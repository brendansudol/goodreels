(function startGoodreels() {
  "use strict";
  const $ = (selector) => document.querySelector(selector);
  const catalog = window.GOODREEL_CATALOG;
  if (!catalog?.movies?.length) {
    $("#movie-count").textContent = "Catalog unavailable";
    return;
  }
  const PAGE_SIZE = 120;
  const runtimeRanges = {
    under90: [1, 89], under120: [1, 119], under150: [1, 149],
    "120plus": [120, Infinity], "180plus": [180, Infinity],
  };
  const meters = {
    tomatometer: {
      label: "Tomatometer", group: "Critics", field: "score", icon: "tomato", title: "Rotten Tomatoes critics’ score",
      unit: "critic reviews", countField: "criticReviews", param: "criticMin", defaultCount: 40, cutoffs: [0, 40, 100],
    },
    popcornmeter: {
      label: "Popcornmeter", group: "Audience", field: "audience", icon: "popcorn", title: "Rotten Tomatoes audience score",
      unit: "audience ratings", countField: "audienceCountMin", param: "audienceMin", defaultCount: 50, cutoffs: [0, 50, 100, 500],
    },
  };
  const meterGroups = {
    any: [],
    tomatometer: ["tomatometer"],
    popcornmeter: ["popcornmeter"],
    both: ["tomatometer", "popcornmeter"],
  };
  const sortByCount = { "audience-count": "popcornmeter", "critic-count": "tomatometer" };
  const icons = {
    filters: '<path d="M3 7h9m4 0h5M3 17h3m4 0h11"/><circle cx="14" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
    reviewers: '<circle cx="9" cy="8" r="3"/><path d="M3 20v-2a6 6 0 0 1 12 0v2M16 5a3 3 0 0 1 0 6m2 3a5 5 0 0 1 3 4v2"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
    popcorn: '<path d="M5 10a2.6 2.6 0 0 1 .9-4.9 3.2 3.2 0 0 1 5.6-2 2.9 2.9 0 0 1 5.3 1.3A3.1 3.1 0 0 1 20 9.8" fill="#fff2ca"/><path d="m4.5 9.5 2.7 12h9.6l2.7-12z" fill="currentColor"/><path d="m8.5 12 1.2 7m5.8-7-1.2 7" stroke="#fff3d5"/>',
    calendar:
      '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4m10-4v4M3 10h18"/>',
    compass:
      '<circle cx="12" cy="12" r="9"/><path d="m16 8-2.7 5.3L8 16l2.7-5.3z"/>',
    bookmark:
      '<path d="M6 4.5A1.5 1.5 0 0 1 7.5 3h9A1.5 1.5 0 0 1 18 4.5V21l-6-4-6 4z"/>',
    saved:
      '<path fill="currentColor" d="M6 4.5A1.5 1.5 0 0 1 7.5 3h9A1.5 1.5 0 0 1 18 4.5V21l-6-4-6 4z"/>',
    eye:
      '<path d="M2 12s3.6-7.5 10-7.5 10 7.5 10 7.5-3.6 7.5-10 7.5S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
    search: '<circle cx="10.5" cy="10.5" r="6.8"/><path d="m16 16 4.5 4.5"/>',
    screen:
      '<rect x="2.5" y="4" width="19" height="13.5" rx="2"/><path d="M8 21h8m-4-3.5V21"/>',
    genre:
      '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
    sort: '<path d="M4 6h16M4 12h11M4 18h6"/>',
    star: '<path d="m12 2 3 6.5 7 1-5.1 4.9 1.3 7L12 18l-6.2 3.4 1.3-7L2 9.5l7-1Z"/>',
    arrow: '<path d="M3 12h17m-7-7 7 7-7 7"/>',
    ticket: '<path d="M4 5h16a1.5 1.5 0 0 1 1.5 1.5v3a2.5 2.5 0 0 0 0 5v3A1.5 1.5 0 0 1 20 19H4a1.5 1.5 0 0 1-1.5-1.5v-3a2.5 2.5 0 0 0 0-5v-3A1.5 1.5 0 0 1 4 5ZM15.3 5v2m0 4v2m0 4v2"/>',
    laurels: ["", "translate(24 0) scale(-1 1)"].map((transform) =>
      `<g transform="${transform}"><path d="M14 21C6.5 20.1 2.1 13.2 6.1 5" stroke-width="1.3"/>
       <path fill="currentColor" stroke="none" d="M4.5 7.7C4 5 6.2 2.4 8.7 1.8 8.5 4.4 7 6.9 4.5 7.7ZM4.1 11C1.6 9.8.8 7.8 1.5 5.1c2 1.4 3 3.6 2.6 5.9Zm.1 1.1C4.2 9.6 6 8.1 8.1 7.5c-.3 2.2-1.5 4-3.9 4.6Zm.7 3.4c-2.6-.2-4.2-2.2-4.6-4.8 2.4.9 4.2 2.3 4.6 4.8Zm1.3 1.7c-1.2-2.2-.5-4.5 1.4-6.3 1.1 2.5.5 4.5-1.4 6.3ZM9 19.4C6.1 20.5 3.7 19 2.4 17c2.2-.2 4.9.3 6.6 2.4Zm1.3.2c-2.1-1.3-2.4-3.3-1.6-5.4 1.8 1.5 2.5 3.2 1.6 5.4Z"/></g>`
    ).join(""),
    trophy: '<path d="M6.4 3.5h11.2v4.1c0 4.3-2.5 7.2-5.6 7.2S6.4 11.9 6.4 7.6ZM6.4 5H2.3c0 4.3 1.2 6.4 5.2 6.6M17.6 5h4.1c0 4.3-1.2 6.4-5.2 6.6M12 14.8v3.6m-3 0h6m-8.3 2.7h10.6"/>',
    letterboxd: '<g stroke="none"><circle cx="4.7" cy="12" r="4.7" fill="#ff8517"/><circle cx="19.3" cy="12" r="4.7" fill="#49ace4"/><circle cx="12" cy="12" r="4.7" fill="#00be68"/><path d="M8.35 9.04a4.7 4.7 0 0 1 0 5.92 4.7 4.7 0 0 1 0-5.92m7.3 0a4.7 4.7 0 0 1 0 5.92 4.7 4.7 0 0 1 0-5.92" fill="white"/></g>',
    chevron: '<path d="m6 9 6 6 6-6"/>',
    back: '<path d="m15 5-7 7 7 7"/>',
    forward: '<path d="m9 5 7 7-7 7"/>',
    close: '<path d="m6 6 12 12M18 6 6 18"/>',
    check: '<path d="m4.5 12 5 5L20 6.5"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-9v.2"/>',
    plus: '<path d="M12 4.5v15m-7.5-7.5h15"/>',
    play:
      '<path d="m7 4.8 12 7.2-12 7.2z" fill="currentColor" stroke-width="1"/>',
    sparkle:
      '<path d="m12 1 2.4 7 7 2.4-7 2.4-2.4 7-2.4-7-7-2.4 7-2.4z" fill="currentColor" stroke="none"/><path d="m19 16 1 2.5 2.5 1-2.5 1-1 2.5-1-2.5-2.5-1 2.5-1z" fill="currentColor" stroke="none"/>',
    film:
      '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M7 3v18m10-18v18M3 8h4m-4 8h4m10-8h4m-4 8h4"/>',
    tomato:
      '<path fill="currentColor" stroke="none" d="M11.8 7c-3.6-2.8-9-.5-9 5.3 0 5.1 3.6 9.4 9.1 9.4 5.3 0 9.2-4.6 9.2-9.5 0-5.6-5.5-7.9-9.3-5.2Z"/><path fill="currentColor" stroke="none" d="M11.6 6C10.5 4.2 8.8 3 6.5 3.1L9 6.2 5.6 7.7l4.7.6 1.9 2.9 1.2-3 4.9.1-3.4-2.1 2.4-2.6-4 1.3 1.3-3-1.8-.3z"/>',
  };
  function icon(name) {
    return `<svg class="icon ${
      name === "tomato" || name === "popcorn" ? name : ""
    }" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${
      icons[name] || ""
    }</svg>`;
  }
  document
    .querySelectorAll("[data-icon]")
    .forEach((el) => (el.outerHTML = icon(el.dataset.icon)));
  const escapeMap = {
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  };
  const esc = (value) =>
    String(value ?? "").replace(/[&<>"']/g, (ch) => escapeMap[ch]);
  const fmt = (num) => num.toLocaleString("en-US");
  const date = (iso) =>
    new Date(iso).toLocaleDateString("en-US", {
      month: "short",
      day: "numeric",
      year: "numeric",
    });
  const runtime = (n) =>
    [
      Math.floor(n / 60) ? `${Math.floor(n / 60)}h` : "",
      n % 60 ? `${n % 60}m` : "",
    ]
      .filter(Boolean)
      .join(" ");
  const softTitle = (value) =>
    value
      .normalize("NFKD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase();
  const displayTitle = (movie) => movie.rtScorecard?.title || movie.rtTitle || movie.title;
  const watchlistActionLabel = (saved) => saved ? "Remove from watchlist" : "Add to watchlist";
  const localPosters = new Set(window.GOODREEL_POSTERS || []);
  const moviesById = new Map(catalog.movies.map((m) => [m.id, m]));
  const accolades = window.GOODREEL_ACCOLADES;
  const accoladeInputs = Array.from(document.querySelectorAll("#accolades input"));
  const accoladeLists = new Map();
  if (accolades) {
    for (const input of accoladeInputs) {
      accoladeLists.set(input.value, {
        label: input.labels[0].textContent.trim(),
        films: new Set(accolades[input.value]),
      });
    }
    $("#accolades").hidden = false;
  }
  function accoladeId(movie) {
    // The verified Isao Takahata listing carries another film's IMDb ID at JustWatch.
    if (movie.id === "tm54176" && movie.imdbId === "tt2531252" &&
        movie.rtPath === "/m/grave_of_the_fireflies") return "tt0095327";
    return movie.imdbId;
  }
  function matchesAccolades(movie) {
    if (!state.accolades.length) return true;
    const id = accoladeId(movie);
    const included = (key) => accoladeLists.get(key).films.has(id);
    return state.matchAll ? state.accolades.every(included) : state.accolades.some(included);
  }
  const providerMarks = {
    Netflix: ["N", "#df2631"],
    "Prime Video": ["prime", "#1479ab"],
    "Disney+": ["D+", "#375bb7"],
    Hulu: ["hulu", "#0b794d"],
    "HBO Max": ["max", "#161619"],
    "Apple TV": ["tv", "#343531"],
    Peacock: ["P", "#262526"],
    "Paramount+": ["P+", "#175db6"],
  };
  const storeForService = {
    "Prime Video": "Amazon Video",
    "Apple TV": "Apple TV Store",
  };
  const library = new Map();
  const keyPrefix = "goodreel.movie.";
  let canSave = true;
  function readLibrary() {
    try {
      const items = new Map();
      for (let i = 0; i < localStorage.length; i++) {
        const key = localStorage.key(i);
        if (!key?.startsWith(keyPrefix)) continue;
        try {
          const item = JSON.parse(localStorage.getItem(key));
          if (
            item?.movie?.id === key.slice(keyPrefix.length) &&
            (item.saved || item.seen)
          )
            items.set(item.movie.id, item);
        } catch {
          /* Skip a damaged entry. */
        }
      }
      library.clear();
      items.forEach((value, key) => library.set(key, value));
    } catch {
      canSave = false;
    }
  }
  readLibrary();
  const catalogYears = new Set(catalog.movies.map((movie) => movie.year).filter(Number.isInteger));
  for (const entry of library.values()) {
    if (Number.isInteger(entry.movie.year)) catalogYears.add(entry.movie.year);
  }
  const firstYear = Math.min(...catalogYears);
  const lastYear = Math.max(...catalogYears);
  const yearPicker = $("#release-year");
  const yearDialog = $("#year-dialog");
  const filtersDialog = $("#filters-dialog");
  for (let year = lastYear; year >= firstYear; year--) {
    yearPicker.add(new Option(String(year), String(year)));
  }
  const movieById = (id) => moviesById.get(id) || library.get(id)?.movie;
  const viewNames = {
    discover: "Movie explorer",
    watchlist: "Watchlist",
    seen: "Seen movies",
  };
  const state = {
    view: "discover",
    score: 90,
    meter: "tomatometer",
    accolades: [],
    matchAll: false,
    minCounts: {},
    service: "",
    genre: "",
    fromYear: null,
    throughYear: null,
    runtime: "",
    sort: "popular",
    unseen: true,
    includePaid: false,
    query: "",
    limit: PAGE_SIZE,
  };
  let visible = [],
    detailId = null,
    detailPosition = -1,
    toastTimer;
  const dialog = $("#dialog");
  const dialogBody = $("#dialog-body");
  function notify(message) {
    const toast = $("#toast");
    toast.textContent = message;
    toast.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toast.classList.remove("show"), 2300);
  }
  function poster(m) {
    if (localPosters.has(m.id))
      return `assets/posters/${encodeURIComponent(m.id)}.jpg`;
    if (!m.poster?.startsWith("/poster/")) return "";
    return (
      "https://images.justwatch.com" +
      m.poster.replace("{profile}", "s332").replace("{format}", "jpg")
    );
  }
  function placeholder(title) {
    return `<span class="missing-art">${icon("film")}<span>${esc(
      title
    )}</span></span>`;
  }
  function posterTag(m, lazy = true) {
    const url = poster(m);
    return url
      ? `<img class="poster-loading" src="${esc(url)}" alt="" data-poster-title="${esc(displayTitle(m))}" ${
          lazy ? 'loading="lazy"' : ""
        } decoding="async">`
      : placeholder(displayTitle(m));
  }
  document.addEventListener("load", (event) => {
    if (event.target instanceof HTMLImageElement) event.target.classList.remove("poster-loading");
  }, true);
  document.addEventListener(
    "error",
    (event) => {
      if (
        event.target instanceof HTMLImageElement &&
        event.target.hasAttribute("data-poster-title")
      ) {
        event.target.outerHTML = placeholder(event.target.dataset.posterTitle);
      }
    },
    true
  );
  const rating = (m, meter) => m[meters[meter].field];
  function qualifyingScore(m) {
    if (state.meter === "any") return Math.max(m.score ?? 0, m.audience ?? 0);
    if (state.meter !== "both") return rating(m, state.meter);
    return Number.isInteger(m.score) && Number.isInteger(m.audience) ? Math.min(m.score, m.audience) : null;
  }
  function meetsMinimumScore(m, minimum) {
    const score = qualifyingScore(m);
    return Number.isInteger(score) && score >= minimum;
  }
  const meterLabel = () => state.meter === "both" ? "Both meters" : meters[state.meter].label;
  function countMinimum(m, meter) {
    return m.rtScorecard?.[meters[meter].countField] ?? m.archivedCounts?.[meters[meter].field]?.count;
  }
  function countLabel(m, meter) {
    const card = m.rtScorecard;
    if (meter === "popcornmeter" && card?.audienceCountLabel) return card.audienceCountLabel.toLowerCase();
    const n = countMinimum(m, meter);
    if (!Number.isInteger(n)) return "Count unavailable";
    const unit = meter === "tomatometer" ? "review" : "rating";
    const archived = m.archivedCounts?.[meters[meter].field];
    const year = archived ? ` (${archived.date.slice(0, 4)})` : "";
    return `${fmt(n)} ${unit}${n === 1 ? "" : "s"}${year}`;
  }
  function cardScore(m, meter) {
    const value = rating(m, meter);
    const percentage = Number.isInteger(value) ? value + "%" : "";
    const { icon: symbol, title } = meters[meter];
    const description = title + " " + (percentage || "unavailable");
    return `<span class="score" role="img" aria-label="${esc(description)}" title="${esc(description)}">${icon(symbol)}${percentage || "—"}</span>`;
  }
  function card(m) {
    const id = esc(m.id);
    const title = esc(displayTitle(m));
    const saved = !!library.get(m.id)?.saved;
    return `<article class="movie-card" data-id="${id}">
      <h2 class="card-heading" aria-labelledby="card-title-${id}">
        <button type="button" class="poster-open" data-action="detail" aria-haspopup="dialog"
          aria-label="View ${title} details" aria-describedby="card-scores-${id}">
          ${posterTag(m)}
          <span class="card-overlay">
            <span class="card-title" id="card-title-${id}" title="${title}">${title}</span>
            <span class="card-scores" id="card-scores-${id}">${meterGroups.both.map((meter) => cardScore(m, meter)).join("")}</span>
          </span>
        </button>
      </h2>
      ${state.view === "discover" ? `<button type="button" class="card-watchlist" data-action="saved"
        aria-label="Save ${title} to watchlist" aria-pressed="${saved}" title="${watchlistActionLabel(saved)}">${icon("bookmark")}</button>` : ""}
    </article>`;
  }
  function switchView(view, params = new URLSearchParams()) {
    if (!Object.hasOwn(viewNames, view)) view = "discover";
    state.view = view;
    const discover = view === "discover";
    const filters = discover ? params : new URLSearchParams();
    const selected = new Set(filters.getAll("accolade"));
    state.accolades = Array.from(accoladeLists.keys()).filter((key) => selected.has(key));
    state.matchAll = state.accolades.length > 1 && filters.get("match") === "all";
    const mode = filters.get("meter");
    state.meter = Object.hasOwn(meterGroups, mode) ? mode : "tomatometer";
    for (const [key, meter] of Object.entries(meters)) {
      const override = filters.get(meter.param);
      state.minCounts[key] = meter.cutoffs.find((n) => String(n) === override) ?? meter.defaultCount;
    }
    const min = Number(filters.get("min"));
    // Older shared links used min=81 for the lower score filter.
    state.score = !discover || min === 80 || min === 81 ? 80 : 90;
    const length = filters.get("runtime");
    state.runtime = Object.hasOwn(runtimeRanges, length) ? length : "";
    $("#runtime").value = state.runtime;
    state.query = filters.get("q") || "";
    const exact = filters.get("year");
    const single = exact && !yearError(exact, exact) ? exact : "";
    const from = single || filters.get("from") || "";
    const through = single || filters.get("through") || "";
    const valid = !yearError(from, through);
    state.fromYear = valid && from ? Number(from) : null;
    state.throughYear = valid && through ? Number(through) : null;
    if (yearDialog.open) yearDialog.close();
    if (filtersDialog.open) filtersDialog.close();
    updateYearControl();
    state.includePaid = filters.has("paid") ? filters.get("paid") === "1" : !discover;
    state.unseen = filters.has("unseen") ? filters.get("unseen") === "1" : discover;
    const sort = params.get("sort");
    state.sort = Array.from($("#sort").options).some((option) => option.value === sort) ? sort : "popular";
    state.limit = PAGE_SIZE;
    $("#search").value = state.query;
    $("#include-paid").checked = state.includePaid;
    for (const key of ["genre", "service"]) {
      const select = $("#" + key);
      select.value = filters.get(key) || "";
      if (!select.value || (select.selectedOptions[0]?.dataset.store && !state.includePaid)) select.value = "";
      state[key] = select.value;
    }
    $("#unseen").checked = state.unseen;
    document.body.classList.toggle("library-view", !discover);
    const sortPicker = $(".sort-picker");
    const sortContainer = $(discover ? ".shelf-footer" : ".section-top");
    if (sortPicker.parentElement !== sortContainer) sortContainer.append(sortPicker);
    if (!discover || min === 81) syncSearch();
    render();
  }
  function matchesDiscoverFilters(m, includePaid = state.includePaid, applyMinCounts = true) {
    if (state.unseen && library.get(m.id)?.seen) return false;
    if (!matchesAccolades(m)) return false;
    if (state.meter !== "any" && !meetsMinimumScore(m, state.score)) return false;
    if (applyMinCounts && meterGroups[state.meter].some((meter) =>
      state.minCounts[meter] > 0 && !(countMinimum(m, meter) >= state.minCounts[meter])
    )) return false;
    if (state.runtime) {
      const [minMinutes, maxMinutes] = runtimeRanges[state.runtime];
      if (!Number.isFinite(m.minutes) || m.minutes < minMinutes || m.minutes > maxMinutes) return false;
    }
    if (state.fromYear || state.throughYear) {
      if (
        !m.year ||
        (state.fromYear && m.year < state.fromYear) ||
        (state.throughYear && m.year > state.throughYear)
      )
        return false;
    }
    const hasSubscription = state.service
      ? Object.hasOwn(m.services, state.service)
      : Object.keys(m.services).length > 0;
    const stores = m.stores || {};
    const hasPaid = includePaid && (state.service
      ? Object.hasOwn(stores, storeForService[state.service] || state.service)
      : Object.keys(stores).length > 0);
    if (!hasSubscription && !hasPaid) return false;
    return (
      (!state.genre || m.genres.includes(state.genre)) &&
      (!state.query || [m.title, displayTitle(m)].some((title) => softTitle(title).includes(softTitle(state.query.trim()))))
    );
  }
  function order(a, b) {
    if (state.sort === "title") return displayTitle(a).localeCompare(displayTitle(b));
    if (state.sort === "score") {
      const diff = (qualifyingScore(b) ?? -1) - (qualifyingScore(a) ?? -1);
      if (diff) return diff;
    }
    const countMeter = sortByCount[state.sort];
    if (countMeter) {
      const diff = (countMinimum(b, countMeter) ?? -1) - (countMinimum(a, countMeter) ?? -1);
      if (diff) return diff;
    }
    if (state.sort === "newest" && a.year !== b.year)
      return (b.year || 0) - (a.year || 0);
    return (b.popularity ?? 0) - (a.popularity ?? 0) || displayTitle(a).localeCompare(displayTitle(b));
  }
  function renderEmpty() {
    if (state.view !== "discover") {
      const seen = state.view === "seen";
      $("#empty").innerHTML = `${icon(seen ? "eye" : "bookmark")}
        <h2>${seen ? "Your viewing history starts here" : "Your watchlist is empty"}</h2>
        <p>${seen ? "Mark movies as seen to keep track of what you’ve watched." : "Select the bookmark on a poster in Discover to save it here."}</p>
        <button type="button" class="secondary-button" data-view="discover">Discover movies</button>`;
      return;
    }
    const active = meterGroups[state.meter];
    if (active.some((meter) => state.minCounts[meter] > 0) && catalog.movies.some((m) => matchesDiscoverFilters(m, state.includePaid, false))) {
      const units = active.map((meter) => meters[meter].unit).join(" or ");
      $("#empty").innerHTML = `${icon("reviewers")}<h2>No movies meet the minimum count</h2><p>Include movies with fewer ${units} or an unavailable count.</p><button class="secondary-button" id="any-count">Use any count</button>`;
      $("#any-count").onclick = () => setMinCount(active, 0);
      return;
    }
    if (!state.includePaid && catalog.movies.some((m) => matchesDiscoverFilters(m, true))) {
      $("#empty").innerHTML = `${icon(
        "search"
      )}<h2>Available to rent or buy</h2><p>There are paid streaming options that match your filters.</p><button class="secondary-button" id="show-paid">Show rentals and purchases</button>`;
      $("#show-paid").onclick = () => $("#include-paid").click();
      return;
    }
    $("#empty").innerHTML = `${icon("search")}<h2>No matching movies</h2>
      <p>Try fewer filters or a different search.</p>
      <button class="secondary-button" id="reset">Reset filters</button>`;
    $("#reset").onclick = () => {
      switchView("discover");
      state.score = 80;
      state.unseen = false;
      $("#unseen").checked = false;
      syncSearch();
      render();
    };
  }
  function ratingsSummary() {
    if (state.meter === "any") return "Any";
    const source = state.meter === "both" ? "Both" : meters[state.meter].group;
    const parts = [source, `${state.score}%+`];
    for (const key of meterGroups[state.meter]) {
      const min = state.minCounts[key];
      if (min) parts.push(`${fmt(min)}+ ${key === "tomatometer" ? "reviews" : "ratings"}`);
    }
    return parts.join(" · ");
  }
  function discoverHeading() {
    let title = "";
    const parts = [];
    const add = (label, short) => parts.push({ label, short });

    // Name the shelf after one selection and summarize the other changes from Discover.
    if (state.accolades.length === 1) {
      const [award] = state.accolades;
      title = accoladeLists.get(award).label;
      if (award === "nominee" || award === "winner") title += "s";
    } else if (state.accolades.length > 1) {
      add(`${state.accolades.length} accolades (match ${state.matchAll ? "all" : "any"})`);
    }
    if (state.service) {
      if (title) add(state.service);
      else title = "Movies on " + state.service;
    }
    if (state.genre) {
      if (title) add(state.genre);
      else title = state.genre === "Made in Europe" ? "Movies made in Europe" : state.genre + " movies";
    }
    if (state.runtime) add($("#runtime").selectedOptions[0].text);
    if (state.meter === "any") {
      add("Any score");
    } else if (state.meter === "both") {
      add(`Critics & audience ${state.score}%+`, `Both ${state.score}%+`);
    } else if (state.meter !== "tomatometer" || state.score !== 90) {
      add(`${meters[state.meter].group} ${state.score}%+`);
    }
    for (const key of meterGroups[state.meter]) {
      const minimum = state.minCounts[key];
      if (minimum === meters[key].defaultCount) continue;
      const unit = key === "tomatometer" ? "review" : "rating";
      add(minimum ? `${fmt(minimum)}+ ${unit}s` : `Any ${unit} count`);
    }
    if (state.includePaid) add("Rentals included", "Rentals");
    if (!state.unseen) add("Seen included");
    return { title, parts };
  }
  function renderHeading() {
    const discover = state.view === "discover";
    const full = discover && visible.length === catalog.movies.length;
    const { title, parts } = discover && !full ? discoverHeading() : { title: "", parts: [] };
    const year = discover && !title && singleYear();
    $(".shelf-heading").classList.toggle("pick-heading", Boolean(year));
    const fallback = year ? `${year} releases` : viewNames[state.view];
    $("#section-title").textContent = full ? "Full catalog" : title || fallback;

    const summary = $("#filter-summary");
    summary.hidden = !title && !parts.length;
    if (summary.hidden) return;
    parts.unshift({ label: $("#movie-count").textContent });
    const labels = parts.map(part => part.label);
    summary.setAttribute("aria-label", [...labels, "Edit filters"].join(", "));
    if (parts.length > 4) {
      const remaining = parts.length - 3;
      parts.splice(3, remaining, { label: `+${remaining} more` });
    }
    summary.innerHTML = parts.map(({ label, short }, index) => {
      const text = short
        ? `<span class="wide-label">${esc(label)}</span><span class="short-label">${esc(short)}</span>`
        : esc(label);
      return `<span>${text}${index === parts.length - 1 ? icon("chevron") : ""}</span>`;
    }).join("");
  }
  function renderDiscoverFilters() {
    for (const input of accoladeInputs) input.checked = state.accolades.includes(input.value);
    $("#accolade-match").hidden = state.accolades.length < 2;
    $("#accolade-match").value = state.matchAll ? "all" : "any";
    $("#reset-accolades").hidden = !state.accolades.length;
    const honors = state.accolades.map((key) => accoladeLists.get(key).label);
    $("#accolades-summary").textContent = honors.length > 1 ? `${honors.length} selected` : honors[0] || "Any";
    $("#ratings-summary").textContent = ratingsSummary();
    $(".score-limits").hidden = state.meter === "any";
    for (const radio of document.querySelectorAll("#ratings input")) {
      radio.checked = radio.value === String(state.minCounts[radio.name] ?? state[radio.name]);
    }
    for (const picker of document.querySelectorAll("[data-count-for]")) {
      picker.hidden = !meterGroups[state.meter].includes(picker.dataset.countFor);
    }
    for (const option of $("#service").options) {
      if (option.dataset.store)
        option.hidden = option.disabled = !state.includePaid;
    }
    $("#filter-sort").value = state.sort;
    for (const select of document.querySelectorAll(".filter-fields select")) {
      select.parentElement.querySelector(".filter-value").textContent = select.selectedOptions[0].text;
    }
    $("#show-results span").textContent = "Show " + $("#movie-count").textContent;
  }
  function render() {
    const discover = state.view === "discover";
    if (discover) {
      visible = catalog.movies.filter((movie) => matchesDiscoverFilters(movie));
    } else {
      const flag = state.view === "seen" ? "seen" : "saved";
      visible = Array.from(library.values())
        .filter((entry) => entry[flag])
        .map((entry) => movieById(entry.movie.id));
    }
    visible.sort(order);
    $("#movie-count").textContent = `${fmt(visible.length)} ${visible.length === 1 ? "movie" : "movies"}`;
    renderHeading();
    $("#sort").value = state.sort;
    if (discover) renderDiscoverFilters();
    document.querySelectorAll(".nav-link").forEach((el) => {
      const active = el.dataset.view === state.view;
      el.classList.toggle("active", active);
      if (active) el.setAttribute("aria-current", "page");
      else el.removeAttribute("aria-current");
    });
    renderLibraryCounts();
    $("#movies").innerHTML = visible.slice(0, state.limit).map(card).join("");
    $("#empty").hidden = visible.length > 0;
    if (!visible.length) renderEmpty();
    renderPagination();
  }
  function renderLibraryCounts() {
    for (const [selector, flag] of [
      ["#watch-count", "saved"],
      ["#seen-count", "seen"],
    ]) {
      const count = Array.from(library.values()).filter((v) => v[flag]).length;
      $(selector).textContent = count ? fmt(count) : "";
    }
  }
  function renderPagination() {
    $("#more-wrap").hidden = visible.length <= state.limit;
    $("#progress").textContent = `Showing ${fmt(
      Math.min(visible.length, state.limit)
    )} of ${fmt(visible.length)}`;
  }
  function toggle(id, flag) {
    const m = movieById(id);
    if (!m) return;
    const row = { ...library.get(id) };
    row[flag] = !row[flag];
    if (moviesById.has(id)) {
      row.movie = m;
      row.asOf = catalog.offersUpdated || catalog.updated;
    }
    const keep = row.saved || row.seen;
    if (keep) library.set(id, row);
    else library.delete(id);
    try {
      if (keep) localStorage.setItem(keyPrefix + id, JSON.stringify(row));
      else localStorage.removeItem(keyPrefix + id);
    } catch {
      canSave = false;
    }
    const message =
      flag === "seen"
        ? row.seen
          ? "Marked as seen"
          : "Marked as unseen"
        : row.saved
        ? "Added to watchlist"
        : "Removed from watchlist";
    notify(
      canSave
        ? message
        : `${message} for this session. Browser storage is unavailable.`
    );
    if (state.view === "discover" && flag === "saved") {
      const bookmark = $(`#movies [data-id="${CSS.escape(id)}"] .card-watchlist`);
      if (bookmark) {
        bookmark.setAttribute("aria-pressed", String(row.saved));
        bookmark.title = watchlistActionLabel(row.saved);
      }
      renderLibraryCounts();
    } else {
      render();
    }
    if (detailId === id && dialog.open) updateDetailActions(row);
  }
  function showDialog(name) {
    dialog.classList.toggle("movie-dialog", detailId !== null);
    dialog.setAttribute("aria-label", name);
    if (!dialog.open) {
      dialog.showModal();
      dialog.scrollTop = 0;
    }
  }
  const dollars = new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
  });
  function storeRow([name, offers], kinds, editions) {
    const links = kinds.map((kind) => {
      if (!offers[kind]) return "<td>—</td>";
      const { url, price } = offers[kind];
      const action = kind === "rent" ? "Rent" : "Buy";
      const edition = editions?.[name]?.[kind];
      const amount = Number.isFinite(price) ? dollars.format(price) : "";
      const label = [action, edition, amount, "on " + name].filter(Boolean).join(" ");
      return `<td><a class="service-link" href="${esc(url)}" target="_blank" rel="noopener noreferrer" aria-label="${esc(label)}">
        ${amount || action}${edition ? `<small>${esc(edition)}</small>` : ""}
      </a></td>`;
    });
    return `<tr class="store-row"><th scope="row">${esc(name)}</th>${links.join("")}</tr>`;
  }
  function rentalOptions(stores, editions) {
    const kinds = ["rent", "buy"].filter((kind) => stores.some(([, offers]) => offers[kind]));
    if (!kinds.length) return "";
    const heading = kinds.length === 2 ? "Rent or buy" : kinds[0] === "rent" ? "Rent" : "Buy";
    const prices = stores.flatMap(([, offers]) => kinds.map((kind) => offers[kind]?.price)).filter(Number.isFinite);
    const lowest = prices.length ? "From " + dollars.format(Math.min(...prices)) : "";
    return `<details class="rental-options">
      <summary>${icon("ticket")}${heading}<span class="offer-label">${lowest}</span>${icon("chevron")}</summary>
      <table aria-label="U.S. rental and purchase options">
        <thead><tr><th scope="col">Store</th>${kinds.map((k) => `<th scope="col">${k === "rent" ? "Rent" : "Buy"}</th>`).join("")}</tr></thead>
        <tbody>${stores.map(entry => storeRow(entry, kinds, editions)).join("")}</tbody>
      </table>
    </details>`;
  }
  function detailRating(m, meter) {
    const { group, label, icon: symbol, field } = meters[meter];
    const value = rating(m, meter);
    const count = countLabel(m, meter);
    const archived = m.archivedCounts?.[field];
    const source = archived ? "Count recorded " + archived.date + " · " + archived.source
      : m.rtScorecard?.checked ? "Scorecard checked " + m.rtScorecard.checked + " UTC" : "";
    const percentage = Number.isInteger(value) ? `${value}<small>%</small>` : '<span role="img" aria-label="Score unavailable">—</span>';
    return `<div class="detail-rating" title="${esc([label, source].filter(Boolean).join(". "))}">
      <dt>${icon(symbol)}<span class="detail-score">${percentage}</span>${group}</dt>
      <dd class="review-count">${esc(count)}</dd>
    </div>`;
  }
  function viewingOptions(m, current) {
    const services = current ? Object.entries(m.services || {}) : [];
    const stores = current && state.includePaid ? Object.entries(m.stores || {}) : [];
    const subscriptions = services.map(([name, url]) => {
      const edition = m.editionInfo?.offers?.[name]?.stream;
      const label = [name, edition].filter(Boolean).join(" · ");
      const [mark, color] = providerMarks[name] || [name[0], "#343531"];
      return `<a class="subscription-link" href="${esc(url)}" target="_blank" rel="noopener noreferrer">
        <span class="provider-mark" aria-hidden="true" style="background:${color}">${esc(mark)}</span>
        <span>${esc(label)}</span><span class="offer-label">Subscription</span>${icon("arrow")}
      </a>`;
    }).join("");
    const paid = rentalOptions(stores, m.editionInfo?.offers);
    const unavailable = '<p class="source-note">No current U.S. listing for the selected viewing options.</p>';
    return `<section class="watch-options" aria-label="Where to watch">${subscriptions + paid || unavailable}</section>`;
  }
  function updateDetailActions(row) {
    const seen = dialogBody.querySelector('[data-action="seen"]');
    const saved = dialogBody.querySelector('[data-action="saved"]');
    seen.setAttribute("aria-pressed", String(!!row.seen));
    seen.title = row.seen ? "Mark as unseen" : "Mark as seen";
    seen.setAttribute("aria-label", seen.title);
    seen.innerHTML = icon(row.seen ? "check" : "eye") + (row.seen ? "Seen" : "Mark as seen");
    saved.setAttribute("aria-pressed", String(!!row.saved));
    saved.title = watchlistActionLabel(row.saved);
    saved.setAttribute("aria-label", saved.title);
    saved.innerHTML = row.saved ? icon("saved") + "In watchlist"
      : icon("bookmark") + '<span><span class="save-prefix">Add to </span>watchlist</span>';
  }
  function movieAbout(m, title, directors, current, asOf) {
    const rt = /^\/m\/[a-zA-Z0-9_-]+$/.test(m.rtPath)
      ? "https://www.rottentomatoes.com" + m.rtPath
      : "https://www.rottentomatoes.com/search?search=" + encodeURIComponent(m.title);
    const checked = m.rtScorecard?.checked;
    const description = (m.description || "").trim();
    // Prefer a complete opening sentence. Keep the original text available in full.
    const preview = description.length <= 160 ? description
      : description.match(/^.{65,160}?[.!?](?=\s)/s)?.[0] || description.slice(0, 138).replace(/\s+\S*$/, "") + "…";
    return `<section class="detail-about" aria-label="About this movie">
      <p class="detail-description"><span>${esc(preview)}</span>
        <button class="read-more" type="button" aria-expanded="false" aria-controls="detail-extra">${description ? "More" : "More details"}</button>
      </p>
      <div id="detail-extra" hidden>
        ${directors.length > 2 ? `<p>Directed by ${esc(directors.join(", "))}</p>` : ""}
        ${title !== m.title ? `<p>Also listed as ${esc(m.title)}</p>` : ""}
        ${m.genres?.length ? `<p>${esc(m.genres.join(" · "))}</p>` : ""}
        ${current && m.editionInfo?.note ? `<p>${esc(m.editionInfo.note)}</p>` : ""}
        <p>U.S. listings via <a href="https://www.justwatch.com${esc(m.path)}" target="_blank" rel="noopener noreferrer">JustWatch</a>${asOf ? " · " + esc(date(asOf)) : ""}</p>
        <p><a href="${esc(rt)}" target="_blank" rel="noopener noreferrer">${m.rtPath ? "View scores on Rotten Tomatoes" : "Find on Rotten Tomatoes"}</a>${checked ? " · Checked " + esc(date(checked + "T12:00:00")) : ""}</p>
        ${m.yearSource === "Rotten Tomatoes" ? "<p>Release year from the matched Rotten Tomatoes scorecard.</p>" : ""}
      </div>
    </section>`;
  }
  function showDetails(m) {
    detailId = m.id;
    const row = library.get(m.id) || {};
    const current = moviesById.has(m.id);
    const title = displayTitle(m);
    const meta = [m.year, m.minutes > 0 && runtime(m.minutes), m.rating].filter(Boolean);
    const directors = m.directors?.length ? m.directors : [m.rtScorecard?.director].filter(Boolean);
    const byline = directors.length > 2 ? directors[0] + " +" + (directors.length - 1) : directors.join(" & ");
    const asOf = current ? catalog.offersUpdated || catalog.updated : row.asOf;
    const detailMeters = state.meter === "popcornmeter" ? ["popcornmeter", "tomatometer"] : meterGroups.both;
    const id = accoladeId(m);
    const marks = {nominee: "laurels", winner: "trophy", "sight-sound": "eye", letterboxd: "letterboxd"};
    const honors = Array.from(accoladeLists)
      .filter(([key, list]) => list.films.has(id) && (key !== "nominee" || !accoladeLists.get("winner").films.has(id)))
      .map(([key, list]) => `<li class="${key}">${icon(marks[key])}${esc(list.label)}</li>`).join("");
    dialogBody.innerHTML = `<div class="movie-details" data-id="${esc(m.id)}">
      <header class="detail-header">
        <div class="detail-art">${posterTag(m, false)}</div>
        <div class="detail-heading">
          <h2${title.length > 60 ? ' class="long-title"' : ""}>${esc(title)}</h2>
          ${meta.length ? `<p class="detail-meta">${meta.map(part => `<span>${esc(part)}</span>`).join("")}</p>` : ""}
          ${byline ? `<p class="detail-director">Directed by <strong>${esc(byline)}</strong></p>` : ""}
        </div>
        <dl class="detail-ratings" aria-label="Rotten Tomatoes">${detailMeters.map(meter => detailRating(m, meter)).join("")}</dl>
      </header>
      ${movieAbout(m, title, directors, current, asOf)}
      ${honors ? `<ul class="detail-accolades" aria-label="Accolades">${honors}</ul>` : ""}
      ${viewingOptions(m, current)}
      <div class="detail-actions">
        <button type="button" class="primary-button" data-action="saved"></button>
        <button type="button" class="secondary-button" data-action="seen"></button>
      </div>
    </div>`;
    const more = dialogBody.querySelector(".read-more");
    const synopsis = more.previousElementSibling;
    const excerpt = synopsis.textContent;
    const moreLabel = more.textContent;
    more.onclick = () => {
      const extra = $("#detail-extra");
      extra.hidden = !extra.hidden;
      synopsis.textContent = extra.hidden ? excerpt : m.description;
      more.textContent = extra.hidden ? moreLabel : "Less";
      more.setAttribute("aria-expanded", String(!extra.hidden));
    };
    updateDetailActions(row);
    showDialog(title);
  }
  function goTo(view) {
    const url = new URL(location.href);
    url.hash = view;
    url.searchParams.delete("q");
    url.searchParams.delete("paid");
    url.searchParams.delete("from");
    url.searchParams.delete("through");
    url.searchParams.delete("year");
    url.searchParams.delete("genre");
    url.searchParams.delete("service");
    url.searchParams.delete("unseen");
    url.searchParams.delete("runtime");
    url.searchParams.delete("min");
    url.searchParams.delete("accolade");
    url.searchParams.delete("match");
    if (url.href !== location.href) history.pushState(null, "", url);
    switchView(view, url.searchParams);
    window.scrollTo({ top: 0 });
  }
  document.addEventListener("click", (event) => {
    const el = event.target.closest("button,a.brand") || event.target.closest(".movie-card")?.querySelector(".poster-open");
    if (!el) return;
    if (el.classList.contains("brand")) {
      event.preventDefault();
      goTo("discover");
      return;
    }
    if (el.dataset.view) {
      goTo(el.dataset.view);
      return;
    }
    const id = el.closest("[data-id]")?.dataset.id;
    if (!id || !el.dataset.action) return;
    const action = el.dataset.action;
    if (action === "detail") {
      detailPosition = visible.findIndex((movie) => movie.id === id);
      showDetails(movieById(id));
    }
    else if (["seen", "saved"].includes(action)) {
      toggle(id, action);
      el.focus({ preventScroll: true });
    }
  });
  for (const trigger of [$("#open-filters"), $("#filter-summary")]) {
    trigger.onclick = () => filtersDialog.showModal();
  }
  filtersDialog.addEventListener("close", () => {
    // Removing the last filter can hide the button that opened the dialog.
    if (!filtersDialog.open && state.view === "discover" && $("#filter-summary").hidden)
      $("#open-filters").focus({ preventScroll: true });
  });
  filtersDialog.addEventListener("cancel", (event) => {
    const section = filtersDialog.querySelector("details[open]");
    if (!section) return;
    event.preventDefault();
    section.open = false;
    section.querySelector("summary").focus();
  });
  $("#show-results").onclick = () => filtersDialog.close();
  $("#full-catalog").onclick = () => {
    switchView("discover", new URLSearchParams({ meter: "any", paid: "1", unseen: "0" }));
    syncSearch(true);
  };
  function updateAccolades(keys) {
    state.accolades = keys;
    state.matchAll = keys.length > 1 && $("#accolade-match").value === "all";
    state.limit = PAGE_SIZE;
    syncSearch();
    render();
  }
  $("#accolades").onchange = () =>
    updateAccolades(accoladeInputs.filter((input) => input.checked).map((input) => input.value));
  $("#reset-accolades").onclick = () => {
    updateAccolades([]);
    accoladeInputs[0].focus();
  };
  for (const modal of [dialog, yearDialog, filtersDialog]) {
    modal.querySelector(".dialog-close").onclick = () => modal.close();
    modal.addEventListener("click", (event) => {
      if (event.target !== modal) return;
      const bounds = modal.getBoundingClientRect();
      if (
        event.clientX < bounds.left || event.clientX > bounds.right ||
        event.clientY < bounds.top || event.clientY > bounds.bottom
      ) modal.close();
    });
  }
  dialog.addEventListener("close", () => {
    if (dialog.open) return;
    if (detailId) {
      const shelf = $("#movies");
      const original = shelf.querySelector(`[data-id="${CSS.escape(detailId)}"]`);
      const neighbor = shelf.children[Math.min(detailPosition, shelf.children.length - 1)];
      const target = (original || neighbor)?.querySelector(".poster-open")
        || $(state.view === "discover" ? "#open-filters" : "#sort");
      target.focus({ preventScroll: true });
    }
    detailId = null;
    detailPosition = -1;
  });
  $("#more").onclick = () => {
    const start = state.limit;
    state.limit += PAGE_SIZE;
    $("#movies").insertAdjacentHTML("beforeend", visible.slice(start, state.limit).map(card).join(""));
    renderPagination();
    $("#movies")
      .children[start]?.querySelector(".poster-open")
      ?.focus({ preventScroll: true });
  };
  for (const [selector, key] of [
    ["#service", "service"],
    ["#genre", "genre"],
    ["#runtime", "runtime"],
    ["#sort", "sort"],
    ["#filter-sort", "sort"],
    ["#score-source", "meter"],
    ["#minimum-score", "score"],
  ]) {
    $(selector).onchange = (event) => {
      state[key] = key === "score" ? Number(event.target.value) : event.target.value;
      state.limit = PAGE_SIZE;
      syncSearch();
      render();
    };
  }
  function setMinCount(keys, value) {
    for (const key of keys) state.minCounts[key] = value;
    state.limit = PAGE_SIZE;
    syncSearch();
    render();
  }
  for (const picker of document.querySelectorAll("[data-count-for]")) {
    const key = picker.dataset.countFor;
    const meter = meters[key];
    picker.querySelector(".segments").innerHTML = meter.cutoffs.map((n) =>
      `<label><input type="radio" name="${key}" value="${n}">${n ? fmt(n) + "+" : "Any"}</label>`
    ).join("");
    picker.onchange = (event) => setMinCount([key], Number(event.target.value));
  }
  $("#unseen").onchange = (event) => {
    state.unseen = event.target.checked;
    state.limit = PAGE_SIZE;
    syncSearch();
    render();
  };
  function syncSearch(push = false) {
    if (location.protocol === "file:") return;
    const url = new URL(location.href);
    if (state.meter !== "tomatometer") url.searchParams.set("meter", state.meter);
    else url.searchParams.delete("meter");
    url.searchParams.delete("accolade");
    for (const key of state.accolades) url.searchParams.append("accolade", key);
    if (state.matchAll) url.searchParams.set("match", "all");
    else url.searchParams.delete("match");
    if (state.sort !== "popular") url.searchParams.set("sort", state.sort);
    else url.searchParams.delete("sort");
    for (const [key, meter] of Object.entries(meters)) {
      if (state.minCounts[key] !== meter.defaultCount) url.searchParams.set(meter.param, state.minCounts[key]);
      else url.searchParams.delete(meter.param);
    }
    if (state.view === "discover" && state.score !== 90) url.searchParams.set("min", state.score);
    else url.searchParams.delete("min");
    if (state.runtime) url.searchParams.set("runtime", state.runtime);
    else url.searchParams.delete("runtime");
    if (state.query) url.searchParams.set("q", state.query);
    else url.searchParams.delete("q");
    if (state.includePaid !== (state.view !== "discover"))
      url.searchParams.set("paid", state.includePaid ? "1" : "0");
    else url.searchParams.delete("paid");
    const year = singleYear();
    for (const [key, value] of Object.entries({
      year, from: !year && state.fromYear, through: !year && state.throughYear,
      genre: state.genre, service: state.service,
      unseen: state.unseen !== (state.view === "discover") && (state.unseen ? "1" : "0"),
    })) {
      if (value) url.searchParams.set(key, value);
      else url.searchParams.delete(key);
    }
    if (url.href !== location.href) {
      if (push) history.pushState(null, "", url);
      else history.replaceState(null, "", url);
    }
  }
  function yearError(from, through) {
    if ([from, through].some((value) => value && !/^[1-9]\d{3}$/.test(value))) {
      return "Enter a four-digit year or leave the field blank.";
    }
    return from && through && Number(from) > Number(through)
      ? "The end year must be the same as or later than the start year."
      : "";
  }
  function singleYear() {
    return state.fromYear === state.throughYear ? state.fromYear : null;
  }
  function updateYearControl() {
    const { fromYear, throughYear } = state;
    const year = singleYear();
    $("#year-from").value = fromYear ?? "";
    $("#year-through").value = throughYear ?? "";
    $("#year-error").hidden = true;
    const custom = $("#year-range-caption");
    const hasBounds = Boolean(fromYear || throughYear);
    const listedYear = year !== null && year >= firstYear && year <= lastYear;
    custom.hidden = !hasBounds || listedYear;
    if (!custom.hidden) {
      if (year) custom.textContent = String(year);
      else if (fromYear && throughYear) custom.textContent = `${fromYear}–${throughYear}`;
      else custom.textContent = fromYear ? `From ${fromYear}` : `Through ${throughYear}`;
    }
    yearPicker.value = listedYear ? String(year) : hasBounds ? "active" : "";
    $("#year-picker-label").textContent = yearPicker.selectedOptions[0].text;
    $(".year-filter").hidden = !year;
    if (!year) return;
    for (const button of document.querySelectorAll("[data-year-step]")) {
      const delta = Number(button.dataset.yearStep);
      const direction = delta < 0 ? "Previous" : "Next";
      button.disabled = delta < 0 ? year <= firstYear : year >= lastYear;
      const target = year + delta;
      const label = button.disabled ? `${direction} year` : `${direction} year (${target})`;
      button.title = label;
      button.setAttribute("aria-label", label);
    }
  }
  function applyYears(from, through, focus = yearPicker) {
    const error = yearError(from, through);
    if (error) {
      $("#year-error").textContent = error;
      $("#year-error").hidden = false;
      return;
    }
    state.fromYear = from ? Number(from) : null;
    state.throughYear = through ? Number(through) : null;
    state.limit = PAGE_SIZE;
    updateYearControl();
    if (yearDialog.open) yearDialog.close();
    syncSearch(true);
    render();
    (focus.disabled ? yearPicker : focus).focus({ preventScroll: true });
  }
  yearPicker.onchange = () => {
    const value = yearPicker.value;
    if (value === "range") {
      updateYearControl();
      yearDialog.showModal();
      $("#year-from").focus();
    } else {
      applyYears(value, value);
    }
  };
  for (const button of document.querySelectorAll("[data-year-step]")) {
    button.onclick = () => {
      const year = singleYear();
      if (!year || button.disabled) return;
      const target = String(year + Number(button.dataset.yearStep));
      applyYears(target, target, button);
    };
  }
  $("#year-form").onsubmit = (event) => {
    event.preventDefault();
    applyYears($("#year-from").value.trim(), $("#year-through").value.trim());
  };
  $("#clear-years").onclick = () => applyYears("", "");
  $("#year-form").oninput = () => {
    $("#year-error").hidden = true;
  };
  document.querySelectorAll(".year-presets button").forEach((button) => {
    button.onclick = () =>
      applyYears(button.dataset.from || "", button.dataset.through);
  });
  $("#include-paid").onchange = (event) => {
    state.includePaid = event.target.checked;
    if (!state.includePaid && $("#service").selectedOptions[0]?.dataset.store) {
      $("#service").value = state.service = "";
    }
    state.limit = PAGE_SIZE;
    syncSearch();
    render();
  };
  $("#search").oninput = (event) => {
    state.query = event.target.value;
    state.limit = PAGE_SIZE;
    syncSearch();
    render();
  };
  document.addEventListener("keydown", (event) => {
    if (
      event.key === "/" &&
      state.view === "discover" &&
      !dialog.open &&
      !yearDialog.open &&
      !filtersDialog.open &&
      !["INPUT", "SELECT", "TEXTAREA"].includes(
        document.activeElement.tagName
      ) &&
      !event.metaKey &&
      !event.ctrlKey
    ) {
      event.preventDefault();
      $("#search").focus();
    }
  });
  window.addEventListener("popstate", () =>
    switchView(location.hash.slice(1), new URLSearchParams(location.search))
  );
  window.addEventListener("storage", (event) => {
    if (event.key === null || event.key.startsWith(keyPrefix)) {
      readLibrary();
      render();
      if (detailId && dialog.open) {
        const row = library.get(detailId);
        if (row && !moviesById.has(detailId) && event.key === keyPrefix + detailId)
          showDetails(row.movie);
        else updateDetailActions(row || {});
      }
    }
  });
  const options = (selector, arr) =>
    arr.forEach((v) => $(selector).add(new Option(v, v)));
  $("#filter-sort").replaceChildren(...Array.from($("#sort").options, option => option.cloneNode(true)));
  options("#service", catalog.services);
  $(".paid-filter").hidden = !catalog.stores?.length;
  for (const name of catalog.stores || []) {
    if (Object.values(storeForService).includes(name)) continue;
    const option = new Option(name, name);
    option.dataset.store = "true";
    $("#service").add(option);
  }
  options(
    "#genre",
    Array.from(new Set(catalog.movies.flatMap((m) => m.genres))).sort()
  );
  function catalogInfo() {
    detailId = null;
    const scoreTotals = state.meter === "any" ? [] : Array.from(document.querySelectorAll("#minimum-score input"), (option) => {
      const minimum = Number(option.value);
      const count = catalog.movies.filter((movie) => meetsMinimumScore(movie, minimum)).length;
      return `<dt>${meterLabel()} · ${minimum}% and up</dt><dd>${fmt(count)} movies</dd>`;
    });
    dialogBody.innerHTML = `<div class="info-body"><h2>About the catalog</h2>
      <dl>
        <dt>Scores</dt><dd><a href="https://www.rottentomatoes.com/about" target="_blank" rel="noopener noreferrer">Rotten Tomatoes</a></dd>
        <dt>U.S. availability</dt><dd><a href="https://www.justwatch.com/us" target="_blank" rel="noopener noreferrer">JustWatch</a></dd>
        <dt>Catalog updated</dt><dd>${date(catalog.updated)}</dd>
        <dt>U.S. listings checked</dt><dd>${date(catalog.offersUpdated || catalog.updated)}</dd>
        <dt>Full catalog</dt><dd>${fmt(catalog.movies.length)} movies</dd>
        ${scoreTotals.join("")}
      </dl>
      ${accolades ? `<h3>Accolades</h3>
        <p><a href="https://awardsdatabase.oscars.org/" target="_blank" rel="noopener noreferrer">Best Picture</a>
          includes nominees through the ${accolades.oscarsThrough}th Academy Awards. Winners also count as nominees.</p>
        <p><a href="https://www.bfi.org.uk/sight-and-sound/greatest-films-all-time" target="_blank" rel="noopener noreferrer">Sight and Sound</a>
          includes the ${accolades.sightSoundYear} critics’ top 250, including ties.</p>
        <p><a href="https://letterboxd.com/official/list/letterboxds-top-500-films/" target="_blank" rel="noopener noreferrer">Letterboxd Top 250</a>
          uses the first 250 films in the official Top 500 as of ${date(accolades.letterboxdDate + "T12:00:00")}.</p>` : ""}
      </div>`;
    showDialog("About the catalog");
  }
  $("#catalog-info").onclick = catalogInfo;
  switchView(location.hash.slice(1), new URLSearchParams(location.search));
})();
