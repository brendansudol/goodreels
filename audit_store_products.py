"""Check Apple Store movie identities against the public U.S. iTunes product catalog."""
import argparse
import hashlib
import json
import os
import re
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from audience_catalog import read_json
from review_counts import editions, normalized

LOOKUP = "https://itunes.apple.com/lookup"


def apple_id(url):
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname != "tv.apple.com" or not parts.path.startswith("/us/movie/"):
        return None
    values = parse_qs(parts.query).get("playableId", [])
    match = re.fullmatch(r"tvs\.sbd\.9001:([0-9]+)", values[0]) if len(values) == 1 else None
    return match[1] if match else None


def default_both_90(movie):
    card, archive = movie.get("rtScorecard") or {}, movie.get("archivedCounts") or {}

    def count(field, meter):
        value = card.get(field)
        return value if value is not None else (archive.get(meter) or {}).get("count") or 0

    return (min(movie.get("score") or 0, movie.get("audience") or 0) >= 90
            and count("criticReviews", "score") >= 40 and count("audienceCountMin", "audience") >= 50)


def sample(movies, week, per_year):
    selected, groups = [], defaultdict(list)
    for movie in movies:
        if not (movie.get("stores") or {}).get("Apple TV Store"):
            continue
        if default_both_90(movie):
            selected.append((movie, "Both 90%+ with default counts"))
        else:
            rank = hashlib.sha256(f"{week}/{movie['id']}".encode()).digest()
            groups[movie.get("year") or 0].append((rank, movie))
    for group in groups.values():
        for _, movie in sorted(group, key=lambda row: row[0])[:per_year]:
            selected.append((movie, "Rotating year sample"))
    return selected


def lookup_products(products):
    records = {}
    keys = sorted(set(products))
    for start in range(0, len(keys), 50):
        if start:
            time.sleep(3.2)  # Apple's public Search API permits approximately 20 requests/minute.
        group = keys[start:start + 50]
        url = LOOKUP + "?" + urlencode({"country": "us", "id": ",".join(group), "limit": 200})
        result = read_json(url)
        if not isinstance(result.get("results"), list) or result.get("resultCount") != len(result["results"]):
            raise ValueError("Apple returned an incomplete product lookup response.")
        for row in result["results"]:
            product = str(row.get("trackId") or "")
            if product in group and row.get("country") == "USA":
                records[product] = row
    return records


def product_metadata(row):
    release = row.get("releaseDate") or ""
    millis = row.get("trackTimeMillis")
    return {"title": row.get("trackName"), "credit": row.get("artistName"), "kind": row.get("kind"),
            "year": int(release[:4]) if re.match(r"^\d{4}-", release) else None,
            "minutes": round(millis / 60000) if isinstance(millis, (float, int)) and millis > 0 else None}


def assess(movie, apple):
    """Return a review reason, or None when independent fields corroborate the listing."""
    if not apple:
        return "No U.S. product returned"
    if apple.get("kind") != "feature-movie":
        return "Product type needs review"
    card = movie.get("rtScorecard") or {}
    titles = [v for v in (movie.get("title"), movie.get("originalTitle"), card.get("title"), movie.get("rtTitle")) if v]
    if editions(" ".join(titles)) != editions(apple.get("title") or ""):
        return "Edition label differs"
    same_title = normalized(apple.get("title") or "") in {normalized(v) for v in titles}
    years = (movie.get("year"), apple.get("year"))
    minutes = (movie.get("minutes"), apple.get("minutes"))
    year_gap = abs(years[0] - years[1]) if all(years) else None
    runtime_gap = abs(minutes[0] - minutes[1]) if all(minutes) else None
    credit = normalized(apple.get("credit") or "")
    directors = {normalized(d) for d in [*(movie.get("directors") or []), card.get("director")] if d}
    known_credit = bool(directors and credit and credit not in ("unknown", "various artists", "various directors"))
    director_match = known_credit and any(" " + d + " " in " " + credit + " " for d in directors)
    if (known_credit and not director_match and year_gap is not None and year_gap > 3
            and runtime_gap is not None and runtime_gap > 12):
        return "Product identity needs review"
    if runtime_gap is not None and runtime_gap > max(12, minutes[0] * 0.12):
        return "Runtime may describe another cut"
    if year_gap is not None and year_gap > 2:
        return "Different release year or reissue"
    if not same_title:
        return "Title differs or is translated"
    if year_gap is None or runtime_gap is None:
        return "Missing year or runtime"
    if known_credit and not director_match:
        return "Credited names differ"
    if runtime_gap > 5 and not director_match:
        return "Runtime needs corroboration"
    return None


