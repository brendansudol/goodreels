"""Nominate film pages using the public movie search on Rotten Tomatoes.

The search index supplies scores and identity clues. Only the individual RT
scorecard establishes the displayed meters and review counts for a new match.
"""
import gzip
import json
import re
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from audience_catalog import AGENT, retry_delay, wait_for_source

SEARCH_PAGE = "https://www.rottentomatoes.com/search?search=movie"
PUBLIC_MOVIES = "isEmsSearchable = 1 AND typeId = 1"
FIELDS = ("type,title,vanity,releaseYear,runTime,castCrew.crew.Director,updateDate,"
          "rottenTomatoes.criticsScore,rottenTomatoes.audienceScore")
YEAR_WINDOW = 1000
TITLE_BATCH = 32


def fetch(request):
    for attempt in range(4):
        wait_for_source("www.rottentomatoes.com")
        try:
            with urlopen(request, timeout=45) as response:
                body = response.read()
                if response.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
            return body
        except HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == 3:
                raise
            time.sleep(retry_delay(error, attempt))
        except (URLError, TimeoutError, HTTPException) as error:
            if attempt == 3:
                raise
            time.sleep(retry_delay(error, attempt))


def search_movie(hit, checked):
    slug = hit.get("vanity")
    if (hit.get("type") != "movie" or not isinstance(slug, str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]+", slug) or not hit.get("title")):
        return None
    directors = ((hit.get("castCrew") or {}).get("crew") or {}).get("Director") or []
    if isinstance(directors, str):
        directors = [directors]
    year, minutes = hit.get("releaseYear"), hit.get("runTime")
    row = {"rtPath": "/m/" + slug, "title": hit["title"], "checked": checked,
           "year": year if type(year) is int and year > 0 else None,
           "minutes": minutes if type(minutes) is int and minutes > 0 else None,
           "directors": [d for d in directors if isinstance(d, str) and d], "indexUpdated": hit.get("updateDate")}
    values = hit.get("rottenTomatoes") or {}
    for source, field in (("criticsScore", "score"), ("audienceScore", "audience")):
        value = values.get(source)
        if type(value) is int and 0 <= value <= 100:
            row[field] = value
    return row


class MovieSearch:
    def __init__(self):
        self.url = None
        self.headers = {"User-Agent": AGENT, "Accept-Encoding": "gzip", "Content-Type": "application/json"}

    def configure(self):
        # The public site publishes the read-only client settings for its own
        # search box. Read them on demand so rotating them needs no repo change.
        body = fetch(Request(SEARCH_PAGE, headers=self.headers))
        match = re.search(rb'"algoliaSearch"\s*:\s*(\{[^}]+\})', body)
        if not match:
            raise ValueError("Rotten Tomatoes public search configuration is unavailable.")
        config = json.loads(match[1])
        app, search_id = config.get("aId"), config.get("sId")
        if not app or not re.fullmatch(r"[A-Z0-9]+", app) or not search_id:
            raise ValueError("Unrecognized Rotten Tomatoes public search configuration.")
        self.url = f"https://{app.lower()}-dsn.algolia.net/1/indexes/*/queries"
        self.headers.update({"X-Algolia-Application-Id": app, "X-Algolia-API-Key": search_id})

    def request(self, queries):
        if self.url is None:
            self.configure()
        base = {"attributesToRetrieve": FIELDS, "attributesToHighlight": "", "attributesToSnippet": "",
                "analytics": "false", "clickAnalytics": "false", "filters": PUBLIC_MOVIES}
        requests = [{"indexName": "content_rt", "params": urlencode({**base, **query})} for query in queries]
        body = json.dumps({"requests": requests}).encode()
        results = json.loads(fetch(Request(self.url, body, self.headers))).get("results", [])
        if len(results) != len(queries) or any(not isinstance(r.get("hits"), list) for r in results):
            raise ValueError("Rotten Tomatoes returned incomplete public search results.")
        return results

    def annual(self, years):
        """Yield one normal annual result window, with the source total to expose truncation."""
        checked = datetime.now(timezone.utc).date().isoformat()
        years = list(dict.fromkeys(years))
        for start in range(0, len(years), 3):
            group = years[start:start + 3]
            queries = [{"query": "", "filters": PUBLIC_MOVIES + f" AND releaseYear = {int(y)}",
                        "hitsPerPage": YEAR_WINDOW} for y in group]
            for year, result in zip(group, self.request(queries)):
                total = result.get("nbHits")
                if type(total) is not int or total < 0 or len(result["hits"]) != min(total, YEAR_WINDOW):
                    raise ValueError(f"Incomplete Rotten Tomatoes search window for {year}.")
                rows = [search_movie(hit, checked) for hit in result["hits"]]
                yield {"year": year, "total": total, "returned": len(rows), "checked": checked,
                       "movies": [row for row in rows if row]}

    def titles(self, keys, cache_path=":memory:"):
        """Yield ((title, year), candidate records) for ordinary title searches.

        Use year zero for an undated listing. Empty results are cached for one
        week too. Each batch commits before the next network request.
        """
        keys = list(dict.fromkeys(keys))
        today = datetime.now(timezone.utc).date()
        checked, oldest = today.isoformat(), (today - timedelta(days=7)).isoformat()
        with closing(sqlite3.connect(cache_path, timeout=30)) as db:
            db.execute("CREATE TABLE IF NOT EXISTS searches(title TEXT NOT NULL, year INTEGER NOT NULL, "
                       "checked TEXT NOT NULL, hits TEXT NOT NULL, PRIMARY KEY(title, year))")
            for start in range(0, len(keys), TITLE_BATCH):
                group = keys[start:start + TITLE_BATCH]
                rows, pending = {}, []
                for title, year in group:
                    saved = db.execute("SELECT hits FROM searches WHERE title=? AND year=? AND checked>?",
                                       (title, year, oldest)).fetchone()
                    if saved:
                        rows[title, year] = json.loads(saved[0])
                    else:
                        pending.append((title, year))
                if pending:
                    queries = []
                    for title, year in pending:
                        filters = PUBLIC_MOVIES
                        if year:
                            filters += f" AND releaseYear >= {int(year)-4} AND releaseYear <= {int(year)+4}"
                        queries.append({"query": title[:220], "filters": filters, "hitsPerPage": 8})
                    results = self.request(queries)
                    with db:
                        for key, response in zip(pending, results):
                            hits = [search_movie(hit, checked) for hit in response["hits"]]
                            rows[key] = [hit for hit in hits if hit]
                            db.execute("INSERT OR REPLACE INTO searches VALUES(?,?,?,?)",
                                       (*key, checked, json.dumps(rows[key], separators=(",", ":"))))
                for key in group:
                    yield key, rows[key]
