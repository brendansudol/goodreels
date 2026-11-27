# Goodreels

Goodreels is a movie guide for finding highly rated films available to stream, rent, or buy in the United States. It combines Rotten Tomatoes scores with JustWatch availability. [Browse Goodreels](https://brendansudol.github.io/goodreels/)

## Run locally

On a Mac with Python 3 installed, double-click **Open Goodreels.command** in this folder. To launch from Terminal, run

```sh
cd ~/Documents/code/goodreels
python3 serve.py --open
```

The server uses the Python standard library. Keep its Terminal window open while browsing. Press Control-C in that window to stop it. [Open Goodreels locally](http://127.0.0.1:8765/)

## Browse the shelf

- Open **Filters** to choose the Tomatometer, the Popcornmeter, or both. **Both** requires each score to meet the selected threshold. The default minimums are 40 critic reviews and 50 audience ratings. **Any count** includes movies with a small or unknown count.
- Choose a release year and use the arrows to move between years with your filters in place. **Custom range** accepts a start year, an end year, or both.
- Turn on **Include rentals and purchases** for digital store offers. Sort by **Most audience ratings** to see widely rated movies first. For a count such as 5,000+, Goodreels sorts using 5,000.
- Open a poster for full scores, review counts, and viewing options. Use **Add to watchlist** or **Mark as seen** there. **Unseen only** hides movies you have marked as seen.

Watchlist and seen history live in browser storage. The public site and the local site each keep their own library in the browser profile you use.

## Refresh the catalog

The shelf starts with the snapshot in `data/catalog.js`. Open **Catalog info** to check the dates for scores and U.S. listings. The local server also offers refresh controls. These commands work from the project folder.

```sh
# Update Rotten Tomatoes scorecards for movies already in the catalog.
python3 refresh_catalog.py --scores-only

# Rebuild the catalog with updated U.S. viewing offers and scores.
python3 refresh_catalog.py
```

Refreshes require an internet connection. Verified scorecards are cached between runs. Reload the site after a refresh finishes. The November 2026 audit records score and review-count coverage before and after the backfill. [Film-by-film coverage audit](docs/goodreels-coverage-audit.xlsx)

## Publish updates

GitHub Pages serves the project from the root of the `main` branch. Push site changes to `main` to deploy them. To update the public catalog, refresh it locally and commit and push the updated `data/catalog.js`.

## Development

The shelf, filters, and browser library are in `index.html`, `style.css`, and `app.js`. The local HTTP server and refresh endpoints are in `serve.py`. The catalog build starts in `refresh_catalog.py`.

Run the scorecard and catalog regression tests from this folder with

```sh
python3 -B -m unittest discover -s tests
```
