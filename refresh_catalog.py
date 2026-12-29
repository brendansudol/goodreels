"""Refresh the Goodreels U.S. catalog from JustWatch. Requires Python 3.8+."""
import argparse
import fcntl
import json
import os
import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from urllib.error import HTTPError, URLError
from audience_catalog import (MIN_SCORE, JustWatchPaused, has_qualifying_score, identities,
                              justwatch_session, rated_movies, read_json)
from audit_store_products import lookup_products
from review_counts import (DEFAULT_LIMIT, ScorecardBudget, ScorecardsPaused, add_review_counts, applies_to_products, apply_edition_details,
                           apply_scorecard, confirmed, default_streaming_movie, film_paths, missing_qualifying_count, offer_product,
                           rejected_paths, reviewed_films, reviewed_matches, reviewed_rejection, verified_prior)
from offer_inventory import (inventory_batches, reconciled_year_groups, year_range_counts,
                             offer_checkpoint, load_stage, save_stage, stored_year_groups,
                             undated_listings, source_totals, IncompleteInventory)
from rt_search import MovieSearch
from discovery import screen_offers
from count_archive import apply_archives, load_archives
from catalog_audit import CatalogAudit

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
EXCLUDED_PAID_PRODUCTS = {
    # The Little Prince links to Pierre-Alain Chartier's The Planet of the Bubble Gob.
    ("tm143992", "tt1754656"): {"tvs.sbd.9001:1071017681"},
    # Nosferatu links to Paul Leni's Waxworks with a contemporary score.
    ("tm85393", "tt0013442"): {"tvs.sbd.9001:1612693060"},
    # Kihachi Okamoto's Kill! links to Keiichi Ozawa's Outlaw: Kill!
    ("tm16341", "tt0063186"): {"tvs.sbd.9001:1323070574"},
    # Marc Craste's short links to a feature documentary about prairie dogs.
    ("tm33538", "tt1369604"): {"tvs.sbd.9001:963807341"},
    # The police drama Chasing Gold links to a paddleboarding documentary.
    ("tm198216", "tt2947064"): {"tvs.sbd.9001:1145540311"},
}
# A replacement applies only while the listing still supplies the wrong SKU.
# Apple must currently offer the feature in the requested transaction mode.
APPLE_PRODUCT_REPLACEMENTS = {
    ("tm90940", "tt0430082"): {
        "tvs.sbd.9001:1378843798": ("815936928", "feng-shui/umc.cmc.5hyc2d746y6zjbx022k3yf3q1"),
    },
    ("tm221118", "tt4542660"): {
        "tvs.sbd.9001:1551871799": ("1560218472", "we-are-blood/umc.cmc.2ubuv53e8x3ed2l4za6mxjskd"),
        "tvs.sbd.9001:1846493004": ("1849759567", "we-are-blood/umc.cmc.2ubuv53e8x3ed2l4za6mxjskd"),
    },
}
SUBSCRIPTION_CORRECTIONS = {
    # The old West Wing reunion watch URL returns a missing-video page on HBO Max.
    ("tm945198", "tt13180026"): {
        "HBO Max": ("hbo-video:df4189af-9cda-4bd0-baa3-df846a17f670",
                    "https://play.hbomax.com/movie/4e90c6e5-bbc0-4508-8ff7-b43d15e5b39c"),
    },
    ("tm1393336", "tt29355505"): {
        # JustWatch links the Spanish-language edition. Disney's movie page links the U.S. general release.
        "Disney+": ("disney:4a68b063-099b-452f-b428-b9b42be79b35",
                    "https://www.disneyplus.com/browse/entity-c99203fc-eeff-4531-a35e-1f558bedce4f"),
    },
}
PACKAGES = SUBSCRIPTIONS + list(STORES)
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


def fetch_page(score_range=(MIN_SCORE, 100), packages=None, after="", size=100, genre_filter=None):
    filters = {"packages": packages or PACKAGES, "monetizationTypes": ["FLATRATE", "RENT", "BUY"], "objectTypes": ["MOVIE"]}
    if score_range is not None:
        filters["tomatoMeter"] = {"min": score_range[0], "max": score_range[1]}
    if genre_filter:
        filters.update(genre_filter)
    # Popularity can reorder equal-ranked films between pages. The offer census
    # verifies distinct IDs and uses stable alphabetical pagination.
    query = QUERY.replace("sortBy: POPULAR", "sortBy: ALPHABETICAL") if score_range is None else QUERY
    return graphql(query, {"filter": filters, "first": size, "after": after, **OFFER_VARIABLES})["popularTitles"]


