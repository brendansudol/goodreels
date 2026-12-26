"""Read score percentages and their matching counts from public Rotten Tomatoes film pages."""
import gzip
import json
import re
import sqlite3
import time
import unicodedata
from collections import defaultdict
from contextlib import closing
from decimal import Decimal
from functools import lru_cache
from http.client import HTTPException
from itertools import chain, cycle, islice, zip_longest
from pathlib import Path
from datetime import date, datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

from audience_catalog import AGENT, MIN_SCORE
from rt_index import load_path_index, slug_key, YEAR_SUFFIX

SCORECARD = re.compile(rb'<script\b[^>]*\bid="media-scorecard-json"[^>]*>(.*?)</script>', re.S)
VANITY = re.compile(rb'<script\b[^>]*\bdata-json="vanity"[^>]*>(.*?)</script>', re.S)
WATCH = re.compile(rb'<script\b[^>]*\bid="where-to-watch-json"[^>]*>(.*?)</script>', re.S)
HERO = re.compile(rb'<script\b[^>]*\bid="media-hero-json"[^>]*>(.*?)</script>', re.S)
MOVIE_SCHEMA = re.compile(rb'<script\b[^>]*\btype="application/ld\+json"[^>]*>(.*?)</script>', re.S)
FILM_PATH = re.compile(r"/m/[a-zA-Z0-9_-]+")
AUDIENCE_BAND = re.compile(r"(Fewer than )?(\d+(?:,\d{3})*(?:\.\d+)?)([KM]?)(\+?) (Verified )?Ratings?", re.I)
WEEK = timedelta(days=7)
DATA = Path(__file__).resolve().parent / "data"
DEFAULT_LIMIT = 500
RECOVERY = -1


def parse_scorecard(card):
    result = {}
    critics = card.get("criticsScore") or {}
    audience = {} if card.get("hideAudienceScore") else card.get("audienceScore") or {}
    for data, field in [(critics, "score"), (audience, "audience")]:
        value = re.fullmatch(r"(\d{1,3})%", str(data.get("scorePercent")))
        if value and 0 <= int(value[1]) <= 100:
            result[field] = int(value[1])
    count = critics.get("reviewCount")
    if type(count) is int and count >= 0:
        result["criticReviews"] = count
    label = " ".join((audience.get("bandedRatingCount") or "").split())
    match = AUDIENCE_BAND.fullmatch(label)
    if match:
        result["audienceCountLabel"] = label
        number = Decimal(match[2].replace(",", "")) * {"": 1, "K": 1000, "M": 1000000}[match[3].upper()]
        if number == int(number):
            result["audienceCountMin"] = 0 if match[1] else int(number)
    return result


def fetch_scorecard(path):
    if not FILM_PATH.fullmatch(path):
        raise ValueError("Invalid Rotten Tomatoes film path")
    url = "https://www.rottentomatoes.com" + path
    request = Request(url, headers={"User-Agent": AGENT, "Accept-Encoding": "gzip"})
    with urlopen(request, timeout=20) as response:
        final = urlsplit(response.geturl())
        final_path = final.path.rstrip("/")
        if final.hostname != "www.rottentomatoes.com" or not FILM_PATH.fullmatch(final_path):
            raise ValueError("Rotten Tomatoes did not return a movie page")
        stream = gzip.GzipFile(fileobj=response) if response.headers.get("Content-Encoding") == "gzip" else response
        body = bytearray()
        while len(body) < 1_048_576:
            chunk = stream.read(32768)
            if not chunk:
                break
            body.extend(chunk)
            if WATCH.search(body) and SCORECARD.search(body):
                break
    return parse_film_page(path, final_path, body)


