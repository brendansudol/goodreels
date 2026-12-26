import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import review_counts as rt
from discovery import ScoreIndex, screen_offers


PATH = "/m/waves_2019"
APPLE = "https://tv.apple.com/us/movie/waves/umc.cmc.4de7jbwhk0795czvy2zslh247"
SKU = "1485811679"


def film(**changes):
    return {**{"id": "example", "imdbId": "wrong-id", "title": "Waves", "year": 2019, "minutes": 135,
               "directors": ["Trey Edward Shults"], "path": "/us/movie/waves-2019", "rtPath": None,
               "score": None, "audience": None, "popularity": 1, "services": {},
               "stores": {"Apple TV Store": {"rent": {"url": APPLE + "?playableId=tvs.sbd.9001%3A" + SKU}}}},
            **changes}


def card(**changes):
    return {**{"title": "Waves", "year": 2019, "minutes": 135, "director": "Trey Edward Shults",
               "retailerIds": {"apple.movie": "umc.cmc.4de7jbwhk0795czvy2zslh247"},
               "score": 84, "audience": 81, "criticReviews": 257, "audienceCountMin": 250,
               "checked": datetime.now(timezone.utc).date().isoformat()}, **changes}


class ScorecardProductTests(unittest.TestCase):
    def test_kizumonogatari_part_three_checks_product_group_and_director(self):
        rule = rt.reviewed_films()["tm292032"]
        movie = film(id="tm292032", title="Kizumonogatari Part 3: Reiketsu", year=2017, minutes=83,
                     imdbId="tt5084198", path="/us/movie/kizumonogatari-part-3-reiketsu",
                     stores={"Amazon Video": {"rent": {"url": "https://watch.amazon.com/detail?gti=" + rule["offerProduct"]}}})
        self.assertIn(movie["id"], rt.reviewed_matches([movie]))
        record = card(title="Kizumonogatari III: Reiketsu-hen", year=2017, minutes=83,
                      director="Tatsuya Oishi", retailerIds={"amazon.asin": "B0GHT3NYYV"})
        self.assertTrue(rt.confirmed(movie, rule["rtPath"], record, None, {}, rule))
        for changes in ({"director": "Other"}, {"minutes": 62}, {"retailerIds": {"amazon.asin": "B000000000"}}):
            self.assertFalse(rt.confirmed(movie, rule["rtPath"], dict(record, **changes), None, {}, rule))

    def test_blank_mind_leech_url_requires_the_reviewed_apple_product(self):
        movie = film(id="tm1289670", path="", title="Mind Leech", imdbId="tt23986476", year=2023, minutes=60,
                     stores={"Apple TV Store": {"rent": {"url": "https://tv.apple.com/us/movie/mind-leech/"
                             "umc.cmc.1uvh0jjhbsc2rdpge0ko8wpo1?playableId=tvs.sbd.9001%3A1763450631"}}})
        self.assertIn(movie["id"], rt.reviewed_matches([movie]))
        self.assertIn(movie["id"], rt.reviewed_matches([dict(movie, path="/us/movie/mind-leech")]))
        for changes in ({"stores": {}}, {"path": "/us/movie/another"}, {"imdbId": None}):
            self.assertFalse(rt.reviewed_matches([dict(movie, **changes)]))

    def test_changed_imdb_id_revalidates_saved_card_without_fetching_or_borrowing_credits(self):
        prior = film(imdbId="correct-id", rtPath=PATH, rtScorecard=card())
        identities = {PATH: "correct-id"}
        with tempfile.TemporaryDirectory() as folder, patch.object(rt, "fetch_scorecard") as fetch:
            for changes in ({}, {"minutes": 134}, {"directors": []}, {"stores": {}},
                            {"path": "/us/movie/waves-extended-edition"}, {"title": "Other"}):
                with self.subTest(changes=changes):
                    movie = film(**changes)
                    rt.add_review_counts({"example": movie}, identities, [prior], 0, Path(folder) / "db", {})
                    self.assertEqual("rtScorecard" in movie, not changes)
            fetch.assert_not_called()

    def test_alternate_release_year_requires_explicit_year_exact_credits_and_no_id_conflict(self):
        movie = film(year=2020)
        page = card(releaseYears=[2019, 2020], retailerIds={})
        self.assertTrue(rt.confirmed(movie, PATH, page, None, {}))
        self.assertFalse(rt.confirmed(movie, PATH, page, None, {PATH: "other"}))
        for changes in ({"releaseYears": [2019, 2021]}, {"minutes": 134}, {"director": "Somebody Else"},
                        {"title": "Waves: Director's Cut"}, {"year": 1994}):
            self.assertFalse(rt.confirmed(movie, PATH, {**page, **changes}, None, {}))

    def test_force_awakens_correction_requires_the_exact_listing_product_and_page(self):
        movie = film(id="tm7", imdbId="tt29895037", title="Star Wars: The Force Awakens", year=2015,
                     minutes=136, path="/us/movie/star-wars-the-force-awakens",
                     stores={"Fandango at Home": {"rent": {"url": "https://athome.fandango.com/content/browse/details/659626"}}})
        rule = rt.reviewed_matches([movie])["tm7"]
        page = card(title=movie["title"], year=2015, minutes=138)
        self.assertTrue(rt.confirmed(movie, rule["rtPath"], page, None, {}, rule))
        self.assertFalse(rt.confirmed(movie, rule["rtPath"], dict(page, minutes=152), None, {}, rule))
        for changes in ({"minutes": 141}, {"stores": {}}, {"year": 2020}, {"imdbId": "other"}):
            self.assertFalse(rt.reviewed_matches([{**movie, **changes}]))

    def test_reviewed_films_survive_changed_listing_ids_and_retail_offers(self):
        apple = "https://tv.apple.com/us/movie/metropolis/umc.cmc.77qb1mzju1ufshb6ztfi51gbu?playableId=tvs.sbd.9001%3A1355571732"
        netflix = "https://www.netflix.com/title/557010"
        metropolis = film(id="tm20203", imdbId="tt0017136", path="/us/movie/metropolis",
                          title="Metropolis", year=1927, minutes=148, directors=["Fritz Lang"],
                          stores={"Apple TV Store": {"rent": {"url": apple}}})
        fireflies = film(id="tm54176", imdbId="tt2531252", path="/us/movie/hotaru-no-haka",
                        title="Grave of the Fireflies", year=1988, minutes=89, directors=["Isao Takahata"],
                        stores={}, services={"Netflix": netflix})
        for movie, path, imdb, minutes, wrong_offer in [
            (metropolis, "/m/metropolis", "tt0017136", 123, {"stores": {}}),
            (fireflies, "/m/grave_of_the_fireflies", "tt0095327", 88, {"services": {"Netflix": netflix + "1"}}),
        ]:
            with self.subTest(film=movie["title"]):
                record = card(title=movie["title"], year=movie["year"], minutes=minutes,
                              director=movie["directors"][0], score=97, audience=91)
                old = dict(movie, rtRejectedPage={"path": path, "checked": record["checked"]})
                with tempfile.TemporaryDirectory() as folder, patch.object(rt, "fetch_scorecard", return_value=record):
                    rt.add_review_counts({movie["id"]: movie}, {path: imdb}, [old], 1, Path(folder) / "cache", {})
                self.assertEqual((movie["rtPath"], movie["score"], movie["audience"]), (path, 97, 91))
                self.assertNotIn("rtRejectedPage", movie)
                self.assertNotIn(movie["id"], rt.reviewed_matches([{**movie, **wrong_offer}]))

    def test_reviewed_wrong_film_cannot_return_from_search_cache_or_redirect(self):
        movie = film()
        rejected = {"example": {"imdbId": movie["imdbId"], "listingPath": movie["path"], "rtPaths": [PATH]}}
        record = card(rtPath=PATH)
        index = ScoreIndex()
        index.update([record])
        with patch.object(rt, "rejection_index", return_value=rejected):
            self.assertIsNone(index.match(movie, PATH, {PATH: movie["imdbId"]}, {}, None))
            self.assertFalse(rt.confirmed(movie, "/m/redirect", dict(record, canonicalPath=PATH), PATH, {}))
            self.assertTrue(rt.confirmed(film(imdbId="different"), PATH, record, PATH, {}))
            self.assertTrue(rt.confirmed(movie, "/m/right", record, "/m/right", {}))
            old = dict(movie, rtPath=PATH, rtScorecard=record, score=99, audience=98)
            rebuilt = dict(old)
            with tempfile.TemporaryDirectory() as folder:
                rt.add_review_counts({"example": rebuilt}, {PATH: movie["imdbId"]}, [old], 0,
                                     Path(folder) / "cache", {}, nominated_paths={"example": PATH})
            self.assertNotIn("rtScorecard", rebuilt)
            self.assertIsNone(rebuilt["audience"])

    def test_reviewed_film_title_is_rechecked_when_a_page_changes(self):
        fix = {"rtPath": PATH, "rtYear": 2019, "rtTitle": "Waves"}
        self.assertTrue(rt.confirmed(film(), PATH, card(), None, {}, fix))
        self.assertFalse(rt.confirmed(film(), PATH, card(title="Another Film"), None, {}, fix))

    def test_rejection_of_a_shortened_cut_does_not_block_a_new_product(self):
        m = film()
        rule = {"example": {"imdbId": m["imdbId"], "listingPath": m["path"], "rtPaths": [PATH],
                            "onlyProducts": ["tvs.sbd.9001:" + SKU]}}
        with patch.object(rt, "rejection_index", return_value=rule):
            self.assertIn(PATH, rt.rejected_paths(m))
            m["services"]["Netflix"] = "https://www.netflix.com/title/12345"
            self.assertNotIn(PATH, rt.rejected_paths(m))

    def test_subscription_guards_identify_a_specific_video(self):
        asset = "3a069b2a-1e53-4b97-bdef-a841a0b407fa"
        token = "CU_Lh470qvyFc1_pqxIamna8u5C_zFA8"
        self.assertEqual(rt.offer_product("https://www.hulu.com/watch/" + asset), "hulu:" + asset)
        self.assertEqual(rt.offer_product("https://play.hbomax.com/video/watch/" + asset), "hbo-video:" + asset)
        self.assertEqual(rt.offer_product("https://www.paramountplus.com/movies/omoiyari/" + token), "paramount:" + token)
        self.assertIsNone(rt.offer_product("https://www.hulu.com/search"))
        self.assertIsNone(rt.offer_product("https://www.paramountplus.com/movies/"))

    def test_edition_labels_follow_the_exact_offer_and_disappear_when_a_required_product_leaves(self):
        offers = {"rent": {"url": "https://athome.fandango.com/content/browse/details/Film/40326"},
                  "buy": {"url": "https://athome.fandango.com/content/browse/details/Film-Extended/201683"}}
        m = film(rtPath=PATH, stores={"Fandango at Home": offers})
        fix = {"rtPath": PATH, "offerProduct": "201683", "additionalOfferProducts": ["40326"],
               "editionNote": "Rotten Tomatoes combines reviews of both cuts.",
               "productLabels": {"40326": "Theatrical cut", "201683": "Extended Edition"}}
        rt.apply_edition_details(m, fix)
        self.assertEqual(m["editionInfo"]["offers"]["Fandango at Home"],
                         {"rent": "Theatrical cut", "buy": "Extended Edition"})
        offers["buy"] = offers["rent"]
        rt.apply_edition_details(m, fix)
        self.assertNotIn("editionInfo", m)
        self.assertFalse(rt.has_reviewed_products(m, fix))

    def test_only_unique_product_urls_from_film_watch_section(self):
        def script(attr, data):
            return f'<script {attr}>{json.dumps(data)}</script>'
        def parse(urls):
            body = (script('data-json="vanity"', {"type": "movie", "href": PATH, "title": "Waves"}) +
                    script('id="media-scorecard-json"', {"criticsScore": {"scorePercent": "84%"}}) +
                    script('id="where-to-watch-json"', {"affiliates": [{"url": u} for u in urls]}) +
                    '<a href="https://www.amazon.com/dp/B000IGNORE">Similar movie</a>').encode()
            return rt.parse_film_page(PATH, PATH, body)
        urls = [APPLE, APPLE + "?playableId=tvs.sbd.9001%3A" + SKU, "https://tv.apple.com/",
                "https://itunes.apple.com/us/movie/waves/id" + SKU,
                "https://www.amazon.com/gp/product/B07WAVES00/ref=pv_ag",
                "https://athome.fandango.com/content/browse/details/Waves/1281692"]
        row = parse(urls)
        self.assertEqual(row["retailerIds"], {"apple.movie": APPLE.split("/")[-1], "apple.sku": SKU,
                                             "amazon.asin": "B07WAVES00"})
        self.assertEqual(row["fandangoId"], "1281692")
        conflict = parse(urls + [APPLE.replace("4de7jbwhk0795czvy2zslh247", "otheredition")])
        self.assertEqual(conflict["retailerIds"], {"amazon.asin": "B07WAVES00"})
        self.assertEqual(rt.retailer_ids(APPLE.replace("/us/", "/ca/")), {})
        self.assertEqual(rt.retailer_ids(APPLE + "?playableId=tvs.sbd.9001:1&playableId=tvs.sbd.9001:2"), {})
        self.assertEqual(rt.retailer_ids("https://[bad-address"), {})
        self.assertEqual(rt.retailer_ids("https://www.amazon.com/"), {})
        self.assertEqual(rt.retailer_ids("https://www.amazon.com.example.org/dp/B07WAVES00"), {})

    def test_conflicting_identifier_requires_independent_credits_and_retail_product(self):
        movie, identities = film(), {PATH: "correct-id"}
        self.assertTrue(rt.confirmed(movie, PATH, card(), None, identities))
        self.assertFalse(rt.confirmed(film(yearSource="Rotten Tomatoes"), PATH, card(), None, identities))
        for change in ({"director": "Another person"}, {"year": 2020}, {"minutes": 134},
                       {"title": "Waves (Director's Cut)"}, {"retailerIds": {}},
                       {"retailerIds": {"apple.movie": APPLE.split("/")[-1], "apple.sku": "12345"}}):
            with self.subTest(change=change):
                self.assertFalse(rt.confirmed(movie, PATH, card(**change), None, identities))
        opera = film(title="Il Postino", year=2012, minutes=160, directors=["Ron Daniels"])
        row = card(title="Il Postino", year=1994, minutes=108, director="Michael Radford")
        self.assertFalse(rt.confirmed(opera, PATH, row, None, identities))
        self.assertFalse(rt.confirmed(opera, PATH, row, None, {}))

    def test_verified_primary_identity_precedes_disputed_search_hit(self):
        index = ScoreIndex()
        index.update([dict(card(), rtPath=PATH), dict(card(), rtPath="/m/primary")])
        self.assertEqual(index.match(film(), "/m/primary", {PATH: "other"}, {}, None)["rtPath"], "/m/primary")
        index.update([dict(card(), rtPath="/m/another")])
        self.assertIsNone(index.match(film(), None, {p: "other" for p in index.rows}, {}, None))

    def test_discovery_can_probe_conflicting_search_hit_but_publishes_only_primary_scores(self):
        from unittest.mock import Mock
        search = Mock()
        hit = {k: v for k, v in card(score=100, audience=100).items() if k != "retailerIds"}
        search.annual.return_value = [{"movies": [dict(hit, rtPath=PATH)]}]
        search.titles.return_value = []
        movie, identities = film(), {PATH: "other"}
        candidates, paths, hints, _ = screen_offers([[{"content": {}, "movie": movie}]], search, {}, [],
            identities, lambda n, **kw: n["movie"], lambda ms: {}, 2019, 2019, ":memory:", blind_per_year=0)
        self.assertIsNone(candidates["example"]["score"])
        seen = []
        def fetch(queue, db, limit, today):
            for p in queue:
                seen.append(p)
                yield p, card()
        with tempfile.TemporaryDirectory() as folder, patch.object(rt, "fetch_pages", side_effect=fetch):
            rt.add_review_counts(candidates, identities, [], 1, Path(folder) / "cache", {},
                                 nominated_paths=paths, hints=hints)
        self.assertEqual(seen, [PATH])
        self.assertEqual(candidates["example"]["score"], 84)
        self.assertNotIn("_rtCreditEvidence", candidates["example"])
        with tempfile.TemporaryDirectory() as folder, patch.object(rt, "fetch_pages", side_effect=fetch):
            unknown = film(directors=[])
            rt.add_review_counts({"example": unknown}, identities, [], 1, Path(folder) / "cache", {},
                                 nominated_paths={"example": PATH})
        self.assertEqual(seen, [PATH])

    def test_year_is_derived_only_from_a_primary_film_with_corroborated_credits_and_product(self):
        for year, offer, minutes, expected in ((None, True, 135, 2019), (None, False, 135, None),
                                                  (None, True, 134, None), (2018, True, 135, 2018)):
            m = film(year=year, minutes=minutes, imdbId="correct-id")
            if not offer:
                m["stores"] = {}
            with self.subTest(year=year, offer=offer, minutes=minutes), tempfile.TemporaryDirectory() as folder:
                old = dict(m, rtPath=PATH, rtScorecard=card())
                rt.add_review_counts({m["id"]: m}, {PATH: "correct-id"}, [old], 0, Path(folder) / "cache", {})
                self.assertEqual(m["year"], expected)
                self.assertEqual(m.get("yearSource"), "Rotten Tomatoes" if year is None and expected else None)

    def test_scores_only_replay_revalidates_derived_year_without_using_it_as_independent_evidence(self):
        m = film(year=2019, yearSource="Rotten Tomatoes", rtPath=PATH, rtScorecard=card(), imdbId="correct-id")
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / "cache"
            rt.add_review_counts({m["id"]: m}, {PATH: "correct-id"}, [m], 0, cache, {})
            self.assertEqual((m["year"], m["yearSource"]), (2019, "Rotten Tomatoes"))
            m["stores"] = {}
            rt.add_review_counts({m["id"]: m}, {PATH: "correct-id"}, [m], 0, cache, {})
            self.assertIsNone(m["year"])
            self.assertNotIn("yearSource", m)
