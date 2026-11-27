"""Refresh the Goodreels U.S. catalog from JustWatch. Requires Python 3.8+."""
import argparse
import fcntl
import json
import os
import re
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from audience_catalog import identities, rated_movies, read_json
from review_counts import add_review_counts, missing_qualifying_count, ScorecardsPaused, DEFAULT_LIMIT
from count_archive import apply_archives, load_archives

ROOT = Path(__file__).resolve().parent
SERVICES = {
    "Netflix": ["nfx", "nfa"],
    "Prime Video": ["amp", "pva"],
    "Hulu": ["hlu"],
    "Disney+": ["dnp"],
    "HBO Max": ["mxx"],
    "Apple TV": ["atp"],
    "Peacock": ["pct", "pcp"],
    "Paramount+": ["ppp", "ppe"],
}
SUBSCRIPTIONS = [code for codes in SERVICES.values() for code in codes]
STORES = {"amz": "Amazon Video", "itu": "Apple TV Store", "vdu": "Fandango at Home"}
PACKAGES = SUBSCRIPTIONS + list(STORES)
PAGE_WINDOW = 1800
OFFER_VARIABLES = {
    "subscriptions": {"packages": SUBSCRIPTIONS, "monetizationTypes": ["FLATRATE"], "bestOnly": True},
    "stores": {"packages": list(STORES), "monetizationTypes": ["RENT", "BUY"]},
}
OFFER_TYPES = "$subscriptions: OfferFilter!, $stores: OfferFilter!"
MOVIE_FIELDS = """fragment MovieFields on Movie {
      id
      content(country: US, language: en) {
        title originalTitle fullPath originalReleaseYear runtime ageCertification shortDescription
        genres { translation(language: en) }
        credits(role: DIRECTOR) { name }
        scoring { tomatoMeter tmdbPopularity } externalIds { imdbId }
        posterUrl backdrops { backdropUrl }
      }
      offers(country: US, platform: WEB, filter: $subscriptions) {
        package { shortName } standardWebURL
      }
      paid: offers(country: US, platform: WEB, filter: $stores) {
        package { shortName } monetizationType standardWebURL retailPriceValue currency
      }
}"""
QUERY = """
query Catalog($filter: TitleFilter!, $after: String!, $first: Int!, %s) {
  popularTitles(country: US, sortBy: POPULAR, filter: $filter, after: $after, first: $first) {
    totalCount pageInfo { hasNextPage endCursor }
    edges { node { ...MovieFields } }
  }
}
""" % OFFER_TYPES + MOVIE_FIELDS


def graphql(query, variables):
    result = read_json("https://apis.justwatch.com/graphql", {"query": query, "variables": variables})
    if result.get("errors"):
        raise ValueError(result["errors"][0]["message"])
    return result["data"]


def fetch_page(score_range=(81, 100), packages=None, after="", size=100, genre_filter=None):
    filters = {"packages": packages or PACKAGES, "monetizationTypes": ["FLATRATE", "RENT", "BUY"], "objectTypes": ["MOVIE"]}
    if score_range is not None:
        filters["tomatoMeter"] = {"min": score_range[0], "max": score_range[1]}
    if genre_filter:
        filters.update(genre_filter)
    return graphql(QUERY, {"filter": filters, "first": size, "after": after, **OFFER_VARIABLES})["popularTitles"]


def store_offers(offers):
    """Keep one offer per store and transaction type, using the lowest listed USD price."""
    result = {}
    for offer in offers:
        name = STORES.get(offer["package"]["shortName"])
        kind = offer["monetizationType"].lower()
        url = offer["standardWebURL"] or ""
        if not name or kind not in ("rent", "buy") or not url.startswith("https://"):
            continue
        price = offer["retailPriceValue"] if offer["currency"] == "USD" else None
        if not isinstance(price, (float, int)) or price <= 0:
            price = None
        store = result.setdefault(name, {})
        current = store.get(kind)
        if current is None or (price is not None and (current["price"] is None or price < current["price"])):
            store[kind] = {"url": url, "price": price}
    return result