def parse_film_page(path, final_path, body):
    identity, primary = VANITY.search(body), SCORECARD.search(body)
    if not identity or not primary:
        raise ValueError("Rotten Tomatoes movie scorecard unavailable")
    identity = json.loads(identity[1])
    if identity.get("type") != "movie" or identity.get("href") != final_path or not identity.get("title"):
        raise ValueError("Rotten Tomatoes movie identity mismatch")
    card = json.loads(primary[1])
    if "criticsScore" not in card and "audienceScore" not in card:
        raise ValueError("Unrecognized Rotten Tomatoes scorecard")
    result = {**parse_scorecard(card), "title": identity["title"]}
    release_years = set()
    if path != final_path:
        result["canonicalPath"] = final_path
    hero = HERO.search(body)
    if hero:
        for prop in json.loads(hero[1]).get("content", {}).get("metadataProps", []):
            if not isinstance(prop, str):
                continue
            duration = re.fullmatch(r"(?:(\d+)h\s*)?(?:(\d+)m)?", prop)
            if duration and prop:
                result["minutes"] = int(duration[1] or 0) * 60 + int(duration[2] or 0)
            year = re.search(r"\b(?:18|19|20)\d{2}\b", prop)
            if year:
                result["year"] = int(year[0])
                release_years.add(result["year"])
    watch = WATCH.search(body)
    if watch:
        details = json.loads(watch[1])
        if details.get("director"):
            result["director"] = details["director"]
        if re.fullmatch(r"[0-9]{4}", str(details.get("releaseYear"))):
            result["year"] = int(details["releaseYear"])
            release_years.add(result["year"])
        products = defaultdict(set)
        for offer in details.get("affiliates") or []:
            for kind, value in retailer_ids(offer.get("url") or "").items():
                products[kind].add(value)
        # If the page promotes multiple editions from the same retailer, none
        # of that retailer's links establishes which edition was reviewed.
        ambiguous = {kind.split(".")[0] for kind, values in products.items() if len(values) > 1}
        unique = {kind: next(iter(values)) for kind, values in products.items()
                  if kind.split(".")[0] not in ambiguous}
        if "fandango" in unique:
            result["fandangoId"] = unique.pop("fandango")
        if unique:
            result["retailerIds"] = unique
    # The hero sometimes promotes a future anniversary screening. The movie's
    # structured data also supplies its original release and credited directors.
    schema = MOVIE_SCHEMA.search(body)
    if schema:
        movie = json.loads(schema[1])
        if isinstance(movie, dict) and movie.get("@type") == "Movie":
            release = re.fullmatch(r"((?:18|19|20)\d{2})(?:-\d{2}-\d{2})?", str(movie.get("dateCreated")))
            if release:
                year = int(release[1])
                result["year"] = min(result.get("year", year), year)
                release_years.add(year)
            directors = [p["name"] for p in movie.get("director") or []
                         if isinstance(p, dict) and isinstance(p.get("name"), str) and p["name"]]
            if directors:
                result.setdefault("director", directors[0])
                if len(directors) > 1:
                    result["directors"] = directors
    if len(release_years) > 1:
        result["releaseYears"] = sorted(release_years)
    return result


def fandango_id(url):
    parts = urlsplit(url)
    if parts.hostname in ("athome.fandango.com", "www.vudu.com"):
        match = re.fullmatch(r"/content/(?:browse/)?(?:details|movies/details)/(?:[^/]+/)?(\d+)/?", parts.path)
        if match:
            return match[1]


def retailer_ids(url):
    """Identify only product-specific US watch links. Amazon ASINs and GTIs are separate."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return {}
    if parts.scheme not in ("http", "https") or parts.username or parts.password:
        return {}
    host = parts.hostname
    if host == "tv.apple.com":
        entity = re.fullmatch(r"/us/movie/[^/]+/(umc\.cmc\.[a-z0-9]+)/?", parts.path)
        if not entity:
            return {}
        ids = {"apple.movie": entity[1]}
        playable = set(parse_qs(parts.query).get("playableId", []))
        if len(playable) > 1:
            return {}
        if playable:
            sku = re.fullmatch(r"tvs\.sbd\.9001:(\d+)", next(iter(playable)))
            if sku:
                ids["apple.sku"] = sku[1]
        return ids
    if host == "itunes.apple.com":
        sku = re.fullmatch(r"/us/movie/(?:[^/]+/)?id(\d+)/?", parts.path)
        return {"apple.sku": sku[1]} if sku else {}
    if host in ("www.amazon.com", "amazon.com", "www.primevideo.com", "watch.amazon.com"):
        if host == "watch.amazon.com" and parts.path.rstrip("/") == "/detail":
            values = parse_qs(parts.query).get("gti", [])
            product = values[0] if len(values) == 1 else ""
        else:
            match = re.fullmatch(r"/(?:gp/product|gp/video/detail|dp|detail)/([^/]+)(?:/ref=[^/]*)?/?", parts.path)
            product = match[1] if match else ""
        if re.fullmatch(r"amzn1\.dv\.gti\.[a-z0-9-]+", product):
            return {"amazon.gti": product}
        if re.fullmatch(r"[A-Z0-9]{10}", product):
            return {"amazon.asin": product}
    product = fandango_id(url)
    return {"fandango": product} if product else {}


def film_paths(movies, identities):
    listings = defaultdict(list)
    for movie in movies:
        if movie.get("imdbId"):
            listings[movie["imdbId"]].append(movie["id"])
    by_imdb = defaultdict(set)
    for path, imdb in identities.items():
        if imdb in listings and FILM_PATH.fullmatch(path):
            by_imdb[imdb].add(path)
    return {movie_id: next(iter(paths)) for imdb, paths in by_imdb.items() if len(paths) == 1
            for movie_id in listings[imdb]}


def matches_store(movie, record, *, undated_credits=False):
    store_id = record.get("fandangoId")
    offers = movie.get("stores", {}).get("Fandango at Home", {})
    if store_id and any(fandango_id(o["url"]) == store_id for o in offers.values()):
        return True
    wanted = record.get("retailerIds") or {}
    if not wanted or not (undated_credits or matches_credits(movie, record)):
        return False
    urls = list(movie.get("services", {}).values())
    urls.extend(o["url"] for store in movie.get("stores", {}).values() for o in store.values())
    for url in urls:
        ids = retailer_ids(url)
        shared = wanted.keys() & ids.keys()
        if shared and all(wanted[k] == ids[k] for k in shared):
            return True
    return False


def editions(text):
    text = re.sub(r"[^a-z0-9]+", " ", text.lower().replace("&", " and "))
    text = text.replace("director s cut", "directors cut")
    return set(re.findall(r"\b(?:directors cut|extended(?= (?:cut|edition|version))|"
                          r"redux|final cut|unrated(?= (?:cut|edition))|sing along|black and chrome)\b", text))


def listing_edition(movie):
    return editions(movie["title"] + " " + (movie.get("path") or "").rsplit("/", 1)[-1])


def same_edition(movie, path, record):
    target = editions(record.get("title", "") + " " + path)
    if listing_edition(movie) != target:
        return False
    minutes, page_minutes = movie.get("minutes"), record.get("minutes")
    if minutes and page_minutes and abs(minutes - page_minutes) > max(12, minutes * 0.12):
        return False
    if movie.get("year") and record.get("year") and abs(movie["year"] - record["year"]) > 2:
        # Corroborate differing festival and streaming years with a second
        # published release year or retailer product plus the title and runtime.
        return bool(minutes and page_minutes and abs(minutes - page_minutes) <= 3
                    and (movie["year"] in record.get("releaseYears", []) or matches_store(movie, record))
                    and normalized(record.get("title", "")) in name_keys(movie))
    return True


@lru_cache(maxsize=1)
def rejection_index():
    return json.loads((DATA / "listing-exclusions.json").read_text(encoding="utf-8"))


def reviewed_rejection(listing_id, imdb, listing_path):
    entry = rejection_index().get(listing_id)
    if entry and entry["imdbId"] == imdb and entry["listingPath"] == listing_path:
        return entry
    return {}


def applies_to_products(review, urls):
    """A finding about a shortened release need not apply to a new distributor's cut."""
    if "onlyProducts" not in review:
        return True
    products = {offer_product(url) for url in urls}
    return bool(products and products.issubset(review["onlyProducts"]))


