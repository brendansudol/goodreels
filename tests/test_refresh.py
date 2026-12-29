import base64
import copy
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import audience_catalog as audience
import refresh_catalog as refresh
import review_counts as rt
from count_archive import apply_archives

def film(i="tm1", imdb="tt1", title="Example", **changes):
    return dict(dict(id=i, imdbId=imdb, title=title, year=2024, minutes=92, score=95, audience=95,
                     rtPath="/m/example", path="/us/movie/example", popularity=1, services={},
                     stores={"Fandango at Home":{"rent":{"url":"https://athome.fandango.com/content/browse/details/Example/1234","price":3.99}}}),
                **changes)

def primary(**changes):
    return dict(dict(title="Example", year=2024, minutes=92, score=100, audience=95, criticReviews=41,
                     audienceCountLabel="100+ Verified Ratings", audienceCountMin=100),
                **changes)

def listing(i, imdb, director="Jane Doe", score=None, offered=True):
    return {"id": i, "content": {"title": "Example", "originalTitle": "Example",
            "fullPath": "/us/movie/example", "originalReleaseYear": 2024, "runtime": 92,
            "ageCertification": None, "shortDescription": "", "genres": [], "posterUrl": None,
            "backdrops": [], "credits": [{"name": director}], "externalIds": {"imdbId": imdb},
            "scoring": {"tomatoMeter": score, "tmdbPopularity": 1}}, "paid": [],
            "offers": [{"package": {"shortName": "nfx"}, "standardWebURL": "https://www.netflix.com/title/123"}] if offered else []}

