"""Match official Rotten Tomatoes audience scores to JustWatch movie listings."""
import base64
import gzip
import json
import os
import re
import tempfile
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from http.client import IncompleteRead
from pathlib import Path
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

RT = "https://www.rottentomatoes.com/cnapi/browse/movies_at_home/"
IDENTITIES = "https://query.wikidata.org/sparql"
AGENT = "Goodreels/1.0 (local streaming movie guide)"
MIN_SCORE = 80
JUSTWATCH_HOST = "apis.justwatch.com"
JUSTWATCH_BACKOFF = (60, 120, 240, 480, 900)
_request_interval = {JUSTWATCH_HOST: 2.25, "www.rottentomatoes.com": 0.5}
_next_request = defaultdict(float)
_request_lock = Lock()


def wait_for_source(host):
    # All discovery and availability workers share the same per-source allowance.
    while True:
        with _request_lock:
            now = time.monotonic()
            delay = _next_request[host] - now
            if delay <= 0:
                _next_request[host] = now + _request_interval.get(host, 0)
                return
        time.sleep(delay)


def retry_delay(error, attempt):
    if isinstance(error, HTTPError):
        header = error.headers.get("Retry-After", "").strip()
        if header.isdigit():
            return int(header)
        if header:
            try:
                return max(0, parsedate_to_datetime(header).timestamp() - time.time())
            except (ValueError, OverflowError, TypeError):
                pass
        if error.code == 429:
            return 60 * (attempt + 1)
    return 2 ** (attempt + 1)


class InvalidSourceResponse(ValueError):
    """The source returned unreadable content after repeated requests."""


def read_json(url, body=None):
    headers = {"Accept": "application/json", "Accept-Encoding": "gzip", "User-Agent": AGENT}
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = Request(url, None if body is None else json.dumps(body).encode(), headers)
    host = urlsplit(url).hostname
    attempt = 0
    while True:
        wait_for_source(host)
        try:
            with urlopen(request, timeout=90) as response:
                data = response.read()
                if response.headers.get("Content-Encoding") == "gzip":
                    data = gzip.decompress(data)
            return json.loads(data)
        except (URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError,
                gzip.BadGzipFile, EOFError, IncompleteRead) as exc:
            if isinstance(exc, HTTPError) and exc.code not in (429, 500, 502, 503, 504):
                raise
            throttled = host == JUSTWATCH_HOST and isinstance(exc, HTTPError) and exc.code == 429
            if attempt >= (len(JUSTWATCH_BACKOFF) if throttled else 3):
                if isinstance(exc, (URLError, TimeoutError)):
                    raise
                raise InvalidSourceResponse(f"{url} returned unreadable JSON after {attempt + 1} attempts: {exc}") from exc
            delay = retry_delay(exc, attempt)
            pace = ""
            with _request_lock:
                if throttled:
                    # Repeatedly returning to full speed after a pause can exhaust
                    # the next window. Keep the slower pace for this refresh.
                    _request_interval[host] = min(4, _request_interval[host] + 1)
                    delay = max(delay, JUSTWATCH_BACKOFF[attempt])
                    pace = f" Spacing subsequent requests at least {_request_interval[host]:g}s apart."
                _next_request[host] = max(_next_request[host], time.monotonic() + delay)
            print(f"{host}: {exc}. Retrying in {delay:.0f}s.{pace}", flush=True)
            attempt += 1


def identities():
    cache = Path(__file__).resolve().parent / "data" / ".rt-imdb.json.gz"
    previous = {}
    if cache.exists():
        try:
            with gzip.open(cache, "rt", encoding="utf-8") as src:
                previous = json.load(src)
            if previous and time.time() - cache.stat().st_mtime < 7 * 86400:
                return previous
        except (OSError, ValueError):
            pass
    query = "SELECT ?rt ?imdb WHERE { ?film wdt:P1258 ?rt ; wdt:P345 ?imdb. }"
    try:
        result = read_json(IDENTITIES + "?" + urlencode({"query": query, "format": "json"}))
        matched = unique_identities(result["results"]["bindings"])
        if not matched:
            raise ValueError("The RT–IMDb crosswalk was empty.")
    except (OSError, ValueError, KeyError):
        if previous:
            print("Using the saved RT–IMDb film identifiers.", flush=True)
            return previous
        raise
    with tempfile.NamedTemporaryFile(dir=cache.parent, delete=False) as tmp:
        tmp.write(gzip.compress(json.dumps(matched, separators=(",", ":")).encode()))
    os.replace(tmp.name, cache)
    return matched