def score_exclusion(movie):
    review = reviewed_rejection(movie.get("id"), movie.get("imdbId"), movie.get("path"))
    if review.get("onlyProducts"):
        urls = list(movie.get("services", {}).values())
        urls.extend(o["url"] for store in movie.get("stores", {}).values() for o in store.values())
        if not applies_to_products(review, urls):
            return {}
    return review


def rejected_paths(movie):
    return score_exclusion(movie).get("rtPaths", ())


@lru_cache(maxsize=1)
def reviewed_films():
    return json.loads((DATA / "rt-matches.json").read_text(encoding="utf-8"))


def reviewed_matches(movies):
    """Manual identity corrections, keyed to the exact JustWatch listing and IMDb ID."""
    rows = reviewed_films()
    result = {}
    for movie in movies:
        row = rows.get(movie["id"])
        if not row or row["imdbId"] != movie.get("imdbId"):
            continue
        if row["listingPath"] != movie.get("path") and not (row.get("allowMissingPath") and not movie.get("path")):
            continue
        # Scores-only refreshes see the already-corrected metadata. Accept it
        # only on the same verified page; fresh listings still need the guards.
        saved_match = movie.get("rtPath") == row["rtPath"] and bool(movie.get("rtScorecard"))
        guards = (("listingTitle", "title"), ("listingYear", "year"), ("listingMinutes", "minutes"),
                  ("listingDirectors", "directors"))
        if any(key in row and movie.get(field) != row[key]
               and not (saved_match and field in row and movie[field] == row[field])
               for key, field in guards):
            continue
        if row.get("offerProduct") and not has_reviewed_products(movie, row):
            continue
        result[movie["id"]] = row
    return result


def has_reviewed_products(movie, row):
    urls = list(movie.get("services", {}).values())
    urls.extend(o["url"] for store in movie.get("stores", {}).values() for o in store.values())
    products = {offer_product(url) for url in urls}
    primary = {row["offerProduct"], *row.get("alternativeOfferProducts", [])}
    return bool(products & primary) and products.issuperset(row.get("additionalOfferProducts", []))


