// The page: read the URL, show the shortlist and one player. The URL is the only state
// (?q= search, p= player, s= section, all=1 ignore the gate), so links and Back just work.

import { chips, compileRules, finish, parseQuery, search, unpack } from "./search.js";

const $ = (id) => document.getElementById(id);
const narrow = matchMedia("(max-width: 899px)");
const calm = matchMedia("(prefers-reduced-motion: reduce)");
const SECTIONS = [["overview", "Overview"], ["fit", "Fit"], ["synergy", "Synergy"], ["report", "Report"]];
const TABLES = [["offense", "Offense"], ["defense", "Defense"], ["playtypes_offense", "Off. plays"],
  ["playtypes_defense", "Def. plays"]];
// Synergy's 22 columns, a few at a time, so the table fits any screen. Each column is in exactly one group.
const COLUMN_GROUPS = [["Scoring", ["POSS", "PPP", "PPP RANK", "RATING"]], ["Usage", ["PTS", "%TIME", "%TIME RANK", "TO%"]],
  ["Shots", ["FG ATT", "FG MADE", "FG MISS", "FG%"]], ["Efficiency", ["EFG%", "TS%", "TSA", "SCORE%"]],
  ["Shot quality", ["SSQ", "PPS", "SSM"]], ["Free throws", ["%FT", "FTA/FGA", "%SF"]]];
const CALL_TONE = { Sign: "good", Watch: "", Pass: "warn" };
const BOARD_SIZE = 12; // how many players the home page shows before anyone searches
const HOME_TITLE = document.title;

/** Curly apostrophes, as in print. Heights like 6'3" keep their straight marks. */
const typeset = (text) => text.replace(/(\p{L})'(\p{L})/gu, "$1’$2");

/** Build an element. Text always goes in as text, never as HTML. */
function el(tag, props = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k === "class") node.className = v;
    else if (k === "style") for (const [name, value] of Object.entries(v)) node.style.setProperty(name, value);
    else node.setAttribute(k, v === true ? "" : v);
  }
  node.append(...kids.flat(Infinity).filter((kid) => kid !== null && kid !== undefined && kid !== false)
    .map((kid) => (typeof kid === "string" ? typeset(kid) : kid)));
  return node;
}

// The build adds ?v=... to every link, so a browser never mixes files from two versions of the site.
const version = new URL(import.meta.url).search;
async function getJSON(path) {
  const r = await fetch(path + version);
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return r.json();
}

// ------------------------------------------------------------------ data
const ready = Promise.all([getJSON("data/index.json"), getJSON("examples.json")]).then(([index, examples]) => ({
  players: unpack(index), rules: compileRules(index.rules), synergyColumns: index.synergy_columns, examples,
}));
const pages = new Map(); // player id -> promise of his page
function playerPage(id) {
  if (!pages.has(id)) {
    const page = getJSON(`data/players/${encodeURIComponent(id)}.json`);
    page.catch(() => pages.delete(id)); // so a failed load can be retried
    pages.set(id, page);
  }
  return pages.get(id);
}

// ------------------------------------------------------------------ URL state
function readURL() {
  const u = new URLSearchParams(location.search);
  const s = u.get("s");
  return { q: (u.get("q") ?? "").trim(), p: u.get("p"), all: u.has("all"),
    s: SECTIONS.some(([key]) => key === s) ? s : "overview" };
}
function urlFor({ q, p, s, all }) {
  const u = new URLSearchParams();
  if (q) u.set("q", q);
  if (all) u.set("all", "1");
  if (p) u.set("p", p);
  if (p && s && s !== "overview") u.set("s", s);
  const query = u.toString(); // not u.size: Safari before 17 doesn't have it, and links would all go home
  return query ? `?${query}` : "./";
}
function go(change, { replace = false } = {}) {
  history[replace ? "replaceState" : "pushState"]({ inApp: true }, "", urlFor({ ...readURL(), ...change }));
  return render();
}
/** Follow a link inside the page, unless they asked for a new tab. */
const follow = (change, options) => (event) => {
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.button) return;
  event.preventDefault();
  go(change, options);
};

