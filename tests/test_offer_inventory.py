import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from offer_inventory import (IncompleteInventory, inventory_batches, undated_listings, source_totals,
                             reconciled_year_groups, year_range_counts, offer_checkpoint, load_stage, save_stage)


def page(years, expected=None, cursor=None):
    return {"totalCount": len(years) if expected is None else expected,
            "pageInfo": {"hasNextPage": bool(cursor), "endCursor": cursor},
            "edges": [{"node": {"id": key, "content": {"originalReleaseYear": year}}}
                      for key, year in years]}


class OfferedInventoryTests(unittest.TestCase):
    def test_interrupted_scan_resumes_at_next_year_and_repairs_changed_earlier_ranges(self):
        def interrupted(lo, hi, attempt):
            yield 1, 1950, [{"id": "old", "content": {"originalReleaseYear": 1923}}]
            yield 1951, 2000, [{"id": "kept", "content": {"originalReleaseYear": 1985}}]
            raise TimeoutError()

        calls = []
        def resume(lo, hi, attempt):
            calls.append((lo, hi, attempt))
            if lo == 2001:
                yield lo, hi, [{"id": "new", "content": {"originalReleaseYear": 2026}}]
            else:
                yield lo, hi, []

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "checkpoint"
            with offer_checkpoint(path, "same") as db, self.assertRaises(TimeoutError):
                list(reconciled_year_groups(interrupted, None, db))
            with offer_checkpoint(path, "same") as db:
                counts = {(1, 1950): 0, (1951, 2000): 1, (2001, 9999): 1}
                result = list(reconciled_year_groups(resume, lambda scopes: counts, db))
                self.assertEqual([n["id"] for group in result for n in group], ["kept", "new"])
                self.assertEqual(calls, [(2001, 9999, 0), (1, 1950, 1)])

    def test_checkpoint_expires_after_six_hours_or_on_new_week_or_changed_input(self):
        monday = datetime(2026, 12, 14, tzinfo=timezone.utc)
        for start, end, scope in [(monday, monday + timedelta(hours=6), "same"),
                                  (monday - timedelta(minutes=1), monday, "same"),
                                  (monday, monday, "different")]:
            with self.subTest(start=start, end=end, scope=scope), tempfile.TemporaryDirectory() as directory, \
                 patch("offer_inventory.datetime", wraps=datetime) as clock:
                path = Path(directory) / "db"
                clock.now.return_value = start
                with offer_checkpoint(path, "same") as db:
                    save_stage(db, "verified", {"dated": 1})
                    save_stage(db, "pacing", {"retry_at": end.timestamp() + 90})
                    with db:
                        db.execute("INSERT INTO ranges VALUES (1,9999,1,NULL)")
                clock.now.return_value = end
                with offer_checkpoint(path, scope) as db:
                    self.assertIsNone(load_stage(db, "verified"))
                    self.assertEqual(load_stage(db, "pacing")["retry_at"], end.timestamp() + 90)
                    self.assertEqual(db.execute("SELECT count(*) FROM ranges").fetchone()[0], 0)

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

    def test_prior_counts_skip_large_probes_but_cover_new_old_and_growing_ranges(self):
        calls = []
        def fetch(scores, packages, genre_filter):
            bounds = tuple(genre_filter["releaseYear"].values())
            calls.append(bounds)
            rows = [("old", 1902), ("new", 2010), ("future", 2040), ("another", 2040)]
            return page([(key, year) for key, year in rows if bounds[0] <= year <= bounds[1]])

        # The first half has shrunk. The second half was empty and now needs splitting.
        groups = list(inventory_batches(fetch, 1900, 2099, ["nfx"], window=2, check_parents=False,
                                        estimates={1940: 2, 1980: 1}))
        self.assertNotIn((1900, 2099), calls)
        self.assertIn((2000, 2099), calls)
        self.assertEqual([node["id"] for _, _, group in groups for node in group],
                         ["old", "new", "future", "another"])
        self.assertEqual([y for lo, hi, _ in groups for y in range(lo, hi + 1)], list(range(1900, 2100)))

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

    def test_stale_source_year_uses_independent_detail_during_full_range_scan(self):
        def fetch(scores, packages, genre_filter):
            lo, hi = genre_filter["releaseYear"].values()
            if lo != hi:
                return page([], expected=2)
            return page([("other", 2014)] if lo == 2014 else [("moved", 2014)])
        corrections = []
        def detail(node_id):
            corrections.append(node_id)
            return {"id": node_id, "content": {"originalReleaseYear": 2014, "title": "Current detail"}}
        batches = list(inventory_batches(fetch, 2014, 2015, ["itu"], window=1, confirm_moved=detail))
        self.assertEqual(corrections, ["moved"])
        self.assertEqual(batches[1][2][0]["content"], {"originalReleaseYear": 2014, "title":"Current detail"})
        with self.assertRaisesRegex(IncompleteInventory, "with year 2014"):
            list(inventory_batches(fetch, 2014, 2015, ["itu"], window=1, confirm_moved=lambda i: None))

    def test_verified_move_cannot_count_twice_in_full_union(self):
        region_totals = iter([3,2])
        def fetch(scores, packages, genre_filter):
            lo, hi = genre_filter["releaseYear"].values()
            if lo != hi:
                return page([], expected=next(region_totals))
            return page([("other", 2014), ("moved", 2014)] if lo == 2014 else [("moved", 2014)])
        def detail(i):
            return {"id": i, "content":{"originalReleaseYear":2014}}
        groups = list(inventory_batches(fetch, 2014, 2015, ["itu"], window=2, confirm_moved=detail))
        self.assertEqual([len(nodes) for _, _, nodes in groups], [2,0])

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

    def test_changed_partitions_are_replaced_before_any_rows_reach_the_shelf(self):
        def node(key, year):
            return {"id":key, "content":{"originalReleaseYear":year}}
        calls = []
        def scan(lo, hi, attempt):
            calls.append((lo, hi, attempt))
            if not attempt:
                return [(2010,2010,[node("old",2010)]), (2015,2015,[node("stable",2015)])]
            return [(2010,2010,[node("new",2010),node("second",2010)])]
        def measure(scopes):
            self.assertEqual(scopes, [(2010,2010),(2015,2015)])
            return {(2010,2010):2,(2015,2015):1}
        result = list(reconciled_year_groups(scan, measure))
        self.assertEqual([[n["id"] for n in group] for group in result], [["new","second"],["stable"]])
        self.assertEqual(calls, [(1,9999,0),(2010,2010,1)])

    def test_staged_partitions_with_persistent_source_hole_are_rejected(self):
        def scan(lo, hi, attempt):
            return [(2000,2000,[])]
        with self.assertRaisesRegex(IncompleteInventory, "did not reconcile"):
            list(reconciled_year_groups(scan, lambda scopes: {(2000,2000):1}))

    def test_count_only_recheck_uses_disjoint_unscored_filters(self):
        def graphql(q, variables):
            self.assertEqual(q.count("sortBy:RELEASE_YEAR"), 2)
            self.assertNotIn("tomatoMeter", str(variables))
            self.assertEqual(variables["f0"]["releaseYear"], {"min":1910,"max":1920})
            return {"f0":{"totalCount":8},"f1":{"totalCount":1}}
        self.assertEqual(year_range_counts(graphql, ["nfx"], [(1910,1920),(2024,2024)]),
                         {(1910,1920):8,(2024,2024):1})

    def test_global_totals_and_undated_count_use_the_same_release_year_order(self):
        def graphql(query, variables):
            self.assertEqual(query.count("sortBy:RELEASE_YEAR"), 2)
            self.assertEqual(variables["all0"]["packages"], ["itu"])
            self.assertEqual(variables["dated0"]["releaseYear"], {"min": 1})
            return {"all0": {"totalCount": 4}, "dated0": {"totalCount": 2}}
        self.assertEqual(source_totals(graphql, ["itu"]), (4, 2))

    def test_impossible_global_counts_are_rechecked_and_must_reconcile(self):
        def graphql(query, variables):
            total = 4 if "first:2" in query else 2
            return {"all0": {"totalCount": total}, "dated0": {"totalCount": 3}}
        self.assertEqual(source_totals(graphql, ["itu"]), (4, 3))
        with self.assertRaisesRegex(IncompleteInventory, "3 dated listings of 2 overall"):
            source_totals(lambda q, v: graphql("", v), ["itu"])

    def test_conflicting_runtime_counts_use_direct_listing_pages_and_require_the_full_union(self):
        rechecks = []
        def graphql(query, variables):
            result = {}
            for key, scope in variables.items():
                if "runtime" not in scope and scope["packages"] == ["nfx", "itu"]:
                    count = 4 if key.startswith("all") else 3
                elif scope.get("runtime") == {"min": 2, "max": 3}:
                    count = 1 if key.startswith("all") else 2
                    if "first:2" in query:
                        rechecks.append(key)
                else:
                    count = 0
                result[key] = {"totalCount": count}
            return result
        def fetch(scores, packages, genre_filter):
            self.assertIsNone(scores)
            self.assertEqual(genre_filter, {"runtime": {"min": 2, "max": 3}})
            return page([("dated", 2000), ("unknown", None)])
        rows = undated_listings(graphql, fetch, ["nfx", "itu"], window=3)
        self.assertEqual(rechecks, ["all0", "dated0"])
        self.assertEqual([n["id"] for n in rows], ["unknown"])
        with self.assertRaisesRegex(IncompleteInventory, "Recovered 0 of 1"):
            undated_listings(graphql, lambda *a, **kw: page([("dated", 2000)]), ["nfx", "itu"], window=3)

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
        with patch.object(refresh, "year_range_counts", return_value={(2025, 2025): 1}), \
             patch.object(refresh, "inventory_batches", return_value=[(2025, 2025, [dated])]), \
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

    def test_newly_dated_detail_is_rechecked_separately_and_cannot_cover_a_hole(self):
        import refresh_catalog as refresh
        indexed = {"id": "indexed", "content": {"originalReleaseYear": 2026}}
        extra = {"id": "extra", "content": {"originalReleaseYear": 2026}}
        snapshot = {"coverage": {"undatedListingIds": ["extra"]}}
        def screen(groups, *args, audit=None):
            self.assertEqual([n["id"] for group in groups for n in group], ["indexed", "extra"])
            return {}, {}, {}, {}
        with patch.object(refresh, "inventory_batches", return_value=[(2026, 2026, [indexed])]), \
             patch.object(refresh, "year_range_counts", return_value={(2026, 2026): 1}), \
             patch.object(refresh, "graphql", return_value={"all0": {"totalCount": 1}, "dated0": {"totalCount": 1}}), \
             patch.object(refresh, "previous_snapshot", return_value=snapshot), \
             patch.object(refresh, "movie", return_value=extra), \
             patch.object(refresh, "detail_batch", return_value=[extra]) as details, \
             patch.object(refresh, "screen_offers", side_effect=screen), patch.object(refresh, "verify_discoveries"):
            coverage = refresh.discover_offered(refresh.discovery_groups(), {}, {}, [], 0)
            self.assertEqual(coverage["undatedListingIds"], [])
            self.assertEqual(coverage["detailOnlyDatedIds"], ["extra"])
            snapshot["coverage"] = coverage
            self.assertEqual(refresh.discover_offered(refresh.discovery_groups(), {}, {}, [], 0), coverage)
            self.assertEqual(details.call_count, 2)
            with patch.object(refresh, "source_totals", return_value=(2, 2)):
                with self.assertRaisesRegex(IncompleteInventory, "1 dated"):
                    list(refresh.discovery_groups())
            details.return_value = []
            self.assertEqual(list(refresh.discovery_groups()), [[indexed], []])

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