@lru_cache(maxsize=32)
def apple_prices(product):
    try:
        record = lookup_products([product]).get(product, {})
    except (URLError, TimeoutError, ValueError) as error:
        print(f"Apple product {product} could not be verified: {error}", file=sys.stderr)
        return {}
    if record.get("kind") != "feature-movie" or record.get("currency") != "USD":
        return {}
    result = {}
    for mode, fields in (("rent", ("trackRentalPrice", "trackHdRentalPrice")),
                         ("buy", ("trackPrice", "trackHdPrice"))):
        prices = [record[k] for k in fields if isinstance(record.get(k), (int, float)) and record[k] > 0]
        if prices:
            result[mode] = min(prices)
    return result


def store_offers(offers, excluded_products=(), replacements=None):
    """Keep one offer per store and transaction type, using the lowest listed USD price."""
    result = {}
    for offer in offers:
        name = STORES.get(offer["package"]["shortName"])
        kind = offer["monetizationType"].lower()
        url = offer["standardWebURL"] or ""
        if not name or kind not in ("rent", "buy") or not url.startswith("https://"):
            continue
        product = offer_product(url) if excluded_products or replacements else None
        if product in excluded_products:
            continue
        price = offer["retailPriceValue"] if offer["currency"] == "USD" else None
        if replacements and product in replacements:
            sku, path = replacements[product]
            price = apple_prices(sku).get(kind)
            if price is None:
                continue
            url = f"https://tv.apple.com/us/movie/{path}?playableId=tvs.sbd.9001%3A{sku}"
        if not isinstance(price, (float, int)) or price <= 0:
            price = None
        store = result.setdefault(name, {})
        current = store.get(kind)
        if current is None or (price is not None and (current["price"] is None or price < current["price"])):
            store[kind] = {"url": url, "price": price}
    return result


def corrected_listing(node, rule):
    """Build a single edition from a mixed listing, using only reviewed U.S. products."""
    content = node["content"]
    source = rule["sourceListing"]
    imdb = (content["externalIds"] or {}).get("imdbId")
    if (content["fullPath"] != rule["listingPath"] or content["originalReleaseYear"] != rule["listingYear"]
            or imdb not in (source["imdbId"], rule["imdbId"])
            or content["title"] not in (source["title"], rule["listingTitle"])
            or content["runtime"] not in (source["minutes"], rule["listingMinutes"])):
        return None
    products = {rule["offerProduct"], *rule.get("alternativeOfferProducts", [])}
    paid = [o for o in node["paid"] if offer_product(o["standardWebURL"] or "") in products]
    if not paid:
        return None
    # The original meter, credits and alternate title can belong to the other film.
    content = {**content, "externalIds": {"imdbId": rule["imdbId"]},
               "title": rule["listingTitle"], "originalTitle": rule["listingTitle"],
               "runtime": rule["listingMinutes"], "ageCertification": rule["listingRating"],
               "credits": [{"name": d} for d in rule["listingDirectors"]],
               "scoring": {**content["scoring"], "tomatoMeter": None}}
    return {**node, "content": content, "offers": [], "paid": paid}


