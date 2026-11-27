"""Enumerate US JustWatch movie offers independently of scores, checking the source totals."""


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


def inventory_batches(fetch_page, first_year, last_year, packages=None, window=1800):
    """Yield (first year, last year, list of full nodes) from verified release-year partitions.

    fetch_page has the refresh_catalog.fetch_page signature. Passing None as
    its first argument removes the score filter. Adjacent small years share a
    request. Each emitted batch is internally complete and safe to checkpoint.
    """
    if first_year > last_year:
        raise ValueError("first_year must be no later than last_year")
    if packages is None:
        from refresh_catalog import PACKAGES
        packages = PACKAGES
    seen = set()
    for lo, hi, nodes in _year_partitions(fetch_page, first_year, last_year, packages, window):
        for node in nodes:
            if node["id"] in seen:
                raise IncompleteInventory(f"JustWatch listing {node['id']} moved between year partitions")
            seen.add(node["id"])
        yield lo, hi, nodes


def _year_partitions(fetch_page, first_year, last_year, packages, window):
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
        returned = 0
        for lo, hi in ((first_year, middle), (middle + 1, last_year)):
            for start, end, batch in _year_partitions(fetch_page, lo, hi, packages, window):
                returned += len(batch)
                yield start, end, batch
        if returned != expected:
            expected = fetch_page(None, packages=packages, genre_filter=scope)["totalCount"]
            if returned != expected:
                raise IncompleteInventory(f"Year partition {first_year}–{last_year} returned {returned} of {expected}")
        return
    for node in rows.values():
        year = node["content"]["originalReleaseYear"]
        if year is None or not first_year <= year <= last_year:
            raise IncompleteInventory(f"JustWatch returned {node['id']} with year {year} in {scope}")
    yield first_year, last_year, list(rows.values())


def _undated_counts(graphql, base, scopes):
    for start in range(0, len(scopes), 8):
        group = scopes[start:start + 8]
        declarations, fields, variables = [], [], {}
        for i, scope in enumerate(group):
            for kind, args in (("all", scope), ("dated", {**scope, "releaseYear": {"min": 1}})):
                key = kind + str(i)
                declarations.append(f"${key}:TitleFilter!")
                fields.append(f"{key}:popularTitles(country:US,sortBy:RELEASE_YEAR,filter:${key},first:1){{totalCount}}")
                variables[key] = {**base, **args}
        query = "query(" + ",".join(declarations) + "){" + " ".join(fields) + "}"
        data = graphql(query, variables)
        for i, scope in enumerate(group):
            total = data[f"all{i}"]["totalCount"]
            missing = total - data[f"dated{i}"]["totalCount"]
            if missing < 0:
                raise IncompleteInventory("JustWatch reported more dated listings than total listings")
            yield scope, total, missing


def source_totals(graphql, packages):
    """Reconcile all dated and yearless IDs against one ordering and response."""
    base = {"packages": packages, "monetizationTypes": ["FLATRATE", "RENT", "BUY"], "objectTypes": ["MOVIE"]}
    _, total, undated = next(_undated_counts(graphql, base, [{}]))
    return total, total - undated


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
        for scope, total, missing in _undated_counts(graphql, base, scopes):
            if not missing:
                continue
            if total > window:
                large.append(scope)
                continue
            found = {}
            for offset in range(total - missing, total, 100):
                after = base64.b64encode(str(offset).encode()).decode() if offset else ""
                page = graphql(by_year, {"filter": {**base, **scope}, "after": after,
                                         "first": min(100, total - offset), **OFFER_VARIABLES})["popularTitles"]
                for edge in page["edges"]:
                    node = edge["node"]
                    if not node["content"]["originalReleaseYear"]:
                        found[node["id"]] = node
            if len(found) != missing:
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

    _, total, expected = next(_undated_counts(graphql, base, [{}]))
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
        _, _, expected = next(_undated_counts(graphql, base, [{}]))
        if len(rows) != expected:
            if detail_only is not None and len(indexed) == expected and len(rows) > expected:
                # The browse index was already complete. These additional IDs
                # have independent current offers and must stay outside its totals.
                detail_only.update(rows.keys() - indexed)
            else:
                raise IncompleteInventory(f"Recovered {len(rows)} of {expected} undated JustWatch listings")
    return list(rows.values())