def movie(node, audience=None, *, allow_unrated=False):
    content = node["content"]
    score = content["scoring"]["tomatoMeter"]
    score = score if isinstance(score, int) and 0 <= score <= 100 else None
    if score is None and audience:
        score = audience.get("score")
    rt = audience or {}
    if not allow_unrated and max(score or 0, rt.get("score") or 0, rt.get("audience") or 0) <= 80:
        return None
    urls = {o["package"]["shortName"]: o["standardWebURL"] for o in node["offers"]}
    streams = {}
    for name, codes in SERVICES.items():
        for code in codes:
            if (urls.get(code) or "").startswith("https://"):
                streams[name] = urls[code]
                break
    paid = store_offers(node["paid"])
    if not (streams or paid):
        return None
    genre_names = {"Science-Fiction": "Sci-Fi", "Kids & Family": "Family"}
    genres = [g["translation"] for g in content["genres"] if g["translation"]]
    title = content["title"] or content["originalTitle"]
    if not title:
        slug = content["fullPath"].rsplit("/", 1)[-1]
        title = re.sub(r"-\d{4}$", "", slug).replace("-", " ").title() or "Untitled movie"
    item = {
        "id": node["id"], "imdbId": (content["externalIds"] or {}).get("imdbId"), "title": title, "year": content["originalReleaseYear"] or None,
        "score": score, "audience": rt.get("audience"),
        "rtPath": audience["rtPath"] if audience else None, "minutes": content["runtime"], "rating": content["ageCertification"],
        "genres": [genre_names.get(g, g) for g in genres], "services": streams, "stores": paid,
        "description": content["shortDescription"] or "", "poster": content["posterUrl"],
        "backdrop": next((b["backdropUrl"] for b in content["backdrops"] if b["backdropUrl"]), None),
        "path": content["fullPath"], "popularity": content["scoring"]["tmdbPopularity"] or 0,
    }
    item["directors"] = [c["name"] for c in content.get("credits", []) if c.get("name")]
    if audience:
        apply_browse(item, audience)
        if content["scoring"]["tomatoMeter"] is None and score is not None:
            item["criticFromBrowse"] = True
    return item


def listing_nodes(first, scores, packages, filters):
    page, cursors = first, set()
    while True:
        for edge in page["edges"]:
            yield edge["node"]
        info = page["pageInfo"]
        if not info["hasNextPage"]:
            return
        cursor = info["endCursor"]
        if not page["edges"] or not cursor or cursor in cursors:
            raise ValueError("The source stopped advancing through the catalog. Try the refresh again.")
        cursors.add(cursor)
        time.sleep(0.15)
        page = fetch_page(scores, packages, cursor, genre_filter=filters)


def collect(scores, catalog, packages=PACKAGES, genre_filter=None):
    # Keep pages inside the source's result window without requiring a release year.
    first = fetch_page(scores, packages, genre_filter=genre_filter)
    count = first["totalCount"]
    if count > PAGE_WINDOW and scores[0] < scores[1]:
        mid = sum(scores) // 2
        collect((scores[0], mid), catalog, packages)
        collect((mid + 1, scores[1]), catalog, packages)
        return
    if count > PAGE_WINDOW and genre_filter is None:
        collect(scores, catalog, packages, {"genres": ["doc"]})
        collect(scores, catalog, packages, {"excludeGenres": ["doc"]})
        return
    if count > PAGE_WINDOW and len(packages) > 1:
        mid = len(packages) // 2
        collect(scores, catalog, packages[:mid], genre_filter)
        collect(scores, catalog, packages[mid:], genre_filter)
        return
    ids = set()
    for node in listing_nodes(first, scores, packages, genre_filter):
        ids.add(node["id"])
        item = movie(node)
        if item:
            catalog[item["id"]] = item
    if len(ids) < count:
        raise ValueError(f"Incomplete page results for scores {scores}: {len(ids)} of {count}.")
    print(f"Scores {scores[0]}–{scores[1]}: {len(ids)} source titles", flush=True)


def year_listings(year):
    """Read offered movies without a score condition. Split large years before the source paging cap."""
    scope = {"releaseYear": {"min": year, "max": year}}
    listings = {}

    def include(page, filters, packages=PACKAGES):
        for node in listing_nodes(page, None, packages, filters):
            listings[node["id"]] = node

    first = fetch_page(None, genre_filter=scope)
    expected = first["totalCount"]
    if expected <= PAGE_WINDOW:
        include(first, scope)
    else:
        # Individual runtimes can be absent. Keep the unfiltered first page
        # and check the union against the unfiltered total before reporting it.
        listings.update((e["node"]["id"], e["node"]) for e in first["edges"])
        starts = (0, 61, 81, 90, 95, 100, 110, 120, 200)
        for i, start in enumerate(starts):
            duration = {"min": start}
            if i + 1 < len(starts):
                duration["max"] = starts[i + 1] - 1
            filters = {**scope, "runtime": duration}
            include(fetch_page(None, genre_filter=filters), filters)
        # Missing runtimes may fall outside every bucket. Check provider lists
        # too if the first pass yielded fewer unique IDs than the annual total.
        if len(listings) < expected:
            for code in PACKAGES:
                include(fetch_page(None, [code], genre_filter=scope), scope, [code])
                if len(listings) >= expected:
                    break
    print(f"Score-independent discovery: checked {len(listings):,} of {expected:,} "
          f"JustWatch listings for {year}.", flush=True)
    return listings.values()