def movie(node, audience=None, *, allow_unrated=False):
    rule = reviewed_films().get(node["id"])
    if rule and "sourceListing" in rule:
        node = corrected_listing(node, rule)
        if not node:
            return None
        if audience and audience.get("rtPath") != rule["rtPath"]:
            audience = None
    content = node["content"]
    imdb_id = (content["externalIds"] or {}).get("imdbId")
    rejection = reviewed_rejection(node["id"], imdb_id, content["fullPath"])
    if rejection.get("onlyProducts") and not applies_to_products(
            rejection, (o["standardWebURL"] or "" for o in node["offers"] + node["paid"])):
        rejection = {}
    if audience and audience.get("rtPath") in rejection.get("rtPaths", ()):
        audience = None
    score = content["scoring"]["tomatoMeter"]
    if rejection.get("ignoreListingScore"):
        score = None
    score = score if isinstance(score, int) and 0 <= score <= 100 else None
    from_browse = score is None and audience is not None and audience.get("score") is not None
    if from_browse:
        score = audience.get("score")
    rt = audience or {}
    if not allow_unrated and max(score or 0, rt.get("score") or 0, rt.get("audience") or 0) < MIN_SCORE:
        return None
    urls = {o["package"]["shortName"]: o["standardWebURL"] for o in node["offers"]}
    streams = {}
    for name, codes in SERVICES.items():
        for code in codes:
            url = urls.get(code) or ""
            if url.startswith("https://") and (not rejection.get("excludedProducts")
                                               or offer_product(url) not in rejection["excludedProducts"]):
                streams[name] = url
                break
    for name, (source_product, url) in SUBSCRIPTION_CORRECTIONS.get((node["id"], imdb_id), {}).items():
        if offer_product(streams.get(name, "")) == source_product:
            streams[name] = url
    excluded = EXCLUDED_PAID_PRODUCTS.get((node["id"], imdb_id), ())
    if rejection.get("excludedProducts"):
        excluded = set(excluded).union(rejection["excludedProducts"])
    paid = store_offers(node["paid"], excluded, APPLE_PRODUCT_REPLACEMENTS.get((node["id"], imdb_id)))
    if not (streams or paid):
        return None
    genre_names = {"Science-Fiction": "Sci-Fi", "Kids & Family": "Family"}
    genres = [g["translation"] for g in content["genres"] if g["translation"]]
    title = content["title"] or content["originalTitle"]
    if not title:
        slug = content["fullPath"].rsplit("/", 1)[-1]
        title = re.sub(r"-\d{4}$", "", slug).replace("-", " ").title() or "Untitled movie"
    item = {
        "id": node["id"], "imdbId": imdb_id, "title": title, "year": content["originalReleaseYear"] or None,
        "score": score, "audience": rt.get("audience"),
        "rtPath": audience["rtPath"] if audience else None, "minutes": content["runtime"], "rating": content["ageCertification"],
        "genres": [genre_names.get(g, g) for g in genres], "services": streams, "stores": paid,
        "description": content["shortDescription"] or "", "poster": content["posterUrl"],
        "backdrop": next((b["backdropUrl"] for b in content["backdrops"] if b["backdropUrl"]), None),
        "path": content["fullPath"], "popularity": content["scoring"]["tmdbPopularity"] or 0,
    }
    if content.get("originalTitle") and content["originalTitle"] != title:
        item["originalTitle"] = content["originalTitle"]
    item["directors"] = [c["name"] for c in content.get("credits", []) if c.get("name")]
    if audience:
        apply_browse(item, audience)
        if from_browse:
            item["criticFromBrowse"] = True
    return item


def verified_groups(checkpoint):
    """Replay only an inventory that passed both the dated and global checks."""
    completed = load_stage(checkpoint, "verified")
    if not completed:
        raise IncompleteInventory("No verified offer inventory")
    count = 0
    for nodes in stored_year_groups(checkpoint):
        count += len(nodes)
        yield nodes
    if count != completed["dated"]:
        raise IncompleteInventory("Saved listings do not match the verified dated total")
    yield from completed["tail"]


def discovery_groups(year=None, checkpoint=None):
    """Verify the complete union, including offered listings with unknown or future release years."""
    if year is not None:
        for _, _, nodes in inventory_batches(fetch_page, year, year, PACKAGES):
            yield nodes
        return
    if checkpoint is not None and load_stage(checkpoint, "verified"):
        yield from verified_groups(checkpoint)
        return
    coverage = previous_snapshot().get("coverage") or {}
    estimates = {int(y): stats["offered"] for y, stats in coverage.get("years", {}).items()}

    def current_detail(node_id):
        return next((node for node in detail_batch([node_id]) if node["id"] == node_id), None)

    def scan(lo, hi, attempt):
        def read_page(*args, **kwargs):
            # Moving the page boundary makes a repair independent of older
            # cached pages and catches equal-rank titles that straddled them.
            return fetch_page(*args, **kwargs, size=100 - attempt)
        return inventory_batches(read_page if attempt else fetch_page, lo, hi, PACKAGES,
                                 confirm_moved=current_detail, check_parents=False,
                                 estimates=None if attempt else estimates)

    seen = set()
    for nodes in reconciled_year_groups(scan, lambda scopes: year_range_counts(graphql, PACKAGES, scopes), checkpoint):
        seen.update(node["id"] for node in nodes)
        yield nodes
    totals_at_date_check = source_totals(graphql, PACKAGES)

    dated_details = {}

    def prior_undated_details(found):
        prior = set(coverage.get("undatedListingIds", [])) | set(coverage.get("detailOnlyDatedIds", []))
        for ids in batches(sorted(prior - seen - found), 15):
            for node in detail_batch(ids):
                if node["id"] not in ids or not movie(node, allow_unrated=True):
                    continue
                if node["content"]["originalReleaseYear"]:
                    # A listing can acquire a year before it appears in browse.
                    # It must never fill a hole in either source count.
                    dated_details[node["id"]] = {**node, "_detailOnly": True}
                else:
                    yield node

    detail_only = set()
    unknown = undated_listings(graphql, fetch_page, recover_missing=prior_undated_details, detail_only=detail_only)
    final_totals = source_totals(graphql, PACKAGES)
    observed = (len(seen) + len(unknown) - len(detail_only), len(seen))
    if seen.intersection(n["id"] for n in unknown) or observed not in (totals_at_date_check, final_totals):
        raise IncompleteInventory(f"All-year inventory returned {len(seen)} dated and "
                                  f"{len(unknown)} undated listings against source totals "
                                  f"{totals_at_date_check} and {final_totals}")
    if detail_only:
        print(f"Rechecked {len(detail_only)} additional current undated offers outside the complete browse index.", flush=True)
    tail = []
    if dated_details:
        print(f"Rechecked {len(dated_details)} additional current dated offers outside the complete browse index.", flush=True)
        tail.append(list(dated_details.values()))
    tail.append(unknown)
    if checkpoint is not None:
        save_stage(checkpoint, "verified", {"dated": len(seen), "tail": tail})
    yield from tail


