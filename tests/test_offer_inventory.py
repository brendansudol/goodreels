import sys
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from offer_inventory import IncompleteInventory, inventory_batches, undated_listings, source_totals


def page(years, expected=None, cursor=None):
    return {"totalCount": len(years) if expected is None else expected,
            "pageInfo": {"hasNextPage": bool(cursor), "endCursor": cursor},
            "edges": [{"node": {"id": key, "content": {"originalReleaseYear": year}}}
                      for key, year in years]}


class OfferedInventoryTests(unittest.TestCase):
    def test_small_neighboring_years_share_a_page_and_keep_unscored_rows(self):
        def fetch(scores, packages, genre_filter):
            self.assertIsNone(scores)
            self.assertEqual(genre_filter, {"releaseYear": {"min": 1920, "max": 1925}})
            return page([("silent", 1921), ("short", 1925)])
        batches = list(inventory_batches(fetch, 1920, 1925, ["nfx"]))
        self.assertEqual([(start, end, [node["id"] for node in nodes]) for start, end, nodes in batches],
                         [(1920, 1925, ["silent", "short"])])

    def test_oversized_range_reconciles_disjoint_years(self):
        def fetch(scores, packages, genre_filter):
            low, high = genre_filter["releaseYear"].values()
            if low != high:
                return page([], expected=3)
            return page([("a", 2020), ("b", 2020)] if low == 2020 else [("c", 2021)])
        self.assertEqual([len(nodes) for _, _, nodes in inventory_batches(fetch, 2020, 2021, ["nfx"], 2)], [2, 1])

    def test_source_total_can_change_during_a_long_scan(self):
        totals = iter([3, 4])
        def fetch(scores, packages, genre_filter):
            lo, hi = genre_filter["releaseYear"].values()
            if lo != hi:
                return page([], expected=next(totals))
            return page([(f"{lo}-A", lo), (f"{lo}-B", lo)])
        groups = list(inventory_batches(fetch, 2020, 2021, ["nfx"], window=2))
        self.assertEqual([len(nodes) for _, _, nodes in groups], [2, 2])

    def test_unreconciled_change_in_aggregate_source_total_still_fails(self):
        def fetch(scores, packages, genre_filter):
            lo, hi = genre_filter["releaseYear"].values()
            return page([], expected=3) if lo != hi else page([(str(lo), lo)])
        with self.assertRaisesRegex(IncompleteInventory, "returned 2 of 3"):
            list(inventory_batches(fetch, 2020, 2021, ["nfx"], window=2))

    def test_duplicate_page_hole_and_inconsistent_year_are_rejected(self):
        def duplicate(scores, packages, genre_filter, after=""):
            return page([("a", 1960)], expected=2, cursor=None if after else "more")
        with self.assertRaisesRegex(IncompleteInventory, "1 distinct listings of 2"):
            list(inventory_batches(duplicate, 1960, 1960, ["nfx"]))
        with self.assertRaisesRegex(IncompleteInventory, "with year 0"):
            list(inventory_batches(lambda *a, **k: page([("bad", 0)]), 1960, 1960, ["nfx"]))

    def test_duplicate_pagination_is_repaired_with_smaller_provider_partitions(self):
        def fetch(scores, packages, genre_filter, after=""):
            if "runtime" in genre_filter and genre_filter["runtime"].get("max") != 60:
                return page([])
            if len(packages) == 2:
                return page([("a", 2022)], expected=2, cursor=None if after else "next")
            return page([("a" if packages == ["nfx"] else "b", 2022)])
        result = list(inventory_batches(fetch, 2022, 2022, ["nfx", "itu"]))
        self.assertEqual({node["id"] for node in result[0][2]}, {"a", "b"})

    def test_one_listing_cannot_silently_count_in_two_years(self):
        def fetch(scores, packages, genre_filter):
            lo, hi = genre_filter["releaseYear"].values()
            if lo != hi:
                return page([], expected=2)
            return page([("moved", lo)])
        with self.assertRaisesRegex(IncompleteInventory, "moved between year partitions"):
            list(inventory_batches(fetch, 2020, 2021, ["nfx"], window=1))

    def test_unknown_runtime_is_recovered_from_provider_partition(self):
        def fetch(scores, packages, genre_filter):
            if "runtime" in genre_filter:
                return page([("short", 2022)]) if genre_filter["runtime"].get("max") == 60 else page([])
            if len(packages) > 1:
                return page([], expected=3)
            return page([("short", 2022), ("unknown", 2022)] if packages == ["nfx"] else
                        [("unknown", 2022), ("second", 2022)])
        batches = list(inventory_batches(fetch, 2022, 2022, ["nfx", "itu"], window=2))
        self.assertEqual({n["id"] for n in batches[0][2]}, {"short", "unknown", "second"})

    def test_global_totals_and_undated_count_use_the_same_release_year_order(self):
        def graphql(query, variables):
            self.assertEqual(query.count("sortBy:RELEASE_YEAR"), 2)
            self.assertEqual(variables["all0"]["packages"], ["itu"])
            self.assertEqual(variables["dated0"]["releaseYear"], {"min": 1})
            return {"all0": {"totalCount": 4}, "dated0": {"totalCount": 2}}
        self.assertEqual(source_totals(graphql, ["itu"]), (4, 2))

    def test_undated_hole_recovers_only_with_live_offer_details_and_matching_global_totals(self):
        import refresh_catalog as refresh
        dated = {"id": "dated", "content": {"originalReleaseYear": 2025}}
        offered = {"id": "previous", "content": {"originalReleaseYear": 0}}
        indexed = {"id": "indexed", "content": {"originalReleaseYear": None}}
        withdrawn = {"id": "withdrawn", "content": {"originalReleaseYear": 0}}
        def graphql(query, variables):
            if "sortBy: RELEASE_YEAR" in query:
                return {"popularTitles": page([("dated", 2025), ("indexed", None)])}
            return {"all0": {"totalCount": 3}, "dated0": {"totalCount": 1}}
        def discover():
            return list(refresh.discovery_groups())
        with patch.object(refresh, "inventory_batches", return_value=[(2025, 2025, [dated])]), \
             patch.object(refresh, "graphql", side_effect=graphql), \
             patch.object(refresh, "fetch_page", return_value=page([("indexed", None), ("dated", 2025)])), \
             patch.object(refresh, "previous_snapshot", return_value={"coverage":{"undatedListingIds":["previous","dated","withdrawn"]}}), \
             patch.object(refresh, "movie", side_effect=lambda n, **k: n is offered), \
             patch.object(refresh, "detail_batch", return_value=[offered,withdrawn]) as details:
            self.assertEqual(discover(), [[dated], [indexed, offered]])
            details.assert_called_once_with(["previous", "withdrawn"])
            details.return_value = [withdrawn]
            with self.assertRaisesRegex(IncompleteInventory, "Recovered 1 of 2"):
                discover()

    def test_extra_live_detail_is_separate_from_a_proven_complete_browse_index(self):
        def graphql(query, variables):
            if "sortBy: RELEASE_YEAR" in query:
                return {"popularTitles": page([("indexed", 0)])}
            return {"all0": {"totalCount": 2}, "dated0": {"totalCount": 1}}
        extra = {"id": "extra", "content": {"originalReleaseYear": None}}
        supplemental = set()
        result = undated_listings(graphql, None, ["nfx"], window=2,
                                  recover_missing=lambda found: [extra], detail_only=supplemental)
        self.assertEqual({n["id"] for n in result}, {"indexed", "extra"})
        self.assertEqual(supplemental, {"extra"})

    def test_incomplete_index_and_an_ambiguous_extra_may_not_mask_a_hole(self):
        def graphql(query, variables):
            if "sortBy: RELEASE_YEAR" in query:
                return {"popularTitles": page([("indexed", 0), ("dated", 2000)])}
            return {"all0": {"totalCount": 3}, "dated0": {"totalCount": 1}}
        def fetch(*args, **kwargs):
            return page([("indexed", 0), ("dated", 2000)])
        extra = [{"id": i, "content": {"originalReleaseYear": 0}} for i in ("extra-1", "extra-2")]
        with self.assertRaisesRegex(IncompleteInventory, "Recovered 3 of 2"):
            undated_listings(graphql, fetch, ["nfx"], window=3,
                             recover_missing=lambda found: extra, detail_only=set())

    def test_undated_source_tail_requires_an_actual_unknown_year(self):
        def graphql(query, variables):
            if "sortBy: RELEASE_YEAR" in query:
                self.assertEqual(variables["after"], "MQ==")
                self.assertEqual(variables["first"], 1)
                self.assertNotIn("tomatoMeter", variables["filter"])
                return {"popularTitles": page([("unknown", 0)])}
            self.assertEqual(variables["dated0"]["releaseYear"], {"min": 1})
            self.assertNotIn("releaseYear", variables["all0"])
            return {"all0": {"totalCount": 2}, "dated0": {"totalCount": 1}}
        result = undated_listings(graphql, None, packages=["nfx"], window=2)
        self.assertEqual([n["id"] for n in result], ["unknown"])

    def test_undated_scan_can_recover_if_the_order_of_nulls_changes(self):
        def graphql(query, variables):
            if "sortBy: RELEASE_YEAR" in query:
                return {"popularTitles": page([("recent", 2020)])}
            return {"all0": {"totalCount": 2}, "dated0": {"totalCount": 1}}
        def fetch(*args, **kwargs):
            return page([("unknown", None), ("recent", 2020)])
        result = undated_listings(graphql, fetch, packages=["nfx"], window=2)
        self.assertEqual([n["id"] for n in result], ["unknown"])


if __name__ == "__main__":
    unittest.main()
