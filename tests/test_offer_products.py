import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from refresh_catalog import movie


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