def offer_product(url):
    parts = urlsplit(url)
    if parts.hostname == "www.hulu.com":
        video = re.fullmatch(r"/watch/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})/?", parts.path)
        return "hulu:" + video[1] if video else None
    if parts.hostname == "play.hbomax.com" and parts.path.startswith("/video/watch/"):
        video = re.fullmatch(r"/video/watch/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})/?", parts.path)
        return "hbo-video:" + video[1] if video else None
    if parts.hostname == "www.paramountplus.com":
        video = re.fullmatch(r"/movies/[^/]+/([a-zA-Z0-9_-]{32})/?", parts.path)
        return "paramount:" + video[1] if video else None
    if parts.hostname == "www.netflix.com" and re.fullmatch(r"/title/\d+", parts.path):
        return "netflix:" + parts.path.rsplit("/", 1)[1]
    if parts.hostname == "play.hbomax.com" and re.fullmatch(r"/(?:show|movie)/[0-9a-f-]{36}", parts.path):
        return "hbo:" + parts.path.rsplit("/", 1)[1]
    if parts.hostname == "www.disneyplus.com":
        asset = re.fullmatch(r"/browse/entity-([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})/?", parts.path)
        return "disney:" + asset[1] if asset else None
    if parts.hostname == "tv.apple.com":
        playable = parse_qs(parts.query).get("playableId")
        if playable:
            return playable[0]
        asset = re.fullmatch(r"/[a-z]{2}/movie/[^/]+/(umc\.cmc\.[a-z0-9]+)/?", parts.path)
        return "apple:" + asset[1] if asset else None
    if parts.hostname == "watch.amazon.com":
        return next(iter(parse_qs(parts.query).get("gti", [])), None)
    return fandango_id(url)


def normalized(value):
    value = unicodedata.normalize("NFKD", value.casefold()).replace("&", " and ")
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in value if not unicodedata.combining(c))))


def name_keys(movie):
    names = [movie["title"], movie.get("originalTitle"), slug_key(movie.get("path") or "")]
    for o in movie.get("stores", {}).get("Fandango at Home", {}).values():
        if fandango_id(o["url"]):
            names.append(urlsplit(o["url"]).path.rstrip("/").split("/")[-2])
    return list(dict.fromkeys(normalized(name) for name in names if name))


def matches_credits(movie, record):
    directors = {normalized(n) for n in [record.get("director"), *record.get("directors", [])] if n}
    return bool(directors and movie.get("year") == record.get("year")
                and movie.get("minutes") and record.get("minutes")
                and abs(movie["minutes"] - record["minutes"]) <= 3
                and normalized(record.get("title", "")) in name_keys(movie)
                and directors.intersection(normalized(d) for d in movie.get("directors", [])))


def exact_edition_credits(movie, path, record, *, allow_undated=False):
    """Independent title, year, director and exact runtime, including cut labels."""
    names = {normalized(n) for n in (movie.get("title"), movie.get("originalTitle")) if n}
    if not record or not record.get("year"):
        return False
    if movie.get("yearSource") == "Rotten Tomatoes" and not allow_undated:
        return False
    if allow_undated and (not movie.get("year") or movie.get("yearSource") == "Rotten Tomatoes"):
        movie = {**movie, "year": record["year"]}
    return (normalized(record.get("title") or "") in names
            and movie.get("minutes") == record.get("minutes")
            and matches_credits(movie, record) and same_edition(movie, path, record))


def candidate_paths(movie, index=None):
    # Slugs only nominate pages. Acceptance needs a shared product ID or
    # independently matching title, director, original year and running time.
    if not movie.get("stores", {}).get("Fandango at Home") and not movie.get("directors"):
        return []
    slug = (movie.get("path") or "").rsplit("/", 1)[-1].replace("-", "_")
    if not slug:
        return []
    plain = re.sub(r"_\d{4}$", "", slug)
    titles = [slug, plain] + [n.replace(" ", "_") for n in name_keys(movie)]
    candidates = list(dict.fromkeys("/m/" + s for s in titles if s and FILM_PATH.fullmatch("/m/" + s)))
    if not index:
        return candidates
    published = {p for c in candidates for p in index.get(slug_key(c), ())}
    year = movie.get("year")
    possible = [p for p in published if p in candidates or not YEAR_SUFFIX.search(p)
                or not year or abs(int(p[-4:]) - year) <= 2]
    return sorted(possible, key=lambda p: (not (year and p.endswith("_" + str(year))), p not in candidates, p))


def missing_qualifying_count(movie):
    card, archive = movie.get("rtScorecard", {}), movie.get("archivedCounts", {})
    return any((movie.get(meter) or 0) >= MIN_SCORE and card.get(count) is None and archive.get(meter, {}).get("count") is None
               for meter, count in (("score", "criticReviews"), ("audience", "audienceCountMin")))


def near_cutoff(movie):
    return any(abs((movie.get(field) or 0) - cutoff) <= 2
               for field in ("score", "audience") for cutoff in (MIN_SCORE, 90))


def recent_release(movie, year):
    return not movie.get("year") or movie["year"] >= year - 2


def weekly_score_check(movie, year):
    return recent_release(movie, year) or near_cutoff(movie)


def default_streaming_movie(movie):
    """Mirror Discover's initial filters, before personal viewing history."""
    count = movie.get("rtScorecard", {}).get("criticReviews")
    if count is None:
        count = movie.get("archivedCounts", {}).get("score", {}).get("count")
    return bool(movie.get("services") and (movie.get("score") or 0) >= 90 and (count or 0) >= 40)


def priority(movie):
    missing_count = missing_qualifying_count(movie)
    lower_score = min(movie.get("score") or 0, movie.get("audience") or 0)
    if missing_count and lower_score >= 90:
        return 0
    if missing_count and lower_score >= MIN_SCORE:
        return 1
    if missing_count:
        return 2
    return 3 if movie.get("score") is None or movie.get("audience") is None else 4