def stage_offers(checkpoint, editions):
    """Seed the shelf only from a complete pass. The checkpoint retains the raw offers."""
    tracked = {i for i, r in reviewed_films().items() if r.get("editionOf")}
    for attempt in range(2):
        catalog = {}
        editions.clear()
        try:
            for nodes in discovery_groups(checkpoint=checkpoint):
                for node in nodes:
                    if node["id"] in tracked:
                        listing = movie(node, allow_unrated=True)
                        if listing:
                            editions[node["id"]] = listing
                    item = movie(node)
                    if item:
                        catalog[item["id"]] = item
        except IncompleteInventory as error:
            if attempt:
                raise
            print(f"{error}. Rechecking the inventory.", flush=True)
        else:
            return catalog


def combine_reviewed_editions(catalog, previous, editions):
    """Keep live offers for a separately listed cut on the film's shared RT scorecard."""
    saved = {m["id"]: m for m in previous}
    for alias, rule in reviewed_matches(editions.values()).items():
        parent = rule.get("editionOf")
        if not parent:
            continue
        listing = editions[alias]
        main = catalog.get(parent, {})
        path = rule["rtPath"]
        sources = (main, catalog.get(alias, {}), saved.get(parent, {}), saved.get(alias, {}))
        cards = [m["rtScorecard"] for m in sources if m.get("rtPath") == path and m.get("rtScorecard")
                 and confirmed(listing, path, m["rtScorecard"], None, {}, rule)]
        if not cards:
            continue
        card = max(cards, key=lambda c: c.get("checked", ""))
        rejections = (m.get("rtRejectedPage", {}) for m in (main, catalog.get(alias, {})))
        if any(r.get("path") == path and r.get("checked", "") >= card.get("checked", "") for r in rejections):
            continue
        if main.get("rtPath") != path or not main.get("rtScorecard"):
            # The reissue may be the only offered version this week.
            if has_qualifying_score(card):
                listing["rtPath"] = path
                apply_scorecard(listing, card)
                apply_edition_details(listing, rule)
                for field in ("year", "minutes"):
                    if field in rule:
                        listing[field] = rule[field]
                catalog[alias] = listing
            continue
        if card.get("checked", "") > main["rtScorecard"].get("checked", ""):
            apply_scorecard(main, card)
        products = rule["productLabels"]
        for store, transactions in listing["stores"].items():
            for mode, offer in transactions.items():
                if offer_product(offer["url"]) not in products:
                    continue
                options = main["stores"].setdefault(store, {})
                old = options.get(mode)
                cheaper = (old is not None and offer["price"] is not None
                           and (old["price"] is None or offer["price"] < old["price"]))
                if old is None or cheaper:
                    options[mode] = offer
        parent_rule = reviewed_matches([main]).get(parent)
        if parent_rule:
            apply_edition_details(main, parent_rule)
        catalog.pop(alias, None)


