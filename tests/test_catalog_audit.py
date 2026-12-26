import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import refresh_catalog as refresh
import review_counts as rt
from catalog_audit import CatalogAudit
from discovery import screen_offers


def listing(key, **changes):
    return dict({"id": key, "title": key, "path": "/us/movie/" + key, "year": 2019, "minutes": 90,
                 "directors": ["Example"], "imdbId": "tt" + key, "score": None, "audience": None,
                 "rtPath": None, "services": {"Netflix": "https://www.netflix.com/title/12345"},
                 "popularity": 1, "stores": {}}, **changes)


def verified(key):
    card = {"title": key, "year": 2019, "minutes": 90, "score": 95, "criticReviews": 50,
            "director": "Example", "checked": "2026-12-21"}
    return listing(key, score=95, rtPath="/m/" + key, rtScorecard=card)


class AuditTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "scorecards"
        self.output = Path(temp.name) / "audit.json"
        self.summary = Path(temp.name) / "summary"

    def screen(self, movies, audit, hits=()):
        search = Mock()
        search.annual.return_value = [{"movies": hits}]
        search.titles.return_value = []
        groups = [[{"content": {}, "item": m} for m in movies]]
        rows, paths, hints, _ = screen_offers(
            groups, search, {}, audit.previous.values(), {}, lambda n, **kw: n["item"],
            lambda ms: {}, 1900, 2026, ":memory:", blind_per_year=0, audit=audit)
        audit.candidates, audit.paths = rows, paths
        return rows, paths, hints

    def test_distinguishes_offer_loss_metadata_drift_and_discover_only_exits(self):
        previous = [verified(k) for k in ("gone", "changed", "paid", "lost")]
        audit = CatalogAudit(previous, self.db)
        changed = listing("changed", minutes=150, imdbId="different", year=2021)
        lost = listing("lost", score=95, rtRejectedPage={"path": "/m/lost", "checked": "2026-12-22"})
        paid = dict(verified("paid"), services={}, stores={"Apple": {}})
        self.screen([changed, lost, paid], audit)
        audit.write(audit.report({"paid": paid, "lost": lost}), self.output, self.summary)
        report = json.loads(self.output.read_text())
        departures = {r["id"]: r for r in report["departures"]}
        self.assertEqual(departures["gone"]["reason"], "no supported offer in census")
        self.assertEqual(departures["changed"]["changed"], ["imdbId", "year", "minutes"])
        self.assertEqual(departures["changed"]["reason"], "offered but not retained")
        self.assertEqual([r["reason"] for r in report["lostScorecards"]], ["page rejected"])
        self.assertEqual(len(report["discoverExits"]), 4)
        self.assertIn("subscription unavailable", [r["reason"] for r in report["discoverExits"]])
        self.assertNotIn("netflix.com", self.output.read_text())
        self.assertIn("2 departures", self.summary.read_text())

    def test_unmatched_scores_are_review_only_and_below_cutoff_checks_supersede_hints(self):
        audit = CatalogAudit([], self.db)
        hits = [dict(verified(k)["rtScorecard"], rtPath="/m/" + k) for k in ("a", "b", "c", "d")]
        hits.append(dict(hits[0], rtPath="/m/other"))
        movies = [listing(k) for k in ("a", "b", "c", "d")] + [listing("e", score=80)]
        rows, paths, _ = self.screen(movies, audit, hits)
        self.assertNotIn("a", rows)
        self.assertIsNone(rows["b"]["score"])
        rows["c"]["rtScorecard"] = {"score": 79, "audience": 64}
        report = audit.report({"d": verified("d")})
        flags = {r["id"]: r for r in report["unmatched"]}
        self.assertEqual(set(flags), {"a", "b", "e"})
        self.assertEqual(len(flags["a"]["candidates"]), 2)
        self.assertEqual(flags["a"]["reason"], "ambiguous or conflicting match")
        self.assertEqual(flags["b"]["nominatedPage"], "https://www.rottentomatoes.com" + paths["b"])
        self.assertEqual(flags["e"]["reason"], "no verified page")
        audit.write(report, self.output)
        later = CatalogAudit([], self.db)
        self.assertIsNone(later.retry_path(movies[0]))
        self.assertEqual(later.report({"a": verified("a")})["verifiedSinceLastRun"], ["a"])

    def test_recovery_survives_a_missing_week_and_consumes_only_one_discovery_slot(self):
        old = verified("returning")
        audit = CatalogAudit([old], self.db)
        audit.write(audit.report({}), self.output)
        later = CatalogAudit([], self.db)
        current = listing("returning", imdbId="corrected")
        self.assertIsNone(later.retry_path(dict(current, path="/us/movie/different")))
        self.assertIsNone(later.retry_path(dict(current, title="Another film")))
        hit = dict(verified("new")["rtScorecard"], rtPath="/m/new")
        rows, paths, hints = self.screen([current, listing("new")], later, [hit])
        self.assertEqual(paths["returning"], old["rtPath"])
        self.assertIsNone(rows["returning"]["score"])
        catalog = {}
        with patch.object(rt, "fetch_scorecard", return_value=old["rtScorecard"]) as fetch, patch.object(rt.time, "sleep"):
            refresh.verify_discoveries(catalog, rows, paths, hints, {}, [], 1, self.db, {})
            fetch.assert_called_once_with(old["rtPath"])
        self.assertEqual(set(catalog), {"returning"})
        report = later.report(catalog)
        self.assertEqual(report["verifiedSinceLastRun"], ["returning"])
        later.write(report, self.output)
        self.assertIsNone(CatalogAudit([], self.db).retry_path(current))

    def test_failed_run_and_wrong_cut_do_not_establish_a_recovery(self):
        old = verified("changed")
        audit = CatalogAudit([old], self.db)
        current = listing("changed", minutes=149, imdbId="new")
        rows, paths, hints = self.screen([current], audit)
        self.assertEqual(paths["changed"], old["rtPath"])
        catalog = {}
        with patch.object(rt, "fetch_scorecard", return_value=old["rtScorecard"]), patch.object(rt.time, "sleep"):
            refresh.verify_discoveries(catalog, rows, paths, hints, {}, [old], 1, self.db, {})
        self.assertFalse(catalog)
        audit.write(audit.report(catalog), self.output, complete=False)
        self.assertTrue(self.output.exists())
        self.assertIsNone(CatalogAudit([], self.db).retry_path(current))
