import unittest
from unittest.mock import Mock

from discovery import ScoreIndex, screen_offers
from review_counts import scheduled_pages


def listing(i, year, title, imdb=None):
    return dict(id=i, year=year, title=title, minutes=90, imdbId=imdb, directors=["Example Director"],
                popularity=5, path="/us/movie/" + i, stores={}, score=None, audience=None)


def hit(i, year, title, **other):
    return dict(rtPath="/m/" + i, year=year, title=title, minutes=90, directors=["Example Director"],
                score=95, audience=93, **other)


class Discovery(unittest.TestCase):
    def test_cached_title_hits_do_not_replace_newer_annual_scores(self):
        index = ScoreIndex()
        fresh = hit("film", 1950, "Film", checked="2026-12-14")
        index.update([fresh])
        index.update([{**fresh, "checked": "2026-12-07", "score": 70}])
        self.assertEqual(index.rows["/m/film"], fresh)

    def test_drop_below_cutoff_needs_fresh_evidence_and_primary_verification(self):
        movie = listing("a", 1950, "Old")
        card = dict(hit("a", 1950, "Old"), checked="2026-12-07")
        saved = {**movie, "rtScorecard": card, "rtPath": "/m/a", "score": 95}
        for checked, expected in [("2026-11-30", {}), ("2026-12-14", {"a": "/m/a"})]:
            search = Mock()
            changed = {**card, "checked": checked, "score": 79, "audience": 76}
            search.annual.return_value = [{"movies": [changed]}]
            _, paths, _, _ = screen_offers([[{"content": {}, "movie": movie}]], search, {"a": saved},
                                            [saved], {}, lambda n, **kw: n["movie"], lambda ms: {},
                                            1950, 1950, ":memory:", blind_per_year=0)
            self.assertEqual(paths, expected)
            self.assertEqual(saved["score"], 95)

    def test_widened_title_search_keeps_the_original_priority(self):
        search = Mock()
        search.annual.return_value = []
        search.titles.return_value = []
        movies = [listing("a", 1950, "Old"), dict(listing("b", 1960, "Close"), score=79),
                  listing("c", 2099, "Recent")]
        screen_offers([[{"content": {}, "movie": m} for m in movies]], search, {}, [], {},
                      lambda n, **kw: n["movie"], lambda ms: {}, 1950, 2099, ":memory:", blind_per_year=0)
        self.assertEqual(search.titles.call_count, 2)
        wide = search.titles.call_args
        self.assertIn(("Old", 0), wide.args[0])
        self.assertNotIn(("Old", 0), wide.kwargs["weekly_keys"])
        self.assertIn(("Close", 0), wide.kwargs["weekly_keys"])
        self.assertIn(("Recent", 0), wide.kwargs["weekly_keys"])

    def test_verified_nominations_cover_early_modern_and_missing_id(self):
        early = listing("early", 1930, "Sample")
        modern = listing("later", 2022, "Another", "tt123")
        search = Mock()
        early_hit = {**hit("early", 1930, "Sample"), "score": 80, "audience": 80}
        search.annual.return_value = [{"movies": [early_hit]}]
        search.titles.return_value = [(("Another", 2022), [hit("later", 2022, "Another")])]
        groups = [[dict(content={}, movie=early)], [dict(content={}, movie=modern)]]
        movies, paths, hints, coverage = screen_offers(
            groups, search, {}, [], {"/m/later": "tt123"}, lambda n, **kwargs: n["movie"],
            lambda rows: {}, 1900, 2022, ":memory:", blind_per_year=0)
        self.assertEqual(paths, {"early": "/m/early", "later": "/m/later"})
        self.assertEqual(hints, {"/m/early": 0, "/m/later": 0})
        self.assertIsNone(movies["early"]["audience"])
        self.assertEqual(coverage[1930]["nominatedBoth"], 1)
        self.assertEqual(coverage[2022]["offered"], 1)

    def test_ambiguous_same_name_and_conflicting_ids_are_not_evidence(self):
        index = ScoreIndex()
        index.update([hit("a", 1930, "Sample"), hit("b", 1930, "Sample")])
        m = listing("x", 1930, "Sample")
        self.assertIsNone(index.match(m, None, {}, {}, None))
        m["imdbId"] = "tt123"
        self.assertIsNone(index.match(m, None, {"/m/a": "tt998", "/m/b": "tt999"}, {}, None))

    def test_restores_previously_verified_offered_film_missing_from_both_indexes(self):
        m = listing("film", 1950, "Sample")
        old = {**m, "rtPath": "/m/film", "rtScorecard": {"title": "Sample", "score": 79, "audience": 80}}
        search = Mock()
        search.annual.return_value = []
        search.titles.return_value = []
        candidates, paths, _, _ = screen_offers(
            [[dict(content={}, movie=m)]], search, {}, [old], {}, lambda n, **kwargs: n["movie"],
            lambda rows: {}, 1950, 1950, ":memory:", blind_per_year=0)
        self.assertEqual(set(candidates), {"film"})
        self.assertEqual(paths, {"film": "/m/film"})

    def test_reviewed_product_nominates_its_page_even_without_search_or_cache(self):
        m = listing("film", 1950, "Sample")
        search = Mock()
        search.annual.return_value = []
        search.titles.return_value = []
        candidates, paths, hints, _ = screen_offers(
            [[dict(content={}, movie=m)]], search, {}, [], {}, lambda n, **kwargs: n["movie"],
            lambda rows: {"film": {"rtPath": "/m/primary"}}, 1950, 1950, ":memory:", blind_per_year=0)
        self.assertEqual(paths, {"film": "/m/primary"})
        self.assertIn("/m/primary", hints)
        self.assertIsNone(candidates["film"]["score"])

    def test_discovery_budget_reaches_years_with_fewer_movies(self):
        jobs = {"/m/" + str(i): [listing(str(i), 2022, str(i))] for i in range(20)}
        jobs["/m/early"] = [listing("early", 1927, "Early")]
        order = list(scheduled_pages(jobs, {}, hints={}))
        self.assertIn("/m/early", order[:2])


if __name__ == "__main__":
    unittest.main()