def verify_retention(groups, catalog, previous, id_map):
    """Refuse a snapshot that silently drops a still-offered, verified high-scoring film."""
    missing = {}
    for old in previous:
        card = old.get("rtScorecard", {})
        current = catalog.get(old["id"], {})
        if (not old.get("rtPath") or not card.get("title") or current.get("rtScorecard", {}).get("title")
                or not has_qualifying_score(card)):
            continue
        rejection = current.get("rtRejectedPage", {})
        if rejection.get("path") == old["rtPath"] and rejection.get("checked", "") >= card.get("checked", ""):
            continue
        missing[old["id"]] = old
    if not missing:
        return
    offered = []
    for nodes in groups:
        for node in nodes:
            if node["id"] in missing:
                item = movie(node, allow_unrated=True)
                if item:
                    offered.append(item)
    mapped = film_paths(offered, id_map)
    fixes = reviewed_matches(offered)
    losses = [item["title"] for item in offered
              if verified_prior(item, missing[item["id"]], mapped.get(item["id"]), id_map, fixes.get(item["id"]))]
    if losses:
        raise ValueError(f"{len(losses)} still-offered movies lost their verified scorecards: "
                         + ", ".join(losses[:12]))


def verify_discoveries(catalog, candidates, paths, hints, id_map, previous, limit, cache_path=None, path_index=None,
                       budget=None):
    notice = add_review_counts(candidates, id_map, previous, limit, cache_path=cache_path, path_index=path_index,
                               nominated_paths=paths, hints=hints, budget=budget)
    added = 0
    for item in candidates.values():
        card = item.get("rtScorecard")
        if card and (item["id"] in catalog or has_qualifying_score(card)):
            added += item["id"] not in catalog
            catalog[item["id"]] = item
    print(f"{notice} Added {added:,} scorecard-confirmed movies from the offer census.", flush=True)


def discover_offered(groups, catalog, id_map, previous, limit, year=None, audit=None, budget=None):
    current = datetime.now(timezone.utc)
    undated_ids = set()
    dated_details = set()

    def observed_groups():
        for nodes in groups:
            if year is not None:
                nodes = [node for node in nodes if node["content"]["originalReleaseYear"] == year]
                if not nodes:
                    continue
            undated_ids.update(node["id"] for node in nodes if not node["content"]["originalReleaseYear"])
            dated_details.update(node["id"] for node in nodes if node.get("_detailOnly"))
            yield nodes

    search = MovieSearch()
    candidates, paths, hints, coverage = screen_offers(
        observed_groups(), search, catalog, previous, id_map, movie, reviewed_matches,
        year or 1870, year or current.year + 1, ROOT / "data" / ".rt-title-search.sqlite3", audit=audit)
    print(f"Rotten Tomatoes title searches: {search.cached_titles:,} cached, {search.queried_titles:,} requested.", flush=True)
    verify_discoveries(catalog, candidates, paths, hints, id_map, previous, limit, budget=budget)
    if audit:
        audit.candidates, audit.paths = candidates, paths
    for i, path in paths.items():
        row = candidates[i]
        if hints.get(path) == 0 and not row.get("rtScorecard"):
            coverage[row.get("year") or 0]["pendingBoth"] += 1
    result = {"checked": current.date().isoformat(), "scope": year or "all", "years": coverage}
    if year is None:
        result["undatedListingIds"] = sorted(undated_ids)
        if dated_details:
            result["detailOnlyDatedIds"] = sorted(dated_details)
    return result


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
    if record["rtPath"] in rejected_paths(item):
        return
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


