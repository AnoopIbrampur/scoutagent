"""Build the static web version (GitHub Pages): score everyone in Python, write files.

Run:  python -m scripts.export_static                      -> build/site
      python -m scripts.export_static --parity build/parity.json
      python -m http.server 8530 --directory build/site    (then open localhost:8530)

What goes where:
  build/site/data/index.json      one compact row per player + the search rules
  build/site/data/players/ID.json one player's page: scores, reasons, fits, Synergy, report
  build/site/*                    the page itself, copied from web/

The page never scores anything. It parses a query and filters/ranks these rows, using the
same patterns and weights as scout/ (exported below, not retyped). Numbers people read are
formatted here too, because Python and JavaScript round ties differently (4.625 -> 4.62
in one and 4.63 in the other), and the page has to agree with the report.

Only synthetic players are ever exported: they are generated from scratch into a temporary
database on every run, and real rosters and Synergy exports are never loaded. The page about the
real-player test (scripts/real_page.py) gets combined results from docs/, with no names in them.
"""

from __future__ import annotations

import os

os.environ["ANTHROPIC_API_KEY"] = ""  # before scout.config loads .env: no paid calls from a build

import argparse  # noqa: E402
import base64  # noqa: E402
import hashlib  # noqa: E402
import itertools  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import tempfile  # noqa: E402
from concurrent.futures import ProcessPoolExecutor  # noqa: E402
from multiprocessing import get_context  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Any  # noqa: E402

from scout import query_parser as qp  # noqa: E402
from scout.agency import representation_call  # noqa: E402
from scout.config import PROJECT_ROOT, SCORING_CONFIG  # noqa: E402
from scout.report import build_report_input, run_checks, template_report  # noqa: E402
from scout.search import (EMPHASIS_STATS, EMPHASIS_WEIGHT, DuckDBSearchBackend,  # noqa: E402
                          player_summary, to_python)
from scout.service import ScoutService, ensure_database  # noqa: E402
from scout.synergy import PERCENT_KEYS, RANK_KEYS, SYNERGY_COLUMNS  # noqa: E402
from scripts import real_page  # noqa: E402

WEB_DIR = PROJECT_ROOT / "web"
OUT_DIR = PROJECT_ROOT / "build" / "site"
FONT = "fonts/BigShoulders-Bold.ttf"
WORKERS = min(8, max(2, (os.cpu_count() or 4) - 2))  # leave a couple of cores free
GOOD_RATINGS, WEAK_RATINGS = ("Excellent", "Very Good"), ("Below Average", "Poor")
RANK_STATS = sorted({s for stats in EMPHASIS_STATS.values() for s in stats})
INDEX_COLUMNS = ["id", "name", "school", "division", "position", "height_in", "height",
                 "t", "u", "a", "t_text", "u_text", "a_text", "call"]
YEARS = {"FR": "freshman", "SO": "sophomore", "JR": "junior", "SR": "senior", "GR": "graduate student"}


class ExportError(RuntimeError):
    """The build would publish something wrong, so it stops."""


# --------------------------------------------------------------------------- search rules
def js(pattern: Any) -> str:
    """Python regex -> the same pattern in JavaScript syntax (only named groups differ)."""
    return getattr(pattern, "pattern", pattern).replace("(?P<", "(?<")


def search_rules(schools: list[str]) -> dict[str, Any]:
    """Everything web/search.js needs to parse and rank like scout.query_parser and scout.search."""
    return {
        "height": js(qp._HEIGHT_RE), "strict_max": list(qp._STRICT_MAX), "strict_min": list(qp._STRICT_MIN),
        "division": js(qp._DIVISION_RE), "target_before": js(qp._TARGET_BEFORE),
        "target_after": js(qp._TARGET_AFTER), "small_school": js(qp._SMALL_SCHOOL_RE),
        "positions": [[js(p), tags] for p, tags in qp._POSITION_PATTERNS], "center": js(qp._CENTER_RE),
        "emphasis": [[js(p), tag] for p, tag in qp._EMPHASIS_PATTERNS],
        "translation_sort": js(qp._TRANSLATION_SORT_RE),
        "schools": sorted(schools, key=len, reverse=True),  # longest first, as keyword_parse tries them
        "gate": SCORING_CONFIG.get("min_translation_to_rank"),
        "emphasis_weight": EMPHASIS_WEIGHT, "emphasis_stats": EMPHASIS_STATS,
    }


