// Search in the browser: turn a typed request into filters, then filter and rank players.
//
// This follows scout/query_parser.py (keyword_parse) and scout/search.py step by step. The
// patterns, weights and gate are not written here: scripts/export_static.py exports them from
// Python into index.json as `rules`. tests/web/parity.test.mjs checks both give the same answers.

const uniq = (list) => [...new Set(list)];

/** Compile the exported patterns once. */
export function compileRules(rules) {
  const re = (src, flags = "") => new RegExp(src, flags);
  return {
    ...rules,
    height: re(rules.height, "g"),
    division: re(rules.division, "g"),
    target_before: re(rules.target_before),
    target_after: re(rules.target_after),
    small_school: re(rules.small_school),
    center: re(rules.center),
    translation_sort: re(rules.translation_sort),
    // "g" so every mention is blanked out; test() isn't used on these, so lastIndex can't bite.
    positions: rules.positions.map(([src, tags]) => [re(src, "g"), tags]),
    emphasis: rules.emphasis.map(([src, tag]) => [re(src), tag]),
  };
}

function heights(q, rules) {
  let min = null, max = null;
  for (const { groups: g } of q.matchAll(rules.height)) {
    const h = Number(g.ft) * 12 + Number(g.inch || 0);
    if (g.maxb) max = rules.strict_max.includes(g.maxb) ? h - 1 : h;
    else if (g.minb) min = rules.strict_min.includes(g.minb) ? h + 1 : h;
    else if (g.maxa) max = h;
    else if (g.mina) min = h;
    else [min, max] = [h - 1, h + 1]; // a bare height allows an inch either way
  }
  return [min, max];
}

function divisions(q, rules) {
  const found = [];
  for (const m of q.matchAll(rules.division)) {
    if (m.groups.naia) { found.push("NAIA"); continue; }
    // "translate to D1" and "D1-ready" describe where he's going, not where he plays.
    const after = q.slice(m.index + m[0].length);
    if (rules.target_before.test(q.slice(0, m.index)) || rules.target_after.test(after)) continue;
    found.push("D" + ({ i: "1", ii: "2", iii: "3" }[m.groups.n] ?? m.groups.n));
  }
  if (rules.small_school.test(q)) found.push("D2", "D3", "NAIA");
  return uniq(found);
}

function positions(q, original, rules) {
  const found = [];
  let rest = q;
  for (const [pattern, tags] of rules.positions) {
    const next = rest.replace(pattern, " "); // so "point guard" doesn't also match "guard"
    if (next !== rest) found.push(...tags);
    rest = next;
  }
  if (rules.center.test(original)) found.push("C");
  return uniq(found);
}

/** Request text -> filters. Never throws; anything it doesn't recognize is ignored. */
export function parseQuery(text, rules) {
  const query = text.trim(), q = query.toLowerCase();
  let [min, max] = heights(q, rules);
  if (min && max && min > max) min = max = null;
  const clamp = (h) => (h === null ? null : Math.max(60, Math.min(90, h)));
  return {
    division: divisions(q, rules),
    position: positions(q, query, rules),
    height_max_in: clamp(max),
    height_min_in: clamp(min),
    stat_emphasis: rules.emphasis.filter(([re]) => re.test(q)).map(([, tag]) => tag),
    sort_by: rules.translation_sort.test(q) ? "translation" : "underrated",
    text_match: rules.schools.find((s) => q.includes(s.toLowerCase())) ?? null,
  };
}

const feet = (inches) => `${Math.floor(inches / 12)}'${inches % 12}"`;

/** Short labels for "Searching for", one per active filter. */
export function chips(f) {
  const out = [];
  if (f.division.length) out.push("Division: " + f.division.join(", "));
  if (f.position.length) out.push("Position: " + f.position.join(", "));
  if (f.height_min_in) out.push(`Height ≥ ${feet(f.height_min_in)}`);
  if (f.height_max_in) out.push(`Height ≤ ${feet(f.height_max_in)}`);
  if (f.stat_emphasis.length) out.push("Emphasis: " + f.stat_emphasis.map((e) => e.replaceAll("_", " ")).join(", "));
  if (f.text_match) out.push(`Matches "${f.text_match}"`);
  out.push("Sorted by: " + (f.sort_by === "underrated" ? "Underrated" : "Translation"));
  return out;
}

