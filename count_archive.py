"""Match dated Rotten Tomatoes review counts when a film's live scorecard is unavailable."""
import csv
import io
import re
import zipfile
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from audience_catalog import AGENT, IDENTITIES, read_json

# A CC0 snapshot of figures published on Rotten Tomatoes on October 31, 2020.
MOVIES_ARCHIVE = ("https://www.kaggle.com/api/v1/datasets/download/"
                  "stefanoleone992/rotten-tomatoes-movies-and-critic-reviews-dataset/rotten_tomatoes_movies.csv")
CRITICS_QUERY = """SELECT ?imdb ?score ?count ?date WHERE {
  ?s pq:P459 wd:Q108403393; pq:P447 wd:Q105584; ps:P444 ?score; pq:P7887 ?count; pq:P585 ?date.
  ?film p:P444 ?s; wdt:P345 ?imdb.
}"""


def wikidata_counts(data):
    latest = {}
    for row in data["results"]["bindings"]:
        imdb, count, date = (row[k]["value"] for k in ("imdb", "count", "date"))
        score = re.fullmatch(r"(\d{1,3})%", row["score"]["value"])
        if not score or not count.isdigit() or date <= latest.get(imdb, {}).get("date", ""):
            continue
        latest[imdb] = {"score": int(score[1]), "count": int(count), "date": date[:10], "source": "Wikidata"}
    return latest


def archived_movies(blob):
    result = {}
    with zipfile.ZipFile(io.BytesIO(blob)) as archive, archive.open("rotten_tomatoes_movies.csv") as f:
        for row in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")):
            pair = {}
            for field, prefix in [("score", "tomatometer"), ("audience", "audience")]:
                score, count = row[prefix + "_rating"], row[prefix + "_count"]
                if score.isdigit() and count.isdigit():
                    pair[field] = {"score": int(score), "count": int(count), "date": "2020-10-31", "source": "2020 archive"}
            result["/" + row["rotten_tomatoes_link"]] = pair
    return result


def load_archives():
    critics, archive = {}, {}
    try:
        critics = wikidata_counts(read_json(IDENTITIES + "?" + urlencode({"query": CRITICS_QUERY, "format": "json"})))
    except (OSError, ValueError, KeyError) as error:
        print(f"Dated critic counts unavailable: {error}", flush=True)
    try:
        with urlopen(Request(MOVIES_ARCHIVE, headers={"User-Agent": AGENT}), timeout=45) as response:
            archive = archived_movies(response.read())
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        print(f"Archived rating counts unavailable: {error}", flush=True)
    return critics, archive


def apply_archives(catalog, previous, critics, archive):
    saved = {(m["id"], m.get("imdbId"), m.get("rtPath")): m.get("archivedCounts", {}) for m in previous}
    for movie in catalog.values():
        card = movie.get("rtScorecard", {})
        # A verified primary card may publish a range or withhold a figure.
        # An older archive cannot supply a more precise current value.
        if "title" in card:
            movie.pop("archivedCounts", None)
            continue
        key = (movie["id"], movie.get("imdbId"), movie.get("rtPath"))
        choices = archive.get(movie.get("rtPath"), {})
        counts = {}
        for field, live_count in (("score", "criticReviews"), ("audience", "audienceCountMin")):
            if card.get(live_count) is not None:
                continue
            candidates = [saved.get(key, {}).get(field), choices.get(field)]
            if field == "score":
                candidates.append(critics.get(movie.get("imdbId")))
            # The older archive does not distinguish verified-ticket scores.
            # Only use its audience counts for films from before that program.
            elif not (0 < (movie.get("year") or 0) < 2019):
                continue
            matching = [r for r in candidates if r and r["score"] == movie.get(field)]
            if matching:
                counts[field] = max(matching, key=lambda r: r["date"])
        if counts:
            movie["archivedCounts"] = counts
        else:
            movie.pop("archivedCounts", None)