// ------------------------------------------------------------------ examples
let shown = [];
function drawExamples(examples) {
  $("pills").replaceChildren(...shown.map((e) =>
    el("a", { class: "idea", href: urlFor({ q: e.query }), onclick: runExample(e.query) }, e.label)));
  const rest = examples.filter((e) => !shown.includes(e));
  if (rest.length && lastQuery) $("q").placeholder = rest[Math.floor(Math.random() * rest.length)].query;
}
const runExample = (query) => (event) => { follow({ q: query, p: null, s: null })(event); };
/** Three others at random: never the ones on screen, or the search just run. */
function rotate(examples) {
  const fresh = examples.filter((e) => !shown.includes(e) && e.query !== readURL().q);
  for (let i = fresh.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [fresh[i], fresh[j]] = [fresh[j], fresh[i]];
  }
  shown = fresh.slice(0, 3);
  drawExamples(examples);
}

// ------------------------------------------------------------------ pieces
const rows = (items, flag) => items.map(([what, detail]) => el("li", {}, flag && el("p", { class: "flag" }, flag),
  el("p", { class: "what" }, what), detail && el("p", { class: "detail" }, detail)));
/** A line of stats, like a box score. `phone` is how many fit across a small screen. */
const stats = (items, phone = 3) => el("dl", { class: "stats", style: { "--n": items.length, "--phone": phone } },
  items.map(([label, value]) => el("div", {}, el("dt", {}, label), el("dd", {}, value))));

const near = (r) => Math.abs(r.a - r.t) < 7;

/** The picture on every row: a hollow dot for attention, a solid dot for Translation, and the gap between them. */
function gap(r, numbers = true) {
  if (r.a === null || r.t === null) return el("span", { class: "gap", "aria-hidden": "true" });
  const known = r.a > r.t, ends = [["a", r.a_text], ["t", r.t_text]];
  return el("span", { class: `gap ${known ? "known" : ""} ${near(r) ? "near" : ""}`, "aria-hidden": "true", style: { "--a": r.a, "--t": r.t } },
    el("span", { class: "run" }), el("span", { class: "dot hollow a" }), el("span", { class: "dot t" }),
    numbers && ends.map(([key, text]) => el("span", { class: `at ${key} ${(key === "a") === known ? "high" : "low"}` }, text)));
}
const key = (full) => el("p", { class: "key" }, el("span", {}, el("i", { class: "dot hollow" }), full ? "Attention he gets" : "Attention"),
  el("span", {}, el("i", { class: "dot" }), full ? "Translation: his stats against D1" : "Translation"),
  full && el("span", {}, el("i", { class: "run" }), "The gap: how overlooked he is"));
const ticks = () => el("span", { class: "ticks" }, ["0", "50", "100"].map((n) => el("span", {}, n)));

const heading = (text) => el("h3", {}, text);
const note = (text) => el("p", { class: "note" }, text);

/** Tabs. The parts are equal, so the line under them slides from wherever it is and quick taps never wait. */
function tabs(label, options, current, onpick) {
  const buttons = options.map(([key, text]) => el("button", {
    type: "button", role: "tab", onclick: () => { select(key); onpick(key); },
  }, text));
  const bar = el("div", { class: "tabs", role: "tablist", "aria-label": label, style: { "--parts": options.length } },
    el("span", { class: "thumb", "aria-hidden": "true" }), buttons);
  function select(key) {
    const at = options.findIndex(([k]) => k === key);
    bar.style.setProperty("--at", at);
    buttons.forEach((b, i) => {
      b.setAttribute("aria-selected", String(i === at));
      b.tabIndex = i === at ? 0 : -1;
    });
  }
  select(current);
  bar.addEventListener("keydown", (e) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    const next = buttons[(buttons.indexOf(document.activeElement) + step + buttons.length) % buttons.length];
    next.focus();
    next.click();
  });
  return bar;
}

