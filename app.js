(function startGoodreels() {
  "use strict";
  const $ = (selector) => document.querySelector(selector);
  const catalog = window.GOODREEL_CATALOG;
  if (!catalog?.movies?.length) {
    $("#movie-count").textContent = "Catalog unavailable";
    $("#empty").hidden = false;
    $("#empty").textContent =
      "Refresh the catalog and reopen Goodreels to browse movies.";
    return;
  }
  const PAGE_SIZE = 120;
  const runtimeRanges = {
    under90: [1, 89], under120: [1, 119], under150: [1, 149],
    "120plus": [120, Infinity], "180plus": [180, Infinity],
  };
  const meters = {
    tomatometer: {
      label: "Tomatometer", field: "score", icon: "tomato", title: "Rotten Tomatoes critics’ score",
      unit: "critic reviews", countField: "criticReviews", param: "criticMin", defaultCount: 40, cutoffs: [0, 40, 100],
    },
    popcornmeter: {
      label: "Popcornmeter", field: "audience", icon: "popcorn", title: "Rotten Tomatoes audience score",
      unit: "audience ratings", countField: "audienceCountMin", param: "audienceMin", defaultCount: 50, cutoffs: [0, 50, 100, 500],
    },
  };
  const meterGroups = {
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
  const localPosters = new Set(window.GOODREEL_POSTERS || []);
  const moviesById = new Map(catalog.movies.map((m) => [m.id, m]));
  const colors = {
    Netflix: "#df2631",
    "Prime Video": "#179bd5",
    "Disney+": "#375bb7",
    Hulu: "#129562",
    "HBO Max": "#5146ad",
    "Apple TV": "#343531",
    Peacock: "#c78911",
    "Paramount+": "#2772bf",
    "Amazon Video": "#179bd5",
    "Apple TV Store": "#343531",
    "Fandango at Home": "#b95622",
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
    toastTimer,
    refreshTimer;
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
      ? `<img src="${esc(url)}" alt="" data-poster-title="${esc(displayTitle(m))}" ${
          lazy ? 'loading="lazy"' : ""
        } decoding="async">`
      : placeholder(displayTitle(m));
  }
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
    if (state.meter !== "both") return rating(m, state.meter);
    return Number.isInteger(m.score) && Number.isInteger(m.audience) ? Math.min(m.score, m.audience) : null;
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
    const unit = meter === "tomatometer" ? "critic review" : "rating";
    const archived = m.archivedCounts?.[meters[meter].field];
    const year = archived ? ` (${archived.date.slice(0, 4)})` : "";
    return `${fmt(n)} ${unit}${n === 1 ? "" : "s"}${year}`;
  }
  function shortCount(m, meter) {
    const label = m.rtScorecard?.audienceCountLabel || "";
    if (meter === "popcornmeter") {
      const upper = /^fewer than ([\d,]+)/i.exec(label);
      if (upper) return "<" + upper[1];
    }
    const count = countMinimum(m, meter);
    if (!Number.isInteger(count)) return "—";
    const plus = meter === "popcornmeter" && label.includes("+") ? "+" : "";
    if (count >= 1000 && count % 100 === 0) return (count / 1000) + "k" + plus;
    return fmt(count) + plus;
  }
  function score(m, meter, compact = false) {
    const value = rating(m, meter);
    const hasScore = Number.isInteger(value);
    if (!compact && !hasScore) return "";
    const { label, icon: symbol } = meters[meter];
    const count = countLabel(m, meter);
    const archived = m.archivedCounts?.[meters[meter].field];
    const source = archived ? "Count recorded " + archived.date + " · " + archived.source
      : m.rtScorecard?.checked ? "Scorecard checked " + m.rtScorecard.checked + " UTC" : "";
    const description = label + " " + (hasScore ? value + "%" : "score unavailable") + ", " + count;
    const shownCount = compact ? "(" + shortCount(m, meter) + ")" : count;
    return `<span class="score-with-count${compact ? " card-score" : ""}" title="${esc([description, source].filter(Boolean).join(". "))}" aria-label="${esc(description)}"><span class="score">${icon(symbol)}${hasScore ? value + "%" : "—"}</span><span class="review-count">${esc(shownCount)}</span></span>`;
  }
  const providerDot = (name) =>
    `<span class="provider-dot" aria-hidden="true" style="--provider:${
      colors[name] || "#888"
    }"></span>`;
  function offerSummary(m) {
    if (!moviesById.has(m.id)) return "No current listing";
    const subscriptions = Object.keys(m.services);
    const included = state.service
      ? subscriptions.includes(state.service) && state.service
      : subscriptions[0];
    if (included) {
      const more = subscriptions.length - 1;
      return included + (more ? " +" + more : "");
    }
    const stores = m.stores || {};
    const name = storeForService[state.service] || state.service;
    const offers = name ? [stores[name]].filter(Boolean) : Object.values(stores);
    if (!state.includePaid || !offers.length) return "No current listing";
    const rent = offers.some(offer => offer.rent);
    const buy = offers.some(offer => offer.buy);
    const kind = rent && buy ? "Rent or buy" : rent ? "Rent" : "Buy";
    return name ? kind + " · " + name : kind;
  }
  function card(m) {
    const title = esc(displayTitle(m));
    const meta = [offerSummary(m), !singleYear() && m.year, m.minutes > 0 && runtime(m.minutes)].filter(Boolean);
    return `<article class="movie-card" data-id="${esc(m.id)}">
        <div class="art"><button class="poster-open" data-action="detail" aria-label="View ${title} details">${posterTag(m)}</button></div>
        <h2 class="card-title">${title}</h2>
        <div class="card-scores">${meterGroups.both.map((meter) => score(m, meter, true)).join("")}</div>
        <p class="card-meta">${meta.map(esc).join(" · ")}</p>
    </article>`;
  }
  function switchView(view, params = new URLSearchParams()) {
    if (!Object.hasOwn(viewNames, view)) view = "discover";
    state.view = view;
    const mode = params.get("meter");
    state.meter = Object.hasOwn(meterGroups, mode) ? mode : "tomatometer";
    for (const [key, meter] of Object.entries(meters)) {
      const override = params.get(meter.param);
      state.minCounts[key] = meter.cutoffs.find((n) => String(n) === override) ?? meter.defaultCount;
    }
    const min = Number(params.get("min"));
    state.score = [81, 90].includes(min) ? min : view === "discover" ? 90 : 81;
    const length = params.get("runtime");
    state.runtime = Object.hasOwn(runtimeRanges, length) ? length : "";
    $("#runtime").value = state.runtime;
    state.query = params.get("q") || "";
    const exact = params.get("year");
    const single = exact && !yearError(exact, exact) ? exact : "";
    const from = single || params.get("from") || "";
    const through = single || params.get("through") || "";
    const valid = !yearError(from, through);
    state.fromYear = valid && from ? Number(from) : null;
    state.throughYear = valid && through ? Number(through) : null;
    if (yearDialog.open) yearDialog.close();
    if (filtersDialog.open) filtersDialog.close();
    updateYearControl();
    state.includePaid = params.has("paid")
      ? params.get("paid") === "1"
      : view !== "discover";
    state.unseen = params.has("unseen") ? params.get("unseen") === "1" : view === "discover";
    const sort = params.get("sort");
    state.sort = Array.from($("#sort").options).some((option) => option.value === sort) ? sort : "popular";
    state.limit = PAGE_SIZE;
    $("#search").value = state.query;
    $("#include-paid").checked = state.includePaid;
    for (const key of ["genre", "service"]) {
      const select = $("#" + key);
      select.value = params.get(key) || "";
      if (!select.value || (select.selectedOptions[0]?.dataset.store && !state.includePaid)) select.value = "";
      state[key] = select.value;
    }
    $("#sort").value = state.sort;
    $("#unseen").checked = state.unseen;
    render();
  }
  function matches(m, includePaid = state.includePaid, applyMinCounts = true) {
    const item = library.get(m.id);
    if (state.view !== "seen" && state.unseen && item?.seen) return false;
    if (state.view === "watchlist" && !item?.saved) return false;
    if (state.view === "seen" && !item?.seen) return false;
    const value = qualifyingScore(m);
    if (!Number.isInteger(value) || value < state.score) return false;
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
    if (moviesById.has(m.id)) {
      const hasSubscription = state.service
        ? Object.hasOwn(m.services, state.service)
        : Object.keys(m.services).length > 0;
      const stores = m.stores || {};
      const hasPaid =
        includePaid &&
        (state.service
          ? Object.hasOwn(
              stores,
              storeForService[state.service] || state.service
            )
          : Object.keys(stores).length > 0);
      if (!hasSubscription && !hasPaid) return false;
    } else if (state.service) return false;
    return (
      (!state.genre || m.genres.includes(state.genre)) &&
      (!state.query || [m.title, displayTitle(m)].some((title) => softTitle(title).includes(softTitle(state.query.trim()))))
    );
  }
  function order(a, b) {
    if (state.sort === "title") return displayTitle(a).localeCompare(displayTitle(b));
    if (state.sort === "score" && qualifyingScore(a) !== qualifyingScore(b)) return qualifyingScore(b) - qualifyingScore(a);
    const countMeter = sortByCount[state.sort];
    if (countMeter) {
      const diff = (countMinimum(b, countMeter) ?? -1) - (countMinimum(a, countMeter) ?? -1);
      if (diff) return diff;
    }
    if (state.sort === "newest" && a.year !== b.year)
      return (b.year || 0) - (a.year || 0);
    return b.popularity - a.popularity || displayTitle(a).localeCompare(displayTitle(b));
  }
  function renderEmpty(list) {
    const active = meterGroups[state.meter];
    if (active.some((meter) => state.minCounts[meter] > 0) && list.some((m) => matches(m, state.includePaid, false))) {
      const units = active.map((meter) => meters[meter].unit).join(" or ");
      $("#empty").innerHTML = `${icon("reviewers")}<h2>No movies meet the minimum count</h2><p>Include movies with fewer ${units} or an unavailable count.</p><button class="secondary-button" id="any-count">Use any count</button>`;
      $("#any-count").onclick = () => setMinCount(active, 0);
      return;
    }
    if (!state.includePaid && list.some((m) => matches(m, true))) {
      $("#empty").innerHTML = `${icon(
        "search"
      )}<h2>Available to rent or buy</h2><p>There are paid streaming options that match your filters.</p><button class="secondary-button" id="show-paid">Show rentals and purchases</button>`;
      $("#show-paid").onclick = () => $("#include-paid").click();
      return;
    }
    const filtered =
      state.query ||
      state.service ||
      state.genre ||
      state.runtime ||
      state.fromYear ||
      state.throughYear ||
      (state.view !== "discover" && (state.score === 90 || state.unseen));
    const emptyList = !filtered && state.view !== "discover" && !list.some((m) =>
      library.get(m.id)?.[state.view === "seen" ? "seen" : "saved"]
    );
    const title = emptyList
      ? state.view === "seen"
        ? "Your viewing history starts here"
        : "Your watchlist is empty"
      : "No matching movies";
    const msg = emptyList
      ? state.view === "seen"
        ? "Mark movies as seen to keep track of what you’ve watched."
        : "Open a movie and choose Add to watchlist to save it for later."
      : "Try a different score, runtime, year, genre, or streaming service.";
    $("#empty").innerHTML = `${icon(
      emptyList ? (state.view === "seen" ? "eye" : "bookmark") : "search"
    )}<h2>${title}</h2><p>${msg}</p><button class="secondary-button" id="reset">${
      emptyList ? "Discover movies" : "Reset filters"
    }</button>`;
    $("#reset").onclick = () => {
      if (emptyList) goTo("discover");
      else {
        switchView(state.view);
        state.score = 81;
        state.unseen = false;
        $("#unseen").checked = false;
        syncSearch();
        render();
      }
    };
  }
  function render() {
    const list =
      state.view === "discover"
        ? catalog.movies
        : Array.from(library, ([id]) => movieById(id));
    visible = list.filter((m) => matches(m)).sort(order);
    $("#section-title").textContent = state.view === "discover" && singleYear() ? `${singleYear()} releases` : viewNames[state.view];
    $("#movie-count").textContent = `${fmt(visible.length)} ${
      visible.length === 1 ? "movie" : "movies"
    }`;
    $("#unseen-control").hidden = state.view === "seen";
    $("#score-source").value = state.meter;
    $("#minimum-score").value = String(state.score);
    $("#sort").value = $("#filter-sort").value = state.sort;
    $("#show-results").textContent = "Show " + $("#movie-count").textContent;
    for (const picker of document.querySelectorAll("[data-count-for]")) {
      const key = picker.dataset.countFor;
      picker.parentElement.hidden = !meterGroups[state.meter].includes(key);
      picker.value = String(state.minCounts[key]);
    }
    const source = state.meter === "both" ? "Both" : meterLabel();
    const summary = [source + (state.score === 90 ? " 90%+" : " over 80%"),
      state.runtime && $("#runtime").selectedOptions[0].text,
      state.includePaid ? "Rentals included" : "Subscriptions", state.service, state.genre];
    for (const key of meterGroups[state.meter]) {
      const n = state.minCounts[key];
      if (n !== meters[key].defaultCount)
        summary.push(n ? fmt(n) + "+ " + meters[key].unit : "Any " + (key === "tomatometer" ? "critic" : "audience") + " count");
    }
    $("#filter-summary").innerHTML = summary.filter(Boolean).map((part) => "<span>" + esc(part) + "</span>").join("");
    for (const option of $("#service").options) {
      if (option.dataset.store)
        option.hidden = option.disabled = !state.includePaid;
    }
    document.querySelectorAll(".nav-link").forEach((el) => {
      const active = el.dataset.view === state.view;
      el.classList.toggle("active", active);
      if (active) el.setAttribute("aria-current", "page");
      else el.removeAttribute("aria-current");
    });
    for (const [selector, flag] of [
      ["#watch-count", "saved"],
      ["#seen-count", "seen"],
    ]) {
      const count = Array.from(library.values()).filter((v) => v[flag]).length;
      $(selector).textContent = count ? fmt(count) : "";
    }
    $("#movies").innerHTML = visible.slice(0, state.limit).map(card).join("");
    $("#empty").hidden = visible.length > 0;
    if (!visible.length) renderEmpty(list);
    renderPagination();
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
    render();
    if (detailId === id && dialog.open) showDetails(m);
  }
  function showDialog(name) {
    dialog.setAttribute("aria-label", name);
    if (!dialog.open) dialog.showModal();
  }
  const dollars = new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
  });
  function storeRow([name, offers], editions) {
    const links = ["rent", "buy"]
      .filter((kind) => offers[kind])
      .map((kind) => {
        const { url, price } = offers[kind];
        const action = kind === "rent" ? "Rent" : "Buy";
        const edition = editions?.[name]?.[kind];
        const label = edition ? `${action} · ${edition}` : action;
        const text = Number.isFinite(price)
          ? `${label} ${dollars.format(price)}`
          : label;
        return `<a class="service-link" href="${esc(
          url
        )}" target="_blank" rel="noopener noreferrer" aria-label="${esc(
          text
        )} on ${esc(name)}">${esc(text)}</a>`;
      });
    return `<div class="store-row"><span class="store-name">${providerDot(
      name
    )}${esc(name)}</span><span>${links.join("")}</span></div>`;
  }
  function showDetails(m) {
    detailId = m.id;
    const row = library.get(m.id) || {};
    const current = moviesById.has(m.id);
    const links = current ? Object.entries(m.services) : [];
    const services = links
      .map(
        ([name, url]) =>
          `<a class="service-link" href="${esc(
            url
          )}" target="_blank" rel="noopener noreferrer">${providerDot(
            name
          )}${esc([name, m.editionInfo?.offers?.[name]?.stream].filter(Boolean).join(" · "))}</a>`
      )
      .join("");
    const stores =
      current && state.includePaid
        ? Object.entries(m.stores || {})
            .map((entry) => storeRow(entry, m.editionInfo?.offers))
            .join("")
        : "";
    const rt = /^\/m\/[a-zA-Z0-9_-]+$/.test(m.rtPath)
      ? "https://www.rottentomatoes.com" + m.rtPath
      : "https://www.rottentomatoes.com/search?search=" + encodeURIComponent(m.title);
    const detailMeters = state.meter === "popcornmeter" ? ["popcornmeter", "tomatometer"] : meterGroups.both;
    const ratings = detailMeters.map((meter) => {
      const value = score(m, meter) || `<span class="score-with-count"><span>Score unavailable</span><span class="review-count">${esc(countLabel(m, meter))}</span></span>`;
      return `<div class="detail-rating">${value}<strong>${meters[meter].label}</strong></div>`;
    })
      .join("");
    dialogBody.innerHTML = `<div data-id="${esc(m.id)}">
        <div class="detail-layout"><div class="detail-art">${posterTag(
          m,
          false
        )}</div>
        <div class="detail-copy"><h2>${esc(
          displayTitle(m)
        )}</h2>${displayTitle(m) !== m.title ? `<p class="detail-genres">Also listed as ${esc(m.title)}</p>` : ""}<div class="detail-meta">${[
      m.year,
      m.minutes && runtime(m.minutes),
      m.rating,
    ]
      .filter(Boolean)
      .map(esc)
      .join(" · ")}</div>
        <p class="detail-genres">${m.genres.map(esc).join(" · ")}</p>
        ${ratings}</div></div>
        ${current && m.editionInfo?.note ? `<p class="source-note">${esc(m.editionInfo.note)}</p>` : ""}
        ${
          m.description
            ? `<p class="detail-description">${esc(m.description)}</p>`
            : ""
        }
        <div class="detail-actions"><button class="primary-button" data-action="seen" aria-pressed="${!!row.seen}">${icon(
      row.seen ? "check" : "eye"
    )}${row.seen ? "Seen · mark unseen" : "Mark as seen"}</button>
        <button class="secondary-button" data-action="saved" aria-pressed="${!!row.saved}">${icon(
      row.saved ? "saved" : "bookmark"
    )}${row.saved ? "Remove from watchlist" : "Add to watchlist"}</button></div>
        ${
          services
            ? `<div class="watch-options"><h3>Stream with a subscription</h3>${services}</div>`
            : ""
        }
        ${
          stores
            ? `<div class="watch-options"><h3>Rent or buy</h3>${stores}</div>`
            : ""
        }
        ${
          !services && !stores
            ? '<p class="source-note">No current U.S. listing for the selected viewing options.</p>'
            : ""
        }
        <p class="source-note">U.S. listings via <a href="https://www.justwatch.com${esc(
          m.path
        )}" target="_blank" rel="noopener noreferrer">JustWatch</a> · ${date(
      current ? catalog.offersUpdated || catalog.updated : row.asOf
    )}. ${m.yearSource === "Rotten Tomatoes" ? "Release year from the matched Rotten Tomatoes scorecard. " : ""}<a href="${esc(
      rt
    )}" target="_blank" rel="noopener noreferrer">${m.rtPath ? "View scores on Rotten Tomatoes" : "Find on Rotten Tomatoes"}</a></p></div>`;
    showDialog(displayTitle(m));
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
      dialog.querySelector(`[data-action="${action}"]`)?.focus({ preventScroll: true });
    }
  });
  $("#open-filters").onclick = () => filtersDialog.showModal();
  $("#show-results").onclick = () => filtersDialog.close();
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
    if (detailId && document.activeElement === document.body) {
      const shelf = $("#movies");
      const original = shelf.querySelector(`[data-id="${CSS.escape(detailId)}"]`);
      const neighbor = shelf.children[Math.min(detailPosition, shelf.children.length - 1)];
      const target = (original || neighbor)?.querySelector(".poster-open") || $("#open-filters");
      target.focus({ preventScroll: true });
    }
    detailId = null;
    detailPosition = -1;
    clearTimeout(refreshTimer);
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
    picker.replaceChildren(...meter.cutoffs.map((n) => new Option(n ? `${fmt(n)}+ ${meter.unit}` : "Any count", String(n))));
    picker.onchange = () => setMinCount([key], Number(picker.value));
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
    if (state.sort !== "popular") url.searchParams.set("sort", state.sort);
    else url.searchParams.delete("sort");
    for (const [key, meter] of Object.entries(meters)) {
      if (state.minCounts[key] !== meter.defaultCount) url.searchParams.set(meter.param, state.minCounts[key]);
      else url.searchParams.delete(meter.param);
    }
    if (state.score !== (state.view === "discover" ? 90 : 81)) url.searchParams.set("min", state.score);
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
    $(".shelf-heading").classList.toggle("pick-heading", Boolean(year) && state.view === "discover");
    $("#year-footer").hidden = !year;
    $("#year-footer-caption").textContent = year ? `${year} releases` : "";
    for (const button of document.querySelectorAll("[data-year-step]")) {
      button.hidden = !year;
      if (!year) continue;
      const delta = Number(button.dataset.yearStep);
      const direction = delta < 0 ? "Previous" : "Next";
      button.disabled = delta < 0 ? year <= firstYear : year >= lastYear;
      const target = year + delta;
      const label = button.disabled ? `${direction} year` : `${direction} year (${target})`;
      button.title = label;
      button.setAttribute("aria-label", label);
      const caption = button.querySelector("span");
      if (caption) caption.textContent = button.disabled ? direction + " year" : String(target);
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
      const fromFooter = $("#year-footer").contains(button);
      applyYears(target, target, fromFooter ? $("#section-title") : button);
      if (fromFooter) $("#explorer").scrollIntoView({ block: "start" });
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
      if (detailId && dialog.open && movieById(detailId))
        showDetails(movieById(detailId));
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
    const paidCoverage = catalog.stores?.length
      ? `Choose <strong>Include rentals and purchases</strong> to add U.S. digital offers from ${esc(
          new Intl.ListFormat("en-US").format(catalog.stores)
        )}.`
      : "Refresh the catalog to load rental and purchase listings.";
    dialogBody.innerHTML = `<div class="info-body"><h2>About the catalog</h2>
    <p>Goodreels shows movies included with a U.S. subscription to ${esc(
      catalog.services.slice(0, -1).join(", ")
    )}, or ${esc(catalog.services.at(-1))}. ${paidCoverage}</p>
    <dl><dt>Catalog updated</dt><dd>${date(
      catalog.updated
    )}</dd><dt>U.S. listings checked</dt><dd>${date(catalog.offersUpdated || catalog.updated)}</dd><dt>${meterLabel()} · over 80%</dt><dd>${fmt(
      catalog.movies.filter((m) => qualifyingScore(m) > 80).length
    )} movies</dd><dt>${meterLabel()} · 90% and up</dt><dd>${fmt(
      catalog.movies.filter((m) => qualifyingScore(m) >= 90).length
    )} movies</dd></dl>
    <p>The Tomatometer is the percentage of positive critic reviews. The Popcornmeter is the percentage of positive audience ratings. Goodreels reads both meters and their counts from the film’s <a href="https://www.rottentomatoes.com/about" target="_blank" rel="noopener noreferrer">Rotten Tomatoes</a> scorecard. It also uses scores from RT’s movie listings and Tomatometer scores from JustWatch. When a U.S. listing has no release year, Goodreels can use the year from a matching film edition on Rotten Tomatoes. A year beside a count identifies a matching historical score and count from <a href="https://www.wikidata.org/wiki/Property:P7887" target="_blank" rel="noopener noreferrer">Wikidata</a> or the <a href="https://www.kaggle.com/datasets/stefanoleone992/rotten-tomatoes-movies-and-critic-reviews-dataset" target="_blank" rel="noopener noreferrer">2020 Rotten Tomatoes dataset</a>. Choose <strong>Any count</strong> to include films with small or unknown counts. Prices are in U.S. dollars.</p>
    <p>Both requires each score to clear the selected threshold. In this mode, Highest score sorts by the lower of the two percentages. Most audience ratings sorts by the count shown, using the lower end of a range such as 10,000+. Movies with unknown counts sort last.</p>
    <p><a href="docs/all-years-coverage.html">View the year-by-year coverage audit</a> for the titles we verified and gaps that remain.</p>
    <p>Unseen means you haven’t marked the movie as seen in this browser. Your watchlist and viewing history stay on this device.</p>
    <div id="refresh-area"><p class="source-note">Run <code>python3 refresh_catalog.py --scores-only</code> in the Goodreels folder to update scorecards. Run <code>python3 refresh_catalog.py</code> to refresh U.S. offers too. Reload to see the update.</p></div></div>`;
    showDialog("About the catalog");
    if (location.protocol === "file:") return;
    if (["127.0.0.1", "localhost"].includes(location.hostname)) refreshStatus();
    else $("#refresh-area").remove();
  }
  async function refreshStatus() {
    const area = $("#refresh-area");
    if (!dialog.open || !area) return;
    try {
      const result = await fetch("api/catalog-status", { cache: "no-store" });
      if (
        !result.ok ||
        !result.headers.get("Content-Type")?.includes("application/json")
      )
        return;
      const status = await result.json();
      if (!area.isConnected) return;
      if (status.busy) {
        area.innerHTML = `<p class="source-note" role="status">${status.scoresOnly ? "Refreshing scorecards…" : "Refreshing scores and streaming offers…"}</p>`;
        clearTimeout(refreshTimer);
        refreshTimer = setTimeout(refreshStatus, 1800);
      } else if (status.updated && status.updated !== catalog.updated) {
        area.innerHTML = `<button class="primary-button" id="reload">Load refreshed catalog</button>${
          status.notice ? `<p class="source-note" role="status">${esc(status.notice)}</p>` : ""}`;
        $("#reload").onclick = () => location.reload();
      } else {
        const scoresButton = status.supportsScoreRefresh
          ? '<button class="secondary-button" data-refresh="api/refresh-scores">Refresh scores</button> ' : "";
        area.innerHTML = `${scoresButton}<button class="secondary-button" id="refresh" data-refresh="api/refresh">Refresh catalog</button>${
          status.error || status.notice
            ? `<p class="source-note" role="status">${esc(status.error || status.notice)}</p>`
            : ""
        }`;
        for (const trigger of area.querySelectorAll("[data-refresh]")) trigger.onclick = async (event) => {
          const button = event.currentTarget;
          button.disabled = true;
          button.textContent = "Refreshing…";
          try {
            const r = await fetch(button.dataset.refresh, {
              method: "POST",
              headers: { "X-Goodreel-Refresh": "1" },
            });
            if (!r.ok) throw new Error("refresh");
            await refreshStatus();
          } catch {
            if (area.isConnected) {
              button.disabled = false;
              button.textContent = "Try refresh again";
              notify("Couldn’t reach the local server.");
            }
          }
        };
      }
    } catch {
      /* The static site can be used without the optional local server. */
    }
  }
  $("#catalog-info").onclick = catalogInfo;
  switchView(location.hash.slice(1), new URLSearchParams(location.search));
})();
