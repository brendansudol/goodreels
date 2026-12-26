"""Enumerate US JustWatch movie offers independently of scores, checking the source totals."""
import gzip
import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone


class IncompleteInventory(ValueError):
    """A source page or a union of partitions omitted expected listings."""


def _nodes(fetch_page, first, filters, packages, window, allow_partial=False):
    expected = first["totalCount"]
    if expected > window:
        raise IncompleteInventory(f"{expected} listings exceed the {window}-listing page window")
    page, cursors, rows = first, set(), {}
    while True:
        for edge in page["edges"]:
            node = edge["node"]
            rows[node["id"]] = node
        info = page["pageInfo"]
        if not info["hasNextPage"]:
            break
        cursor = info["endCursor"]
        if not page["edges"] or not cursor or cursor in cursors:
            raise IncompleteInventory(f"JustWatch stopped advancing through {filters}")
        cursors.add(cursor)
        page = fetch_page(None, packages=packages, after=cursor, genre_filter=filters)
    if len(rows) != expected and not allow_partial:
        raise IncompleteInventory(f"JustWatch returned {len(rows)} distinct listings of {expected} for {filters}")
    return rows


def _single_year(fetch_page, year_scope, expected, packages, window, rows):
    # Read disjoint runtime ranges, then recover missing-runtime titles through
    # the provider/genre index if the union falls short of the unfiltered total.
    def include(filters, group):
        first = fetch_page(None, packages=group, genre_filter=filters)
        if first["totalCount"] <= window:
            found = _nodes(fetch_page, first, filters, group, window, allow_partial=True)
            rows.update(found)
            if len(found) == first["totalCount"]:
                return
            # Popularity can move a title between pages. Recover omitted IDs
            # using smaller source partitions, keeping every observed listing.
        if len(group) > 1:
            mid = len(group) // 2
            include(filters, group[:mid])
            include(filters, group[mid:])
        elif "excludeGenres" not in filters and "genres" not in filters:
            # Partition by membership. The final complement also covers movies
            # with no genre or a genre outside this list.
            genres = ["doc", "ani", "hrr", "act", "trl", "cmy", "drm"]
            for i, genre in enumerate(genres):
                split = {**filters, "genres": [genre]}
                if i:
                    split["excludeGenres"] = genres[:i]
                include(split, group)
            include({**filters, "excludeGenres": genres}, group)
        # Providers overlap. Even if one leaf exceeds the window, keep trying
        # the others, then verify the union against the original year count.

    cuts = (0, 61, 81, 90, 95, 100, 110, 120, 200)
    for i, lo in enumerate(cuts):
        duration = {"min": lo}
        if i + 1 < len(cuts):
            duration["max"] = cuts[i + 1] - 1
        include({**year_scope, "runtime": duration}, packages)
    if len(rows) < expected:
        for code in packages:
            include(year_scope, [code])
            if len(rows) >= expected:
                break
    if len(rows) != expected:
        # Availability can change while a large year is being enumerated.
        expected = fetch_page(None, packages=packages, genre_filter=year_scope)["totalCount"]
        if len(rows) != expected:
            raise IncompleteInventory(f"JustWatch returned {len(rows)} distinct listings of {expected} for {year_scope}")
    return rows


def _planned_ranges(lo, hi, window, estimates):
    """Skip oversized parent probes, never years. Each leaf still gets a live count."""
    if estimates and lo < hi and sum(n for y, n in estimates.items() if lo <= y <= hi) > window:
        middle = (lo + hi) // 2
        yield from _planned_ranges(lo, middle, window, estimates)
        yield from _planned_ranges(middle + 1, hi, window, estimates)
    else:
        yield lo, hi