def index_rows(backend: DuckDBSearchBackend) -> list[list[Any]]:
    """One row per player: what the shortlist shows, plus unrounded scores to rank by."""
    rows = []
    for _, r in backend.scored.iterrows():
        s = player_summary(r)
        t, u, a = (to_python(r[k]) for k in ("translation_score", "underrated_score", "attention_score"))
        rows.append([s["player_id"], s["name"], s["school"], s["division"], s["position"], s["height_in"],
                     s["height"], t, u, a, score(s["translation_score"]), score(s["underrated_score"]), score(s["attention_score"]),
                     representation_call(t, u)[0], *(to_python(r[f"pct_{k}"]) for k in RANK_STATS)])
    return rows


# --------------------------------------------------------------------------- one player's page
def score(v: float | None) -> str:
    return "n/a" if v is None else f"{v:.1f}"


def split_fact(text: str) -> list[str]:
    """'Assists per 40 14.1: 99th percentile' -> [headline, detail]."""
    what, _, detail = text.partition(": ")
    return [what, detail]


def synergy_cell(key: str, v: Any) -> str:
    """Format one cell the way a Synergy export shows it."""
    if v is None:
        return "–"
    if key in PERCENT_KEYS:
        return f"{100 * v:.1f}%"
    if key in RANK_KEYS:
        return f"{v:.0f}%"
    if key == "ppp":
        return f"{v:.3f}"
    if key == "ssm":
        return f"{v:+.2f}"
    if key in ("ssq", "pps", "fta_per_fga"):
        return f"{v:.2f}"
    return str(v)


def synergy_page(syn: dict[str, list[dict[str, Any]]] | None) -> dict[str, Any] | None:
    if not syn:
        return None
    total = {side: next((r for r in syn.get(side, []) if r["situation"] == "All Possessions"), None)
             for side in ("offense", "defense")}
    o, d = total["offense"], total["defense"]
    tiles, ratings = [], []
    if o:
        tiles += [["Points per possession", f"{o['ppp']:.3f}"], ["Shot-making over expected", f"{o['ssm']:+.2f}"],
                  ["Turnover rate", f"{100 * o['to_pct']:.1f}%"]]
    if d:
        tiles.append(["Allowed per possession", f"{d['ppp']:.3f}"])
    for side, row in (("Offense", o), ("Defense", d)):
        if row and row["rating"]:
            tone = "good" if row["rating"] in GOOD_RATINGS else "warn" if row["rating"] in WEAK_RATINGS else ""
            ratings.append([f"{side}: {row['rating']}", tone])
    return {"tiles": tiles, "ratings": ratings,
            "tables": {name: [[r["situation"], *(synergy_cell(k, r[k]) for k, _ in SYNERGY_COLUMNS)] for r in rows]
                       for name, rows in syn.items() if rows}}