// ------------------------------------------------------------------ sections of a player's page
const overview = (p) => [
  heading("Why he ranks here"),
  el("ul", { class: "rows" }, rows(p.reasons), rows([p.concern], "Biggest concern")),
  heading("Against D1 players at his position"),
  el("div", { class: "scale", "aria-hidden": "true" }, el("span"),
    el("span", { class: "ends" }, el("span", {}, "Below"), el("span", {}, "Above")), el("span")),
  el("ul", { class: "chart" }, p.chart.map(([label, pct, text, counts]) => el("li", { class: counts ? "" : "context" },
    el("span", { class: "label" }, label),
    el("span", { class: "gap", "aria-hidden": "true", style: { "--a": 50, "--t": pct } }, el("span", { class: "run" }), el("span", { class: "dot t" })),
    el("span", { class: "num" }, text)))),
  note("Percentiles, after adjusting for the level he plays at. The middle line is the D1 average. Blue counts toward Translation; gray is only context."),
  heading("Where the scores come from"),
  el("ul", { class: "sources" }, p.notes.map((text) => el("li", { class: "note" }, text))),
];

const fit = (p) => [
  heading("Leverage points"),
  p.leverage.length ? el("ul", { class: "rows stacked" }, rows(p.leverage))
    : note("No standout numbers to lead with yet."),
  p.leverage.length ? note("What to lead with when talking to a program or a collective.") : null,
  heading("Best-fit destinations"),
  el("ol", { class: "rows fits" }, p.fits.map(([school, conference, score, reason]) => el("li", {},
    el("p", { class: "what" }, school, el("span", { class: "side" }, `, ${conference}`)),
    el("p", { class: "num" }, el("span", { class: "side" }, "Fit "), score),
    el("p", { class: "detail" }, reason)))),
  note("Fit is 60% need at his position (senior minutes opening up, and whether he projects above their best returning player) and 40% style (how closely their play-type mix matches his). These programs are made up."),
];

function synergy(p, { synergyColumns }) {
  if (!p.synergy) return [note("No Synergy data for this player.")];
  const box = el("div", { class: "table" }), about = note("");
  let table = "offense", group = COLUMN_GROUPS[0][0];
  const picks = COLUMN_GROUPS.map(([name]) => el("button", { type: "button", class: "pick", onclick: () => { group = name; draw(); } }, name));
  function draw() {
    const plays = table.startsWith("playtypes"), columns = COLUMN_GROUPS.find(([name]) => name === group)[1];
    const at = columns.map((c) => synergyColumns.indexOf(c));
    for (const b of picks) b.setAttribute("aria-pressed", String(b.textContent === group));
    box.replaceChildren(el("table", { class: "stack" },
      el("thead", {}, el("tr", {}, [plays ? "Play type" : "Situation", ...columns].map((c) => el("th", { scope: "col" }, c)))),
      el("tbody", {}, p.synergy.tables[table].map(([first, ...cells]) =>
        el("tr", {}, el("th", { scope: "row" }, first.replace("Miscellaneous", "Misc.")), at.map((i, n) => el("td", { "data-label": columns[n] }, cells[i])))))));
    about.textContent = "The same stats as a Synergy Player Details export, grouped to fit, with made-up numbers. Ranks are percentiles across all players. A dash means fewer than 10 possessions."
      + (plays ? " The play-type layout is assumed until a real play-type export confirms it." : "");
  }
  draw();
  return [stats(p.synergy.tiles, 2), el("p", { class: "verdict" }, p.synergy.ratings.map(([text, tone], i) =>
    [i ? ", " : "", text.split(": ")[0], " ", el("b", { class: tone }, text.split(": ")[1])])),
    tabs("Synergy table", TABLES.filter(([key]) => p.synergy.tables[key]), table, (key) => { table = key; draw(); }),
    el("div", { class: "picks", role: "group", "aria-label": "Columns to show" }, picks), box, about];
}