class Scores(unittest.TestCase):
    def test_old_stable_scorecards_wait_four_weeks_while_near_cutoffs_and_recent_stay_weekly(self):
        today = datetime.now(timezone.utc).date()
        for year, score, age, expected in [(1950, 96, 7, 0), (1950, 96, 28, 1),
                                            (1950, 79, 7, 1), (1950, 92, 7, 1),
                                            (today.year, 96, 7, 1), (today.year, 96, 6, 0)]:
            with self.subTest(year=year, score=score, age=age), tempfile.TemporaryDirectory() as directory:
                card = primary(year=year, score=score, checked=(today - timedelta(days=age)).isoformat())
                previous = film(year=year, score=score, rtScorecard=card)
                item = film(year=year, score=score)
                with patch.object(rt, "fetch_scorecard", return_value=card) as fetch, patch.object(rt.time, "sleep"):
                    rt.add_review_counts({"tm1":item}, {"/m/example":"tt1"}, [previous], 1,
                                         cache_path=Path(directory)/"cache", path_index={})
                    self.assertEqual(fetch.call_count, expected)
                    self.assertEqual(item["score"], score)

    def test_revisits_prioritize_cutoffs_without_starving_older_films(self):
        jobs = {}
        for path, score, checked in [("old", 95, "2026-10-01"), ("near", 81, "2026-11-01"), ("also", 90, "2026-11-02")]:
            jobs[path] = [film(year=1960, score=score, rtPath=path, rtScorecard=primary(checked=checked))]
        self.assertEqual(list(rt.scheduled_pages(jobs, {})), ["near", "old", "also"])

    def test_upkeep_reserves_checks_for_the_default_view_and_rotates_other_groups(self):
        today = datetime(2026, 12, 28).date()
        jobs = {}

        def add(key, days, **changes):
            path = "/m/" + key
            card = primary(checked=(today - timedelta(days=days)).isoformat())
            item = film(key, rtPath=path, rtScorecard=card, year=1960)
            item.update(changes)
            jobs[path] = [item]

        for i in range(250):
            add(f"other{i}", 30, popularity=10)
        for i in range(20):
            add(f"shelf{i}", 28, services={"Netflix": "url"})
        for i in range(100):
            add(f"probe{i}", 0, rtScorecard={}, score=91)
        add("oldest", 80)
        add("next_oldest", 79)
        add("popular", 40, popularity=1000)
        add("recent", 15, year=2026)
        add("close", 14, score=89)
        order = list(rt.upkeep_pages(jobs, {}, today))
        self.assertCountEqual(order, jobs.keys())
        self.assertEqual(sum(p.startswith("/m/shelf") for p in order[:10]), 4)
        self.assertEqual(sum(p.startswith("/m/probe") for p in order[:10]), 1)
        for name in ("oldest", "next_oldest", "recent", "close", "popular"):
            self.assertIn("/m/" + name, order[:10])

        for i in range(12):
            add(f"overdue{i}", 182, popularity=0)
        batch = list(rt.upkeep_pages(jobs, {}, today))[:10]
        self.assertEqual(sum(p.startswith("/m/overdue") for p in batch), 4)
        self.assertEqual(sum(p.startswith("/m/shelf") for p in batch), 2)

    def test_caught_up_shelf_releases_slots_and_shared_paths_only_appear_once(self):
        today = datetime(2026, 12, 28).date()
        recent = film(services={"Netflix": "url"}, rtPath="recent", score=90, year=2026,
                      popularity=999, rtScorecard=primary(checked="2026-12-21"))
        old = film(rtPath="old", year=1980, rtScorecard=primary(checked="2026-06-01"))
        jobs = {"recent": [recent, dict(recent, id="second")], "old": [old]}
        self.assertEqual(list(rt.upkeep_pages(jobs, {}, today)), ["old", "recent"])
        self.assertEqual(list(rt.upkeep_pages({}, {}, today)), [])

    def test_reserve_only_checks_overdue_confirmed_pages(self):
        today = datetime(2026, 12, 28).date()
        jobs = {}

        def add(path, age, **changes):
            card = primary(checked=(today - timedelta(days=age)).isoformat())
            item = film(path, rtPath=path, rtScorecard=card, year=1980)
            item.update(changes)
            jobs[path] = [item]

        for i in range(200):
            add(f"popular{i}", 7, popularity=100, score=90)
        add("popular0", 28, popularity=100)
        add("unknown", 90, rtScorecard={})
        add("recent", 28, year=2025)
        add("recent-fresh", 27, year=2025)
        add("close", 56, audience=78)
        add("close-fresh", 55, score=92)
        add("stable", 90)
        add("stable-fresh", 83)
        add("shelf", 28, services={"Hulu": "url"})
        order = list(rt.upkeep_pages(jobs, {}, today, regular_limit=0))
        self.assertEqual(order[:2], ["shelf", "stable"])
        self.assertCountEqual(order, ["shelf", "popular0", "recent", "close", "stable"])

    def test_reserve_stops_after_soft_deadline_and_never_expands_regular_checks(self):
        today = datetime.now(timezone.utc).date()
        for age, elapsed, expected in [(7, 1, 1), (35, 1, 3), (35, 35 * 60, 1)]:
            with self.subTest(age=age, elapsed=elapsed), tempfile.TemporaryDirectory() as d:
                budget = rt.ScorecardBudget(4, 2)
                card = primary(checked=(today - timedelta(days=age)).isoformat())
                movies = [film(f"tm{i}", f"tt{i}", rtPath=f"/m/test_{i}", year=today.year,
                               rtScorecard=dict(card)) for i in range(5)]
                ids = {m["rtPath"]: m["imdbId"] for m in movies}
                with patch.object(rt, "fetch_scorecard", return_value=primary(year=today.year)) as fetch, \
                     patch.object(rt, "time") as clock:
                    clock.monotonic.side_effect = [0, elapsed, elapsed]
                    notice = rt.add_review_counts({m["id"]: dict(m) for m in movies}, ids, movies, 3,
                                                  Path(d) / "pages", {}, overdue_reserve=2, budget=budget)
                self.assertEqual(fetch.call_count, expected)
                self.assertIn(f"{expected - 1} of 2 extra", notice)
                self.assertEqual(budget.discovery_limit, 3 if age == 7 else 1)
                self.assertEqual(budget.timed_out, elapsed >= 35 * 60)

    def test_only_unused_reserve_transfers_to_discovery(self):
        for used, expected in ((0, 2250), (500, 2250), (750, 2250), (1000, 2000), (2250, 750)):
            budget = rt.ScorecardBudget(3000, 1500)
            budget.upkeep = used
            self.assertEqual(budget.discovery_limit, expected)
            self.assertLessEqual(used + expected, budget.limit)
        self.assertEqual(rt.ScorecardBudget(501, 0).discovery_limit, 250)

    def test_failed_page_attempts_consume_shared_budget_across_passes(self):
        budget = rt.ScorecardBudget(10, 4)
        old = (datetime.now(timezone.utc).date() - timedelta(days=100)).isoformat()
        prior = [film(f"old{i}", f"tt{i}", rtPath=f"/m/old_{i}", rtScorecard=primary(checked=old))
                 for i in range(5)]
        discoveries = [film(f"new{i}", f"new{i}", rtPath=f"/m/new_{i}") for i in range(10)]
        ids = {m["rtPath"]: m["imdbId"] for m in prior + discoveries}
        with tempfile.TemporaryDirectory() as folder, patch.object(rt.time, "sleep"), \
             patch.object(rt, "fetch_scorecard", side_effect=TimeoutError()) as fetch:
            cache = Path(folder) / "pages"
            rt.add_review_counts({m["id"]: dict(m) for m in prior}, ids, prior, budget.upkeep_limit,
                                 cache, {}, overdue_reserve=budget.reserve, budget=budget)
            self.assertEqual((budget.upkeep, budget.discovery_limit), (5, 5))
            refresh.verify_discoveries({}, {m["id"]: m for m in discoveries}, {}, {}, ids, prior,
                                       budget.discovery_limit, cache, {}, budget=budget)
            self.assertEqual(fetch.call_count, 10)
            self.assertEqual(budget.discovery, 5)
            self.assertIn("including 2 from the unused overdue reserve", budget.summary())

    def test_scorecard_freshness_matches_critic_only_streaming_view(self):
        today = datetime(2026, 12, 28).date()
        current = film(services={"Netflix": "url"}, audience=None, score=90,
                       rtScorecard=primary(criticReviews=40, checked="2026-12-01"))
        older = dict(current, rtScorecard=primary(checked="2026-11-30"))
        archived = dict(current, rtScorecard={}, archivedCounts={"score": {"count": 45}})
        excluded = [dict(current, services={}), dict(current, score=89),
                    dict(archived, rtScorecard=primary(criticReviews=39))]
        summary = refresh.scorecard_freshness([current, older, archived, *excluded], today)
        self.assertIn("3 movies", summary)
        self.assertIn("1 checked in the last 28 days · 1 checked earlier · 1 without a check date", summary)

    def test_upkeep_and_discovery_count_failed_requests_against_the_limit(self):
        movies = [film(f"tm{i}", f"tt{i}", rtPath=f"/m/movie_{i}") for i in range(16)]
        ids = {m["rtPath"]: m["imdbId"] for m in movies}
        error = HTTPError("url", 500, "Error", {}, io.BytesIO())
        self.addCleanup(error.close)
        with tempfile.TemporaryDirectory() as d, patch.object(rt.time, "sleep"), \
             patch.object(rt, "fetch_scorecard", side_effect=error) as fetch:
            cache = Path(d) / "cache"
            catalog = {m["id"]: m for m in movies}
            rt.add_review_counts(catalog, ids, [], 5, cache, {})
            self.assertEqual(fetch.call_count, 5)
            rt.add_review_counts(catalog, ids, [], 4, cache, {}, hints={})
            self.assertEqual(fetch.call_count, 9)
            self.assertEqual(len({call.args[0] for call in fetch.call_args_list}), 9)

    def test_unreadable_json_retries_the_same_request_and_fails_closed(self):
        def response(body):
            stream = io.BytesIO(body)
            stream.headers = {}
            return stream

        url = "https://example.org/films"
        with patch.object(audience, "wait_for_source"), patch.object(audience, "_next_request", {"example.org": 0}):
            with patch.object(audience, "urlopen", side_effect=[response(b""), response(b'{"total": 2}')]) as fetch:
                self.assertEqual(audience.read_json(url, {"page": 2}), {"total": 2})
                self.assertEqual(fetch.call_args_list[0], fetch.call_args_list[1])
            with patch.object(audience, "urlopen", side_effect=[response(b"<html>") for _ in range(4)]) as fetch:
                with self.assertRaisesRegex(audience.InvalidSourceResponse, "example.org/films"):
                    audience.read_json(url)
                self.assertEqual(fetch.call_count, 4)

    def test_unreadable_rt_cursor_recovers_the_same_rows_from_overlapping_pages(self):
        def page(*ids):
            return {"grid": {"list": list(ids)}, "pageInfo": {"hasNextPage": True}}

        with patch.object(audience, "read_json", side_effect=[
                audience.InvalidSourceResponse("empty"), page(9, 10, 11, 12), page(11, 12, 13, 14)]):
            result = audience.browse_page("sort:critic_highest", "MTA=")
            self.assertEqual(result["grid"]["list"], [10, 11, 12, 13])
            self.assertEqual(result["pageInfo"]["endCursor"], "MTQ=")

    def test_rt_recovers_consecutive_bad_offsets_without_gaps_or_duplicates(self):
        path = "ratings:nr,ur~sort:audience_highest"
        attempts = []

        def cursor(n):
            return base64.b64encode(str(n).encode()).decode()

        def fetch(url):
            after = int(base64.b64decode(parse_qs(urlsplit(url).query)["after"][0]))
            attempts.append(after)
            if after in (4048, 4050):
                raise HTTPError(url, 404, "Not Found", {}, io.BytesIO())
            if after in (4047, 4049):
                raise audience.InvalidSourceResponse("Maintenance")
            rows = [{"mediaUrl": f"/m/{i}", "title": str(i), "posterUri": str(after)}
                    for i in range(after + 1, after + 31)]
            return {"grid": {"list": rows}, "pageInfo": {"hasNextPage": True,
                    "startCursor": cursor(after + 1), "endCursor": cursor(after + 30)}}

        with patch.object(audience, "read_json", side_effect=fetch):
            page = audience.browse_page(path, cursor(4049))
        self.assertEqual(attempts, [4049, 4048, 4047, 4046, 4050, 4051])
        self.assertEqual([r["title"] for r in page["grid"]["list"]], list(map(str, range(4050, 4080))))
        self.assertEqual(page["pageInfo"], {"hasNextPage": True,
                                          "startCursor": cursor(4050), "endCursor": cursor(4079)})

    def test_rt_recovery_honors_a_short_last_page(self):
        last = {"grid": {"list": [9, 10, 11]}, "pageInfo": {"hasNextPage": False}}
        with patch.object(audience, "read_json", side_effect=[audience.InvalidSourceResponse(), last]):
            result = audience.browse_page("sort:critic_highest", "MTA=")
        self.assertEqual(result["grid"]["list"], [10, 11])
        self.assertEqual(result["pageInfo"]["endCursor"], "MTI=")
        self.assertFalse(result["pageInfo"]["hasNextPage"])

    def test_rt_recovery_refuses_disagreement_or_a_persistent_outage(self):
        left = {"grid": {"list": [9, 10, 11, 12]}, "pageInfo": {"hasNextPage": True}}
        right = {"grid": {"list": [11, 99, 13, 14]}, "pageInfo": {"hasNextPage": True}}
        with patch.object(audience, "read_json", side_effect=[audience.InvalidSourceResponse(), left, right]):
            with self.assertRaisesRegex(audience.InvalidSourceResponse, "disagree"):
                audience.browse_page("sort:critic_highest", "MTA=")
        with patch.object(audience, "read_json", side_effect=audience.InvalidSourceResponse()) as get:
            with self.assertRaisesRegex(audience.InvalidSourceResponse, "offset 4049"):
                audience.browse_page("sort:critic_highest", "NDA0OQ==")
            self.assertLessEqual(get.call_count, 6)

    def test_rt_recovery_does_not_hide_first_page_or_other_http_errors(self):
        for code, cursor in [(404, None), (403, "MTA="), (429, "MTA=")]:
            error = HTTPError("url", code, "Unavailable", {}, io.BytesIO())
            with self.subTest(code=code), error, patch.object(audience, "read_json", side_effect=error) as get:
                with self.assertRaises(HTTPError) as caught:
                    audience.browse_page("sort:critic_highest", cursor)
                self.assertIs(caught.exception, error)
                get.assert_called_once()

    def test_unchecked_movies_with_two_qualifying_scores_get_checked_first(self):
        palm = film(score=80, audience=80, rtPath="/m/palm", popularity=1)
        jobs = {"/m/palm": [palm]}
        for i in range(5):
            path = f"/m/other_{i}"
            jobs[path] = [film(rtPath=path, audience=None, popularity=100+i)]
        jobs["/m/recent"] = [film(rtPath="/m/recent", rtScorecard=primary(checked="2026-11-07"))]
        jobs["/m/older"] = [film(rtPath="/m/older", rtScorecard=primary(checked="2026-09-12"))]
        queue = list(rt.scheduled_pages(jobs, {}))
        self.assertEqual(queue[0], "/m/palm")
        self.assertEqual(queue[4], "/m/older")
        self.assertEqual(queue[-1], "/m/recent")
        self.assertCountEqual(queue, jobs.keys())

    def test_cold_weekly_rebuild_keeps_verified_counts_with_fresh_offers(self):
        old = film(score=95, audience=89, rtScorecard=primary(score=95, audience=89,
                   criticReviews=254, audienceCountMin=2500, checked="2026-11-27"))
        rebuilt = film(score=95, audience=None, rtPath=None, services={"Hulu": "https://example.org/watch"})
        with tempfile.TemporaryDirectory() as directory:
            rt.add_review_counts({rebuilt["id"]: rebuilt}, {"/m/example":"tt1"}, [old], limit=0,
                                 cache_path=Path(directory)/"empty-cache", path_index={})
        self.assertEqual(rebuilt["rtScorecard"], old["rtScorecard"])
        self.assertEqual((rebuilt["score"], rebuilt["audience"]), (95, 89))
        self.assertIn("Hulu", rebuilt["services"])

    def test_reviewed_listing_metadata_requires_matching_offer(self):
        movie = film("tm165512", "tt2991224", "Tangerines", year=2020, minutes=23,
                     rtPath="/m/tangerines", path="/us/movie/tangerines")
        self.assertNotIn(movie["id"], rt.reviewed_matches([movie]))
        movie["stores"]["Fandango at Home"]["rent"]["url"] = "https://athome.fandango.com/content/browse/details/Tangerines/1036731"
        card = primary(title="Tangerines", year=2013, minutes=83, checked="2026-11-27")
        old = {**movie, "rtScorecard":card}
        with tempfile.TemporaryDirectory() as directory:
            rt.add_review_counts({movie["id"]:movie}, {}, [old], limit=0,
                                 cache_path=Path(directory)/"empty-cache", path_index={})
        self.assertEqual((movie["year"], movie["minutes"]), (2013, 87))

    def test_source_retry_timing(self):
        error = HTTPError("https://example.org", 429, "Too many requests", {}, None)
        self.assertEqual(audience.retry_delay(error, 0), 60)
        error.headers["Retry-After"] = "90"
        self.assertEqual(audience.retry_delay(error, 0), 90)
        error.headers["Retry-After"] = "Thu, 01 Jan 1970 00:02:00 GMT"
        with patch.object(audience.time, "time", return_value=30):
            self.assertEqual(audience.retry_delay(error, 0), 90)

    def test_justwatch_resumes_the_same_page_after_four_429s_and_stays_slower(self):
        url = "https://apis.justwatch.com/graphql"
        now = 0
        waits = []

        def sleep(seconds):
            nonlocal now
            waits.append(seconds)
            now += seconds

        def page():
            response = io.BytesIO(b'{"data":{"popularTitles":{"totalCount":5}}}')
            response.headers = {}
            return response

        failures = [HTTPError(url, 429, "Too many requests", headers, io.BytesIO())
                    for headers in ({}, {"Retry-After": "150"}, {}, {})]
        with audience.justwatch_session() as pace, \
             patch.object(audience, "time") as clock, patch.object(audience, "urlopen") as get:
            clock.monotonic.side_effect = lambda: now
            clock.sleep.side_effect = sleep
            get.side_effect = [page(), *failures, page(), page()]
            refresh.fetch_page(None)
            self.assertEqual(refresh.fetch_page(None, after="cursor")["totalCount"], 5)
            refresh.fetch_page(None, after="next")
            self.assertEqual(waits, [3, 60, 150, 240, 480, 10])
            self.assertEqual((pace.requests, pace.throttles, pace.backoff), (7, 4, 930))
            self.assertEqual(get.call_args_list[1:6], [get.call_args_list[1]] * 5)
            self.assertEqual(audience._request_interval["www.rottentomatoes.com"], 0.5)

    def test_persistent_justwatch_throttle_stops_before_the_next_batch(self):
        url = "https://apis.justwatch.com/graphql"
        ratings = {str(i): {"title": str(i), "score": 95} for i in range(25)}
        with audience.justwatch_session(), \
             patch.object(audience, "wait_for_source"), patch.object(audience, "urlopen") as get:
            get.side_effect = [HTTPError(url, 429, "Too many requests", {}, io.BytesIO()) for _ in range(6)]
            with self.assertRaises(HTTPError) as failure:
                refresh.add_audience({}, ratings, [])
            self.assertEqual(failure.exception.code, 429)
            self.assertEqual(get.call_count, 6)
            self.assertEqual(get.call_args_list, [get.call_args_list[0]] * 6)

    def test_pacing_recovers_gradually_only_after_clean_runs(self):
        pace = audience.JustWatchPacing()
        pace.throttle(60)
        for _ in range(29):
            pace.success()
        self.assertEqual(pace.interval, 5)
        pace.throttle(60)
        pace.success()
        self.assertEqual(pace.interval, 7)
        for _ in range(29):
            pace.success()
        self.assertEqual(pace.interval, 6)
        for _ in range(300):
            pace.success()
        self.assertEqual(pace.interval, 3)

    def test_justwatch_budget_preserves_retry_after_across_runners_and_prevents_publication(self):
        url = "https://apis.justwatch.com/graphql"
        error = HTTPError(url, 429, "Too many requests", {"Retry-After": "150"}, io.BytesIO())
        page = io.BytesIO(b'{"data":{"popularTitles":{"totalCount":5}}}')
        page.headers = {}
        def check_page(*args):
            return refresh.fetch_page(None)

        with tempfile.TemporaryDirectory() as directory, patch.object(refresh, "ROOT", Path(directory)), \
             patch.object(refresh, "identities", return_value={}), patch.object(refresh, "save") as publish, \
             patch.object(refresh, "prepare_offers", side_effect=check_page), \
             patch.object(audience, "time") as clock, patch.object(audience, "urlopen", side_effect=[error, page]) as get, \
             patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": ""}):
            (refresh.ROOT / "data").mkdir()
            clock.time.return_value = 1000
            clock.monotonic.return_value = 700
            with self.assertRaises(refresh.JustWatchPaused):
                refresh.main(offer_budget_minutes=1)
            clock.sleep.assert_not_called()
            self.assertEqual(get.call_count, 1)
            # The second runner starts 40 seconds later with a different monotonic clock.
            clock.time.return_value = 1040
            clock.monotonic.return_value = 10
            def advance(seconds):
                clock.monotonic.return_value += seconds
                clock.time.return_value += seconds
            clock.sleep.side_effect = advance
            refresh.main(prepare_only=True, offer_budget_minutes=2)
            clock.sleep.assert_called_once_with(110)
            self.assertEqual(get.call_count, 2)
            self.assertEqual(get.call_args_list[0].args[0].data, get.call_args_list[1].args[0].data)
            publish.assert_not_called()

    def test_exhausted_retries_keep_the_last_cooldown_for_the_continuation(self):
        url = "https://apis.justwatch.com/graphql"
        errors = [HTTPError(url, 429, "Slow down", {}, io.BytesIO()) for _ in range(6)]
        errors[-1].headers["Retry-After"] = "1800"
        with patch.object(audience, "time") as clock, patch.object(audience, "urlopen", side_effect=errors) as get, \
             patch.object(audience, "wait_for_source"):
            clock.time.return_value = 1000
            clock.monotonic.return_value = 200
            with audience.justwatch_session(budget_minutes=200) as pace:
                with self.assertRaises(refresh.JustWatchPaused):
                    audience.read_json(url)
                self.assertEqual(get.call_count, 6)
                self.assertEqual(pace.snapshot()["retry_at"], 2800)
                self.assertEqual(pace.interval, 10)

    def test_extra_attempts_are_specific_to_justwatch_rate_limits(self):
        for url, code in [("https://apis.justwatch.com/graphql", 503), (audience.RT, 429)]:
            with self.subTest(url=url, code=code), audience.justwatch_session(), patch.dict(audience._next_request, clear=True), \
                 patch.object(audience, "wait_for_source"), patch.object(audience, "urlopen") as get:
                get.side_effect = [HTTPError(url, code, "Unavailable", {}, io.BytesIO()) for _ in range(4)]
                with self.assertRaises(HTTPError):
                    audience.read_json(url)
                self.assertEqual(get.call_count, 4)

    def test_visible_meters_and_unavailable_values(self):
        page=(Path(__file__).parent/"fixtures"/"no-other-land.html").read_bytes()
        self.assertEqual(rt.parse_scorecard(json.loads(rt.SCORECARD.search(page)[1])), {
            "score":100, "criticReviews":105, "audience":100, "audienceCountMin":100,
            "audienceCountLabel":"100+ Verified Ratings"})
        for label, floor in [("Fewer than 50 Ratings",0),("2.5K+ Verified Ratings",2500),("1,000,000+ Ratings",1000000)]:
            c=rt.parse_scorecard({"criticsScore":{"reviewCount":3},"audienceScore":{"bandedRatingCount":label}})
            self.assertEqual(c,{"criticReviews":3,"audienceCountLabel":label,"audienceCountMin":floor})
        self.assertEqual(rt.parse_scorecard({"criticsScore":{"scorePercent":"0%"},"hideAudienceScore":True,
                                             "audienceScore":{"scorePercent":"97%","bandedRatingCount":"100+ Ratings"}}),
                         {"score":0})
        self.assertEqual(rt.parse_scorecard({"audienceScore":{"bandedRatingCount":"--"}}),{})

    def test_identity_conflicts_and_independent_proof(self):
        def row(path,i):return {"rt":{"value":"m/"+path},"imdb":{"value":i}}
        self.assertEqual(audience.unique_identities([row("old","tt1"),row("redux","tt1"),row("other","tt2"),
                                               row("other","tt3"),row("unique","tt4")]),{"/m/unique":"tt4"})
        m=film(directors=["Zoë Example"])
        c=primary(director="Zoe Example")
        self.assertTrue(rt.confirmed(m,"/m/example",c,None,{}))
        self.assertFalse(rt.confirmed(m,"/m/example",primary(director="Other Person"),None,{}))
        self.assertFalse(rt.confirmed(m,"/m/example",primary(year=1981,director="Zoe Example"),None,{}))
        self.assertFalse(rt.confirmed(film(path="/us/movie/example-directors-cut"),"/m/example",primary(fandangoId="1234"),"/m/example",{}))
        self.assertFalse(rt.same_edition(m,"/m/example",primary(minutes=160,fandangoId="1234")))
        self.assertTrue(rt.same_edition(m,"/m/example",primary(year=2020,minutes=92,fandangoId="1234")))
        self.assertFalse(rt.same_edition(m,"/m/example",primary(year=2020,title="New Edition",fandangoId="1234")))
        self.assertFalse(rt.confirmed(m,"/m/old",primary(canonicalPath="/m/new"),"/m/old",{}))
        self.assertTrue(rt.confirmed(m,"/m/old",primary(canonicalPath="/m/new",fandangoId="1234"),"/m/old",{}))
        self.assertFalse(rt.confirmed(m,"/m/example",c,None,{"/m/example":"tt9"}))

    def test_original_year_and_named_release_versions(self):
        url="/m/star_wars_episode_iv_a_new_hope"
        raw=(Path(__file__).parent/"fixtures"/(url[3:]+".html")).read_bytes()
        card=rt.parse_film_page(url,url,raw)
        self.assertEqual((card["year"],card["minutes"],card["director"]),(1977,121,"George Lucas"))
        self.assertIn(2027,card["releaseYears"])
        m=film(year=2021,directors=["First Director"])
        c=primary(year=2018,releaseYears=[2018,2021],director="First Director")
        self.assertTrue(rt.confirmed(m,"/m/example",c,"/m/example",{}))
        self.assertFalse(rt.confirmed(m,"/m/example",c,None,{}))
        self.assertEqual(rt.offer_product("https://tv.apple.com/us/movie/film/asset?playableId=tvs.sbd.9001%3A123"),
                         "tvs.sbd.9001:123")

    def test_browse_preserves_each_published_meter(self):
        rows=[{"mediaUrl":"/m/critic_only","title":"Critic only","criticsScore":{"score":"92"}},
              {"mediaUrl":"/m/aud_only","title":"Audience only","audienceScore":{"score":94}},
              {"mediaUrl":"/m/both","title":"Both","criticsScore":{"score":80},"audienceScore":{"score":0}},
              {"mediaUrl":"/m/lower","title":"Lower","criticsScore":{"score":79}}]
        with patch.object(audience,"browse_page",return_value={"grid":{"list":rows},"pageInfo":{}}):
            result=audience.browse("","critic")
        self.assertEqual(result["/m/critic_only"]["score"],92)
        self.assertNotIn("audience",result["/m/critic_only"])
        self.assertEqual(result["/m/aud_only"]["audience"],94)
        self.assertEqual(result["/m/both"]["audience"],0)
        self.assertNotIn("/m/lower",result)
        m=film(score=None)
        refresh.apply_browse(m,result["/m/critic_only"])
        self.assertEqual((m["score"],m["audience"]),(92,95))

    def test_checkpoint_and_source_pause(self):
        first=film()
        second=film("tm2","tt2",rtPath="/m/other",path="/us/movie/other",popularity=0)
        source=[first,second]
        ids={"/m/example":"tt1","/m/other":"tt2"}
        record=primary()
        del record["score"]
        exc=HTTPError("https://www.rottentomatoes.com/m/other",429,"Too many requests",{},None)
        with tempfile.TemporaryDirectory() as d, patch.object(rt.time,"sleep"):
            db=Path(d)/"cache.db"
            catalog={m["id"]:copy.deepcopy(m) for m in source}
            with patch.object(rt,"fetch_scorecard",side_effect=[record,exc]) as get:
                notice=rt.add_review_counts(catalog,ids,source,limit=2,cache_path=db,path_index={})
                self.assertEqual(get.call_count,2)
                self.assertIn("429",notice)
            self.assertIsNone(catalog["tm1"]["score"])
            self.assertEqual(catalog["tm1"]["rtScorecard"]["criticReviews"],41)
            self.assertNotIn("rtScorecard",catalog["tm2"])
            with sqlite3.connect(db) as check:self.assertEqual(check.execute("SELECT count(*) FROM pages").fetchone()[0],1)
            with patch.object(rt,"fetch_scorecard",return_value=primary()) as get:
                rt.add_review_counts(catalog,ids,source,limit=2,cache_path=db,path_index={})
                get.assert_called_once_with("/m/other")
            self.assertTrue(all("rtScorecard" in m for m in catalog.values()))

    def test_uncorroborated_cut_stays_unlinked_across_refreshes(self):
        m=film(path="/us/movie/example-directors-cut",rtScorecard=primary())
        with tempfile.TemporaryDirectory() as d:
            for _ in range(2):
                c={m["id"]:copy.deepcopy(m)}
                rt.add_review_counts(c,{"/m/example":"tt1"},[m],limit=0,cache_path=Path(d)/"cache",path_index={})
                m=c[m["id"]]
                self.assertIsNone(m["rtPath"])
                self.assertIsNone(m["audience"])

    def test_removed_film_page_expires_its_previous_scorecard(self):
        m=film(rtScorecard=primary(checked="2020-10-31"))
        gone=HTTPError("https://www.rottentomatoes.com/m/example",410,"Gone",{},None)
        with tempfile.TemporaryDirectory() as d,patch.object(rt.time,"sleep"),patch.object(rt,"fetch_scorecard",side_effect=gone):
            path=Path(d)/"cache"
            for _ in range(2):
                c={m["id"]:copy.deepcopy(m)}
                rt.add_review_counts(c,{"/m/example":"tt1"},[m],limit=1,cache_path=path,path_index={})
                m=c[m["id"]]
                self.assertNotIn("rtScorecard",m)
                self.assertIsNone(m["rtPath"])

    def test_cold_rebuild_keeps_wrong_editions_out_until_rechecked(self):
        path = "/m/example"
        movie = film()
        ids = {path: movie["imdbId"]}
        with tempfile.TemporaryDirectory() as directory, patch.object(rt.time, "sleep"):
            with patch.object(rt, "fetch_scorecard", return_value=primary(year=1980)):
                rt.add_review_counts({"tm1":movie}, ids, [], limit=1,
                                     cache_path=Path(directory)/"first", path_index={})
            self.assertIsNone(movie["rtPath"])
            rebuilt = film()
            rt.add_review_counts({"tm1":rebuilt}, ids, [movie], limit=0,
                                 cache_path=Path(directory)/"cold", path_index={})
            self.assertIsNone(rebuilt["audience"])
            self.assertEqual(rebuilt["rtRejectedPage"], movie["rtRejectedPage"])
            rebuilt["rtRejectedPage"]["checked"] = "2020-01-01"
            corrected = film()
            with patch.object(rt, "fetch_scorecard", return_value=primary()):
                rt.add_review_counts({"tm1":corrected}, ids, [rebuilt], limit=1,
                                     cache_path=Path(directory)/"cold", path_index={})
            self.assertEqual(corrected["rtScorecard"]["criticReviews"], 41)
            self.assertNotIn("rtRejectedPage", corrected)

    def test_archives_cannot_resurrect_a_hidden_score_or_migrate_to_another_edition(self):
        old=film(archivedCounts={"audience":{"score":95,"count":200,"date":"2020-10-31","source":"2020 archive"}})
        m=film(year=2018)
        rt.apply_scorecard(m,{"title":"Example","score":92,"criticReviews":40})
        apply_archives({m["id"]:m},[old],{}, {})
        self.assertIsNone(m["audience"])
        self.assertNotIn("archivedCounts",m)
        replacement=film(year=2018, rtPath="/m/new")
        apply_archives({replacement["id"]:replacement},[old],{}, {})
        self.assertNotIn("archivedCounts",replacement)

    def test_new_stale_identity_can_recover_in_the_same_pass(self):
        movie = film(rtPath=None, directors=["Jane Doe"])
        paths = {"/m/old_slug": movie["imdbId"]}
        def scorecard(path):
            if path == "/m/old_slug":
                raise HTTPError(path, 404, "Not Found", {}, None)
            return primary(director="Jane Doe")
        with tempfile.TemporaryDirectory() as directory, patch.object(rt, "fetch_scorecard", side_effect=scorecard):
            rt.add_review_counts({movie["id"]: movie}, paths, [], 2,
                                 cache_path=Path(directory)/"pages", path_index={"example": ["/m/example"]})
            self.assertEqual(movie["rtPath"], "/m/example")
            self.assertEqual(movie["rtScorecard"]["audienceCountMin"], 100)

    def test_score_independent_discovery_checks_edition_and_offers(self):
        nodes = [listing("verified", None, "Jane Doe"), listing("low-jw", "tt1", "Jane Doe", 65),
                 listing("wrong-director", None, "Jane Smith"), listing("wrong-id", "tt2", "Jane Doe"),
                 listing("unavailable", "tt1", "Jane Doe", offered=False)]
        path = "/m/example"
        ids = {path: "tt1"}
        def collect(catalog, previous, limit, cache):
            candidates = {}
            for node in nodes:
                m = refresh.movie(node, allow_unrated=True)
                if m:
                    candidates[m["id"]] = m
            refresh.verify_discoveries(catalog, candidates, {}, {}, ids, previous, limit, cache, {"example": [path]})
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "pages"
            with patch.object(rt, "fetch_scorecard", return_value=primary(director="Jane Doe")) as fetch:
                catalog = {}
                collect(catalog, [], 1, cache)
                self.assertEqual(set(catalog), {"verified", "low-jw"})
                self.assertEqual(catalog["verified"]["rtScorecard"]["criticReviews"], 41)
                self.assertEqual(catalog["low-jw"]["score"], 100)
                fetch.assert_called_once_with(path)
            rebuilt = {}
            collect(rebuilt, list(catalog.values()), 0, Path(directory) / "empty")
            self.assertEqual(rebuilt, catalog)
            for score, audience_score, expected in [
                (80, 79, {"verified", "low-jw"}),
                (79, 80, {"verified", "low-jw"}),
                (79, 79, set()),
            ]:
                card = primary(score=score, audience=audience_score, director="Jane Doe")
                with self.subTest(score=score, audience=audience_score), patch.object(rt, "fetch_scorecard", return_value=card):
                    selected = {}
                    collect(selected, [], 1, Path(directory) / f"{score}-{audience_score}")
                    self.assertEqual(set(selected), expected)

    def test_year_listing_pages_keep_unscored_movies_and_deduplicate(self):
        def page(ids, next_page=False):
            return {"totalCount": 3, "edges": [{"node": {"id": i, "content": {"originalReleaseYear": 2022}}} for i in ids],
                    "pageInfo": {"hasNextPage": next_page, "endCursor": "next" if next_page else ""}}
        def get(query, variables):
            filters = variables["filter"]
            self.assertNotIn("tomatoMeter", filters)
            self.assertEqual(filters["releaseYear"], {"min": 2022, "max": 2022})
            return {"popularTitles": page(["a", "b"], True) if not variables["after"] else page(["b", "c"])}
        with patch.object(refresh, "graphql", side_effect=get):
            self.assertEqual([n["id"] for batch in refresh.discovery_groups(2022) for n in batch], ["a", "b", "c"])

    def test_full_refresh_retries_inventory_before_using_its_rows(self):
        def node(i, year):
            return {"id": i, "content": {"originalReleaseYear": year}}
        partial, known, unknown = node("partial", 1999), node("known", 1999), node("unrated", 1930)
        def interrupted():
            yield [partial]
            raise refresh.IncompleteInventory("short result")
        with patch.object(refresh, "discovery_groups", side_effect=[interrupted(), [[known, unknown]]]), \
             patch.object(refresh, "movie", side_effect=lambda n: None if n is unknown else n):
            candidates = refresh.stage_offers(None, {})
        self.assertEqual(set(candidates), {"known"})
        def check_year(groups, *args, audit=None):
            self.assertIsNone(audit)
            self.assertEqual(list(groups), [[unknown]])
            return {}, {}, {}, {}
        with patch.object(refresh, "screen_offers", side_effect=check_year), patch.object(refresh, "verify_discoveries"):
            refresh.discover_offered([[known, unknown]], candidates, {}, [], 0, year=1930)

    def test_still_offered_verified_movie_cannot_disappear_silently(self):
        old = film(score=80, audience=None, rtScorecard=primary(score=80, audience=None, checked="2026-11-20"))
        with patch.object(refresh, "movie", return_value=old):
            with self.assertRaisesRegex(ValueError, "still-offered"):
                refresh.verify_retention([[{"id": old["id"]}]], {}, [old], {old["rtPath"]: old["imdbId"]})
            rejection = {"path": old["rtPath"], "checked": "2026-11-22"}
            refresh.verify_retention([[{"id": old["id"]}]], {old["id"]: {"rtRejectedPage": rejection}},
                                     [old], {old["rtPath"]: old["imdbId"]})
        with patch.object(refresh, "movie", return_value=None):
            refresh.verify_retention([[{"id": old["id"]}]], {}, [old], {old["rtPath"]: old["imdbId"]})

    def test_corrected_id_reuses_the_census_and_is_covered_by_retention(self):
        node = listing("tm1", "corrected")
        old = film(imdb="wrong", rtScorecard=primary(checked="2026-11-20"))
        ids = {old["rtPath"]: "corrected"}
        result = {}
        with patch.object(refresh, "detail_batch", side_effect=AssertionError("unexpected detail")):
            refresh.add_audience(result, {}, [old], [[node]], ids)
        self.assertEqual(result["tm1"]["imdbId"], "corrected")
        self.assertEqual(result["tm1"]["services"], {"Netflix": "https://www.netflix.com/title/123"})
        with self.assertRaisesRegex(ValueError, "still-offered"):
            refresh.verify_retention([[node]], {}, [old], ids)
        node["content"]["runtime"] = 130
        refresh.verify_retention([[node]], {}, [old], ids)

    def test_weekly_default_shelf_uses_both_cutoffs_and_count_fallback(self):
        movie = film(score=90, audience=80, rtScorecard={"criticReviews": None, "audienceCountMin": 50},
                     archivedCounts={"score": {"count": 40}})
        self.assertEqual(refresh.default_shelf_status(movie, 80), "Eligible")
        self.assertEqual(refresh.default_shelf_status(movie, 90), "Score below cutoff")
        movie["rtScorecard"]["audienceCountMin"] = 0
        self.assertEqual(refresh.default_shelf_status(movie, 80), "Review count below minimum")
        movie["rtScorecard"].pop("audienceCountMin")
        self.assertEqual(refresh.default_shelf_status(movie, 80), "Missing review count")

    def test_complete_year_union_refuses_a_missing_offered_listing(self):
        with patch.object(refresh, "source_totals", return_value=(3, 2)), \
             patch.object(refresh, "year_range_counts", return_value={(1902, 2026): 1}), \
             patch.object(refresh, "inventory_batches", return_value=[(1902, 2026, [{"id": "dated", "content": {"originalReleaseYear": 1999}}])]), \
             patch.object(refresh, "undated_listings", return_value=[{"id": "unknown"}]):
            with self.assertRaises(refresh.IncompleteInventory):
                list(refresh.discovery_groups())

    def test_returning_audience_only_film_rechecks_offers(self):
        old=film(score=None, audience=80, rtScorecard=primary(score=None, audience=80))
        source={"tm1":old}
        node={"id":"tm1","content":{"title":"Example","originalTitle":"Example","originalReleaseYear":2024,
              "fullPath":old["path"],"scoring":{"tomatoMeter":None,"tmdbPopularity":1},
              "externalIds":{"imdbId":"tt1"},"genres":[],"runtime":92,"ageCertification":None,
              "shortDescription":"","posterUrl":None,"backdrops":[],"credits":[]},
              "offers":[{"package":{"shortName":"nfx"},"standardWebURL":"https://www.netflix.com/title/123"}],"paid":[]}
        with patch.object(refresh,"detail_batch",return_value=[node]) as details:
            new={}
            refresh.add_audience(new,{},list(source.values()))
            details.assert_called_once_with(["tm1"])
            self.assertEqual(new["tm1"]["audience"],80)
            self.assertEqual(new["tm1"]["services"],{"Netflix":"https://www.netflix.com/title/123"})
            self.assertEqual(new["tm1"]["stores"],{})
            node["offers"] = []
            expired = {}
            refresh.add_audience(expired, {}, [old])
            self.assertEqual(expired, {})

    def test_census_reuses_exact_and_unique_matches_but_resolves_ambiguous_and_missing_ids(self):
        saved = listing("saved", "tt1")
        prior = film("saved", path=saved["content"]["fullPath"], rtScorecard=primary())
        ratings = {f"tt{i}": {"title": f"Title {i}", "audience": 91, "rtPath": f"/m/{i}"} for i in (2, 3, 4)}
        groups = [[saved, listing("unique", "tt2")], [listing("other-cut", "tt3"), listing("chosen", "tt3")]]
        with patch.object(refresh, "search_batch", return_value=[("chosen", "tt3"), ("absent", "tt4")]) as search, \
             patch.object(refresh, "detail_batch", return_value=[listing("absent", "tt4")]) as detail:
            result = {}
            refresh.add_audience(result, ratings, [prior], groups)
            search.assert_called_once_with(["Title 3", "Title 4"])
            detail.assert_called_once_with(["absent"])
            self.assertEqual(set(result), {"saved", "unique", "chosen", "absent"})
            self.assertEqual(result["saved"]["services"], {"Netflix": "https://www.netflix.com/title/123"})
            self.assertEqual(result["saved"]["stores"], {})
        saved["content"]["fullPath"] = "/us/movie/different-film"
        with patch.object(refresh, "detail_batch", return_value=[saved]):
            result = {}
            refresh.add_audience(result, {}, [prior], [[saved]])
            self.assertFalse(result)

    def test_justwatch_pause_keeps_completed_rt_ratings_for_next_runner(self):
        ids = {"/m/example": "tt1"}
        ratings = {"tt1": {"rtPath": "/m/example", "title": "Example", "audience": 91}}
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(refresh, "rated_movies", return_value=ratings) as rated, \
             patch.object(refresh, "stage_offers", side_effect=[
                 refresh.JustWatchPaused(), {"tm1": film(audience=None)}]), \
             patch.object(refresh, "verified_groups", return_value=[]):
            path = Path(directory) / "offers.sqlite3"
            with refresh.offer_checkpoint(path, "same") as db:
                with self.assertRaises(refresh.JustWatchPaused):
                    refresh.prepare_offers(db, ids, [])
                self.assertIsNone(refresh.load_stage(db, "matched"))
            with refresh.offer_checkpoint(path, "same") as db:
                matched = refresh.prepare_offers(db, ids, [])
                self.assertEqual(matched["catalog"]["tm1"]["audience"], 91)
            rated.assert_called_once_with(ids)

    def test_failed_rt_scan_is_not_saved_and_changed_movie_ids_force_a_new_scan(self):
        ids = {"/m/example": "tt2"}
        with refresh.offer_checkpoint("", "same") as db, patch.object(refresh, "stage_offers", return_value={}), \
             patch.object(refresh, "rated_movies", side_effect=audience.InvalidSourceResponse()) as rated:
            with self.assertRaises(audience.InvalidSourceResponse):
                refresh.prepare_offers(db, ids, [])
            self.assertIsNone(refresh.load_stage(db, "ratings"))
            refresh.save_stage(db, "ratings", {"tt1": {"rtPath": "/m/example", "audience": 91}})
            with self.assertRaises(audience.InvalidSourceResponse):
                refresh.prepare_offers(db, ids, [])
            self.assertEqual(rated.call_count, 2)
            self.assertIsNone(refresh.load_stage(db, "matched"))

    def test_score_failure_resumes_verified_offers_and_never_publishes_partial_data(self):
        row = listing("tm1", "tt1")
        ratings = {"tt1": {"title": "Example", "audience": 91, "rtPath": "/m/example"}}
        def screen(groups, *args, audit=None):
            self.assertEqual([n for group in groups for n in group], [row])
            self.assertIsNotNone(audit)
            return {}, {}, {}, {2024: {"offered": 1}}
        with tempfile.TemporaryDirectory() as directory, patch.object(refresh, "ROOT", Path(directory)), \
             patch.object(refresh, "identities", return_value={}), patch.object(refresh, "rated_movies", return_value=ratings) as rated, \
             patch.object(refresh, "inventory_batches", return_value=[(1, 9999, [row])]) as scan, \
             patch.object(refresh, "year_range_counts", return_value={(1, 9999): 1}), \
             patch.object(refresh, "graphql", return_value={"all0": {"totalCount": 1}, "dated0": {"totalCount": 1}}), \
             patch.object(refresh, "search_batch", side_effect=AssertionError("unexpected search")), \
             patch.object(refresh, "detail_batch", side_effect=AssertionError("unexpected detail")), \
             patch.object(refresh, "load_archives", return_value=({}, {})), \
             patch.object(refresh, "add_review_counts", side_effect=[TimeoutError(), "checked", "checked"]) as checks, \
             patch.object(refresh, "screen_offers", side_effect=screen), \
             patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": "", "GOODREELS_AUDIT": directory + "/report.json"}):
            (refresh.ROOT / "data").mkdir()
            target = refresh.ROOT / "data" / "catalog.js"
            target.write_text('window.GOODREEL_CATALOG={"updated":"before","movies":[]};')
            refresh.main(prepare_only=True)
            self.assertEqual(refresh.previous_snapshot()["updated"], "before")
            with self.assertRaises(TimeoutError):
                refresh.main()
            self.assertEqual(refresh.previous_snapshot()["updated"], "before")
            refresh.main(scorecard_limit=3000, overdue_reserve=1500)
            upkeep, discovery = checks.call_args_list[-2:]
            self.assertEqual(upkeep.args[3], 2250)
            self.assertEqual(upkeep.kwargs["overdue_reserve"], 1500)
            self.assertIs(discovery.kwargs["budget"], upkeep.kwargs["budget"])
            self.assertEqual(discovery.args[3], 2250)  # The mocked upkeep made no requests.
            self.assertEqual(json.loads((Path(directory) / "report.json").read_text())["departures"], [])
            scan.assert_called_once()
            rated.assert_called_once()
            saved = refresh.previous_snapshot()
            self.assertEqual(saved["movies"][0]["audience"], 91)
            self.assertLessEqual(saved["offersUpdated"], saved["updated"])
            refresh.main(prepare_only=True)
            self.assertEqual(scan.call_count, 2)

    def test_replay_rejects_unverified_or_missing_ranges(self):
        with refresh.offer_checkpoint("", "input") as db:
            with self.assertRaisesRegex(refresh.IncompleteInventory, "No verified"):
                list(refresh.verified_groups(db))
            refresh.save_stage(db, "verified", {"dated": 1, "tail": [[]]})
            with self.assertRaisesRegex(refresh.IncompleteInventory, "verified dated total"):
                list(refresh.verified_groups(db))

if __name__ == "__main__":
    unittest.main()
