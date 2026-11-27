"""Use Rotten Tomatoes' public movie sitemaps to nominate canonical film URLs."""
import gzip
import os
import re
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from urllib.request import Request, urlopen

from audience_catalog import AGENT

SITEMAP = "https://www.rottentomatoes.com/sitemaps/sitemap.xml"
MOVIE_MAP = re.compile(rb"<loc>(https://www\.rottentomatoes\.com/sitemaps/movie_\d+\.xml)</loc>")
MOVIE = re.compile(rb"<loc>https://www\.rottentomatoes\.com(/m/[\w-]+)</loc>")
YEAR_SUFFIX = re.compile(r"_(?:18|19|20)\d{2}$")


def slug_key(path):
    slug = path.rsplit("/", 1)[-1].lower().replace("-", "_")
    return YEAR_SUFFIX.sub("", re.sub(r"^\d{6,}_", "", slug))


def read_sitemap(url):
    request = Request(url, headers={"User-Agent": AGENT, "Accept-Encoding": "gzip"})
    with urlopen(request, timeout=25) as response:
        data = response.read()
        return gzip.decompress(data) if response.headers.get("Content-Encoding") == "gzip" else data


def load_path_index(online=True, cache=None):
    cache = cache or Path(__file__).resolve().parent / "data" / ".rt-paths.gz"
    if online and (not cache.exists() or time.time() - cache.stat().st_mtime > 7 * 86400):
        try:
            sources = MOVIE_MAP.findall(read_sitemap(SITEMAP))
            if not sources:
                raise ValueError("No movie sitemaps found")
            paths = set()
            for url in sources:
                entries = MOVIE.findall(read_sitemap(url.decode("ascii")))
                if not entries:
                    raise ValueError("Empty movie sitemap")
                paths.update(entries)
            with tempfile.NamedTemporaryFile(dir=cache.parent, delete=False) as tmp:
                tmp.write(gzip.compress(b"\n".join(sorted(paths)), compresslevel=5))
            os.replace(tmp.name, cache)
        except (OSError, ValueError) as error:
            print(f"RT film index unavailable: {error}", flush=True)
    index = defaultdict(list)
    if cache.exists():
        with gzip.open(cache, "rt", encoding="ascii") as rows:
            for row in rows:
                path = row.strip()
                index[slug_key(path)].append(path)
    return index