def inventory_batches(fetch_page, first_year, last_year, packages=None, window=1800, confirm_moved=None,
                      check_parents=True, estimates=None):
    """Yield (first year, last year, list of full nodes) from verified release-year partitions.

    fetch_page has the refresh_catalog.fetch_page signature. Passing None as
    its first argument removes the score filter. Adjacent small years share a
    request. Batch bounds refer to the source search index. A full scan can
    pass confirm_moved(id) to validate a different current release year by detail.
    The staged weekly scan rechecks each leaf and the global total separately,
    so it can disable the intermediate parent counts when those caches disagree.
    """
    if first_year > last_year:
        raise ValueError("first_year must be no later than last_year")
    if packages is None:
        from refresh_catalog import PACKAGES
        packages = PACKAGES
    seen, verified_moves = {}, {}
    def resolve(node):
        if not confirm_moved:
            return None
        if node["id"] not in verified_moves:
            checked = confirm_moved(node["id"])
            if (not checked or checked["id"] != node["id"]
                    or (checked["content"]["originalReleaseYear"] or 0) <= 0):
                return None
            verified_moves[node["id"]] = checked
        return verified_moves[node["id"]]

    ranges = _planned_ranges(first_year, last_year, window, None if check_parents else estimates)
    for start, end in ranges:
        for lo, hi, nodes in _year_partitions(fetch_page, start, end, packages, window, resolve, check_parents):
            unique = []
            for node in nodes:
                if node["id"] in seen:
                    current = verified_moves.get(node["id"])
                    if current and seen[node["id"]] == current["content"]["originalReleaseYear"]:
                        continue
                    raise IncompleteInventory(f"JustWatch listing {node['id']} moved between year partitions")
                seen[node["id"]] = node["content"]["originalReleaseYear"]
                unique.append(node)
            yield lo, hi, unique


def _year_partitions(fetch_page, first_year, last_year, packages, window, resolve, check_parents):
    scope = {"releaseYear": {"min": first_year, "max": last_year}}
    first = fetch_page(None, packages=packages, genre_filter=scope)
    expected = first["totalCount"]
    if expected <= window:
        rows = _nodes(fetch_page, first, scope, packages, window, allow_partial=True)
    else:
        rows = {edge["node"]["id"]: edge["node"] for edge in first["edges"]}
    if len(rows) != expected and first_year == last_year:
        rows = _single_year(fetch_page, scope, expected, packages, window, rows)
    elif len(rows) != expected:
        # Splitting by calendar year includes movies without a published runtime.
        middle = (first_year + last_year) // 2
        returned_ids = set()
        for lo, hi in ((first_year, middle), (middle + 1, last_year)):
            for start, end, batch in _year_partitions(fetch_page, lo, hi, packages, window, resolve, check_parents):
                if check_parents:
                    returned_ids.update(n["id"] for n in batch)
                yield start, end, batch
        returned = len(returned_ids)
        if check_parents and returned != expected:
            expected = fetch_page(None, packages=packages, genre_filter=scope)["totalCount"]
            if returned != expected:
                raise IncompleteInventory(f"Year partition {first_year}–{last_year} returned {returned} of {expected}")
        return
    for node in rows.values():
        year = node["content"]["originalReleaseYear"]
        if year is None or not first_year <= year <= last_year:
            # The search index and movie metadata can refresh at different times.
            # A full-range scan may retain the movie under its current detail year.
            current = resolve(node)
            if current is None:
                raise IncompleteInventory(f"JustWatch returned {node['id']} with year {year} in {scope}")
            rows[node["id"]] = current
    yield first_year, last_year, list(rows.values())


def year_range_counts(graphql, packages, ranges):
    """Measure the disjoint source buckets in batches, with the same order as the final totals."""
    result = {}
    for start in range(0, len(ranges), 12):
        group = ranges[start:start + 12]
        args, fields, variables = [], [], {}
        for i, (lo, hi) in enumerate(group):
            key = f"f{i}"
            args.append(f"${key}:TitleFilter!")
            fields.append(f"{key}:popularTitles(country:US,sortBy:RELEASE_YEAR,filter:${key},first:1){{totalCount}}")
            variables[key] = {"packages": packages, "monetizationTypes": ["FLATRATE", "RENT", "BUY"],
                              "objectTypes": ["MOVIE"], "releaseYear": {"min": lo, "max": hi}}
        data = graphql("query(" + ",".join(args) + "){" + " ".join(fields) + "}", variables)
        result.update({scope: data[f"f{i}"]["totalCount"] for i, scope in enumerate(group)})
    return result


def _encode(value):
    return gzip.compress(json.dumps(value, separators=(",", ":")).encode(), compresslevel=1)


def load_stage(db, name):
    row = db.execute("SELECT body FROM stages WHERE name=?", (name,)).fetchone()
    return json.loads(gzip.decompress(row[0])) if row else None


def save_stage(db, name, value):
    with db:
        db.execute("INSERT OR REPLACE INTO stages VALUES (?,?)", (name, _encode(value)))