def scheduled_pages(jobs, cache, hints=None):
    """Order candidate paths for discovery or unresolved catalog matches."""
    recoveries, new, urgent, repeats = [], [], [], []
    year = datetime.now(timezone.utc).year
    for path, movies in jobs.items():
        rank = min((priority(m), not weekly_score_check(m, year), path != m.get("rtPath"), -m["popularity"])
                   for m in movies)
        important = any(weekly_score_check(m, year) or missing_qualifying_count(m) for m in movies)
        if hints is not None:
            important = important or hints.get(path) == 0
            rank = (hints.get(path, 2), *rank)
        due, record = cache.get(path, ("", None))
        checked = max((m.get("rtScorecard", {}).get("checked", "") for m in movies
                       if m.get("rtPath") == path), default="")
        rejected = max((m["rtRejectedPage"]["checked"] for m in movies
                        if m.get("rtRejectedPage", {}).get("path") == path), default="")
        checked = max(checked, rejected, (record or {}).get("checked", ""))
        if hints is not None and hints.get(path) == RECOVERY:
            recoveries.append((checked or due, rank, path))
        elif due or checked:
            (urgent if important else repeats).append((checked or due, rank, path))
        else:
            new.append((rank, path))
    def ordered(entries):
        paths = [entry[-1] for entry in sorted(entries)]
        if hints is None:
            yield from paths
            return
        # Distribute discovery requests across years before visiting a year
        # again. Each year's strongest unchecked candidates come first.
        from collections import deque
        by_year = defaultdict(deque)
        for path in paths:
            year = jobs[path][0].get("year") or 0
            by_year[year].append(path)
        years = deque(by_year.values())
        while years:
            group = years.popleft()
            yield group.popleft()
            if group:
                years.append(group)

    yield from ordered(recoveries)
    revisits = (p for pair in zip_longest(ordered(urgent), ordered(repeats)) for p in pair if p)
    for index, path in enumerate(ordered(new), 1):
        yield path
        if index % 4 == 0:
            revisit = next(revisits, None)
            if revisit is not None:
                yield revisit
    yield from revisits


def upkeep_pages(jobs, cache, today, regular_limit=None, pending=None):
    """Rotate confirmed film pages independently of unverified URL candidates."""
    cards, candidates = {}, {}
    for path, movies in jobs.items():
        matched = [m for m in movies if m.get("rtPath") == path and m.get("rtScorecard", {}).get("checked")]
        if matched:
            cards[path] = matched
        else:
            candidates[path] = movies

    # Order within each group by the last successful check. The snapshot supplies
    # these dates even when the runner has lost its SQLite cache.
    checked = {p: max(m["rtScorecard"]["checked"] for m in group) for p, group in cards.items()}
    popularity = {p: max(m["popularity"] for m in group) for p, group in cards.items()}
    oldest = sorted(cards, key=lambda p: (checked[p], -popularity[p], p))

    def matching(predicate, before=None):
        return (p for p in oldest if (not before or checked[p] <= before) and any(predicate(m) for m in cards[p]))

    # Once caught up, return the shelf's reserved capacity to older films.
    # A recently checked shelf title can still qualify in another group.
    shelf = matching(default_streaming_movie, (today - 4 * WEEK).isoformat())
    recent = matching(lambda m: recent_release(m, today.year))
    close = matching(near_cutoff)
    top = set(sorted(oldest, key=popularity.get, reverse=True)[:200])
    popular = (p for p in oldest if p in top)
    backlog = iter(oldest)
    probes = scheduled_pages(candidates, cache)

    # Two of the shelf's four turns go to the oldest cards when they reach
    # six months. Both iterators share the same shelf position.
    cutoff = (today - 26 * WEEK).isoformat()
    catchup = chain((p for p in oldest if checked[p] <= cutoff), shelf)
    rotation = (shelf, popular, probes, catchup, backlog, recent, shelf, close, backlog, catchup)
    selected = set()

    def take(group):
        # Multiple groups can nominate the same URL, including shared editions.
        return next((p for p in group if p not in selected and (pending is None or pending(p))), None)

    for group in cycle(rotation):
        if len(selected) == regular_limit:
            break
        path = take(group) or take(backlog) or take(probes)
        if path is None:
            return
        selected.add(path)
        yield path

    # Use the reserve only on verified pages. Keep the default view current
    # even when a large batch of lower-priority cards comes due at once.
    overdue = []
    for path in oldest:
        if path in selected:
            continue
        group = cards[path]
        on_shelf = any(default_streaming_movie(m) for m in group)
        if on_shelf or path in top or any(recent_release(m, today.year) or missing_qualifying_count(m)
                                        for m in group):
            weeks = 4
        elif any(near_cutoff(m) for m in group):
            weeks = 8
        else:
            weeks = 12
        due = date.fromisoformat(checked[path]) + weeks * WEEK
        if due <= today:
            overdue.append((not on_shelf, due, -popularity[path], path))
    for _, _, _, path in sorted(overdue):
        if pending is None or pending(path):
            yield path