def player_page(svc: ScoutService, player_id: str) -> dict[str, Any]:
    """Everything the page shows for one player, with every number already formatted."""
    p = svc.player(player_id)
    s, raw, der, exp, ag = p["summary"], p["raw"], p["derived"], p["explanation"], p["agency"]

    row = svc.backend.get_player(player_id)
    facts = build_report_input(row, svc.backend.playtype_summary(player_id), ag)
    markdown = template_report(facts, row)
    if problems := {k: v for k, v in run_checks(markdown, facts).items() if v}:
        raise ExportError(f"Report for {player_id} failed the fact check: {problems}")

    def plural(v: float | None, thing: str) -> str:
        return f"{'?' if v is None else f'{v:,.0f}'} {thing}{'' if v == 1 else 's'}"

    notes = [*exp["notes"],
             "Underrated is Translation minus Attention, rescaled to 0–100",
             f"Attention {score(s['attention_score'])} from {plural(raw['recruiting_stars'], 'recruiting star')} and "
             f"{plural(raw['news_mentions_90d'], 'news mention')} in 90 days",
             f"Marketability {score(s['marketability_score'])} from {plural(raw['social_followers'], 'follower')}"]
    three = "–" if raw["three_pct"] is None else f"{100 * raw['three_pct']:.1f}%"
    return {
        "id": player_id, "name": s["name"], "call": ag["call"], "call_reason": ag["call_reason"],
        "meta": f"{s['height']} {s['position']}, {s['school']}, {s['division']} {s['conference'] or ''}".rstrip()
                + f", {YEARS.get(s['class_year'], s['class_year'])}",
        "scores": {"translation": score(s["translation_score"]), "attention": score(s["attention_score"]),
                   "underrated": score(s["underrated_score"]), "marketability": score(s["marketability_score"])},
        "reasons": [split_fact(f["text"]) for f in exp["top_factors"]],
        "concern": split_fact(exp["top_concern"]["text"]),
        "chart": [[c["label"], c["percentile"], f"{float(row['pct_' + c['stat']]):.0f}", c["weight"] > 0]
                  for c in sorted(p["percentiles_vs_d1_position"], key=lambda c: -c["percentile"])],
        "box": [["PPG", f"{raw['points_pg']:.1f}"], ["RPG", f"{raw['rebounds_pg']:.1f}"], ["APG", f"{raw['assists_pg']:.1f}"],
                ["TS%", f"{100 * der['ts_pct']:.1f}%"], ["AST/TO", f"{der['ast_to']:.2f}"], ["3P%", three]],
        "notes": notes,
        "leverage": [split_fact(lv) for lv in ag["leverage"]],
        "fits": [[f["school"], f["conference"], f"{f['fit']:.1f}", f["reason"]] for f in ag["fits"]],
        "synergy": synergy_page(p["synergy"]),
        "report": markdown,
    }


# --------------------------------------------------------------------------- parity cases
def parity_queries() -> list[str]:
    """Queries both parsers must agree on: hand-written phrasings plus every mix of common parts."""
    from scripts.try_queries import SAMPLE_QUERIES
    examples = json.loads((WEB_DIR / "examples.json").read_text())
    written = [
        "", "guard", "D1-ready wings from small schools", "division iii center at least 6'9 who blocks shots",
        "6-1 or shorter guard who takes care of the ball", "a 6'5 wing", "over 6’8” big man", "most D1-ready bigs",
        "who could play D1 from NAIA", "D-2 or D-3 PG", "div 2 sg", "Division II C", "a C from NAIA", "D1 talent in D3",
        "non-D1 combo guard", "6 feet 4 inches or taller", "6ft or above", "between 6'2 and 6'5", "max 6'11 center",
        "taller than 7 feet", "5'5 or under", "power forward or small forward", "two guard who can score points",
        "C's who rebound", "floor general with court vision", "stretch four", "ranked by translation", "safest big, ready now",
        "low turnover guard, true shooting", "ts% leader", "lead guard not a wing", "blocks and steals and boards",
        "asdf qwerty", "🏀 guard", "<=6'2 guard", ">= 6'8 forward", "under 6'3 and over 6'6", "6'10\" +",
    ]
    levels = ["", "D2", "NAIA or D3", "small-school", "d-1"]
    roles = ["", "point guard", "wing", "big", "PG or SF"]
    sizes = ["", "under 6'4", "at least 6'6\"", "6-7 or taller"]
    skills = ["", "who can shoot and pass", "who defends the rim and rebounds", "efficient scorer, low turnovers"]
    mixes = [" ".join(filter(None, parts)) for parts in itertools.product(levels, roles, sizes, skills)]
    return list(dict.fromkeys([e["query"] for e in examples] + SAMPLE_QUERIES + written + mixes))


def parity_cases(svc: ScoutService, queries: list[str]) -> list[dict[str, Any]]:
    """What Python answers for each query, with the ranking gate on and off."""
    be, cases = svc.backend, []
    for i, q in enumerate([*queries, *(f"who should I watch at {s}?" for s in be.schools[:10])]):
        parsed = qp.parse_query(q, known_schools=be.schools)
        for gated in ((True, False) if i < 60 else (i % 2 == 0,)):
            res = be.search(parsed.filters, limit=25, apply_gate=gated)
            cases.append({"query": q, "gated": gated, "filters": parsed.filters.model_dump(), "chips": parsed.chips(),
                          "total": res["total_matches"], "excluded": res["excluded_by_gate"],
                          "ids": [r["player_id"] for r in res["results"]]})
    return cases