/** The report is a small, known subset of Markdown: ## headings, - bullets, **bold**, paragraphs. */
function report(p) {
  const bold = (text) => text.split("**").map((part, i) => (i % 2 ? el("strong", {}, part) : part));
  const out = [];
  for (const line of p.report.split("\n")) {
    if (line.startsWith("## ")) out.push(el("h3", {}, line.slice(3)));
    else if (line.startsWith("- ")) {
      if (out.at(-1)?.tagName !== "UL") out.push(el("ul"));
      out.at(-1).append(el("li", {}, bold(line.slice(2))));
    } else if (line.trim()) out.push(el("p", {}, bold(line)));
  }
  return [note("A template draft, written from his numbers when this page was built. Every number was checked against his data."),
    el("div", { class: "report" }, out)];
}
const VIEWS = { overview, fit, synergy, report };

// ------------------------------------------------------------------ render
let lastQuery = null, lastPlayer = null, drawnList = null, renderId = 0;
let lastView = null; // "home", "list" or "player" (the last only on phones, where he is a screen of his own)
const places = {}; // where each view was scrolled to, so Back returns there
let lastFromList = false; // did they reach this player from the list (so Back returns there)?
let worth = null; // the big attention-to-Translation picture, kept so it can slide from one player to the next

const message = (title, text) => el("div", { class: "message" }, el("h2", {}, title), note(text));

function drawSummary(state, lost, f, found, { players, rules }) {
  const box = $("summary");
  if (!state.q) {
    box.replaceChildren(...(lost ? [message("That player isn't in this demo",
      "The link may be old or mistyped. Search above, or start with the most overlooked players below.")] : []));
    return;
  }
  const labels = chips(f), hidden = found.excluded;
  const line = note(`${found.total} of ${players.length} players match.`);
  if (hidden) line.append(` ${hidden} ${hidden === 1 ? "is" : "are"} hidden because their Translation is below ${rules.gate}. `,
    el("a", { href: urlFor({ ...state, all: true }), onclick: follow({ all: true, p: null }) }, "Show them"));
  else if (state.all) line.append(" That includes low Translation scores. ",
    el("a", { href: urlFor({ ...state, all: false }), onclick: follow({ all: false, p: null }) }, "Hide them"));
  const understood = labels.length > 1 ? null
    : note("That didn't include a level, position, height or skill ScoutAgent knows, so this is everyone.");
  const missing = lost ? note("The player in this link isn't in this demo. Here's the whole shortlist.") : null;
  const facts = labels.filter((c) => !c.startsWith("Sorted by")); // the list says how it's ranked
  box.replaceChildren(...[facts.length && el("dl", { class: "facts" }, facts.map((c) => {
    const [, name, value] = /^(Height|Matches|[^:]+:) ?(.*)$/.exec(c);
    return el("div", {}, el("dt", {}, `${name.replace(":", "")} `), el("dd", {}, value));
  })), missing, understood, line].filter(Boolean));
  if (!found.results.length) box.append(message("No players match",
    hidden ? "Everyone who fits is below the Translation cutoff. Show them, or loosen one filter." : "Loosen one filter and search again."));
}