def audit(movies, week, per_year=4, lookup=lookup_products):
    selected = sample(movies, week, per_year)
    pairs = []
    for movie, reason in selected:
        products = {}
        for kind, offer in movie["stores"]["Apple TV Store"].items():
            url = offer.get("url") or ""
            product = apple_id(url)
            row = products.setdefault(product or url, {"id": product, "url": url, "offerTypes": []})
            row["offerTypes"].append(kind)
        pairs.extend((movie, reason, row) for row in products.values())
    keys = {row["id"] for _, _, row in pairs if row["id"]}
    records = lookup(keys)
    flags, counts = [], Counter()
    for movie, reason, row in pairs:
        product = row["id"]
        apple = product_metadata(records[product]) if product in records else None
        finding = assess(movie, apple) if product else "No supported U.S. product ID"
        if finding:
            counts[finding] += 1
            priority = "Check product identity" if finding in ("Product identity needs review", "Product type needs review") else "Metadata uncertainty"
            flags.append({"reason": finding, "priority": priority, "sample": reason, "listingId": movie["id"], "title": movie["title"],
                          "year": movie.get("year"), "minutes": movie.get("minutes"), "directors": movie.get("directors"),
                          "justwatchUrl": "https://www.justwatch.com" + movie["path"],
                          "rtUrl": "https://www.rottentomatoes.com" + movie["rtPath"] if movie.get("rtPath") else None,
                          "offers": row, "apple": apple, "lookupUrl": f"{LOOKUP}?country=us&id={product}" if product else None})
    flags.sort(key=lambda row: (row["priority"], row["reason"], row["listingId"]))
    return {"sampleWeek": week, "selectedMovies": len(selected), "years": sorted({m.get("year") or 0 for m, _ in selected}),
            "both90DefaultWithApple": sum(default_both_90(m) for m, _ in selected), "listingProductPairs": len(pairs),
            "requestedProducts": len(keys), "returnedProducts": len(records), "corroboratedPairs": len(pairs) - len(flags),
            "flagCounts": dict(sorted(counts.items())), "flags": flags}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=Path(__file__).resolve().parent / "data" / "catalog.js")
    parser.add_argument("--output", type=Path, help="Optional JSON report with comparison details and source links.")
    parser.add_argument("--github-summary", action="store_true", help="Append totals to the Actions step summary.")
    args = parser.parse_args()
    snapshot = json.loads(args.catalog.read_text(encoding="utf-8").split("=", 1)[1].rstrip(";\n "))
    now = datetime.now(timezone.utc)
    report = audit(snapshot["movies"], now.strftime("%G-W%V"))
    report["checked"] = now.date().isoformat()
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    identity_flags = sum(row["priority"] == "Check product identity" for row in report["flags"])
    kinds = ", ".join(f"{count} {reason.lower()}" for reason, count in report["flagCounts"].items())
    message = (f"U.S. Apple Store product check ({report['checked']})\n\n"
               f"Checked {report['selectedMovies']} movies, including all {report['both90DefaultWithApple']} "
               f"Both 90%+ titles with default review counts and an Apple offer. Apple returned "
               f"{report['returnedProducts']} of {report['requestedProducts']} unique product IDs. "
               f"{report['corroboratedPairs']} of {report['listingProductPairs']} listing–product pairs "
               f"had corroborating metadata. {identity_flags} pairs have metadata "
               f"suggesting a different work. {len(report['flags']) - identity_flags} have uncertain metadata.\n")
    if kinds:
        message += "\n" + kinds + ".\n"
    print(message)
    if args.github_summary and os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as output:
            output.write("### " + message + "\n")


if __name__ == "__main__":
    main()
