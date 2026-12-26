"""Update just the dated Letterboxd selection, independently of catalog refreshes."""
import json
import os
import re
import tempfile
import time
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from audience_catalog import AGENT, IDENTITIES, read_json

FILE = Path(__file__).resolve().parent / "data" / "accolades.js"
LIST = "https://letterboxd.com/official/list/letterboxds-top-500-films/"
PREFIX = "window.GOODREEL_ACCOLADES = "


def fetch_pages():
    for page in range(1, 4):
        if page > 1:
            time.sleep(2)
        url = LIST if page == 1 else f"{LIST}page/{page}/"
        with urlopen(Request(url, headers={"User-Agent": AGENT}), timeout=30) as response:
            yield response.read().decode("utf-8")


def selection(pages):
    dates, films = set(), {}
    for html in pages:
        stamp = re.search(r"As of ([A-Za-z]+ \d{1,2}, \d{4})\.", html)
        if not stamp:
            raise ValueError("Missing Letterboxd list date")
        dates.add(datetime.strptime(stamp[1], "%B %d, %Y").date().isoformat())
        for slug, index in re.findall(r'data-item-slug="([^"]+)"[^>]*data-list-index="(\d+)"', html):
            rank = int(index) + 1
            if rank <= 250:
                if rank in films or not re.fullmatch(r"[a-z0-9-]+", slug):
                    raise ValueError(f"Unexpected Letterboxd entry at position {rank}")
                films[rank] = slug
    if len(dates) != 1 or len(films) != 250 or len(set(films.values())) != 250:
        raise ValueError("Expected 250 distinct films from a single Letterboxd edition")
    return dates.pop(), list(films.values())


def imdb_ids(slugs):
    # Wikidata P6127 is the Letterboxd film slug. Never guess from a title.
    matches = {slug: set() for slug in slugs}
    for start in range(0, len(slugs), 125):
        values = " ".join(json.dumps(s) for s in slugs[start:start + 125])
        query = ("SELECT ?slug ?imdb WHERE { VALUES ?slug { " + values +
                 " } ?movie wdt:P6127 ?slug; wdt:P345 ?imdb. }")
        data = read_json(IDENTITIES + "?" + urlencode({"query": query, "format": "json"}))
        for row in data["results"]["bindings"]:
            value = row["imdb"]["value"]
            if re.fullmatch(r"tt[0-9]{7,}", value):
                matches[row["slug"]["value"]].add(value)
    uncertain = [s for s, ids in matches.items() if len(ids) != 1]
    if uncertain:
        raise ValueError(f"Missing or ambiguous film IDs for {uncertain}")
    ids = set().union(*matches.values())
    if len(ids) != 250:
        raise ValueError("Expected 250 distinct IMDb titles")
    return sorted(ids)


def refresh(path=FILE, today=None):
    source = path.read_text(encoding="utf-8")
    if not source.startswith(PREFIX):
        raise ValueError("Unexpected accolades file format")
    data = json.loads(source[len(PREFIX):].rstrip(";\n"))
    stamp, slugs = selection(fetch_pages())
    if stamp < data["letterboxdDate"]:
        raise ValueError("Letterboxd returned an older list")
    today = today or datetime.now(timezone.utc).date()
    age = (today - date.fromisoformat(stamp)).days
    if not 0 <= age <= 14:
        raise ValueError(f"Letterboxd edition {stamp} is outside the last 14 days. Keeping the previous snapshot.")
    previous = set(data["letterboxd"])
    current = imdb_ids(slugs)
    data["letterboxd"] = current
    data["letterboxdDate"] = stamp
    fields = []
    for key, value in data.items():
        if isinstance(value, list):
            lines = [json.dumps(value[i:i + 8])[1:-1] for i in range(0, len(value), 8)]
            body = "[\n    " + ",\n    ".join(lines) + "\n  ]"
        else:
            body = json.dumps(value)
        fields.append(json.dumps(key) + ": " + body)
    rendered = PREFIX + "{\n  " + ",\n  ".join(fields) + "\n};\n"
    if rendered != source:
        with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as out:
            out.write(rendered)
        os.replace(out.name, path)
    summary = (f"Letterboxd Top 250 · {stamp} · {len(set(current) - previous)} added, "
               f"{len(previous.difference(current))} removed.")
    print(summary)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            print(summary, file=out)


if __name__ == "__main__":
    refresh()