def apply_scorecard(movie, record):
    movie["rtScorecard"] = {k: v for k, v in record.items() if k != "canonicalPath"}
    movie.pop("criticFromBrowse", None)
    for field in ("score", "audience"):
        # A successfully read primary card can explicitly withhold a meter.
        # Older cached records only included the fields the old parser knew.
        if field in record or "title" in record:
            movie[field] = record.get(field)


def apply_edition_details(movie, correction):
    """Publish an aggregate-score note and labels only for this verified set of products."""
    movie.pop("editionInfo", None)
    if (not correction or not correction.get("editionNote") or movie.get("rtPath") != correction["rtPath"]
            or not has_reviewed_products(movie, correction)):
        return
    labels = correction.get("productLabels", {})
    offers = {}
    for store, transactions in movie.get("stores", {}).items():
        for kind, offer in transactions.items():
            label = labels.get(offer_product(offer["url"]))
            if label:
                offers.setdefault(store, {})[kind] = label
    for service, url in movie.get("services", {}).items():
        label = labels.get(offer_product(url))
        if label:
            offers.setdefault(service, {})["stream"] = label
    movie["editionInfo"] = {"note": correction["editionNote"], "offers": offers}


def clear_match(movie):
    from_browse = movie.pop("criticFromBrowse", False)
    if "score" in movie.get("rtScorecard", {}) or from_browse:
        movie["score"] = None
    movie["rtPath"] = movie["audience"] = None
    for key in ("rtScorecard", "rtTitle", "archivedCounts", "editionInfo"):
        movie.pop(key, None)


class ScorecardsPaused(Exception):
    pass


def fetch_pages(queue, db, limit, today):
    """Checkpoint each response. A source-wide refusal ends this pass."""
    for path in islice(queue, limit):
        record = None
        delay = WEEK
        try:
            record = {**fetch_scorecard(path), "checked": today.isoformat()}
        except HTTPError as error:
            if error.code in (401, 403, 429):
                raise ScorecardsPaused(f"Rotten Tomatoes paused requests (HTTP {error.code}).") from error
            if error.code in (404, 410):
                record = {"unavailable": True, "checked": today.isoformat()}
            else:
                delay = timedelta(days=1)
        except (OSError, ValueError, HTTPException) as error:
            print(f"Skipped {path}: {error}", flush=True)
            delay = timedelta(days=1)
        with db:
            db.execute("""INSERT INTO pages VALUES (?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET due=excluded.due, body=coalesce(excluded.body, pages.body)""",
                       (path, (today + delay).isoformat(), json.dumps(record) if record is not None else None))
        if record is not None:
            yield path, record
        time.sleep(0.25)


def conflicting_id(movie, path, identities):
    listed, mapped = movie.get("imdbId"), identities.get(path)
    return bool(listed and mapped and listed != mapped)


def confirmed(movie, requested, record, imdb_path, identities, fix=None):
    if record.get("unavailable"):
        return False
    path = record.get("canonicalPath", requested)
    blocked = rejected_paths(movie)
    if requested in blocked or path in blocked:
        return False
    if fix:
        return (path == fix["rtPath"] and record.get("year") == fix["rtYear"]
                and ("rtTitle" not in fix or normalized(fix["rtTitle"]) == normalized(record.get("title") or ""))
                and ("rtDirector" not in fix or normalized(fix["rtDirector"]) in
                     {normalized(d) for d in [record.get("director"), *record.get("directors", [])] if d})
                and ("amazonAsin" not in fix or fix["amazonAsin"] == record.get("retailerIds", {}).get("amazon.asin"))
                and ("rtMinutes" not in fix or fix["rtMinutes"] == record.get("minutes")))
    if conflicting_id(movie, path, identities):
        return exact_edition_credits(movie, path, record) and matches_store(movie, record)
    if not same_edition(movie, path, record):
        return False
    # A festival premiere and a wider release can both be on the film page.
    # Accept the alternate year only with the full, exact edition credits.
    if (movie.get("year") in record.get("releaseYears", []) and record.get("year")
            and 0 < abs(movie["year"] - record["year"]) <= 2
            and exact_edition_credits(movie, path, {**record, "year": movie["year"]})):
        return True
    if not movie.get("year") and exact_edition_credits(movie, path, record, allow_undated=True):
        if matches_store(movie, record, undated_credits=True):
            return True
    return path == imdb_path or matches_store(movie, record) or matches_credits(movie, record)


