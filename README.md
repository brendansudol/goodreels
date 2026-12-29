# Goodreels

Goodreels is a movie guide for finding highly rated films available to stream, rent, or buy in the United States. It combines Rotten Tomatoes scores with JustWatch availability. [Browse Goodreels](https://bsudol.com/goodreels/)

## Run locally

On a Mac with Python 3 installed, double-click **Open Goodreels.command** in this folder. To launch from Terminal, run

```sh
cd ~/Documents/code/goodreels
python3 serve.py --open
```

The server uses the Python standard library. Keep its Terminal window open while browsing. Press Control-C in that window to stop it. [Open Goodreels locally](http://127.0.0.1:8765/)

## Browse the shelf

- Open **Filters** and expand **Ratings** to choose **Critics** (Tomatometer), **Audience** (Popcornmeter), or **Both**. Pick **80%+** or **90%+**. With **Both**, each score must meet that minimum. The default minimums are 40 critic reviews and 50 audience ratings. Choose **Any** under a count to include movies with a small or unknown count.
- The heading names a selected accolade, streaming service or genre. Select the movie count and filter summary beneath it to edit your filters.
- Under **Accolades**, choose Best Picture nominees or winners, Sight and Sound, or the Letterboxd Top 250. With several selections, **Match any** includes films on at least one list and **Match all** requires every selection. Winners count as nominees. **Clear** inside **Accolades** keeps the other filters in place.
- **Full catalog** clears the search and filters, including the score and review minimums, and shows seen films and paid offers. To keep other filters while dropping just the score and count requirements, choose **Any** under **Score source**.
- The year menu lists the four most recent years, decades back to the 1990s, and **Pre-1990**. Shared links to other years or ranges still work.
- Turn on **Include rentals & purchases** for digital store offers. Sort by **Most audience ratings** to see widely rated movies first. For a count such as 5,000+, Goodreels sorts using 5,000.
- In **Discover**, select **+** beside a title to save it to your watchlist or the checkmark to remove it. Open the poster to see scores, review counts, and viewing options or to mark the movie as seen. **Unseen only** hides movies you have marked as seen.

Watchlist and seen history live in browser storage. The public site and the local site each keep their own library in the browser profile you use.

## Accolade sources

`data/accolades.js` stores dated sets of IMDb title IDs. The browser matches these to the current catalog, so an offer change requires no new award lookup. Movie details display the highest Best Picture distinction and any other matching lists. A film must be in the Goodreels catalog to appear.

- [Academy Awards database](https://awardsdatabase.oscars.org/) and the [chronological Best Picture table](https://en.wikipedia.org/wiki/Academy_Award_for_Best_Picture) through the 98th ceremony, with 621 nominees including 98 winners.
- [Sight and Sound’s 2022 critics’ poll](https://www.bfi.org.uk/sight-and-sound/greatest-films-all-time), with 264 films in the top 250 after ties.
- [Letterboxd’s official Top 500](https://letterboxd.com/official/list/letterboxds-top-500-films/), positions 1–250 on the date shown in **Catalog info**.

These snapshots are maintained separately from weekly availability. Film identifiers were checked against [Wikidata](https://www.wikidata.org/) and the catalog, including original titles, release years and directors for ambiguous matches.

[Refresh Letterboxd Top 250](https://github.com/brendansudol/goodreels/actions/workflows/refresh-letterboxd.yml) runs Tuesdays at 18:43 UTC. It shares a deployment queue with the Monday catalog refresh and can run independently even if that refresh fails. The job checks that all three pages share one edition date and resolves each film’s Letterboxd slug to an IMDb title ID via Wikidata. A missing or ambiguous match, an incomplete list, a date regression, a future date or an edition over 14 days old fails the check and leaves the previous snapshot in place.

The run summary shows the edition date and how many films entered or left the list. Changes to `data/accolades.js` are committed to `main` and checked against the public file on GitHub Pages. An unchanged list requires no new commit. To retry, use **Run workflow** on `main`. Run `python3 refresh_letterboxd.py` for a local check.

## Refresh the catalog

The public shelf refreshes every Monday at 08:17 UTC. The workflow checks U.S. offers on the eight supported subscription services and three digital stores across every release year. It also checks listings with a missing or future year. The offer census runs without a minimum Rotten Tomatoes score and reconciles distinct listing IDs against JustWatch’s source totals. An incomplete census is retried before publication. [Refresh catalog workflow](https://github.com/brendansudol/goodreels/actions/workflows/refresh-catalog.yml)

JustWatch requests start three seconds apart. Each rate limit (HTTP 429) increases the spacing by two seconds, up to ten. After 30 successful requests without a rate limit, the spacing drops by one second toward the initial pace. The refresh retries the same request up to five times with increasing waits and honors longer waits requested by JustWatch. Each job reports request counts, rate limits and time spent waiting for retries in the Actions summary.

Last week's counts help split large release-year ranges before requesting pages. The refresh reads every range live, saves each completed range and verifies the totals. It reuses current listings by JustWatch ID or a unique IMDb match and requests extra details for missing or unresolved listings.

The first job has a 200-minute availability budget. If it runs short of time or exhausts the rate-limit retries, the next job resumes from the checkpoint with up to 240 more minutes for availability before scoring. It respects the remaining cooldown, restarts any unfinished range and rechecks the counts for completed ranges, rereading any that changed. If coverage cannot be verified, the previous catalog stays live. A retry can open a checkpoint within six hours of the start of the scan, in the same UTC week and on the same starting catalog. Each Monday starts a fresh availability check.

The Rotten Tomatoes ratings scan runs alongside the JustWatch inventory. A resumed job reuses completed ratings from the same checkpoint if the film identifiers still match. If a ratings page returns a 404 or unreadable data, the scan tries overlapping pages nearby and checks that the films line up. A gap or conflicting order stops publication.

Rotten Tomatoes’ public movie search supplies candidate film pages. The refresh searches by release year, then by title and available aliases for unmatched listings. It checks the individual film page before adding a search discovery and preserves the distinction between editions. When the original year or runtime conflicts across sources, a reviewed correction can bind a specific listing and retailer product to a specific scorecard. A missing public meter or count stays unknown. A previously verified movie gets a fresh U.S. availability check even if it drops out of the discovery feeds. A publication check catches verified, still-offered movies that would otherwise lose their scorecards.

New title searches run immediately. The weekly search checks recent releases (this year and the prior two), future and undated films, and scores within two points of 80% or 90%. Other title searches rotate over four weeks, including searches with no results. Recent releases and films near either cutoff become eligible for a detailed scorecard recheck after one week. Stable older cards become eligible after four weeks. Actual check dates depend on the queue.

The weekly run compares the finished catalog with the previous snapshot and saves a **catalog-audit** JSON artifact for 30 days. It lists departures, lost scorecards, exits from default Discover and unresolved listings with at least one possible score of 80% or higher. These groups can overlap. Each entry identifies the listing and reason, with candidate film pages when available. Ambiguous search hits are leads for review. They cannot supply scores for publication. Set `GOODREELS_AUDIT` to an output file to produce the same report during a local all-years refresh.

When an IMDb ID changes, the refresh checks the saved card against the current listing, identity mapping, credits and retailer products. A second release year on the individual film page can corroborate an exact title, runtime and director match. The existing scorecard cache remembers previously verified pages for up to eight weeks after a loss. A returning listing with the same ID, title and path can nominate one of these pages for another check within the discovery budget. The report also lists previously flagged IDs that now have a verified card.

The scheduled refresh gives upkeep and discovery 750 individual film-page attempts each. Overdue verified cards get first use of a shared reserve of 1,500 more attempts. Discovery can use the remaining reserve, up to 2,250 discovery attempts if no cards are overdue. If upkeep uses 600 reserve attempts, for example, discovery can use 1,650 attempts. The hard limit is 3,000 per run (`--scorecard-limit 3000 --overdue-reserve 1500`). Failed attempts count against the limit. Cache hits are free. Local runs have no reserve by default.

Of the 750 regular upkeep requests, four in every ten target default Discover movies whose detailed scorecards are at least 28 days old. These are subscription films with at least 90% from critics and 40 critic reviews. Two turns go to the oldest due cards. Once a card has waited 26 weeks, the oldest cards can take two additional turns from Discover. The remaining four turns cover recent or undated releases, films near either cutoff, the 200 most popular due pages and unresolved matches. Shared URLs are requested once and unused turns go to the backlog.

Extra requests go first to overdue default-view films, then to the other films furthest past their target date. The targets are four weeks for the default view, popular titles, recent or undated releases and missing review counts, eight weeks for other films near a score cutoff, and twelve weeks for the rest. If the 35-minute upkeep guard stops the overdue queue, discovery keeps its regular 750 attempts and the remaining reserve expires to leave time for publication. The Actions summary reports reserve use by each pass, total attempts and 28-day scorecard coverage for the default view before personal viewing history.

Discovery checks new candidates and rotates through other offered films. The workflow reports how many offers it screened, how many possible two-meter matches still need verification, and how many default-filter titles entered or left each shelf. It records whether departures came from offer, score, or review-count changes. A separate weekly check compares Apple Store products for dual-90% default-count films and a rotating sample from other release years. Each workflow run includes the flagged retailer links for review. Each detailed scorecard has its own check date. To run an additional discovery pass for one release year, use `python3 refresh_catalog.py --discovery-year 2022`. [All-years coverage audit](docs/all-years-coverage.html) · [Initial 2022 comparison](docs/2022-coverage.html)

The weekly refresh rechecks reviewed matches against the film page and the specific U.S. product used to identify the edition. It skips documented wrong-film links and incomplete bundles. When two listings share a film scorecard, a verified reissue can contribute its current rental or purchase offer to the existing film. [Decisions and sources for the 122 uncertain matches](docs/uncertain-matches.html)

For mixed listings, `sourceListing` in [the reviewed matches](data/rt-matches.json) identifies the conflicting source title, runtime and IMDb ID. The refresh keeps only reviewed products, replaces the film metadata before matching and discards the source meter. These checks separate *Motu Patlu: King of Kings*, Norman Stone’s *KJB* and the English-language *The Message* from other works or versions.

The shelf starts with the snapshot in `data/catalog.js`. Open **Catalog info** to check the dates for scores and U.S. listings. To refresh the snapshot locally, run one of these commands from the project folder.

```sh
# Update Rotten Tomatoes scorecards for movies already in the catalog.
python3 refresh_catalog.py --scores-only

# Rebuild the catalog with updated U.S. viewing offers and scores.
python3 refresh_catalog.py
```

To run the two workflow stages separately, start with `python3 refresh_catalog.py --prepare-offers`. This saves progress in `data/.refresh-offers.sqlite3` and leaves the public snapshot alone. Then run `python3 refresh_catalog.py` to finish. After a failure, repeating the command resumes eligible work. With `--offer-budget-minutes N`, exit code 75 means the availability scan paused and can resume. Local runs have no time budget by default.

Refreshes require an internet connection. Verified scorecards are cached between runs. Reload the site after a refresh finishes. The November 2026 audit records score and review-count coverage before and after the backfill. [Film-by-film coverage audit](docs/goodreels-coverage-audit.xlsx)

A year beside a review count identifies a historical snapshot. [Wikidata review counts](https://www.wikidata.org/wiki/Property:P7887) · [2020 Rotten Tomatoes dataset](https://www.kaggle.com/datasets/stefanoleone992/rotten-tomatoes-movies-and-critic-reviews-dataset)

## Publish updates

GitHub Pages serves the project from the root of the `main` branch. Push site changes to `main` to deploy them. The weekly workflow commits the refreshed `data/catalog.js` to `main`, requests a Pages build, and verifies the public catalog against the committed file. If the catalog rebuild fails, the previous snapshot stays live.

## Development

The shelf, filters, and browser library are in `index.html`, `style.css`, and `app.js`. The site and audit pages share fonts, colors, and the wordmark in `theme.css`. The local HTTP server and refresh endpoints are in `serve.py`. The catalog build starts in `refresh_catalog.py`.

Run the scorecard and catalog regression tests from this folder with

```sh
python3 -B -m unittest discover -s tests
```
