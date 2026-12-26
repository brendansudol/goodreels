"""Reconcile the weekly catalog against the same U.S. census and score checks."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from audience_catalog import has_qualifying_score
from review_counts import FILM_PATH, default_streaming_movie, normalized


def identity(movie):
    return {key: movie.get(key) for key in ("title", "path", "imdbId", "year", "minutes")}


def page_url(path):
    return "https://www.rottentomatoes.com" + path if path else None


def discover_reason(movie):
    if not movie:
        return "left catalog"
    if not movie.get("services"):
        return "subscription unavailable"
    if (movie.get("score") or 0) < 90:
        return "critic score missing or below 90%"
    return "critic count missing or below 40"


class CatalogAudit:
    """Keep review evidence out of the public catalog. Only page hints survive between scans."""

    def __init__(self, previous, cache_path):
        self.previous = {m["id"]: m for m in previous}
        self.offered = {}
        self.signals = {}
        self.candidates = {}
        self.paths = {}
        self.cache_path = cache_path
        self.today = datetime.now(timezone.utc).date()
        with closing(sqlite3.connect(cache_path)) as db:
            db.execute("CREATE TABLE IF NOT EXISTS review_queue(id TEXT PRIMARY KEY, hint TEXT)")
            self.queue = {i: json.loads(hint) for i, hint in db.execute("SELECT id, hint FROM review_queue")}

    def retry_path(self, movie):
        # A previously verified page may become usable again after a temporary
        # runtime or ID change. Never use a review hint as evidence of a score.
        hint = self.queue.get(movie["id"])
        if (hint and hint.get("expires", "") >= self.today.isoformat()
                and movie.get("path") and movie["path"] == hint["path"]
                and normalized(movie["title"]) == normalized(hint["title"])
                and FILM_PATH.fullmatch(hint["rtPath"])):
            return hint["rtPath"]

    def observe(self, movie, hits):
        key = movie["id"]
        if key in self.previous:
            self.offered[key] = identity(movie)
        if hits or has_qualifying_score(movie):
            self.signals[key] = {**identity(movie), "listingScore": movie.get("score"),
                                 "candidates": [{"url": page_url(h["rtPath"]), "score": h.get("score"),
                                                 "audience": h.get("audience")} for h in hits]}

    def report(self, catalog):
        departures, lost, exits, unmatched = [], [], [], []
        verified = {i for i, m in catalog.items() if m.get("rtScorecard", {}).get("title")}
        for key, old in self.previous.items():
            current = catalog.get(key)
            offered = self.offered.get(key) or (identity(current) if current else None)
            changes = [field for field, value in identity(old).items() if offered and offered[field] != value]
            row = {"id": key, "previous": identity(old), "current": offered, "changed": changes,
                   "previousPage": page_url(old.get("rtPath"))}
            if not current:
                reason = "offered but not retained" if offered else "no supported offer in census"
                departures.append({**row, "reason": reason})
            elif old.get("rtScorecard", {}).get("title") and key not in verified:
                rejected = current.get("rtRejectedPage", {}).get("path") == old.get("rtPath")
                reason = "page rejected" if rejected else "listing changed" if changes else "page unverified"
                lost.append({**row, "reason": reason})
            if default_streaming_movie(old) and not default_streaming_movie(current or {}):
                exits.append({**row, "reason": discover_reason(current)})

        for key, signal in self.signals.items():
            if key in verified:
                continue
            checked = self.candidates.get(key, {})
            # A verified primary page supersedes an old high search percentage.
            if checked.get("rtScorecard") and not has_qualifying_score(checked["rtScorecard"]):
                continue
            rejected = checked.get("rtRejectedPage") or catalog.get(key, {}).get("rtRejectedPage")
            path = self.paths.get(key) or (rejected or {}).get("path") or catalog.get(key, {}).get("rtPath")
            if rejected and rejected["path"] == path:
                reason = "page rejected"
            elif key in self.paths:
                reason = "awaiting page verification"
            elif signal["candidates"]:
                reason = "ambiguous or conflicting match"
            else:
                reason = "no verified page"
            unmatched.append({"id": key, **signal, "inCatalog": key in catalog,
                              "nominatedPage": page_url(path), "reason": reason})
        return {"checked": self.today.isoformat(), "departures": departures, "lostScorecards": lost,
                "discoverExits": exits, "unmatched": unmatched,
                "verifiedSinceLastRun": sorted(verified.intersection(self.queue))}

    def write(self, report, output, summary=None, *, complete=True):
        Path(output).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        line = (f"Catalog audit · {len(report['departures']):,} departures · "
                f"{len(report['lostScorecards']):,} retained listings lost a scorecard · "
                f"{len(report['discoverExits']):,} Discover exits · "
                f"{len(report['unmatched']):,} unverified high scores · "
                f"{len(report['verifiedSinceLastRun']):,} prior review items verified.")
        print(line, flush=True)
        if summary:
            with open(summary, "a", encoding="utf-8") as out:
                print(line, "See the catalog-audit artifact for individual listings.\n", file=out)
        if not complete:
            return
        # Store just IDs for reconciliation and short-lived, previously verified
        # page nominations for recovery. Unverified search hits cannot seed retries.
        queue = {r["id"]: {} for r in report["unmatched"]}
        for key, hint in self.queue.items():
            if key not in report["verifiedSinceLastRun"] and hint.get("expires", "") > report["checked"]:
                queue[key] = hint
        for row in report["lostScorecards"] + report["departures"]:
            old = self.previous[row["id"]]
            if old.get("rtPath") and has_qualifying_score(old.get("rtScorecard", {})):
                queue[old["id"]] = {"title": old["title"], "path": old["path"], "rtPath": old["rtPath"],
                                    "expires": (self.today + timedelta(weeks=8)).isoformat()}
        with closing(sqlite3.connect(self.cache_path)) as db, db:
            db.execute("DELETE FROM review_queue")
            db.executemany("INSERT INTO review_queue VALUES (?, ?)", ((i, json.dumps(h)) for i, h in queue.items()))