function drawShortlist(state, f, results, found, { rules }) {
  const skills = f.stat_emphasis.map((tag) => tag.replaceAll("_", " "));
  const order = [f.sort_by === "underrated" ? "Underrated" : "Translation", ...skills].join(", ").replace(/, ([^,]*)$/, " and $1");
  $("shortlist").replaceChildren(
    el("div", { class: "list-head" },
      state.q ? el("h2", {}, "Shortlist") : el("h2", {}, "The most overlooked players"),
      note(state.q ? `${results.length < found.total - found.excluded ? "The top " : ""}${results.length} ${results.length === 1 ? "player" : "players"}, ranked by ${order}`
        : `The top ${results.length} of ${found.total - found.excluded} with a Translation of ${rules.gate} or better, by Underrated score`),
      key(!state.q)),
    el("div", { class: "columns", "aria-hidden": "true" }, el("span"), el("span", { class: "who" }, "Player"), ticks(),
      el("span", { class: "under" }, "Underrated"), el("span", { class: "call" }, "Call")),
    el("ol", {}, results.map(({ player: r }, i) => el("li", {}, el("a", {
      href: urlFor({ ...state, p: r.id }), "data-id": r.id, onclick: follow({ p: r.id }),
      onpointerenter: () => playerPage(r.id).catch(() => {}),
    },
    el("span", { class: "rank", "aria-hidden": "true" }, String(i + 1)),
    el("span", { class: "who" }, el("span", { class: "name" }, r.name), el("span", { class: "sub" }, `${r.height} ${r.division} ${r.position}, ${r.school}`)),
    gap(r),
    el("span", { class: "sr" }, `Attention ${r.a_text}, Translation ${r.t_text}, Underrated`),
    el("span", { class: "under num" }, r.u_text),
    el("span", { class: `call ${CALL_TONE[r.call]}` }, r.call))))));
}

/** The same picture, large, at the top of a player's page. It stays on the page and slides to the next player's numbers. */
function drawWorth(r, scores) {
  const known = r.a > r.t, name = (k) => (k === "a" ? ["Attention ", scores.attention] : ["Translation ", scores.translation]);
  const parts = () => [...worth.querySelectorAll(".run, .dot")].map((n) => [n, n.getBoundingClientRect()]);
  const before = worth?.isConnected && worth.offsetParent && !calm.matches ? parts() : [];
  if (!worth) worth = el("div", { class: "worth" });
  const big = el("p", { class: "big" }, scores.underrated, el("span", {}, "Underrated"));
  const ends = el("p", { class: "ends" }, (known ? ["t", "a"] : ["a", "t"]).map((k) => el("span", {}, name(k)[0], el("b", {}, name(k)[1]))));
  const picture = worth.querySelector(".gap");
  if (picture) {
    picture.classList.toggle("known", known); picture.classList.toggle("near", near(r));
    picture.style.setProperty("--a", r.a); picture.style.setProperty("--t", r.t);
    worth.querySelector(".big").replaceWith(big); worth.querySelector(".ends").replaceWith(ends);
  } else worth.append(big, el("div", {}, ends, gap(r, false), ticks()));
  for (const [node, old] of before) { // start from where it is on screen now, even halfway through the last slide
    for (const running of node.getAnimations()) running.cancel();
    const now = node.getBoundingClientRect();
    node.animate({ transform: [`translateX(${old.left - now.left}px) scaleX(${old.width / (now.width || 1)})`, "none"] }, { duration: 380, easing: "cubic-bezier(.32, .72, 0, 1)" });
  }
  return worth;
}

