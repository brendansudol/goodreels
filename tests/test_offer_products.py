import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from refresh_catalog import apple_prices, combine_reviewed_editions, movie
from review_counts import reviewed_films, reviewed_matches


WRONG_APPLE = ("https://tv.apple.com/us/movie/the-little-prince-the-planet-of-the-bubble-gob/"
               "umc.cmc.4xkt175iduvx3hzu0wpzv9jxh?playableId=tvs.sbd.9001%3A1071017681")
AMAZON = "https://watch.amazon.com/detail?gti=amzn1.dv.gti.babbb5aa-4e40-c5b9-bbc9-c1cf320b696b"
PARAMOUNT = "https://www.paramountplus.com/movies/video/y_QdTFKbfN7DTco_SY2cfV9wTwQUeHiT/"


def offer(package, url, kind="RENT", price=3.99):
    return {"package": {"shortName": package}, "standardWebURL": url,
            "monetizationType": kind, "currency": "USD", "retailPriceValue": price}


def listing(*paid, subscriptions=(), listing_id="tm143992", imdb="tt1754656"):
    return {
        "id": listing_id, "paid": list(paid), "offers": list(subscriptions),
        "content": {"externalIds": {"imdbId": imdb}, "title": "The Little Prince",
                    "originalReleaseYear": 2015, "runtime": 92, "ageCertification": "PG",
                    "shortDescription": "", "posterUrl": None, "backdrops": [], "genres": [],
                    "fullPath": "/us/movie/the-little-prince-2015",
                    "scoring": {"tomatoMeter": 92, "tmdbPopularity": 1}},
    }


