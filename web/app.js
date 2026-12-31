// The page: read the URL, show the shortlist and one player. The URL is the only state
// (?q= search, p= player, s= section, all=1 ignore the gate), so links and Back just work.

import { chips, compileRules, parseQuery, search, unpack } from "./search.js";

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
  node.append(...kids.flat().filter((kid) => kid !== null && kid !== undefined && kid !== false)
    .map((kid) => (typeof kid === "string" ? typeset(kid) : kid)));
  return node;
}
const chip = (text, tone = "") => el("span", { class: `chip ${tone}` }, text);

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
    el("a", { class: "pill", href: urlFor({ q: e.query }), onclick: runExample(e.query) }, e.label)));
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
const tiles = (items, kind = "") => el("dl", { class: `tiles ${kind}` }, items.map(([label, value, help]) =>
  el("div", {}, el("dt", {}, label), el("dd", {}, value), help && el("dd", { class: "help" }, help))));
const heading = (text) => el("h3", {}, text);
const note = (text) => el("p", { class: "note" }, text);

/** Segmented control. The parts are equal, so the highlight slides from wherever it is and quick taps never wait. */
function segmented(label, options, current, onpick) {
  const buttons = options.map(([key, text]) => el("button", {
    type: "button", role: "tab", onclick: () => { select(key); onpick(key); },
  }, text));
  const bar = el("div", { class: "segmented", role: "tablist", "aria-label": label, style: { "--parts": options.length } },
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
  heading("Why this ranking"),
  el("ul", { class: "rows" }, rows(p.reasons), rows([p.concern], "Biggest concern")),
  heading("Against D1 players at his position"),
  el("ul", { class: "chart" }, p.chart.map(([label, pct, text, counts]) => el("li", { class: counts ? "" : "context" },
    el("span", { class: "label" }, label),
    el("span", { class: "track", "aria-hidden": "true" }, el("span", { class: "bar", style: { "--pct": `${pct}%` } })),
    el("span", { class: "value" }, text)))),
  note("Percentile after the level adjustment. The dashed line is the D1 average. Blue bars count toward Translation; gray bars are context."),
  tiles(p.box, "five"),
  note(p.notes.join(" · ")),
];

const fit = (p) => [
  heading("Leverage points"),
  note("What to lead with when talking to a program or a collective."),
  p.leverage.length ? el("ul", { class: "rows" }, rows(p.leverage))
    : note("No standout numbers to lead with yet."),
  heading("Best-fit destinations"),
  el("ol", { class: "rows" }, p.fits.map(([school, conference, score, reason]) => el("li", {},
    el("p", { class: "what" }, school, el("span", { class: "side" }, ` · ${conference} · fit\u00a0${score}`)),
    el("p", { class: "detail" }, reason)))),
  note("Fit is 60% need at his position (senior minutes opening up, and whether he projects above their best returning player) and 40% style (how closely their play-type mix matches his). These programs are made up."),
];

function synergy(p, { synergyColumns }) {
  if (!p.synergy) return [note("No Synergy data for this player.")];
  const box = el("div", { class: "table-wrap" }), about = note("");
  let table = "offense", group = COLUMN_GROUPS[0][0];
  const picks = COLUMN_GROUPS.map(([name]) => el("button", { type: "button", class: "pill", onclick: () => { group = name; draw(); } }, name));
  function draw() {
    const plays = table.startsWith("playtypes"), columns = COLUMN_GROUPS.find(([name]) => name === group)[1];
    const at = columns.map((c) => synergyColumns.indexOf(c));
    for (const b of picks) b.setAttribute("aria-pressed", String(b.textContent === group));
    box.replaceChildren(el("table", {},
      el("thead", {}, el("tr", {}, [plays ? "PLAY TYPE" : "STAT", ...columns].map((c) => el("th", { scope: "col" }, c)))),
      el("tbody", {}, p.synergy.tables[table].map(([first, ...cells]) =>
        el("tr", {}, el("th", { scope: "row" }, first.replace("Miscellaneous", "Misc.")), at.map((i) => el("td", {}, cells[i])))))));
    about.textContent = "The same stats as a Synergy Player Details export, grouped to fit, with made-up numbers. Ranks are percentiles across all players. A dash means fewer than 10 possessions."
      + (plays ? " The play-type layout is assumed until a real play-type export confirms it." : "");
  }
  draw();
  return [tiles(p.synergy.tiles), el("p", { class: "chips" }, p.synergy.ratings.map(([text, tone]) => chip(text, tone))),
    segmented("Synergy table", TABLES.filter(([key]) => p.synergy.tables[key]), table, (key) => { table = key; draw(); }),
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
  return [el("p", { class: "chips" }, chip("Fact-checked", "good"), chip("Template draft")),
    el("div", { class: "report" }, out),
    note("Drafted from his numbers when this page was built. Every number was checked against his data.")];
}
const VIEWS = { overview, fit, synergy, report };

// ------------------------------------------------------------------ render
let lastQuery = null, lastPlayer = null, drawnList = null, renderId = 0;
let listScroll = 0; // where the shortlist was before a player opened over it (phones)
let lastFromList = false; // did they reach this player from the shortlist (so Back returns there)?

const start = $("summary").firstElementChild; // the panel already on the page when it opens

function drawSummary(state, lost, f, found, { players, rules }) {
  const box = $("summary");
  if (!state.q) {
    if (lost) box.replaceChildren(el("div", { class: "panel" }, el("h2", {}, "That player isn't in this demo"),
      note("The link may be old or mistyped. Describe who you need above to see a new shortlist.")));
    else if (state.p) box.replaceChildren(); // a direct link to one player
    else box.replaceChildren(start);
    return;
  }
  const labels = chips(f), hidden = found.excluded;
  const line = el("p", { class: "note" }, `${found.total} of ${players.length} players match`);
  if (hidden) line.append(` · ${hidden} below Translation ${rules.gate} hidden `,
    el("a", { href: urlFor({ ...state, all: true }), onclick: follow({ all: true, p: null }) }, "Show them"));
  else if (state.all) line.append(" · including low Translation scores ",
    el("a", { href: urlFor({ ...state, all: false }), onclick: follow({ all: false, p: null }) }, "Hide them"));
  const understood = labels.length > 1 ? null
    : note("That didn't include a level, position, height or skill ScoutAgent knows, so this is everyone.");
  const missing = lost ? note("The player in this link isn't in this demo. Here's the whole shortlist.") : null;
  box.replaceChildren(el("p", { class: "chips" }, el("span", { class: "side" }, "Searching for"),
    labels.map((c) => chip(c, c.startsWith("Sorted") ? "" : "accent"))), ...[missing, understood, line].filter(Boolean));
  if (!found.results.length) box.append(el("div", { class: "panel" }, el("h2", {}, "No players match"),
    note(hidden ? "Everyone who fits is below the Translation cutoff. Show them, or loosen one filter." : "Loosen one filter and search again.")));
}

function drawShortlist(state, results) {
  $("shortlist").replaceChildren(
    el("h2", {}, "Shortlist ", el("span", { class: "side" }, String(results.length))),
    el("div", { class: "columns", "aria-hidden": "true" }, el("span", {}, "Player"), el("span", {}, "Call"),
      el("span", {}, "Underrated"), el("span", {}, "Transl.")),
    el("ol", {}, results.map(({ player: r }) => el("li", {}, el("a", {
      href: urlFor({ ...state, p: r.id }), "data-id": r.id, onclick: follow({ p: r.id }),
      onpointerenter: () => playerPage(r.id).catch(() => {}),
    },
    el("span", { class: "who" }, el("span", { class: "name" }, r.name),
      el("span", { class: "sub" }, `${r.division} ${r.position} · ${r.height}`, el("span", { class: "dot" }, " · "), el("span", { class: "school" }, r.school))),
    chip(r.call, CALL_TONE[r.call]),
    el("span", { class: "meter" }, el("span", { class: "num" }, r.u_text),
      el("span", { class: "track", "aria-hidden": "true" }, el("span", { class: "bar", style: { "--pct": `${r.u}%` } }))),
    el("span", { class: "num t" }, r.t_text))))));
}

async function drawDetail(state, id, rank, data, mine) {
  const box = $("detail");
  const back = el("a", { class: "back", href: urlFor({ ...state, p: null }), onclick: (e) => {
    e.preventDefault();
    if (history.state?.inApp && lastFromList) history.back(); else go({ p: null, s: null }, { replace: true });
  } }, "‹ Shortlist"); // phones only: there the player is the whole screen, even when he fails to load
  let p;
  try {
    p = await playerPage(id);
  } catch {
    if (mine !== renderId) return;
    box.replaceChildren(back, el("h2", {}, "Couldn't load this player"), note("Check your connection, then try again."),
      el("button", { type: "button", class: "primary", onclick: () => render() }, "Try again"));
    return;
  }
  if (mine !== renderId) return; // they've already moved on to someone else
  if (state.p || !narrow.matches) document.title = `${p.name} · ScoutAgent`;
  const body = el("div", { class: "section", role: "tabpanel" }, VIEWS[state.s](p, data));
  box.replaceChildren(
    back,
    el("p", { class: "overline" }, rank === 0 ? "Top match" : rank > 0 ? `#${rank + 1} on the shortlist` : "Player"),
    el("h2", { class: "title", tabindex: "-1" }, p.name),
    el("p", { class: "meta" }, p.meta),
    el("p", { class: "chips" }, chip(`Call: ${p.call}`, CALL_TONE[p.call]), el("span", { class: "side" }, p.call_reason)),
    tiles(p.tiles),
    segmented("Section", SECTIONS, state.s, (key) => {
      history.replaceState(history.state, "", urlFor({ ...readURL(), p: id, s: key }));
      body.replaceChildren(...VIEWS[key](p, data).filter(Boolean));
    }),
    body);
}

async function render() {
  const mine = ++renderId, state = readURL(), look = document.body.classList;
  let data;
  try {
    data = await ready;
  } catch {
    look.remove("loading", "reading");
    $("summary").replaceChildren(el("div", { class: "panel" }, el("h2", {}, "Couldn't load the players"),
      note("Check your connection, then reload the page.")));
    return;
  }
  if (mine !== renderId) return;

  if (state.q !== lastQuery) {
    const first = lastQuery === null;
    $("q").value = state.q;
    $("q").setCustomValidity("");
    lastQuery = state.q;
    if (first) { shown = data.examples.slice(0, 3); drawExamples(data.examples); } else { rotate(data.examples); scrollTo(0, 0); }
  }
  const known = Boolean(state.p) && data.players.some((r) => r.id === state.p), lost = Boolean(state.p) && !known;
  look.toggle("searched", Boolean(state.q || state.p)); // the headline steps aside for results
  const f = parseQuery(state.q, data.rules);
  const found = state.q ? search(data.players, f, data.rules, { gated: !state.all }) : { results: [], total: 0, excluded: 0 };
  drawSummary(state, lost, f, found, data);
  const ids = found.results.map((r) => r.player.id);
  const id = known ? state.p : ids[0]; // the top match is open by default
  $("split").hidden = !id;
  $("split").classList.toggle("alone", !ids.length);
  look.remove("loading");

  // On a phone the player is a screen of his own; beside the list there's room for both.
  const wasReading = look.contains("reading"), reading = known, turned = narrow.matches && wasReading !== reading;
  if (!wasReading && reading && lastPlayer) lastFromList = true;
  if (!reading) lastFromList = false;
  if (turned && reading) listScroll = scrollY;
  look.toggle("reading", reading);
  document.title = lost && !state.q ? "Player not found · ScoutAgent" : id ? `${state.q || "Player"} · ScoutAgent` : state.q ? `${state.q} · ScoutAgent` : HOME_TITLE;
  if (!id) { lastPlayer = null; if (turned) scrollTo(0, 0); return; }

  // Redraw the list only for a new search, so picking a player keeps its scroll and focus.
  const listKey = `${state.all}|${state.q}`;
  if (listKey !== drawnList) { drawShortlist(state, found.results); $("shortlist").scrollTop = 0; drawnList = listKey; }
  for (const a of $("shortlist").querySelectorAll("a[data-id]")) {
    if (a.dataset.id === id) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current");
  }
  const changed = id !== lastPlayer;
  lastPlayer = id;
  if (turned) { // move before anything is fetched, so the page never shows one place and then jumps to another
    if (reading && changed) $("detail").replaceChildren();
    scrollTo(0, reading ? 0 : listScroll);
  }
  await drawDetail(state, id, ids.indexOf(id), data, mine);
  if (mine !== renderId) return;
  if (turned && reading) {
    $("detail").animate({ opacity: [0, 1] }, { duration: 180, easing: "ease-out" }); // the whole page fades in as one piece
    $("detail").querySelector(".title")?.focus({ preventScroll: true });
  } else if (!narrow.matches && changed && known && $("detail").getBoundingClientRect().top < 0) {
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
$("more").addEventListener("click", async () => rotate((await ready).examples));
$("home").addEventListener("click", follow({ q: "", p: null, s: null, all: false }));
addEventListener("popstate", render);
history.scrollRestoration = "manual";
render();