def add_audience(catalog, ratings, previous=None, groups=(), id_map=None):
    if previous is None:
        previous = previous_movies()
    remaining = {imdb: r for imdb, r in ratings.items() if has_qualifying_score(r)}
    for item in catalog.values():
        imdb = item["imdbId"]
        if imdb in ratings:
            apply_browse(item, ratings[imdb])
            remaining.pop(imdb, None)
    # Keep only this scan's relevant nodes. Existing matches stay bound to
    # their listing ID. A new match needs an unambiguous IMDb ID.
    saved = {m["id"]: m for m in previous if m["id"] not in catalog and m.get("rtPath")
             and has_qualifying_score(m.get("rtScorecard", {}))}
    known_ids = {m["imdbId"]: m["id"] for m in previous if m.get("imdbId") in remaining}
    wanted = set(known_ids.values()) | set(saved)
    scanned, by_imdb = {}, {}

    def listing_imdb(node):
        rule = reviewed_films().get(node["id"])
        if rule and "sourceListing" in rule:
            node = corrected_listing(node, rule)
            if not node:
                return None
        return (node["content"]["externalIds"] or {}).get("imdbId")

    for nodes in groups:
        for node in nodes:
            key = node["id"]
            imdb = listing_imdb(node)
            if key in wanted or imdb in remaining:
                scanned[key] = node
            if imdb in remaining:
                by_imdb[imdb] = key if imdb not in by_imdb else None
    for imdb, key in by_imdb.items():
        if key and imdb not in known_ids and movie(scanned[key], allow_unrated=True):
            known_ids[imdb] = key
    titles = sorted({r["title"] for imdb, r in remaining.items() if imdb not in known_ids})
    print(f"Checking U.S. availability for {len(remaining):,} more RT-rated movies.", flush=True)
    # All batches use the same JustWatch quota. Finish each one before starting
    # the next so a prolonged rate limit stops the queue immediately.
    for group in batches(titles, 12):
        for node_id, imdb in search_batch(group):
            if imdb in remaining:
                known_ids.setdefault(imdb, node_id)
    listings = set(known_ids.values()) | set(saved)

    def include(node):
        imdb = listing_imdb(node)
        record = remaining.get(imdb)
        old = saved.get(node["id"], {})
        if not record and old and node["content"]["fullPath"] == old.get("path"):
            if imdb != old.get("imdbId"):
                current = movie(node, allow_unrated=True)
                if not current or not verified_prior(
                        current, old, film_paths([current], id_map or {}).get(node["id"]),
                        id_map or {}, reviewed_matches([current]).get(node["id"])):
                    return False
            record = {**old["rtScorecard"], "rtPath": old["rtPath"]}
        if record:
            item = movie(node, record)
            if item:
                catalog[item["id"]] = item
                return True
        return False

    missing = []
    for key in sorted(listings):
        if key not in scanned or not include(scanned[key]):
            missing.append(key)
    print(f"Reused {len(listings) - len(missing):,} current listings. Requesting details for {len(missing):,}.", flush=True)
    for group in batches(missing, 20):
        for node in detail_batch(group):
            if node["id"] in group:
                include(node)


def save(catalog, snapshot=None, coverage=None, offers_updated=None):
    if not catalog:
        raise ValueError("The source returned no eligible movies.")
    if not snapshot and not any((m.get("audience") or 0) >= MIN_SCORE for m in catalog.values()):
        raise ValueError("No verified audience scores with U.S. offers were found.")
    now = datetime.now(timezone.utc).isoformat()
    data = {**(snapshot or {}), "updated": now, "region": "US",
            "source": "JustWatch", "audienceSource": "Rotten Tomatoes", "services": list(SERVICES),
            "stores": list(STORES.values()), "movies": sorted(catalog.values(), key=lambda m: -m["popularity"])}
    data["offersUpdated"] = (snapshot.get("offersUpdated") or snapshot["updated"]) if snapshot else (offers_updated or now)
    if coverage is not None:
        data["coverage"] = coverage
    # A complete snapshot replaces the previous one in one atomic step.
    target = ROOT / "data" / "catalog.js"
    with tempfile.NamedTemporaryFile("w", dir=target.parent, delete=False, encoding="utf-8") as out:
        out.write("window.GOODREEL_CATALOG=")
        json.dump(data, out, separators=(",", ":"), ensure_ascii=False)
        out.write(";\n")
    os.replace(out.name, target)
    print(f"Saved {len(catalog):,} movies to {target.name}", flush=True)


def default_shelf_status(movie, minimum):
    if not movie or not (movie.get("services") or movie.get("stores")):
        return "No supported offer"
    scores = [movie.get("score"), movie.get("audience")]
    if None in scores:
        return "Missing score"
    if min(scores) < minimum:
        return "Score below cutoff"
    card, archive = movie.get("rtScorecard", {}), movie.get("archivedCounts", {})
    for field, meter, threshold in (("criticReviews", "score", 40), ("audienceCountMin", "audience", 50)):
        count = card.get(field)
        if count is None:
            count = archive.get(meter, {}).get("count")
        if count is None:
            return "Missing review count"
        if count < threshold:
            return "Review count below minimum"
    return "Eligible"


def scorecard_freshness(movies, today):
    """Measure detailed page checks separately from the weekly offers and search indexes."""
    dates = [m.get("rtScorecard", {}).get("checked") for m in movies if default_streaming_movie(m)]
    cutoff = (today - timedelta(days=28)).isoformat()
    recent = sum(1 for checked in dates if checked and checked > cutoff)
    missing = sum(not checked for checked in dates)
    return (f"Default streaming view · {len(dates):,} movies · detailed RT scorecards · "
            f"{recent:,} checked in the last 28 days · {len(dates) - recent - missing:,} checked earlier · "
            f"{missing:,} without a check date.")