async function drawDetail(state, id, rank, total, data, mine) {
  const box = $("detail");
  const back = el("a", { class: "back", href: urlFor({ ...state, p: null }), onclick: (e) => {
    e.preventDefault();
    if (history.state?.inApp && lastFromList) history.back(); else go({ p: null, s: null }, { replace: true });
  } }, state.q ? "‹ Shortlist" : "‹ Top players"); // phones only: there the player is the whole screen, even when he fails to load
  let p;
  try {
    p = await playerPage(id);
  } catch {
    if (mine !== renderId) return;
    box.replaceChildren(back, message("Couldn't load this player", "Check your connection, then try again."),
      el("button", { type: "button", class: "primary", onclick: () => render() }, "Try again"));
    return;
  }
  if (mine !== renderId) return; // they've already moved on to someone else
  if (state.p ? state.p === id : !narrow.matches) document.title = `${p.name} · ScoutAgent`;
  const body = el("div", { class: "section", role: "tabpanel" }, VIEWS[state.s](p, data));
  const top = [back,
    rank >= 0 && el("p", { class: "place" }, `No. ${rank + 1} of ${total}`),
    el("h2", { class: "title", tabindex: "-1" }, p.name),
    el("p", { class: "meta" }, p.meta),
    stats(p.box),
    el("p", { class: "verdict" }, el("b", { class: CALL_TONE[p.call] }, `${p.call}.`), " ", p.call_reason)].filter(Boolean);
  const rest = [note(`Marketability ${p.scores.marketability}: his social following against every other player's`),
    tabs("Section", SECTIONS, state.s, (key) => {
      history.replaceState(history.state, "", urlFor({ ...readURL(), p: id, s: key }));
      body.replaceChildren(...VIEWS[key](p, data).filter(Boolean));
    }),
    body];
  const picture = drawWorth(data.players.find((r) => r.id === id), p.scores);
  if (picture.parentNode === box) { // swap everything around the picture, so it never leaves the page
    while (picture.previousSibling) picture.previousSibling.remove();
    while (picture.nextSibling) picture.nextSibling.remove();
    picture.before(...top); picture.after(...rest);
  } else box.replaceChildren(...top, picture, ...rest);
}

async function render({ back = false } = {}) {
  const mine = ++renderId, state = readURL(), look = document.body.classList;
  let data;
  try {
    data = await ready;
  } catch {
    look.remove("loading", "reading");
    $("summary").replaceChildren(message("Couldn't load the players", "Check your connection, then reload the page."));
    return;
  }
  if (mine !== renderId) return;
  const from = scrollY, known = Boolean(state.p) && data.players.some((r) => r.id === state.p), lost = Boolean(state.p) && !known;

  if (state.q !== lastQuery) {
    const first = lastQuery === null;
    $("q").value = state.q;
    offer("");
    $("q").setCustomValidity("");
    lastQuery = state.q;
    if (first) { shown = data.examples.slice(0, 3); drawExamples(data.examples); } else if (state.q) { rotate(data.examples); scrollTo(0, 0); }
  }
  const home = !state.q && !state.p; // before a search, the page shows the whole demo's top players
  look.toggle("searched", !home); // the headline steps aside for results
  const f = parseQuery(state.q, data.rules);
  const found = search(data.players, f, data.rules, state.q ? { gated: !state.all } : { limit: BOARD_SIZE });
  drawSummary(state, lost, f, found, data);
  const ids = found.results.map((r) => r.player.id);
  const id = known ? state.p : home ? undefined : ids[0]; // the top match is open by default
  $("split").hidden = !ids.length && !id;
  look.toggle("empty", !ids.length); // nothing found: the ideas come back
  look.remove("loading");

  // On a phone the player is a screen of his own; beside the list there's room for both.
  const view = home ? "home" : known && narrow.matches ? "player" : "list", moved = lastView !== null && view !== lastView;
  if (known && lastView !== null && lastView !== "player") lastFromList = true;
  if (!known) lastFromList = false;
  look.toggle("reading", known);
  document.title = lost && !state.q ? "Player not found · ScoutAgent" : id ? `${state.q || "Player"} · ScoutAgent` : state.q ? `${state.q} · ScoutAgent` : HOME_TITLE;

  // Redraw the list only for a new search, so picking a player keeps its scroll and focus.
  const listKey = `${state.all}|${state.q}`;
  if (listKey !== drawnList) { drawShortlist(state, f, found.results, found, data); $("shortlist").scrollTop = 0; drawnList = listKey; }
  for (const a of $("shortlist").querySelectorAll("a[data-id]")) {
    a.href = urlFor({ ...state, p: a.dataset.id, s: null });
    if (a.dataset.id === id) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current");
  }
  const changed = id !== lastPlayer;
  lastPlayer = id;
  if (changed && (!id || view === "player")) $("detail").replaceChildren(); // never the last player under the next one's address
  if (moved) { // move before anything is fetched, so the page never shows one place and then jumps to another
    places[lastView] = from;
    scrollTo(0, back && view !== "player" ? places[view] ?? 0 : 0);
  }
  lastView = view;
  if (!id) return;
  await drawDetail(state, id, ids.indexOf(id), ids.length, data, mine);
  if (mine !== renderId) return;
  if (moved && view === "player") {
    $("detail").animate({ opacity: [0, 1] }, { duration: 180, easing: "ease-out" }); // the whole page fades in as one piece
    $("detail").querySelector(".title")?.focus({ preventScroll: true });
  } else if (!narrow.matches && changed && known && !moved && $("detail").getBoundingClientRect().top < 0) {
    $("detail").scrollIntoView({ behavior: calm.matches ? "auto" : "smooth", block: "start" });
  }
}