def unique_identities(rows):
    choices, paths = defaultdict(set), defaultdict(set)
    for row in rows:
        slug, imdb = row["rt"]["value"], row["imdb"]["value"]
        if slug.startswith("m/") and re.fullmatch(r"tt[0-9]+", imdb):
            choices["/" + slug].add(imdb)
            paths[imdb].add("/" + slug)
    # Some IMDb IDs cover multiple cuts or parts with separate RT scorecards.
    return {slug: imdb for slug, ids in choices.items() if len(ids) == 1
            for imdb in ids if len(paths[imdb]) == 1}


def browse_page(path, cursor=None):
    def fetch(after):
        query = "?" + urlencode({"after": after}) if after else ""
        return read_json(RT + path + query)

    try:
        return fetch(cursor)
    except HTTPError as error:
        if error.code != 404 or not cursor:
            raise
    except InvalidSourceResponse:
        if not cursor:
            raise
    # The public grid occasionally returns an unreadable page or 404 for one offset while the
    # immediately adjacent windows work. Overlap them to recover every row.
    offset = int(base64.b64decode(cursor, validate=True))
    def shifted(delta):
        return base64.b64encode(str(offset + delta).encode()).decode()
    left, right = fetch(shifted(-1)), fetch(shifted(1))
    rows = left["grid"]["list"][1:]
    tail = right["grid"]["list"][max(len(rows) - 1, 0):len(rows)]
    left["grid"]["list"] = rows + tail
    left["pageInfo"]["startCursor"] = shifted(1)
    if tail:
        left["pageInfo"]["endCursor"] = shifted(len(rows) + 1)
        left["pageInfo"]["hasNextPage"] = bool(right["pageInfo"]["hasNextPage"] or len(right["grid"]["list"]) > len(rows))
    return left


def has_qualifying_score(record):
    return max(record.get("score") or 0, record.get("audience") or 0) >= MIN_SCORE


def browse(partition, ranking="audience"):
    path = (partition + "~" if partition else "") + "sort:" + ranking + "_highest"
    cursor = None
    scores, cursors = {}, set()
    while True:
        page = browse_page(path, cursor)
        entries = page["grid"]["list"]
        for row in entries:
            ranked = (row.get("criticsScore" if ranking == "critic" else "audienceScore") or {}).get("score")
            if str(ranked).isdigit() and int(ranked) < MIN_SCORE:
                return scores
            slug = row.get("mediaUrl", "")
            if not re.fullmatch(r"/m/[A-Za-z0-9_\-]+", slug):
                continue
            for key, field in (("audienceScore", "audience"), ("criticsScore", "score")):
                value = (row.get(key) or {}).get("score")
                if str(value).isdigit() and 0 <= int(value) <= 100:
                    scores.setdefault(slug, {"title": row["title"], "rtPath": slug})[field] = int(value)
        info = page["pageInfo"]
        if not info.get("hasNextPage"):
            return scores
        cursor = info.get("endCursor")
        if not entries or not cursor or cursor in cursors:
            raise ValueError("Rotten Tomatoes returned an incomplete page sequence.")
        cursors.add(cursor)


def rated_movies(id_map=None):
    # The unfiltered browse feed has a result cap. The rating partitions also
    # reach titles below that cutoff; the general feed includes unrated entries.
    parts = ["", "ratings:g,nc_17,pg,pg_13,r", "ratings:nr,ur"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        mapping = pool.submit(identities) if id_map is None else None
        critic_titles = pool.submit(browse, "", "critic")
        partitions = pool.map(browse, parts)
        scores = critic_titles.result()
        for result in partitions:
            for slug, record in result.items():
                scores.setdefault(slug, {}).update(record)
        if mapping is not None:
            id_map = mapping.result()
    if not scores or not id_map:
        raise ValueError("Could not load audience scores and movie identifiers.")
    # Discard conflicting duplicate identities instead of guessing the edition.
    by_id = {}
    ambiguous = set()
    for slug, record in scores.items():
        imdb = id_map.get(slug)
        if not imdb:
            continue
        if imdb in by_id and by_id[imdb]["rtPath"] != slug:
            ambiguous.add(imdb)
        by_id[imdb] = record
    for imdb in ambiguous:
        del by_id[imdb]
    if not by_id:
        raise ValueError("No audience ratings could be matched to movie identifiers.")
    print(f"Matched {len(by_id):,} Rotten Tomatoes film ratings to IMDb IDs.", flush=True)
    return by_id
