import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rt_search import MovieSearch, search_movie


def hit(title="Example", slug="example"):
    return {"title": title, "vanity": slug, "type": "movie", "runTime": 92, "releaseYear": 2022,
            "rottenTomatoes": {"wantToSeeCount": 325, "audienceScore": 0},
            "castCrew": {"crew": {"Director": ["A. Director"]}}}


class PublicMovieSearch(unittest.TestCase):
    def test_old_titles_rotate_over_four_weeks_and_misses_share_batches(self):
        search = MovieSearch()
        search.request = Mock(side_effect=lambda queries: [{"hits": []} for _ in queries])
        old = [(f"Classic {i}", 1950) for i in range(100)]
        priority = [("Near cutoff", 1980), ("Recent", 2026), ("Undated", 0)]
        start = datetime(2026, 11, 2, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as folder, patch("rt_search.datetime") as clock:
            cache = Path(folder) / "search.db"
            clock.now.return_value = start
            list(search.titles(old + priority, cache))
            rotation = []
            for week in range(1, 5):
                clock.now.return_value = start + timedelta(weeks=week)
                search.request.reset_mock()
                list(search.titles(old + priority, cache, weekly_keys=set(priority)))
                queried = [q["query"] for call in search.request.call_args_list for q in call.args[0]]
                self.assertEqual(search.request.call_count, (len(queried) + 31) // 32)
                self.assertTrue({name for name, year in priority}.issubset(queried))
                rotation.extend(name for name in queried if name.startswith("Classic"))
            self.assertCountEqual(rotation, [name for name, year in old])
            search.request.reset_mock()
            list(search.titles(old + [("Never searched", 1900)], cache))
            self.assertEqual([q["query"] for q in search.request.call_args.args[0]], ["Never searched"])

    def test_scores_are_optional_and_want_to_see_is_never_a_count(self):
        movie = search_movie(hit(), "2026-11-27")
        self.assertEqual(movie["audience"], 0)
        self.assertEqual(movie["rtPath"], "/m/example")
        self.assertIsNone(search_movie({**hit(), "runTime": 0}, "2026-11-27")["minutes"])
        self.assertEqual(movie["directors"], ["A. Director"])
        for key in ("score", "criticReviews", "audienceCountMin", "wantToSeeCount"):
            self.assertNotIn(key, movie)
        self.assertIsNone(search_movie({**hit(), "type": "tvSeries"}, "2026-11-27"))
        self.assertIsNone(search_movie(hit(slug="name/../other"), "2026-11-27"))

    def test_annual_keeps_full_source_count_even_for_capped_windows(self):
        search = MovieSearch()
        search.request = Mock(return_value=[{"nbHits": 1300, "hits": [hit()]}])
        with patch("rt_search.YEAR_WINDOW", 1):
            result, = search.annual([2022])
        self.assertEqual((result["total"], result["returned"], len(result["movies"])), (1300, 1, 1))
        self.assertIn("releaseYear = 2022", search.request.call_args[0][0][0]["filters"])

    def test_annual_does_not_report_a_partial_response_as_checked(self):
        search = MovieSearch()
        search.request = Mock(return_value=[{"nbHits": 2, "hits": []}])
        with self.assertRaisesRegex(ValueError, "2022"):
            list(search.annual([2022]))

    def test_title_search_checkpoints_matches_and_empty_results(self):
        search = MovieSearch()
        search.request = Mock(return_value=[{"hits": [hit()]}, {"hits": []}])
        keys = [("Example", 2022), ("Unknown", 0)]
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "titles.sqlite"
            expected = dict(search.titles(keys + keys, cache))
            self.assertEqual(expected[("Example", 2022)][0]["title"], "Example")
            self.assertEqual(expected[("Unknown", 0)], [])
            self.assertEqual(dict(search.titles(keys, cache)), expected)
            with patch("rt_search.fetch", side_effect=AssertionError("unexpected request")):
                self.assertEqual(dict(MovieSearch().titles(keys, cache)), expected)
            search.request.assert_called_once()
            q1, q2 = search.request.call_args[0][0]
            self.assertIn("releaseYear >= 2018", q1["filters"])
            self.assertNotIn("releaseYear", q2["filters"])