$("search").addEventListener("submit", (e) => {
  e.preventDefault();
  const q = $("q").value.trim();
  if (!q) {
    $("q").setCustomValidity("Describe the player first, like: D2 guard who can shoot.");
    $("q").reportValidity(); // the browser shows it beside the box and puts the cursor there
    return;
  }
  if (narrow.matches) $("q").blur(); // put the keyboard away so the results show
  go({ q, p: null, s: null });
});
$("q").addEventListener("input", () => $("q").setCustomValidity(""));

// Tab writes down what the box suggests: the gray example when it's empty, or the rest of what's being typed.
// Once it has, or after Escape, Tab moves on as usual, so nobody using the keyboard gets stuck here.
let offered = "", accepting = false;
const keys = matchMedia("(hover: hover) and (pointer: fine)"); // phones have no Tab key
function offer(rest) {
  const box = $("q");
  offered = keys.matches ? rest : "";
  $("typed").textContent = box.value;
  $("rest").textContent = box.value ? offered : ""; // when it's empty, the gray example is already there
  $("typing").classList.toggle("offering", Boolean(offered));
  $("offer").textContent = offered ? `Suggestion: ${box.value}${offered}. Press Tab to use it, or Escape to skip it.` : "";
}
const atEnd = () => $("q").selectionStart === $("q").value.length;
async function suggest() {
  const box = $("q");
  if (!box.value) return offer(box.placeholder);
  const { examples, rules } = await ready;
  if (document.activeElement !== box) return;
  offer("");
  if (atEnd() && box.scrollWidth <= box.clientWidth) offer(finish(box.value, examples.map((e) => e.query), rules.schools)); // text that has scrolled can't line up with it
  const [typed, room] = [$("typed"), document.querySelector(".ghost")].map((n) => n.getBoundingClientRect().width);
  if (offered && room - typed < 32) offer(""); // never offer words there's no room to show
}
$("q").addEventListener("input", (e) => { if (e.isComposing || accepting) offer(""); else suggest(); });
$("q").addEventListener("focus", () => { if (!$("q").value) suggest(); });
$("q").addEventListener("blur", () => offer(""));
$("q").addEventListener("keydown", (e) => {
  if (!offered || e.isComposing) return;
  if (e.key === "Escape") { e.preventDefault(); offer(""); }
  if (e.key !== "Tab" || e.shiftKey || e.ctrlKey || e.altKey || e.metaKey || !atEnd()) return;
  e.preventDefault();
  const text = offered, whole = $("q").value + text;
  accepting = true;
  if (!document.execCommand("insertText", false, text)) $("q").value = whole; // typed in, so Undo takes it back out
  accepting = false;
  offer("");
});
$("more").addEventListener("click", async () => rotate((await ready).examples));
$("home").addEventListener("click", follow({ q: "", p: null, s: null, all: false }));
addEventListener("popstate", () => render({ back: true }));
history.scrollRestoration = "manual";
render();