def verified_prior(movie, old, imdb_path, identities, fix=None):
    """Revalidate a saved page against today's listing, even after an IMDb correction."""
    path, card = old.get("rtPath"), old.get("rtScorecard", {})
    if (not path or not card.get("title") or movie["id"] != old.get("id")
            or movie.get("path") != old.get("path")
            or not confirmed(movie, path, card, imdb_path, identities, fix)):
        return False
    if movie.get("imdbId") == old.get("imdbId") or fix:
        return True
    # A recycled listing must not inherit the prior film's metadata. Require
    # the current crosswalk or independent credits and the same retail product.
    return bool(movie.get("path") and normalized(movie["title"]) == normalized(old["title"])
                and (path == imdb_path or (exact_edition_credits(movie, path, card)
                                           and matches_store(movie, card))))


class ScorecardBudget:
    """Share the overdue reserve across the two passes of one full refresh."""

    def __init__(self, limit, reserve):
        if not 0 <= reserve <= limit:
            raise ValueError("The overdue reserve must fit within the scorecard limit.")
        self.limit = limit
        self.reserve = reserve
        self.base_discovery = (limit - reserve) // 2
        self.upkeep_limit = limit - self.base_discovery
        self.upkeep = self.discovery = 0
        self.timed_out = False

    @property
    def discovery_limit(self):
        # Protect time for the normal discovery pass when upkeep ran slowly.
        available = 0 if self.timed_out else min(self.reserve, self.upkeep_limit - self.upkeep)
        return self.base_discovery + available

    def summary(self):
        extra = max(0, self.discovery - self.base_discovery)
        stopped = " The 35-minute limit stopped reserve spending." if self.timed_out else ""
        return (f"Discovery used {self.discovery:,} of {self.discovery_limit:,} requests, "
                f"including {extra:,} from the unused overdue reserve. "
                f"Total film-page attempts: {self.upkeep + self.discovery:,} of {self.limit:,}.{stopped}")