def add_year_discoveries(catalog, nodes, id_map, previous, limit, cache_path=None, path_index=None):
    """Admit an independently discovered listing only after an edition-checked RT scorecard."""
    candidates = {}
    for node in nodes:
        if node["id"] in catalog:
            continue
        item = movie(node, allow_unrated=True)
        if item:
            candidates[item["id"]] = item
    notice = add_review_counts(candidates, id_map, previous, limit, cache_path=cache_path, path_index=path_index)
    added = 0
    for item in candidates.values():
        card = item.get("rtScorecard", {})
        if max(card.get("score") or 0, card.get("audience") or 0) > 80:
            catalog[item["id"]] = item
            added += 1
    print(f"{notice} Added {added:,} scorecard-confirmed movies from the year check.", flush=True)


def batches(values, size):
    return [values[i:i + size] for i in range(0, len(values), size)]


def search_batch(titles):
    # Search narrows the candidates; the final join requires an exact IMDb ID.
    declarations, fields, variables = ["$packages:[String!]!"], [], {"packages": PACKAGES}
    for i, title in enumerate(titles):
        name = f"t{i}"
        declarations.append(f"${name}:String!")
        variables[name] = title
        fields.append(f"""{name}:popularTitles(country:US,first:10,filter:{{
            objectTypes:[MOVIE], searchQuery:${name}, packages:$packages,
            monetizationTypes:[FLATRATE,RENT,BUY]
        }}) {{ edges {{ node {{ id ...on Movie {{ content(country:US,language:en) {{ externalIds {{ imdbId }} }} }} }} }} }}""")
    query = "query(" + ",".join(declarations) + "){" + " ".join(fields) + "}"
    result = graphql(query, variables)
    return [(edge["node"]["id"], (edge["node"]["content"]["externalIds"] or {}).get("imdbId"))
            for page in result.values() for edge in page["edges"]]


def detail_batch(ids):
    declarations, fields, variables = [OFFER_TYPES], [], dict(OFFER_VARIABLES)
    for i, node_id in enumerate(ids):
        key = f"m{i}"
        variables[key] = node_id
        declarations.append(f"${key}:ID!")
        fields.append(f"{key}:node(id:${key}) {{ ...MovieFields }}")
    query = "query(" + ",".join(declarations) + "){" + " ".join(fields) + "}" + MOVIE_FIELDS
    return [node for node in graphql(query, variables).values() if node and "content" in node]


def previous_snapshot():
    snapshot = ROOT / "data" / "catalog.js"
    if not snapshot.exists():
        return {}
    with snapshot.open(encoding="utf-8") as src:
        return json.loads(src.read().split("=", 1)[1].rstrip(";\n"))


def previous_movies():
    return previous_snapshot().get("movies", [])


def apply_browse(item, record):
    if record.get("audience") is not None:
        item["audience"] = record["audience"]
    item["rtPath"] = record["rtPath"]
    if record.get("title"):
        if record["title"] != item["title"]:
            item["rtTitle"] = record["title"]
        else:
            item.pop("rtTitle", None)
    if item.get("score") is None and record.get("score") is not None:
        item["score"] = record["score"]
        item["criticFromBrowse"] = True


