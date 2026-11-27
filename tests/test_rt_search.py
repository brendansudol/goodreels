import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rt_search import MovieSearch, search_movie


def hit(title="Example", slug="example"):
    return {"title": title, "vanity": slug, "type": "movie", "runTime": 92, "releaseYear": 2022,
            "rottenTomatoes": {"wantToSeeCount": 325, "audienceScore": 0},
            "castCrew": {"crew": {"Director": ["A. Director"]}}}


class PublicMovieSearch(unittest.TestCase):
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
        search = MovieSearch.__new__(MovieSearch)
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
        search = MovieSearch.__new__(MovieSearch)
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