class OfferProductTests(unittest.TestCase):
    def test_mixed_listings_use_only_verified_products_and_their_credits(self):
        for key, apple, imdb, title, minutes, director in (
                ("tm340927", "1620105584", "tt6278732", "Motu Patlu: King of Kings", 105, "Suhas Kadav"),
                ("tm167707", "422812383", "tt1913052", "KJB: The Book That Changed the World", 94, "Norman Stone"),
                ("tm91925", "1802324387", "tt0074896", "The Message", 178, "Moustapha Akkad")):
            with self.subTest(key=key):
                rule = reviewed_films()[key]
                source = rule["sourceListing"]
                url = f"https://tv.apple.com/us/movie/film?playableId=tvs.sbd.9001%3A{apple}"
                node = listing(offer("amz", AMAZON), offer("itu", url), listing_id=key, imdb=source["imdbId"],
                               subscriptions=[offer("nfx", "https://www.netflix.com/title/123")])
                node["content"].update(title=source["title"], originalTitle=source["title"],
                                       runtime=source["minutes"], fullPath=rule["listingPath"],
                                       originalReleaseYear=rule["listingYear"], credits=[{"name": "Other director"}])
                wrong = {"rtPath": "/m/other", "score": 98, "audience": 97}
                self.assertIsNone(movie(node, wrong))
                item = movie(node, wrong, allow_unrated=True)
                self.assertEqual((item["imdbId"], item["title"], item["minutes"], item["directors"]),
                                 (imdb, title, minutes, [director]))
                self.assertNotIn("originalTitle", item)
                self.assertIsNone(item["score"])
                self.assertIsNone(item["audience"])
                self.assertEqual(list(item["stores"]), ["Apple TV Store"])
                self.assertFalse(item["services"])
                self.assertIn(key, reviewed_matches([item]))
                self.assertEqual(node["content"]["externalIds"]["imdbId"], source["imdbId"])
                for change in ({"fullPath": "/us/movie/wrong"}, {"runtime": 47},
                               {"externalIds": {"imdbId": "another"}}, {"title": "Other"}):
                    changed = {**node, "content": {**node["content"], **change}}
                    self.assertIsNone(movie(changed, allow_unrated=True))
                node["paid"].pop()
                self.assertIsNone(movie(node, allow_unrated=True))
                if key == "tm91925":
                    node["paid"].append(offer("vdu", "https://athome.fandango.com/content/browse/details/The-Message/4169483"))
                    item = movie(node, allow_unrated=True)
                    self.assertEqual(list(item["stores"]), ["Fandango at Home"])
                    self.assertIn(key, reviewed_matches([item]))

    def test_narrated_gold_rush_offer_is_retained_without_counting_the_film_twice(self):
        rule = reviewed_films()["tm407443"]
        url = "https://athome.fandango.com/content/browse/details/The-Gold-Rush/3576294"
        offer = {"rent": {"url": url, "price": 5.99}}
        edition = {"id": "tm407443", "imdbId": rule["imdbId"], "path": rule["listingPath"],
                   "title": rule["listingTitle"], "year": 1942, "minutes": 72,
                   "services": {}, "stores": {"Fandango at Home": offer}}
        card = {"title": "The Gold Rush", "year": 1925, "minutes": 82, "score": 98, "audience": 93}
        main = {"id": rule["editionOf"], "rtPath": rule["rtPath"], "rtScorecard": card, "stores": {}}
        shelf = {main["id"]: main, edition["id"]: dict(edition)}
        combine_reviewed_editions(shelf, [], {edition["id"]: edition})
        self.assertEqual(list(shelf), [main["id"]])
        self.assertEqual(main["stores"]["Fandango at Home"], offer)
        shelf = {}
        combine_reviewed_editions(shelf, [main], {edition["id"]: dict(edition)})
        self.assertEqual(shelf[edition["id"]]["rtScorecard"], card)
        self.assertEqual(shelf[edition["id"]]["year"], 1942)
        shelf = {}
        combine_reviewed_editions(shelf, [main], {edition["id"]: {**edition, "stores": {}}})
        self.assertEqual(shelf, {})

    def test_wrong_compilation_score_never_seeds_the_shelf(self):
        node = listing(offer("amz", AMAZON), listing_id="bundle")
        rule = {"imdbId": "tt1754656", "listingPath": node["content"]["fullPath"],
                "rtPaths": ["/m/part_one"], "ignoreListingScore": True}
        with patch("review_counts.rejection_index", return_value={"bundle": rule}):
            self.assertIsNone(movie(node, {"rtPath": "/m/part_one", "score": 99, "audience": 98}))
            self.assertIsNone(movie(node, allow_unrated=True)["score"])
            correct = movie(node, {"rtPath": "/m/whole", "audience": 95})
            self.assertEqual(correct["audience"], 95)
            self.assertIsNone(correct["score"])

    def test_namesakes_remove_only_the_wrong_apple_sku(self):
        for listing_id, imdb, sku in (("tm33538", "tt1369604", "963807341"),
                                     ("tm198216", "tt2947064", "1145540311")):
            with self.subTest(listing=listing_id):
                url = f"https://tv.apple.com/us/movie/film?playableId=tvs.sbd.9001%3A{sku}"
                self.assertIsNone(movie(listing(offer("itu", url), listing_id=listing_id, imdb=imdb)))
                row = movie(listing(offer("itu", url), offer("amz", AMAZON), listing_id=listing_id, imdb=imdb))
                self.assertEqual(list(row["stores"]), ["Amazon Video"])
                self.assertIsNotNone(movie(listing(offer("itu", url), listing_id=listing_id, imdb="other")))

    def test_apple_feature_replacements_use_its_current_buy_and_rent_terms(self):
        def url(sku):
            return "https://tv.apple.com/us/movie/film?playableId=tvs.sbd.9001%3A" + sku
        old_a, old_b = url("1551871799"), url("1846493004")
        node = listing(offer("itu", old_a), offer("itu", old_a, "BUY"),
                       offer("itu", old_b), offer("itu", old_b, "BUY"), listing_id="tm221118", imdb="tt4542660")
        with patch("refresh_catalog.apple_prices", side_effect=lambda sku: {
                "1560218472": {"buy": 5.99}, "1849759567": {"rent": 3.99, "buy": 9.99}}[sku]):
            result = movie(node)["stores"]["Apple TV Store"]
        self.assertTrue(result["buy"]["url"].endswith("1560218472"))
        self.assertEqual(result["buy"]["price"], 5.99)
        self.assertTrue(result["rent"]["url"].endswith("1849759567"))
        self.assertEqual(result["rent"]["price"], 3.99)
        sequel = listing(offer("itu", url("1378843798")), listing_id="tm90940", imdb="tt0430082")
        with patch("refresh_catalog.apple_prices", return_value={}):
            self.assertIsNone(movie(sequel))
        with patch("refresh_catalog.apple_prices", return_value={"rent": 4.49}):
            result = movie(sequel)["stores"]["Apple TV Store"]
            self.assertEqual(result["rent"]["price"], 4.49)
            self.assertTrue(result["rent"]["url"].endswith("815936928"))

    def test_apple_prices_require_a_usd_movie_and_a_positive_price_for_each_mode(self):
        row = {"kind": "feature-movie", "currency": "USD", "trackHdPrice": 4.99, "trackPrice": 3.99,
               "trackRentalPrice": -1, "trackHdRentalPrice": 0}
        self.addCleanup(apple_prices.cache_clear)
        for changes, expected in (({}, {"buy": 3.99}), ({"kind": "song"}, {}), ({"currency": "CAD"}, {})):
            with self.subTest(changes=changes), patch("refresh_catalog.lookup_products", return_value={"1": {**row, **changes}}):
                apple_prices.cache_clear()
                self.assertEqual(apple_prices("1"), expected)

    def test_disney_language_edition_replacement_requires_the_original_active_subscription(self):
        old = "https://www.disneyplus.com/browse/entity-4a68b063-099b-452f-b428-b9b42be79b35"
        general = "https://www.disneyplus.com/browse/entity-c99203fc-eeff-4531-a35e-1f558bedce4f"
        future = "https://www.disneyplus.com/browse/entity-00000000-0000-0000-0000-000000000001"
        for source, imdb, expected in ((old, "tt29355505", general), (future, "tt29355505", future),
                                      (old, "another-movie", old), (None, "tt29355505", None)):
            subscriptions = [offer("dnp", source, "FLATRATE")] if source else []
            with self.subTest(source=source, imdb=imdb):
                row = movie(listing(offer("amz", AMAZON), subscriptions=subscriptions,
                                    listing_id="tm1393336", imdb=imdb))
                self.assertEqual(row["services"].get("Disney+"), expected)
                self.assertIn("Amazon Video", row["stores"])

    def test_wrong_film_is_removed_from_rent_and_buy_before_choosing_cheapest(self):
        replacement = "https://tv.apple.com/us/movie/verified?playableId=tvs.sbd.9001%3A123"
        row = movie(listing(offer("itu", WRONG_APPLE), offer("itu", WRONG_APPLE, "BUY"),
                            offer("itu", replacement, price=4.99), offer("amz", AMAZON),
                            subscriptions=[offer("ppp", PARAMOUNT, "FLATRATE")]))
        self.assertEqual(row["stores"]["Apple TV Store"], {"rent": {"url": replacement, "price": 4.99}})
        self.assertEqual(row["stores"]["Amazon Video"]["rent"]["url"], AMAZON)
        self.assertEqual(row["services"], {"Paramount+": PARAMOUNT})

    def test_wrong_product_as_only_offer_excludes_the_listing(self):
        self.assertIsNone(movie(listing(offer("itu", WRONG_APPLE)), allow_unrated=True))

    def test_nosferatu_does_not_link_to_waxworks(self):
        waxworks = ("https://tv.apple.com/us/movie/groundup-music-presents-waxworks/"
                    "umc.cmc.6rbotpqsyu10o0aer1tdqjwrw?playableId=tvs.sbd.9001%3A1612693060")
        listing_with_wrong_film = listing(offer("itu", waxworks), listing_id="tm85393", imdb="tt0013442")
        self.assertIsNone(movie(listing_with_wrong_film))

    def test_product_exclusion_applies_only_to_verified_film_and_listing(self):
        for identity in ({"listing_id": "other"}, {"imdb": "tt9999999"}):
            with self.subTest(identity=identity):
                row = movie(listing(offer("itu", WRONG_APPLE), **identity))
                self.assertEqual(row["stores"]["Apple TV Store"]["rent"]["url"], WRONG_APPLE)