def report_shelf_changes(previous, catalog, out):
    from collections import Counter
    for minimum in (MIN_SCORE, 90):
        old = {m["id"] for m in previous if default_shelf_status(m, minimum) == "Eligible"}
        new = {i for i, m in catalog.items() if default_shelf_status(m, minimum) == "Eligible"}
        reasons = Counter(default_shelf_status(catalog.get(i), minimum) for i in old - new)
        print(f"Both meters · {minimum}% and up with 40+ critics and 50+ audience ratings — "
              f"{len(old):,} → {len(new):,} ({len(new - old):,} added, {len(old - new):,} removed).", file=out)
        for reason, n in sorted(reasons.items()):
            print(f"- {reason}: {n:,}", file=out)
        print(file=out)


def prepare_offers(checkpoint, id_map, previous):
    matched = load_stage(checkpoint, "matched")
    if matched:
        print(f"Resuming verified U.S. offers from {matched['checked']}.", flush=True)
        return matched
    editions = {}
    ratings = load_stage(checkpoint, "ratings")
    if ratings and all(id_map.get(row["rtPath"]) == imdb for imdb, row in ratings.items()):
        print(f"Reusing {len(ratings):,} Rotten Tomatoes matches from this scan.", flush=True)
        catalog = stage_offers(checkpoint, editions)
    else:
        with ThreadPoolExecutor(max_workers=1) as pool:
            audience = pool.submit(rated_movies, id_map)
            try:
                catalog = stage_offers(checkpoint, editions)
            finally:
                # Keep a completed ratings scan even when JustWatch pauses. Only
                # the main thread writes SQLite, and a pause must still propagate.
                if audience.exception() is None:
                    save_stage(checkpoint, "ratings", audience.result())
            ratings = audience.result()
    add_audience(catalog, ratings, previous, verified_groups(checkpoint), id_map)
    matched = {"catalog": catalog, "editions": editions, "checked": datetime.now(timezone.utc).isoformat()}
    save_stage(checkpoint, "matched", matched)
    return matched


def check_availability(checkpoint, id_map, previous, budget_minutes):
    with justwatch_session(load_stage(checkpoint, "pacing"), budget_minutes) as pace:
        try:
            return prepare_offers(checkpoint, id_map, previous)
        finally:
            save_stage(checkpoint, "pacing", pace.snapshot())
            summary = (f"JustWatch in this job — {pace.requests:,} requests, {pace.throttles:,} HTTP 429s, "
                       f"{pace.backoff / 60:.1f} minutes in backoff, final spacing {pace.interval}s.")
            print(summary, flush=True)
            if os.environ.get("GITHUB_STEP_SUMMARY"):
                with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
                    print(summary, file=out)
                    print(file=out)


