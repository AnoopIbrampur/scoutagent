"""Fill in web/real-players.html from the committed test result, so no number is typed by hand.

Reads docs/real_test_result.json and nothing else. That file holds totals only, and this module picks
the fields it needs by name, so a player's name has no way onto the page. It never opens data/real/.
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any

from scout.config import PROJECT_ROOT, SYNERGY_WEIGHTS

RESULT = PROJECT_ROOT / "docs" / "real_test_result.json"
MAIN = "Main measure (edge = difference from the baseline)"
QUARTER = "Rotation players in the top quarter"
SECOND = "Second question: what is left once pre-move minutes are known"
LABELS = {  # every score in the result, in table order
    "points_pg": "Points per game",
    "pre_minutes_share": "Share of his team’s minutes",
    "refitted": "Refitted score",
    "shipped": "This demo’s score, box-score part",
    "no_conference": "The same, without the conference adjustment",
    "box_bpm": "Box plus-minus (box_bpm)",
}
OURS = ("shipped", "refitted")
CHART = ("shipped", "refitted", "pre_minutes_share")
AXIS = (-0.18, 0.09)  # left and right ends of the first chart, in rank correlation
SHARES = (0.5, 0.9)  # and of the second, as shares of players


class PageError(RuntimeError):
    """The page would be wrong or incomplete, so the build stops."""


def signed(v: float) -> str:
    return f"{v:+.3f}".replace("-", "−")


def percent(v: float) -> str:
    return f"{100 * v:.0f}%"


def at(v: float, axis: tuple[float, float] = AXIS) -> str:
    """Where a value sits on a chart, as a percentage of its width."""
    share = (v - axis[0]) / (axis[1] - axis[0])
    if not 0 <= share <= 1:
        raise PageError(f"{v} is off the chart, which runs from {axis[0]} to {axis[1]}")
    return f"{100 * share:.1f}"


def line(score: str, label: str, low: float, dot: float, high: float, zero: float, axis: tuple[float, float], value: str, side: str) -> str:
    """One row of a chart: a dot for the result, a line for its interval, and a mark for what it's compared with."""
    return (f'        <li class="{"" if score in OURS else "other"}"><span class="label">{html.escape(label)}</span>'
            f'<span class="range" aria-hidden="true" style="--zero:{at(zero, axis)}%;--low:{at(low, axis)}%;--high:{at(high, axis)}%;--dot:{at(dot, axis)}%"><i></i></span>'
            f'<span class="value">{value} <span class="side">{side}</span></span></li>')


def by_score(result: dict[str, Any], section: str) -> dict[str, dict[str, Any]]:
    return {row["score"]: row for row in result[section]}


def values(result: dict[str, Any]) -> dict[str, str]:
    """Every blank in the template, as text."""
    main, quarter, second = (by_score(result, s) for s in (MAIN, QUARTER, SECOND))
    demo, refit = main["shipped"], main["refitted"]
    if not (demo["edge_high"] < 0 and refit["edge_low"] <= 0 <= refit["edge_high"]):
        raise PageError("The page's wording no longer fits the result, so rewrite it before publishing.")

    chart = "\n".join(
        line(s, LABELS[s], r["edge_low"], r["edge"], r["edge_high"], 0, AXIS, signed(r["edge"]), f'{signed(r["edge_low"])} to {signed(r["edge_high"])}')
        for s, r in ((s, main[s]) for s in CHART))
    everyone = quarter["all moves up"]["rate"]
    shares = "\n".join(
        line(s, label, r["low"], r["rate"], r["high"], everyone, SHARES, percent(r["rate"]), f'{100 * r["low"]:.0f}% to {100 * r["high"]:.0f}%')
        for s, label, r in ((s, label, quarter[s]) for s, label in
                            (("points_pg", "Points per game"), ("refitted", "Refitted score"), ("shipped", "This demo’s score"))))

    def difference(r: dict[str, Any]) -> str:
        return "–" if r["edge"] is None else f"{signed(r['edge'])} [{signed(r['edge_low'])}, {signed(r['edge_high'])}]"

    table = "\n".join(
        f'          <tr><th scope="row">{html.escape(label).replace("box_bpm", "<code>box_bpm</code>")}</th>'
        f"<td data-label=\"Rank correlation\">{main[s]['measure']:.3f} [{signed(main[s]['low']).lstrip('+')}, {main[s]['high']:.3f}]</td>"
        f"<td data-label=\"Difference\">{difference(main[s])}</td>"
        f"<td data-label=\"Became rotation players\">{percent(quarter[s]['rate'])} [{100 * quarter[s]['low']:.0f}, {100 * quarter[s]['high']:.0f}]</td></tr>"
        for s, label in LABELS.items())
    extra, ppg = second["refitted"], second["points_pg"]
    return {
        "players": f"{result['arrivals']:,}", "chart": chart, "shares": shares, "table": table, "zero": at(0),
        "everyone": percent(everyone), "everyone_at": at(everyone, SHARES),
        "demo_gap": f"{-demo['edge']:.3f}", "demo_near": f"{-demo['edge_high']:.3f}", "demo_far": f"{-demo['edge_low']:.3f}",
        "refit_edge": signed(refit["edge"]), "refit_low": signed(refit["edge_low"]), "refit_high": signed(refit["edge_high"]),
        "extra": f"{extra['measure']:.3f}", "extra_low": f"{extra['low']:.3f}", "extra_high": f"{extra['high']:.3f}",
        "ppg_extra": f"{ppg['measure']:.3f}", "ppg_extra_low": f"{ppg['low']:.3f}", "ppg_extra_high": f"{ppg['high']:.3f}",
        "synergy_share": percent(sum(SYNERGY_WEIGHTS.values())),
    }


def fill(path: Path, result_path: Path = RESULT) -> None:
    """Fill in the page at `path`. A missing result, blank or leftover stops the build."""
    try:
        blanks = values(json.loads(result_path.read_text()))
    except (OSError, KeyError, TypeError) as e:
        raise PageError(f"Can't fill in {path.name} from {result_path.name}: {e!r}") from e
    text = path.read_text()
    asked = set(re.findall(r"\{\{(\w+)\}\}", text))
    if asked != set(blanks):
        raise PageError(f"{path.name} and its numbers don't line up: {sorted(asked ^ set(blanks))}")
    path.write_text(re.sub(r"\{\{(\w+)\}\}", lambda m: blanks[m[1]], text))