# --------------------------------------------------------------------------- build
_svc: ScoutService | None = None  # one per worker process


def _start_worker(db_path: str) -> None:
    global _svc
    _svc = ScoutService(backend=DuckDBSearchBackend(db_path, dataset="synthetic"), db_path=db_path)


def _write_player(job: tuple[str, str]) -> None:
    player_id, folder = job
    write_json(Path(folder) / f"{player_id}.json", player_page(_svc, player_id))


def _write_parity(path: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    write_json(Path(path), parity_cases(_svc, parity_queries()))


def write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False))


def embed_font(css: str) -> str:
    """Put the typeface inside the stylesheet, so a headline is never drawn in one font and then redrawn in another."""
    data = base64.b64encode((WEB_DIR / FONT).read_bytes()).decode()
    text, n = re.subn(re.escape(f'url("{FONT}")'), f'url("data:font/ttf;base64,{data}")', css)
    if n != 1:
        raise ExportError(f"style.css should load {FONT} exactly once, not {n} times")
    return text


def add_version(out: Path) -> str:
    """Put ?v=<hash of the whole site> on the page's own files, so an update never meets a saved old copy.

    GitHub Pages lets browsers keep files for ten minutes. Without this, a new page can load with
    yesterday's styles. app.js passes the same version on to every data file it asks for.
    """
    files = sorted(f for f in out.rglob("*") if f.is_file())
    version = hashlib.sha256(b"".join(f.relative_to(out).as_posix().encode() + f.read_bytes() for f in files)).hexdigest()[:10]
    for page in out.glob("*.html"):
        page.write_text(re.sub(r'((?:href|src)="(?:style\.css|search\.js|suggest\.js|steady\.js|filters\.js|app\.js|data/index\.json))"', rf'\1?v={version}"', page.read_text()))
    script = out / "app.js"
    script.write_text(re.sub(r'from "\./(search|suggest|steady|filters)\.js"', rf'from "./\1.js?v={version}"', script.read_text()))
    return version


def export(out: Path = OUT_DIR, parity: Path | None = None, limit: int | None = None, workers: int = WORKERS) -> int:
    """Build the site into `out`. `limit` writes only that many player files (for tests)."""
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "synthetic.duckdb"
        ensure_database(db_path)
        svc = ScoutService(backend=DuckDBSearchBackend(db_path, dataset="synthetic"), db_path=db_path)

        if out.exists():
            shutil.rmtree(out)
        shutil.copytree(WEB_DIR, out)
        real_page.fill(out / "real-players.html")
        (out / "style.css").write_text(embed_font((out / "style.css").read_text()))
        (out / FONT).unlink()  # it's in the stylesheet now; its license stays beside it
        players_dir = out / "data" / "players"
        players_dir.mkdir(parents=True)
        write_json(out / "data" / "index.json", {
            "columns": INDEX_COLUMNS + [f"pct_{k}" for k in RANK_STATS], "players": index_rows(svc.backend),
            "synergy_columns": [label for _, label in SYNERGY_COLUMNS], "rules": search_rules(svc.backend.schools)})

        ids = [str(i) for i in svc.backend.scored["player_id"]][:limit]
        # Clean helpers, not copies: on Linux a copy of a program with an open database can wait forever.
        with ProcessPoolExecutor(workers, initializer=_start_worker, initargs=(str(db_path),), mp_context=get_context("spawn")) as pool:
            cases = pool.submit(_write_parity, str(parity)) if parity else None  # runs beside the players
            list(pool.map(_write_player, [(i, str(players_dir)) for i in ids], chunksize=10))
            if cases:
                cases.result()
    add_version(out)
    return len(ids)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=OUT_DIR)
    ap.add_argument("--parity", type=Path, help="also write Python's answers for the JavaScript search test")
    ap.add_argument("--workers", type=int, default=WORKERS)
    args = ap.parse_args()
    n = export(args.out, args.parity, workers=args.workers)
    size = sum(f.stat().st_size for f in args.out.rglob("*") if f.is_file()) / 1e6
    print(f"Wrote {n} players to {args.out} ({size:.1f} MB). Every report passed the fact check.")


if __name__ == "__main__":
    main()