def add_audience(catalog, ratings, previous=None):
    if previous is None:
        previous = previous_movies()
    remaining = {imdb: r for imdb, r in ratings.items() if max(r.get("audience") or 0, r.get("score") or 0) > 80}
    for item in catalog.values():
        imdb = item["imdbId"]
        if imdb in ratings:
            apply_browse(item, ratings[imdb])
            remaining.pop(imdb, None)
    # Recheck all offers on refresh, including movies previously found by audience rating.
    # Some verified scorecards never appear in RT's capped discovery feeds.
    # Recheck the same listing's US offers before carrying those films forward.
    saved = {m["id"]: m for m in previous if m["id"] not in catalog and m.get("rtPath")
             and max((m.get("rtScorecard", {}).get(k) or 0) for k in ("score", "audience")) > 80}
    known_ids = {m["imdbId"]: m["id"] for m in previous if m.get("imdbId") in remaining}
    titles = sorted({r["title"] for imdb, r in remaining.items() if imdb not in known_ids})
    print(f"Checking U.S. availability for {len(remaining):,} more RT-rated movies.", flush=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        for candidates in pool.map(search_batch, batches(titles, 12)):
            for node_id, imdb in candidates:
                if imdb in remaining:
                    known_ids.setdefault(imdb, node_id)
        listings = sorted(set(known_ids.values()) | set(saved))
        print(f"Checking current streaming offers for {len(listings):,} matched movies.", flush=True)
        for nodes in pool.map(detail_batch, batches(listings, 20)):
            for node in nodes:
                imdb = (node["content"]["externalIds"] or {}).get("imdbId")
                record = remaining.get(imdb)
                old = saved.get(node["id"], {})
                if (not record and old and imdb == old.get("imdbId")
                        and node["content"]["fullPath"] == old.get("path")):
                    record = {**old["rtScorecard"], "rtPath": old["rtPath"]}
                if record:
                    item = movie(node, record)
                    if item:
                        catalog[item["id"]] = item


def save(catalog, snapshot=None):
    if not catalog:
        raise ValueError("The source returned no eligible movies.")
    if not snapshot and not any((m.get("audience") or 0) > 80 for m in catalog.values()):
        raise ValueError("No verified audience scores with U.S. offers were found.")
    now = datetime.now(timezone.utc).isoformat()
    data = {**(snapshot or {}), "updated": now, "region": "US",
            "source": "JustWatch", "audienceSource": "Rotten Tomatoes", "services": list(SERVICES),
            "stores": list(STORES.values()), "movies": sorted(catalog.values(), key=lambda m: -m["popularity"])}
    data["offersUpdated"] = (snapshot.get("offersUpdated") or snapshot["updated"]) if snapshot else now
    # A complete snapshot replaces the previous one in one atomic step.
    target = ROOT / "data" / "catalog.js"
    with tempfile.NamedTemporaryFile("w", dir=target.parent, delete=False, encoding="utf-8") as out:
        out.write("window.GOODREEL_CATALOG=")
        json.dump(data, out, separators=(",", ":"), ensure_ascii=False)
        out.write(";\n")
    os.replace(out.name, target)
    print(f"Saved {len(catalog):,} movies to {target.name}", flush=True)


def refresh(scores_only, scorecard_limit, discovery_year=None):
    catalog = {}
    snapshot = previous_snapshot()
    previous = snapshot.get("movies", [])
    id_map = identities()
    discovery_limit = 0 if scores_only else scorecard_limit // 4
    if scores_only:
        if not previous:
            raise ValueError("A catalog is required for a scores-only refresh.")
        catalog = {m["id"]: dict(m) for m in previous}
        archives = {}, {}
    else:
        with ThreadPoolExecutor(max_workers=1) as pool:
            audience = pool.submit(rated_movies, id_map)
            collect((81, 100), catalog)
            add_audience(catalog, audience.result(), previous)
        if discovery_year is None:
            # Revisit each of the twelve most recent release years every twelve weeks.
            now = datetime.now(timezone.utc).date()
            discovery_year = now.year - ((now.toordinal() // 7) % 12)
        archives = load_archives()
    apply_archives(catalog, previous, *archives)
    try:
        notice = add_review_counts(catalog, id_map, previous, scorecard_limit - discovery_limit, raise_on_pause=True)
    except ScorecardsPaused as error:
        notice = str(error)
    else:
        if not scores_only:
            add_year_discoveries(catalog, year_listings(discovery_year), id_map, previous, discovery_limit)
    apply_archives(catalog, previous, *archives)
    if not scores_only or list(catalog.values()) != previous:
        save(catalog, snapshot if scores_only else None)
    print(notice, flush=True)
    both = [m for m in catalog.values() if min(m.get("score") or 0, m.get("audience") or 0) > 80]
    gaps = sum(missing_qualifying_count(m) for m in both)
    summary = f"Both meters over 80%: {len(both):,} movies, {gaps:,} missing at least one review count."
    print(summary, flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            print(summary, file=out)


def main(scores_only=False, scorecard_limit=DEFAULT_LIMIT, discovery_year=None):
    # The launcher and command line can refresh the same snapshot.
    with (ROOT / "data" / ".refresh.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("A Goodreels refresh is already running.")
        refresh(scores_only, scorecard_limit, discovery_year)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scores-only", action="store_true", help="Keep the catalog and US offers, and refresh RT scorecards.")
    parser.add_argument("--scorecard-limit", type=int, default=DEFAULT_LIMIT, metavar="N",
                        help="Maximum film-page requests this pass (default %(default)s).")
    parser.add_argument("--discovery-year", type=int, metavar="YYYY",
                        help="Check this original release year for additional offered movies regardless of JustWatch score.")
    args = parser.parse_args()
    if args.discovery_year is not None and (args.scores_only or not 1870 <= args.discovery_year <= datetime.now(timezone.utc).year):
        parser.error("--discovery-year requires a full refresh and a release year from 1870 through the current year")
    if args.scorecard_limit < 0:
        parser.error("--scorecard-limit must be zero or greater")
    try:
        main(args.scores_only, args.scorecard_limit, args.discovery_year)
    except HTTPError as error:
        sys.exit(f"Refresh failed for {error.url}: {error}. Your previous catalog is still available.")
    except (ValueError, OSError, KeyError, TypeError) as error:
        sys.exit(f"Refresh failed. Your previous catalog is still available. {error}")