@contextmanager
def offer_checkpoint(path, scope):
    """Resume a recent attempt on the same input, never a prior week's availability."""
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS stages(name TEXT PRIMARY KEY, body BLOB)")
        db.execute("CREATE TABLE IF NOT EXISTS ranges(lo INTEGER PRIMARY KEY, hi INTEGER, n INTEGER, body BLOB)")
        now = datetime.now(timezone.utc)
        key = [1, scope, *now.isocalendar()[:2]]
        info = load_stage(db, "input")
        if (not info or info["key"] != key or
                not timedelta(0) <= now - datetime.fromisoformat(info["started"]) < timedelta(hours=6)):
            # A server-directed wait can outlive the inventory it applied to.
            pacing = load_stage(db, "pacing")
            with db:
                db.execute("DELETE FROM stages")
                db.execute("DELETE FROM ranges")
                save_stage(db, "input", {"key": key, "started": now.isoformat()})
                if pacing and pacing["retry_at"] > now.timestamp():
                    save_stage(db, "pacing", pacing)
        yield db


def stored_year_groups(db):
    """Decode one range at a time and reconcile listings that moved between ranges."""
    seen = {}
    for count, raw in db.execute("SELECT n,body FROM ranges ORDER BY lo"):
        nodes = json.loads(gzip.decompress(raw))
        if len(nodes) != count:
            raise IncompleteInventory("Incomplete saved year range")
        group = []
        for node in nodes:
            key, year = node["id"], node["content"]["originalReleaseYear"]
            if key in seen:
                if seen[key] != year:
                    raise IncompleteInventory(f"Conflicting current release years for {key}")
                continue
            seen[key] = year
            group.append(node)
        yield group


def reconciled_year_groups(scan, measure, checkpoint=None):
    """Resume complete ranges, then recheck every count and repair only changed ranges."""
    if checkpoint is None:
        with offer_checkpoint("", None) as db:
            yield from reconciled_year_groups(scan, measure, db)
        return

    def stage(scope, nodes):
        with checkpoint:
            checkpoint.execute("INSERT OR REPLACE INTO ranges VALUES (?,?,?,?)",
                               (*scope, len(nodes), _encode(nodes)))

    chunks = {(lo, hi): n for lo, hi, n in checkpoint.execute("SELECT lo,hi,n FROM ranges ORDER BY lo")}
    if chunks:
        print(f"Rechecking {len(chunks)} saved release-year ranges.", flush=True)
    first = max((hi for _, hi in chunks), default=0) + 1
    if first <= 9999:
        for lo, hi, nodes in scan(first, 9999, 0):
            stage((lo, hi), nodes)
            chunks[lo, hi] = len(nodes)
    for attempt in range(3):
        expected = measure(list(chunks))
        changed = [scope for scope, count in chunks.items() if count != expected[scope]]
        if not changed:
            break
        if attempt == 2:
            raise IncompleteInventory(f"Release-year source counts did not reconcile for {changed}")
        for lo, hi in changed:
            rows = {}
            for _, _, nodes in scan(lo, hi, attempt + 1):
                rows.update({n["id"]: n for n in nodes})
            stage((lo, hi), list(rows.values()))
            chunks[lo, hi] = len(rows)
    yield from stored_year_groups(checkpoint)


def _undated_counts(graphql, base, scopes, page_size=1):
    """Return total and dated counts for each scope, rechecking inconsistent pairs."""
    for start in range(0, len(scopes), 8):
        group = scopes[start:start + 8]
        declarations, fields, variables = [], [], {}
        for i, scope in enumerate(group):
            for kind, args in (("all", scope), ("dated", {**scope, "releaseYear": {"min": 1}})):
                key = kind + str(i)
                declarations.append(f"${key}:TitleFilter!")
                fields.append(f"{key}:popularTitles(country:US,sortBy:RELEASE_YEAR,filter:${key},first:{page_size}){{totalCount}}")
                variables[key] = {**base, **args}
        query = "query(" + ",".join(declarations) + "){" + " ".join(fields) + "}"
        data = graphql(query, variables)
        for i, scope in enumerate(group):
            total = data[f"all{i}"]["totalCount"]
            dated = data[f"dated{i}"]["totalCount"]
            if dated > total:
                if page_size == 1:
                    # Recheck only the conflicting pair with a different page
                    # boundary before restarting a complete all-years scan.
                    print(f"JustWatch reported {dated} dated listings of {total} for {scope}. Rechecking.", flush=True)
                    yield from _undated_counts(graphql, base, [scope], page_size=2)
                    continue
                if not scope:
                    raise IncompleteInventory(f"JustWatch reported {dated} dated listings of {total} overall")
            yield scope, total, dated