/** Mean percentile of the stats behind the requested skills. A stat two skills share counts twice. */
function emphasisScore(player, tags, rules) {
  const values = tags.flatMap((t) => rules.emphasis_stats[t]).map((s) => player[`pct_${s}`]).filter((v) => v !== null);
  return values.length ? values.reduce((a, b) => a + b, 0) / values.length : null;
}

/** Filter and rank. Returns {results, total, excluded}; excluded = hidden by the Translation gate. */
export function search(players, f, rules, { gated = true, limit = 25 } = {}) {
  const needle = f.text_match?.toLowerCase();
  let rows = players.filter((p) =>
    (!f.division.length || f.division.includes(p.division)) &&
    (!f.position.length || f.position.includes(p.position)) &&
    (!f.height_min_in || p.height_in >= f.height_min_in) &&
    (!f.height_max_in || p.height_in <= f.height_max_in) &&
    (!needle || p.name.toLowerCase().includes(needle) || p.school.toLowerCase().includes(needle)));
  const total = rows.length;

  if (gated && f.sort_by === "underrated" && rules.gate !== null) rows = rows.filter((p) => p.t >= rules.gate);
  const excluded = total - rows.length;

  const w = rules.emphasis_weight;
  const ranked = rows.map((player) => {
    const base = f.sort_by === "underrated" ? player.u : player.t;
    const emph = f.stat_emphasis.length ? emphasisScore(player, f.stat_emphasis, rules) : 0;
    const known = base !== null && emph !== null;
    return { player, rank: !known ? -Infinity : f.stat_emphasis.length ? (1 - w) * base + w * emph : base };
  }).sort((a, b) => b.rank - a.rank || 0);
  return { results: ranked.slice(0, limit), total, excluded };
}

/** index.json stores players as arrays to stay small; turn them back into objects. */
export function unpack(index) {
  return index.players.map((row) => Object.fromEntries(index.columns.map((c, i) => [c, row[i]])));
}

// ------------------------------------------------------------------ the heading over the results
const SPOTS = ["PG", "SG", "SF", "PF", "C"];
const PEOPLE = { PG: "point guards", SG: "shooting guards", SF: "small forwards", PF: "power forwards", C: "centers",
  "PG,SG": "guards", "SG,SF": "wings", "SF,PF": "forwards", "PF,C": "bigs", "PG,SG,SF": "guards and wings", "SG,SF,PF": "wings and forwards", "SF,PF,C": "forwards and bigs" };
const CAN = { passing: "pass", shooting: "shoot", scoring: "score", rebounding: "rebound", defense: "defend",
  rim_protection: "protect the rim", efficiency: "score efficiently", ball_security: "take care of the ball" };
const and = (list) => list.join(", ").replace(/, ([^,]*)$/, " and $1");

/** What the search asked for, as a heading: "NAIA wings who can shoot". */
export function headline(f) {
  const spots = SPOTS.filter((s) => f.position.includes(s)), { height_min_in: min, height_max_in: max } = f;
  const small = f.division.length === 3 && !f.division.includes("D1");
  const skills = f.stat_emphasis.filter((s) => s !== "scoring" || !f.stat_emphasis.includes("efficiency"));
  const parts = [f.sort_by === "translation" && "most D1-ready", small ? "small-school" : and(f.division), PEOPLE[spots.join()] ?? (and(spots.map((s) => PEOPLE[s])) || "players"),
    min && max ? `${feet(min)} to ${feet(max)}` : min ? `${feet(min)} or taller` : max ? `${feet(max)} or shorter` : "",
    f.text_match && `at ${f.text_match}`, skills.length && `who can ${and(skills.map((s) => CAN[s]))}`].filter(Boolean);
  const text = parts.join(" ");
  return text === "players" ? "All players" : text[0].toUpperCase() + text.slice(1);
}

// ------------------------------------------------------------------ what the box suggests
// Only things the search understands. tests/web/parity.test.mjs checks each one against the parser.
export const PHRASES = [
  "point guard", "shooting guard", "shooting wing", "small forward", "small-school", "small school", "power forward", "combo guard", "center", "guard", "wing", "forward",
  "stretch four", "big man", "strong passer", "rim protector", "rebounding", "lockdown defender", "efficient scorer", "low turnovers",
  "who can shoot", "who can pass", "who can score", "who can rebound", "who plays defense", "who protects the rim", "who takes care of the ball", "takes care of the ball",
  "under 6'4\"", "at least 6'6\"", "over 6'8\"", "most D1-ready", "division 2", "division 3",
];
