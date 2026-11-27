import unittest
from copy import deepcopy
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import audit_store_products as store


def movie(i="tm1", year=1968):
    offer = {"url": "https://tv.apple.com/us/movie/kill/umc.cmc.x?playableId=tvs.sbd.9001%3A1323070574"}
    return {"id": i, "year": year, "minutes": 114, "title": "Kill!", "directors": ["Kihachi Okamoto"],
            "path": "/us/movie/kill-1968", "stores": {"Apple TV Store": {"rent": offer, "buy": offer}},
            "score": 90, "audience": 90, "rtScorecard": {"criticReviews": 40, "audienceCountMin": 50}}


class AppleProductAudit(unittest.TestCase):
    def test_product_ids_require_an_explicit_apple_us_movie_sku(self):
        url = movie()["stores"]["Apple TV Store"]["rent"]["url"]
        self.assertEqual(store.apple_id(url), "1323070574")
        for invalid in [url.replace("tv.apple.com", "tv.apple.com.example"), url.replace("/us/", "/ca/"),
                        url.replace("9001", "other"), url + "&playableId=123", url.split("?")[0]]:
            self.assertIsNone(store.apple_id(invalid))

    def test_sample_covers_qualifiers_and_rotates_the_remaining_year_groups(self):
        exact = movie()
        self.assertTrue(store.default_both_90(exact))
        old = {**movie("tm-old"), "rtScorecard": {}, "archivedCounts": {"score": {"count": 40}, "audience": {"count": 50}}}
        self.assertTrue(store.default_both_90(old))
        self.assertFalse(store.default_both_90({**old, "rtScorecard": {"criticReviews": 0}}))
        remaining = [{**movie(str(i), year), "audience": 89} for year in [1968, 2000] for i in range(year, year+10)]
        rows = [exact, old, *remaining]
        def ids(week):
            return {m["id"] for m, _ in store.sample(rows, week, 1)}
        self.assertEqual(len(ids("a")), 4)
        self.assertIn("tm1", ids("b"))
        self.assertNotEqual(ids("a"), ids("b"))
        self.assertEqual(ids("a"), {m["id"] for m, _ in store.sample(list(reversed(rows)), "a", 1)})

    def test_read_only_pair_check_keeps_different_cuts_and_remakes_for_review(self):
        m = movie()
        original = deepcopy(m)
        apple = {"trackName": "Kill!", "artistName": "Keiichi Ozawa", "trackTimeMillis": 86*60000,
                 "kind": "feature-movie", "releaseDate": "2016-01-01"}
        calls = []
        def lookup(keys):
            calls.append(keys)
            return {"1323070574": apple}
        result = store.audit([m], "2026-W48", lookup=lookup)
        self.assertEqual(calls, [{"1323070574"}])
        self.assertEqual(result["listingProductPairs"], 1)
        self.assertEqual(result["flags"][0]["reason"], "Product identity needs review")
        self.assertEqual(set(result["flags"][0]["offers"]["offerTypes"]), {"rent", "buy"})
        self.assertEqual(m, original)
        meta = {"title": "Kill!", "year": 1968, "minutes": 114, "credit": "Kihachi Okamoto", "kind": "feature-movie"}
        self.assertIsNone(store.assess(m, meta))
        for changed in [{"year": 2022}, {"title": "Kiru"}, {"minutes": None}, {"title": "Kill! (Director's Cut)"}]:
            self.assertTrue(store.assess(m, {**meta, **changed}))
        self.assertEqual(store.assess(m, None), "No U.S. product returned")

    def test_unexpected_and_non_us_products_never_match_a_requested_sku(self):
        result = {"resultCount": 3, "results": [{"trackId": 10, "country": "CAN"},
                                                 {"trackId": 11, "country": "USA"}, {"trackId": 12, "country": "USA"}]}
        with patch.object(store, "read_json", return_value=result):
            self.assertEqual(set(store.lookup_products(["10", "11"])), {"11"})
        with patch.object(store, "read_json", return_value={"resultCount": 1, "results": []}):
            with self.assertRaises(ValueError):
                store.lookup_products(["11"])
