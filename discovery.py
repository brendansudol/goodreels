"""Find offered films that the score-filtered discovery feeds can miss."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import sha256

from audience_catalog import MIN_SCORE, has_qualifying_score
from review_counts import (RECOVERY, confirmed, conflicting_id, exact_edition_credits, film_paths, name_keys,
                           normalized, rejected_paths, weekly_score_check)


class ScoreIndex:
    """Match public search hits to a listing before nominating its individual film page."""

    def __init__(self):
        self.rows = {}
        self.names = defaultdict(set)

    def update(self, hits):
        for row in hits:
            path = row['rtPath']
            old = self.rows.get(path)
            if old and old.get('checked', '') > row.get('checked', ''):
                continue
            if old and old['title'] != row['title']:
                self.names[normalized(old['title'])].discard(path)
            self.rows[path] = row
            self.names[normalized(row['title'])].add(path)

    def match(self, movie, primary, identities, previous, correction):
        # A reviewed or crosswalk URL nominates even a listing that changed title.
        # Applying a score later still requires verification on the individual page.
        paths = [correction.get('rtPath') if correction else None, primary, previous.get('rtPath')]
        for name in name_keys(movie):
            paths.extend(sorted(self.names.get(name, ())))
        matches, disputed = [], []
        blocked = rejected_paths(movie)
        for path in dict.fromkeys(paths):
            if path in blocked:
                continue
            hit = self.rows.get(path)
            if hit and confirmed(movie, path, hit, primary, identities, correction):
                if correction or path == primary:
                    return hit
                matches.append(hit)
            elif hit and not correction:
                conflict = conflicting_id(movie, path, identities)
                if (conflict or not movie.get('year')) and exact_edition_credits(
                        movie, path, hit, allow_undated=not conflict):
                    disputed.append(hit)
        options = matches or disputed
        return options[0] if len(options) == 1 else None

    def possible_high_scores(self, movie, primary):
        """For human review only. These may be different films or editions."""
        paths = {primary}
        for name in name_keys(movie):
            paths.update(self.names.get(name, ()))
        return [self.rows[p] for p in sorted(paths - {None}) if p in self.rows
                and has_qualifying_score(self.rows[p])
                and (p == primary or not movie.get("year") or not self.rows[p].get("year")
                     or abs(self.rows[p]["year"] - movie["year"]) <= 2)]


def screen_offers(groups, search, catalog, previous, identities, movie_from_node, reviewed_matches,
                  first_year, last_year, cache_path, blind_per_year=8, audit=None):
    """Scan every supplied offer. Reserve independent spot checks even where RT search has no match."""
    lookup = ScoreIndex()
    for result in search.annual(range(first_year, last_year + 1)):
        lookup.update(result['movies'])
    saved = {m['id']: m for m in previous}
    candidates, paths, hints, coverage = {}, {}, {}, defaultdict(Counter)
    today = datetime.now(timezone.utc).date()
    week = today.toordinal() // 7
    controls = defaultdict(list)

    def match(m, corrections, mapped):
        return lookup.match(m, mapped.get(m['id']), identities,
                            saved.get(m['id'], {}), corrections.get(m['id']))

    for nodes in groups:
        group = []
        for node in nodes:
            movie = movie_from_node(node, allow_unrated=True)
            if movie:
                group.append((movie, node['content'].get('originalTitle')))
        fixes = reviewed_matches([m for m, _ in group])
        mapped = film_paths((m for m, _ in group), identities)
        queries, weekly = set(), set()
        pending_titles = []
        for m, original in group:
            card = catalog.get(m['id'], {}).get('rtScorecard')
            if card or match(m, fixes, mapped):
                continue
            names = [m['title'], original]
            unique = {normalized(n) for n in names if n}
            names.extend(alias for alias in name_keys(m) if alias not in unique)
            keys = {(title, m['year'] or 0) for title in names if title}
            queries.update(keys)
            if weekly_score_check(catalog.get(m['id'], m), today.year):
                weekly.update(keys)
                weekly.add((m['title'], 0))
            if m['year']:
                pending_titles.append((m['title'], keys))
        found = set()
        if queries:
            for key, hits in search.titles(sorted(queries), cache_path=cache_path, weekly_keys=weekly):
                lookup.update(hits)
                if hits:
                    found.add(key)
        # A festival date or a bad retailer year can place a film outside the
        # narrow search window. Widen an empty search, then verify its edition.
        wider = {(title, 0) for title, keys in pending_titles if found.isdisjoint(keys)}
        if wider:
            for _, hits in search.titles(sorted(wider), cache_path=cache_path, weekly_keys=weekly):
                lookup.update(hits)
        for m, _ in group:
            year = m['year'] or 0
            tally = coverage[year]
            tally['offered'] += 1
            movie_id = m['id']
            item = catalog.get(movie_id, m)
            hit = match(m, fixes, mapped)
            card = item.get('rtScorecard')
            if audit and not card:
                signals = [hit] if hit and has_qualifying_score(hit) else []
                if not hit:
                    signals = lookup.possible_high_scores(m, mapped.get(movie_id))
                if (item.get('rtPath') and has_qualifying_score(item)
                        and item['rtPath'] not in {h['rtPath'] for h in signals}):
                    signals.append(item)
                audit.observe(m, signals)
            if card:
                tally['previouslyVerified'] += 1
                if (not hit or hit.get('checked', '') < card.get('checked', '')
                        or all(card.get(f) == hit.get(f) for f in ('score', 'audience'))):
                    continue
            if hit:
                tally['matchedSearch'] += 1
            prior = saved.get(movie_id, {})
            prior_card = prior.get('rtScorecard', {})
            # The listing ID and stable URL can nominate a page across an IMDb
            # correction. Only the individual page can establish a match.
            retry = None
            if (prior.get('rtPath') and prior.get('path') == m.get('path')
                    and has_qualifying_score(prior_card)
                    and (prior.get('imdbId') == m.get('imdbId')
                         or (m.get('path') and normalized(m['title']) == normalized(prior['title'])))):
                retry = prior['rtPath']
            elif audit and not card:
                retry = audit.retry_path(m)
            if not card and retry and retry not in rejected_paths(m):
                candidates[movie_id] = dict(item)
                paths[movie_id] = retry
                if hints.get(retry) != 0:
                    hints[retry] = RECOVERY
            correction = fixes.get(movie_id)
            if not card and correction:
                # A reviewed product can identify a film even when RT search
                # omits it. The individual page still decides its eligibility.
                path = correction['rtPath']
                candidates[movie_id] = dict(item)
                paths[movie_id] = path
                hints.setdefault(path, 1)
            # A recent signal that a verified movie fell below both cutoffs
            # also deserves a primary page check before changing the shelf.
            if hit and (has_qualifying_score(hit) or (card and item.get('rtPath') == hit['rtPath'])):
                candidates[movie_id] = dict(item)
                path = hit['rtPath']
                paths[movie_id] = path
                both = min(hit.get('score') or 0, hit.get('audience') or 0) >= MIN_SCORE
                hints[path] = 0 if both else min(hints.get(path, 2), 1)
                tally['nominatedBoth' if both else 'nominatedSingle'] += 1
            elif movie_id not in candidates:
                # Rotate low/unknown-score controls independently of listing popularity.
                key = sha256(f'{week}/{movie_id}'.encode()).digest()
                controls[year].append((key, m, hit))
        for year in {m['year'] or 0 for m, _ in group}:
            if year in controls:
                controls[year] = sorted(controls[year], key=lambda e: e[0])[:blind_per_year]
    for entries in controls.values():
        for _, m, hit in entries:
            candidates[m['id']] = dict(catalog.get(m['id'], m))
            if hit:
                paths[m['id']] = hit['rtPath']
    for movie_id, path in paths.items():
        movie = candidates[movie_id]
        hit = lookup.rows.get(path)
        if hit and conflicting_id(movie, path, identities) and exact_edition_credits(movie, path, hit):
            # Make the reason for probing available to add_review_counts. Index
            # scores are never copied onto a candidate for publication.
            movie['_rtCreditEvidence'] = {k: hit[k] for k in
                                         ('rtPath', 'title', 'year', 'minutes', 'director', 'directors') if k in hit}
    return candidates, paths, hints, dict(coverage)
