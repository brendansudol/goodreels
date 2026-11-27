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
from http.client import HTTPException
from itertools import islice
from pathlib import Path
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

from audience_catalog import AGENT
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
        for offer in details.get("affiliates") or []:
            store_id = fandango_id(offer.get("url") or "")
            if store_id:
                result["fandangoId"] = store_id
                break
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


def film_paths(movies, identities):
    by_imdb = defaultdict(set)
    for path, imdb in identities.items():
        if FILM_PATH.fullmatch(path):
            by_imdb[imdb].add(path)
    paths = {}
    for movie in movies:
        matches = by_imdb.get(movie.get("imdbId"), ())
        if len(matches) == 1:
            paths[movie["id"]] = next(iter(matches))
    return paths


def matches_store(movie, record):
    store_id = record.get("fandangoId")
    offers = movie.get("stores", {}).get("Fandango at Home", {})
    return bool(store_id) and any(fandango_id(o["url"]) == store_id for o in offers.values())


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


def reviewed_matches(movies):
    """Manual identity corrections, keyed to the exact JustWatch listing and IMDb ID."""
    rows = json.loads((DATA / "rt-matches.json").read_text(encoding="utf-8"))
    result = {}
    for movie in movies:
        row = rows.get(movie["id"])
        if not row or row["imdbId"] != movie.get("imdbId") or row["listingPath"] != movie.get("path"):
            continue
        if row.get("offerProduct"):
            urls = list(movie.get("services", {}).values())
            urls.extend(o["url"] for store in movie.get("stores", {}).values() for o in store.values())
            if not any(offer_product(url) == row["offerProduct"] for url in urls):
                continue
        result[movie["id"]] = row
    return result


def offer_product(url):
    parts = urlsplit(url)
    if parts.hostname == "www.netflix.com" and re.fullmatch(r"/title/\d+", parts.path):
        return "netflix:" + parts.path.rsplit("/", 1)[1]
    if parts.hostname == "play.hbomax.com" and re.fullmatch(r"/(?:show|movie)/[0-9a-f-]{36}", parts.path):
        return "hbo:" + parts.path.rsplit("/", 1)[1]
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
    names = [movie["title"], slug_key(movie.get("path") or "")]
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
    return any((movie.get(meter) or 0) > 80 and card.get(count) is None and archive.get(meter, {}).get("count") is None
               for meter, count in (("score", "criticReviews"), ("audience", "audienceCountMin")))


def priority(movie):
    missing_count = missing_qualifying_count(movie)
    lower_score = min(movie.get("score") or 0, movie.get("audience") or 0)
    if missing_count and lower_score >= 90:
        return 0
    if missing_count and lower_score > 80:
        return 1
    if missing_count:
        return 2
    return 3 if movie.get("score") is None or movie.get("audience") is None else 4


def scheduled_pages(jobs, cache):
    """Fill unchecked pages while rotating previously attempted pages oldest first."""
    new, repeats = [], []
    for path, movies in jobs.items():
        rank = min((priority(m), path != m.get("rtPath"), -m["popularity"]) for m in movies)
        due, record = cache.get(path, ("", None))
        checked = max((m.get("rtScorecard", {}).get("checked", "") for m in movies
                       if m.get("rtPath") == path), default="")
        rejected = max((m["rtRejectedPage"]["checked"] for m in movies
                        if m.get("rtRejectedPage", {}).get("path") == path), default="")
        checked = max(checked, rejected, (record or {}).get("checked", ""))
        if due or checked:
            repeats.append((checked or due, rank, path))
        else:
            new.append((rank, path))
    revisits = iter(path for _, _, path in sorted(repeats))
    for index, (_, path) in enumerate(sorted(new), 1):
        yield path
        if index % 4 == 0:
            revisit = next(revisits, None)
            if revisit is not None:
                yield revisit
    yield from revisits


def apply_scorecard(movie, record):
    movie["rtScorecard"] = {k: v for k, v in record.items() if k != "canonicalPath"}
    movie.pop("criticFromBrowse", None)
    for field in ("score", "audience"):
        # A successfully read primary card can explicitly withhold a meter.
        # Older cached records only included the fields the old parser knew.
        if field in record or "title" in record:
            movie[field] = record.get(field)


def clear_match(movie):
    from_browse = movie.pop("criticFromBrowse", False)
    if "score" in movie.get("rtScorecard", {}) or from_browse:
        movie["score"] = None
    movie["rtPath"] = movie["audience"] = None
    for key in ("rtScorecard", "rtTitle", "archivedCounts"):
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
    if fix:
        return (path == fix["rtPath"] and record.get("year") == fix["rtYear"]
                and ("rtMinutes" not in fix or fix["rtMinutes"] == record.get("minutes")))
    if conflicting_id(movie, path, identities) or not same_edition(movie, path, record):
        return False
    return path == imdb_path or matches_store(movie, record) or matches_credits(movie, record)


def add_review_counts(catalog, identities, previous, limit=DEFAULT_LIMIT, cache_path=None, path_index=None, raise_on_pause=False):
    paths = film_paths(catalog.values(), identities)
    reviewed = reviewed_matches(catalog.values())
    if path_index is None:
        path_index = load_path_index(online=limit > 0 and len(paths) < len(catalog))
    prior = {m["id"]: m for m in previous}
    jobs = defaultdict(list)
    resolved = {}
    now = datetime.now(timezone.utc)
    today, oldest = now.date(), (now - WEEK).date().isoformat()
    def apply(movie, path, record):
        canonical = record.get("canonicalPath", path)
        if confirmed(movie, path, record, paths.get(movie["id"]), identities, reviewed.get(movie["id"])):
            movie["rtPath"] = canonical
            movie.pop("rtRejectedPage", None)
            apply_scorecard(movie, record)
            corrections = reviewed.get(movie["id"], {})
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
            if (old.get("imdbId"), old.get("path")) != (m.get("imdbId"), m.get("path")):
                old = {}
            if old.get("directors") and not m.get("directors"):
                m["directors"] = old["directors"]
            path = paths.get(m["id"])
            if m["id"] in reviewed:
                path = reviewed[m["id"]]["rtPath"]
            elif old.get("rtPath") and (matches_store(m, old.get("rtScorecard", {}))
                                       or matches_credits(m, old.get("rtScorecard", {}))):
                if not conflicting_id(m, old["rtPath"], identities):
                    path = old["rtPath"]
            obvious_conflict = bool(path and listing_edition(m) != editions(path))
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
                probes.extend(p for p in candidate_paths(m, path_index) if p != path)
            for probe in probes:
                if conflicting_id(m, probe, identities) and m["id"] not in reviewed:
                    continue
                due, record = cache.get(probe, ("", None))
                if probe == path:
                    record = known
                saved = old.get("rtScorecard") if old.get("rtPath") == probe else None
                if saved and (not record or saved["checked"] > record["checked"]):
                    record = saved
                if record:
                    apply(m, probe, record)
                if due <= today.isoformat() and (not record or record.get("checked", "") <= oldest):
                    jobs[probe].append(m)
                if m["id"] in resolved:
                    break
        queue = scheduled_pages(jobs, cache)
        if jobs and limit:
            print(f"Checking up to {min(limit, len(jobs)):,} of {len(jobs):,} pending RT scorecards.", flush=True)
        checked = 0
        pending = (p for p in queue if any(resolved.get(m["id"], p) == p for m in jobs[p]))
        try:
            for path, record in fetch_pages(pending, db, limit, today):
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
        return f"Checked {checked:,} Rotten Tomatoes {noun}."
