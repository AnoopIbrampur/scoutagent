// The page's search must give the same answers as the Python search.
// Run after: python -m scripts.export_static --parity build/parity.json
//   node --test tests/web/*.test.mjs          (SITE_DIR and PARITY_FILE override the default paths)

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { chips, compileRules, headline, parseQuery, PHRASES, search, unpack } from "../../web/search.js";
import { finish } from "../../web/suggest.js";

const site = process.env.SITE_DIR ?? "build/site";
const read = (path) => JSON.parse(readFileSync(path, "utf8"));
const index = read(`${site}/data/index.json`);
const cases = read(process.env.PARITY_FILE ?? "build/parity.json");
const rules = compileRules(index.rules), players = unpack(index);

test("same filters and labels as the Python parser", () => {
  for (const c of cases) {
    const f = parseQuery(c.query, rules);
    assert.deepEqual(f, c.filters, `filters for: ${c.query}`);
    assert.deepEqual(chips(f), c.chips, `labels for: ${c.query}`);
  }
});

test("same players in the same order as the Python search", () => {
  for (const c of cases) {
    const where = `${c.query} (gate ${c.gated ? "on" : "off"})`;
    const all = search(players, c.filters, rules, { gated: c.gated, limit: Infinity });
    assert.equal(all.total, c.total, `matches for: ${where}`);
    assert.equal(all.excluded, c.excluded, `hidden for: ${where}`);
    const rank = new Map(all.results.map((r) => [r.player.id, r.rank]));
    const mine = all.results.slice(0, 25);
    assert.equal(mine.length, c.ids.length, `count for: ${where}`);
    // Exact ties may come out in either order; anything else must match position by position.
    c.ids.forEach((id, i) => assert.ok(Math.abs(rank.get(id) - mine[i].rank) < 1e-9,
      `#${i + 1} for: ${where}: Python has ${id}, the page has ${mine[i].player.id}`));
  }
});

test("the cases cover every kind of filter", () => {
  const has = (check) => cases.some((c) => check(c.filters));
  for (const d of ["D1", "D2", "D3", "NAIA"]) assert.ok(has((f) => f.division.includes(d)), d);
  for (const p of ["PG", "SG", "SF", "PF", "C"]) assert.ok(has((f) => f.position.includes(p)), p);
  for (const tag of Object.keys(rules.emphasis_stats)) assert.ok(has((f) => f.stat_emphasis.includes(tag)), tag);
  assert.ok(has((f) => f.height_min_in) && has((f) => f.height_max_in));
  assert.ok(has((f) => f.text_match) && has((f) => f.sort_by === "translation"));
  assert.ok(cases.some((c) => c.excluded > 0) && cases.some((c) => c.total === 0));
});

test("the search understands everything it suggests", () => {
  const plain = JSON.stringify(parseQuery("", rules));
  for (const phrase of PHRASES) assert.notEqual(JSON.stringify(parseQuery(phrase, rules)), plain, phrase);
});

test("suggestions finish what's being typed", () => {
  const queries = ["Best shooting wings from small schools"], schools = rules.schools, words = { queries, phrases: PHRASES, schools };
  for (const [typed, rest] of [["best sh", "ooting wings from small schools"], ["D2 point g", "uard"], ["NAIA wing who can sh", "oot"], ["guard under", " 6'4\""],
    ["D2 guard", ""], ["", ""], ["x", ""], ["zzzz", ""], [schools[0], ""]]) assert.equal(finish(typed, words), rest, typed);
  const school = schools.find((s) => s.startsWith("Verona"));
  assert.equal("guard at Vero" + finish("guard at Vero", words), `guard at ${school}`);
});

test("the heading says what was asked", () => {
  for (const [text, title] of [["NAIA wing who can shoot", "NAIA wings who can shoot"], ["Best shooting wings from small schools", "Small-school wings who can shoot"],
    ["NAIA or D3 big who protects the rim", "NAIA and D3 bigs who can protect the rim"], ["D2 point guard under 6'3\"", "D2 point guards 6'2\" or shorter"],
    ["most D1-ready bigs", "Most D1-ready bigs"], ["Who should I watch at Verona Hills State?", "Players at Verona Hills State"], ["asdf", "All players"]]) assert.equal(headline(parseQuery(text, rules)), title);
});