def add_review_counts(catalog, identities, previous, limit=DEFAULT_LIMIT, cache_path=None, path_index=None,
                      raise_on_pause=False, nominated_paths=None, hints=None, overdue_reserve=0, budget=None):
    if not 0 <= overdue_reserve <= limit or (overdue_reserve and hints is not None):
        raise ValueError("The overdue reserve must fit within the upkeep request limit.")
    if budget:
        remaining = budget.limit - budget.upkeep - budget.discovery
        limit = min(limit, remaining)
    paths = film_paths(catalog.values(), identities)
    reviewed = reviewed_matches(catalog.values())
    if path_index is None:
        path_index = load_path_index(online=limit > 0 and len(paths) < len(catalog))
    prior = {m["id"]: m for m in previous}
    jobs = defaultdict(list)
    resolved = {}
    now = datetime.now(timezone.utc)
    today = now.date()
    weekly, monthly = ((today - WEEK * weeks).isoformat() for weeks in (1, 4))
    def apply(movie, path, record):
        canonical = record.get("canonicalPath", path)
        if confirmed(movie, path, record, paths.get(movie["id"]), identities, reviewed.get(movie["id"])):
            movie["rtPath"] = canonical
            movie.pop("rtRejectedPage", None)
            apply_scorecard(movie, record)
            corrections = reviewed.get(movie["id"], {})
            apply_edition_details(movie, corrections)
            if not movie.get("year") and record.get("year") and (
                    corrections.get("year") == record["year"]
                    or (not conflicting_id(movie, canonical, identities)
                        and exact_edition_credits(movie, canonical, record, allow_undated=True)
                        and matches_store(movie, record, undated_credits=True))):
                movie["year"] = record["year"]
                movie["yearSource"] = "Rotten Tomatoes"
            for field in ("year", "minutes"):
                if field in corrections:
                    movie[field] = corrections[field]
            resolved[movie["id"]] = path
            return True
        elif movie.get("rtPath") == path:
            clear_match(movie)
            movie["rtRejectedPage"] = {"path": path, "checked": record["checked"]}
            resolved.pop(movie["id"], None)
        return False

    with closing(sqlite3.connect(cache_path or DATA / ".rt-scorecards.sqlite3", timeout=30)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS pages(path TEXT PRIMARY KEY, due TEXT NOT NULL, body TEXT)")
        cache = {p: (due, json.loads(body) if body else None) for p, due, body in db.execute("SELECT * FROM pages")}
        for m in catalog.values():
            old = prior.get(m["id"], {})
            if score_exclusion(m).get("ignoreListingScore") and not m.get("rtScorecard") and not m.get("criticFromBrowse"):
                m["score"] = None
            m.pop("editionInfo", None)
            # A scores-only replay can receive a previously derived date.
            # Validate it again using the current offer and individual page.
            if m.get("yearSource") == "Rotten Tomatoes":
                del m["yearSource"]
                m["year"] = None
            path = paths.get(m["id"])
            retained = verified_prior(m, old, path, identities, reviewed.get(m["id"]))
            if (old.get("imdbId"), old.get("path")) != (m.get("imdbId"), m.get("path")):
                if not retained:
                    old = {}
            elif old.get("directors") and not m.get("directors"):
                m["directors"] = old["directors"]
            evidence = m.pop("_rtCreditEvidence", {})
            if m["id"] in reviewed:
                path = reviewed[m["id"]]["rtPath"]
            elif retained and (not path or old.get("imdbId") != m.get("imdbId")):
                path = old["rtPath"]
            elif nominated_paths and nominated_paths.get(m["id"]):
                candidate = nominated_paths[m["id"]]
                if not conflicting_id(m, candidate, identities):
                    path = candidate
            elif old.get("rtPath") and confirmed(m, old["rtPath"], old.get("rtScorecard", {}), None, identities):
                if not conflicting_id(m, old["rtPath"], identities):
                    path = old["rtPath"]
            blocked = rejected_paths(m)
            if path in blocked:
                path = None
            obvious_conflict = bool(path and m["id"] not in reviewed and listing_edition(m) != editions(path))
            if m.get("rtPath") and (m["rtPath"] != path or obvious_conflict):
                clear_match(m)
            if path and not obvious_conflict:
                m["rtPath"] = path
            known = cache.get(path, ("", None))[1]
            # A runner can lose its SQLite cache between weekly builds. Keep a
            # ruled-out match from reattaching scores from the discovery feed.
            rejected = old.get("rtRejectedPage", {})
            if (rejected.get("path") == path and path and m["id"] not in reviewed
                    and all(m.get(k) == old.get(k) for k in ("title", "year", "minutes", "directors"))
                    and (not known or known["checked"] < rejected["checked"])):
                known = {"unavailable": True, "checked": rejected["checked"]}
            probes = [path] if path else []
            # Queue alternatives behind an unchecked identity link. A good primary
            # match skips them; a dead or wrong link can recover in this same pass.
            if (not known or obvious_conflict or
                    not confirmed(m, path, known, paths.get(m["id"]), identities, reviewed.get(m["id"]))):
                disputed = (nominated_paths or {}).get(m["id"]) or old.get("rtPath")
                if disputed and disputed != path and conflicting_id(m, disputed, identities):
                    probes.append(disputed)
                probes.extend(p for p in candidate_paths(m, path_index) if p != path)
            for probe in dict.fromkeys(probes):
                if probe in blocked:
                    continue
                due, record = cache.get(probe, ("", None))
                if probe == path:
                    record = known
                saved = old.get("rtScorecard") if old.get("rtPath") == probe else None
                if saved and (not record or saved["checked"] > record["checked"]):
                    record = saved
                if conflicting_id(m, probe, identities) and m["id"] not in reviewed:
                    credits = evidence if evidence.get("rtPath") == probe else record
                    if not exact_edition_credits(m, probe, credits):
                        continue
                    # Resolve an untried primary identity before spending the
                    # budget on a competing identifier. A failed primary can
                    # be followed by a proven credit match on the next run.
                    if path and path != probe and not known:
                        continue
                if record:
                    apply(m, probe, record)
                # A fresh discovery signal or a qualifying score without counts
                # can bring a stable older card back into the weekly queue.
                frequent = (weekly_score_check(m, today.year) or missing_qualifying_count(m)
                            or probe in (hints or {}))
                oldest = weekly if frequent else monthly
                if due <= today.isoformat() and (not record or record.get("checked", "") <= oldest):
                    jobs[probe].append(m)
                if m["id"] in resolved:
                    break
        def pending(path):
            return any(resolved.get(m["id"], path) == path for m in jobs[path])

        regular = limit - overdue_reserve
        if hints is None:
            queue = upkeep_pages(jobs, cache, today, regular, pending)
        else:
            queue = filter(pending, scheduled_pages(jobs, cache, hints))
        if jobs and limit:
            print(f"Checking up to {min(limit, len(jobs)):,} of {len(jobs):,} pending RT scorecards.", flush=True)
        checked = attempted = 0

        def requests():
            nonlocal attempted
            # Leave time for discovery and publication if the source slows down.
            deadline = time.monotonic() + 35 * 60
            for path in islice(queue, limit):
                if attempted >= regular and time.monotonic() >= deadline:
                    if budget:
                        budget.timed_out = True
                    print("Skipping remaining overdue checks to leave time for discovery.", flush=True)
                    return
                attempted += 1
                if budget:
                    if hints is None:
                        budget.upkeep += 1
                    else:
                        budget.discovery += 1
                yield path

        try:
            for path, record in fetch_pages(requests(), db, limit, today):
                if not record.get("unavailable"):
                    checked += 1
                for m in jobs[path]:
                    if resolved.get(m["id"], path) == path:
                        apply(m, path, record)
        except ScorecardsPaused as error:
            message = f"{error} Saved {checked:,} completed scorecard checks."
            if raise_on_pause:
                raise ScorecardsPaused(message) from error
            return message
        noun = "scorecard" if checked == 1 else "scorecards"
        notice = f"Checked {checked:,} Rotten Tomatoes {noun}."
        if overdue_reserve:
            notice += (f" Used {min(regular, attempted):,} regular upkeep requests and "
                       f"{max(0, attempted - regular):,} of {overdue_reserve:,} extra requests for overdue cards.")
        return notice