def source_totals(graphql, packages):
    """Reconcile all dated and yearless IDs against one ordering and response."""
    base = {"packages": packages, "monetizationTypes": ["FLATRATE", "RENT", "BUY"], "objectTypes": ["MOVIE"]}
    _, total, dated = next(_undated_counts(graphql, base, [{}]))
    return total, dated


def undated_listings(graphql, fetch_page, packages=None, window=1800, recover_missing=None, detail_only=None):
    """Read the offered movies that disappear when any positive release year is required.

    JustWatch has no null-year filter. Within each small result set, ordering by
    release year puts the undated titles at its end. Counts on paired unscored
    queries give the tail length. Check the resulting rows and the global union.
    """
    import base64
    from refresh_catalog import PACKAGES, QUERY, OFFER_VARIABLES
    packages = PACKAGES if packages is None else packages
    base = {"packages": packages, "monetizationTypes": ["FLATRATE", "RENT", "BUY"], "objectTypes": ["MOVIE"]}
    by_year = QUERY.replace("sortBy: POPULAR", "sortBy: RELEASE_YEAR")
    rows = {}

    def read_small(scopes):
        large = []
        for scope, total, dated in _undated_counts(graphql, base, scopes):
            if dated == total:
                continue
            if max(total, dated) > window:
                large.append(scope)
                continue
            found = {}
            # A contradictory subgroup count has no usable tail. The range
            # is empty and the full-page fallback below inspects every row.
            for offset in range(dated, total, 100):
                after = base64.b64encode(str(offset).encode()).decode() if offset else ""
                page = graphql(by_year, {"filter": {**base, **scope}, "after": after,
                                         "first": min(100, total - offset), **OFFER_VARIABLES})["popularTitles"]
                for edge in page["edges"]:
                    node = edge["node"]
                    if not node["content"]["originalReleaseYear"]:
                        found[node["id"]] = node
            if dated > total or len(found) != total - dated:
                # Recover if the source changes its cursor or the ordering of nulls.
                group = scope.get("packages", packages)
                filters = {k: v for k, v in scope.items() if k != "packages"}
                first = fetch_page(None, packages=group, genre_filter=filters)
                full = _nodes(fetch_page, first, filters, group, window, allow_partial=True)
                found.update({i: n for i, n in full.items() if not n["content"]["originalReleaseYear"]})
            # A direct detail lookup may recover an omitted listing from a previous census.
            # The full, distinct undated union is checked below.
            rows.update(found)
        return large

    _, total, dated = next(_undated_counts(graphql, base, [{}]))
    expected = total - dated
    if expected and total <= window:
        read_small([{}])
    elif expected:
        # Two-minute buckets are intentional: equal integer endpoints can yield
        # an empty range on this source, even when movies of that length exist.
        durations = [{"max": 1}, *({"min": n, "max": n + 1} for n in range(2, 180, 2)), {"min": 180}]
        large = read_small([{"runtime": duration} for duration in durations])
        if large:
            genres = [g["shortName"] for g in graphql("{genres{shortName}}", {})["genres"]]
            genres.sort(key=lambda g: (g == "drm", g == "cmy"))
            smaller = []
            for scope in large:
                for i, genre in enumerate(genres):
                    filters = {**scope, "genres": [genre]}
                    if i:
                        filters["excludeGenres"] = genres[:i]
                    smaller.append(filters)
                smaller.append({**scope, "excludeGenres": genres})
            large = read_small(smaller)
        if large:
            read_small([{**scope, "packages": [code]} for scope in large for code in packages])
        if len(rows) < expected:
            # Also cover yearless movies whose runtime is absent from the index.
            read_small([{"packages": [code]} for code in packages])
    indexed = set(rows)
    if recover_missing:
        for node in recover_missing(indexed):
            if node["content"]["originalReleaseYear"]:
                raise IncompleteInventory(f"A dated detail entered the undated partition: {node['id']}")
            rows[node["id"]] = node
    if len(rows) != expected:
        _, total, dated = next(_undated_counts(graphql, base, [{}]))
        expected = total - dated
        if len(rows) != expected:
            if detail_only is not None and len(indexed) == expected and len(rows) > expected:
                # The browse index was already complete. These additional IDs
                # have independent current offers and must stay outside its totals.
                detail_only.update(rows.keys() - indexed)
            else:
                raise IncompleteInventory(f"Recovered {len(rows)} of {expected} undated JustWatch listings")
    return list(rows.values())