def refresh(scores_only, scorecard_limit, discovery_year=None, prepare_only=False, offer_budget_minutes=None,
            overdue_reserve=0):
    if not 0 <= overdue_reserve <= scorecard_limit or (overdue_reserve and (scores_only or prepare_only)):
        raise ValueError("The overdue reserve requires a full refresh and must fit within the scorecard limit.")
    catalog = {}
    snapshot = previous_snapshot()
    previous = snapshot.get("movies", [])
    id_map = identities()
    coverage = snapshot.get("coverage")
    offers_updated = None
    audit = None
    audit_output = os.environ.get("GOODREELS_AUDIT")
    if scores_only:
        if not previous:
            raise ValueError("A catalog is required for a scores-only refresh.")
        catalog = {m["id"]: dict(m) for m in previous}
        archives = {}, {}
        notice = add_review_counts(catalog, id_map, previous, scorecard_limit)
    else:
        scope = [snapshot.get("updated"), PACKAGES, OFFER_VARIABLES, QUERY]
        with offer_checkpoint(ROOT / "data" / ".refresh-offers.sqlite3", scope) as checkpoint:
            matched = check_availability(checkpoint, id_map, previous, offer_budget_minutes)
            if prepare_only:
                return
            catalog, editions, offers_updated = matched["catalog"], matched["editions"], matched["checked"]
            archives = load_archives()
            apply_archives(catalog, previous, *archives)
            budget = ScorecardBudget(scorecard_limit, overdue_reserve)
            try:
                notice = add_review_counts(catalog, id_map, previous, budget.upkeep_limit,
                                           raise_on_pause=True, overdue_reserve=overdue_reserve, budget=budget)
            except ScorecardsPaused as error:
                raise ValueError(f"{error} The previous snapshot stays live.") from error
            if audit_output and discovery_year is None:
                audit = CatalogAudit(previous, ROOT / "data" / ".rt-scorecards.sqlite3")
            result = discover_offered(verified_groups(checkpoint), catalog, id_map, previous,
                                      budget.discovery_limit, discovery_year, audit, budget)
            notice += " " + budget.summary()
            try:
                verify_retention(verified_groups(checkpoint), catalog, previous, id_map)
            except ValueError:
                if audit:
                    audit.write(audit.report(catalog), audit_output, os.environ.get("GITHUB_STEP_SUMMARY"),
                                complete=False)
                raise
            combine_reviewed_editions(catalog, previous, editions)
            if discovery_year is None or not coverage:
                coverage = result
    apply_archives(catalog, previous, *archives)
    if audit:
        audit.write(audit.report(catalog), audit_output, os.environ.get("GITHUB_STEP_SUMMARY"))
    if not scores_only or list(catalog.values()) != previous:
        save(catalog, snapshot if scores_only else None, coverage, offers_updated)
    print(notice, flush=True)
    both = [m for m in catalog.values() if min(m.get("score") or 0, m.get("audience") or 0) >= MIN_SCORE]
    gaps = sum(missing_qualifying_count(m) for m in both)
    summary = f"Both meters · {MIN_SCORE}% and up — {len(both):,} movies, {gaps:,} missing at least one review count."
    if coverage:
        years = coverage["years"].values()
        summary += (f" Last offer census ({coverage['checked']}): {sum(y['offered'] for y in years):,} offered, "
                    f"{sum(y.get('pendingBoth', 0) for y in years):,} potential two-meter matches await verification.")
    print(summary, flush=True)
    freshness = scorecard_freshness(catalog.values(), datetime.now(timezone.utc).date())
    print(freshness, flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            if overdue_reserve:
                print(notice, file=out)
                print(file=out)
            print(summary, file=out)
            print(file=out)
            print(freshness, file=out)
            print(file=out)
            report_shelf_changes(previous, catalog, out)


def main(scores_only=False, scorecard_limit=DEFAULT_LIMIT, discovery_year=None, prepare_only=False,
         offer_budget_minutes=None, overdue_reserve=0):
    # The launcher and command line can refresh the same snapshot.
    with (ROOT / "data" / ".refresh.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("A Goodreels refresh is already running.")
        refresh(scores_only, scorecard_limit, discovery_year, prepare_only, offer_budget_minutes, overdue_reserve)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scores-only", action="store_true", help="Keep the catalog and US offers, and refresh RT scorecards.")
    parser.add_argument("--prepare-offers", action="store_true", help="Checkpoint verified availability without publishing.")
    parser.add_argument("--offer-budget-minutes", type=int, metavar="N",
                        help="Checkpoint and exit 75 before a JustWatch request would start past this budget.")
    parser.add_argument("--scorecard-limit", type=int, default=DEFAULT_LIMIT, metavar="N",
                        help="Maximum film-page requests this pass (default %(default)s).")
    parser.add_argument("--overdue-reserve", type=int, default=0, metavar="N",
                        help="Give overdue verified pages first use of N requests, then share unused slots with discovery.")
    parser.add_argument("--discovery-year", type=int, metavar="YYYY",
                        help="Check this original release year for additional offered movies regardless of JustWatch score.")
    args = parser.parse_args()
    if args.prepare_offers and (args.scores_only or args.discovery_year is not None):
        parser.error("--prepare-offers requires a full availability scan")
    if args.offer_budget_minutes is not None and (args.scores_only or args.offer_budget_minutes < 1):
        parser.error("--offer-budget-minutes requires a positive budget and a full availability scan")
    if args.discovery_year is not None and (args.scores_only or not 1870 <= args.discovery_year <= datetime.now(timezone.utc).year):
        parser.error("--discovery-year requires a full refresh and a release year from 1870 through the current year")
    if args.scorecard_limit < 0:
        parser.error("--scorecard-limit must be zero or greater")
    try:
        main(args.scores_only, args.scorecard_limit, args.discovery_year, args.prepare_offers,
             args.offer_budget_minutes, args.overdue_reserve)
    except JustWatchPaused as error:
        print(f"Availability paused. {error} Saved progress. The previous catalog stays live.", file=sys.stderr)
        sys.exit(75)
    except HTTPError as error:
        sys.exit(f"Refresh failed for {error.url}: {error}. Your previous catalog is still available.")
    except (ValueError, OSError, KeyError, TypeError) as error:
        sys.exit(f"Refresh failed. Your previous catalog is still available. {error}")
