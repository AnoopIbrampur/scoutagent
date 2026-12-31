"""What the real-player page shows, as plain data: search, one player, latest games, watchlist, side by side.

local_app/server.py sends these to the page in local_app/, which only draws them. Every number is already
written out here, so the page never rounds or works anything out for itself.

Points and minutes lead everywhere. The ScoutAgent score comes last, with how it did in the locked
test, and there are no Sign, Watch or Pass calls on real people.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd
from pydantic import ValidationError

from scout import live, watchlist
from scout.config import SCORING_CONFIG
from scout.live_search import CONFERENCES, POWER, Picked, headline, in_use, in_words, parse, pick, search
from scout.query_parser import inches_to_str
from scout.sportsdataverse import MIN_MINUTES

STALE_DAYS = 3
MAX_COMPARED = 3
AVERAGE_SCALE, NIGHT_SCALE = 40, 50  # how far the points line runs, unless someone passes it
GROUP_NAME = {"G": "guards", "F": "forwards", "C": "centers"}
BASELINE_NAME = {"points_pg": "points per game"}  # what Phase 3 named
START = "smaller conference"  # what the list shows before anything is typed
EXAMPLES = {
    "6'5 wing, 38% from three": "6'5 wing from a smaller conference who shoots 38% from three",
    "Point guards with 5+ assists": "point guards with 5+ assists and under 3 turnovers",
    "Freshmen scoring 12+": "mid-major freshmen scoring 12+",
    "Mid-major shot blockers": "mid-major big who protects the rim",
    "Guards heating up lately": "mid-major guards heating up lately",
}
_HEIGHTS = [["", "Any"]] + [[h, inches_to_str(h)] for h in range(60, 91)]
FILTERS = [  # the row of filters. web/filters.js draws them, and scout/live_search.py's Picked reads them back
    {"label": "Position", "parts": [{"kind": "many", "key": "positions", "options": [
        ["PG", "Point guard", "PG"], ["SG", "Shooting guard", "SG"], ["SF", "Small forward", "SF"], ["PF", "Power forward", "PF"], ["C", "Center", "C"]]}]},
    {"label": "Height", "parts": [{"kind": "menu", "key": "height_min", "label": "At least", "short": "# or taller", "options": _HEIGHTS},
                                  {"kind": "menu", "key": "height_max", "label": "At most", "short": "# or shorter", "options": _HEIGHTS}]},
    {"label": "Class", "parts": [{"kind": "many", "key": "years", "options": [[y, y] for y in ("Freshman", "Sophomore", "Junior", "Senior")]}]},
    {"label": "Team", "parts": [{"kind": "menu", "key": "where", "label": "Conference", "options": [
        ["", "Any"], ["smaller", "Smaller conferences"], ["low", "Weakest half"], ["power", "Power conferences"], *sorted(([c, name] for c, (name, _) in CONFERENCES.items()), key=lambda x: x[1].lower())]},
        {"kind": "one", "key": "team", "label": "How good the team is", "options": [["stronger", "Stronger teams"], ["weaker", "Weaker teams"]]}]},
    {"label": "Good at", "parts": [{"kind": "many", "key": "skills", "options": [
        ["passing", "Passing"], ["shooting", "Shooting"], ["scoring", "Scoring"], ["rebounding", "Rebounding"], ["defense", "Defense"],
        ["rim_protection", "Protecting the rim"], ["efficiency", "Scoring efficiently"], ["ball_security", "Taking care of the ball"]]}]},
    {"label": "Stats", "parts": [{"kind": "numbers", "key": "stats", "options": [
        ["points_pg", "Points at least", "#+ points"], ["rebounds_pg", "Rebounds at least", "#+ rebounds"], ["assists_pg", "Assists at least", "#+ assists"],
        ["steals_pg", "Steals at least", "#+ steals"], ["blocks_pg", "Blocks at least", "#+ blocks"], ["turnovers_pg", "Turnovers at most", "# turnovers at most"],
        ["minutes_pg", "Minutes at least", "#+ minutes"], ["three_pct", "3P% at least", "#%+ from three"], ["fg_pct", "FG% at least", "#%+ shooting"], ["ft_pct", "FT% at least", "#%+ free throws"]]}]},
    {"label": "Role", "parts": [{"kind": "one", "key": "role", "options": [["starter", "Starter"], ["bench", "Off the bench"]]},
                                {"kind": "one", "key": "lately", "label": "Lately", "options": [["yes", "Heating up lately", "heating up"]]}]},
]
PHRASES = [  # what the search box can finish as you type. tests/test_live_search.py checks the search understands each one
    "point guard", "shooting guard", "small forward", "power forward", "combo guard", "center", "guard", "wing", "forward", "stretch four", "big man",
    "freshman", "sophomore", "junior", "senior", "smaller conference", "mid-major", "power conference",
    "who can shoot", "who can pass", "who can score", "who can rebound", "who can defend", "who protects the rim", "who shoots 38% from three",
    "rim protector", "heating up lately", "starter", "off the bench", "at least 6'6", "under 6'4", "over 15 points", "under 3 turnovers", "5+ assists", "8+ rebounds",
]
SORTS = {  # menu label -> column
    "Best for this search": None, "Points": "points_pg", "Minutes": "minutes_pg", "Rebounds": "rebounds_pg", "Assists": "assists_pg",
    "3P%": "three_pct", "True shooting": "ts_pct", "Last 5 games": "trend", "ScoutAgent score": "score",
}
COLUMNS = {  # column a list can be ranked by -> (its heading, how to write it)
    "points_pg": ("Points", "{:.1f}"), "minutes_pg": ("Minutes", "{:.1f}"), "rebounds_pg": ("Rebounds", "{:.1f}"),
    "assists_pg": ("Assists", "{:.1f}"), "blocks_pg": ("Blocks", "{:.1f}"), "steals_blocks": ("Stl + blk", "{:.1f}"),
    "three_pct": ("3P%", "%"), "ts_pct": ("TS%", "%"), "ast_to": ("Ast/TO", "{:.1f}"), "skills": ("Match", "{:.0f}"),
    "trend": ("Last 5", "{:+.1f}"), "score": ("Score", "{:.1f}"),
}
NAMES = {"points_pg": "Points", "rebounds_pg": "Rebounds", "assists_pg": "Assists", "steals_pg": "Steals", "blocks_pg": "Blocks",
         "ts_pct": "True shooting", "three_pct": "3P%", "ft_pct": "FT%", "ast_to": "Assists per turnover"}


class Problem(Exception):
    """Something the page should say in words."""


@dataclass(frozen=True)
class Board:
    """The last good board, its players, and where its files are."""

    folder: Path
    built: int
    about: dict[str, Any]
    players: pd.DataFrame

    def player(self, player_id: str) -> pd.Series:
        found = self.players[self.players["player_id"] == player_id]
        if found.empty:
            raise Problem("That player isn't on this season's board.")
        return found.iloc[0]


@lru_cache(maxsize=1)
def _load(folder: Path, built: int) -> Board:
    about = live.load_board(folder)
    return Board(folder, built, about, pd.DataFrame(about.pop("players")))


def open_board(folder: Path) -> Board | None:
    """The board, read again only after a refresh swaps in a new one. None if none has been built here."""
    where = live.current(folder)
    return _load(folder, (where / "board.json").stat().st_mtime_ns) if where else None


@lru_cache(maxsize=4)
def _nights(folder: Path, built: int, days: int) -> pd.DataFrame:
    return live.latest_games(live.current(folder), days)


# --------------------------------------------------------------------------- how things are written
def day(iso: str) -> str:
    d = date.fromisoformat(iso[:10])
    return f"{d:%B} {d.day}, {d.year}"


def short_day(when: Any) -> str:
    d = pd.Timestamp(when)
    return f"{d:%b} {d.day}"


def height(inches: float | None) -> str:
    return "" if pd.isna(inches) else inches_to_str(int(inches))


def number(v: float | None, form: str = "{:.1f}") -> str:
    if pd.isna(v):
        return "–"
    if form == "%":
        return f"{100 * v:.1f}%"
    said = form.format(v)
    return said.lstrip("+-") if not float(said) else said.replace("-", "−")  # no change is 0.0, not +0.0


def percent(v: float | None) -> str:
    return number(v, "%")


def stat(p: pd.Series, column: str) -> str:
    return number(p[column], "%" if column.endswith("_pct") else "{:.1f}")


def short_of_all(v: float) -> str:
    """The share of others he, or his team, is ahead of. Nobody is ahead of all of them, himself included."""
    return f"{min(max(v, 1), 99):.0f}%"


def ordinal(v: float) -> str:
    n = int(round(v))
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def plural(n: int, one: str) -> str:
    return f"{n:,} {one}{'' if n == 1 else 's'}"


def conference(key: str) -> str:
    return CONFERENCES.get(key, (key,))[0]


def opponent(g: pd.Series) -> str:
    return f"{'at' if g['home_away'] == 'away' else 'vs'} {g['opponent'] if pd.notna(g['opponent']) else '?'}"


def result(g: pd.Series) -> str:
    return f"{'W' if g['won'] else 'L'} {g['team_score']:.0f}–{g['opponent_team_score']:.0f}"


def listed(p: pd.Series, *more: str) -> str:
    """'6'5" SG, Place, junior': what he is, leaving out anything the source doesn't have."""
    who = " ".join(filter(None, [height(p["height_in"]), p["position"]]))
    year = p.get("year")
    return ", ".join(filter(None, [who, *more, year.lower() if isinstance(year, str) else ""]))


def scale_for(points: pd.Series, usual: int) -> int:
    top = points.max()
    return usual if pd.isna(top) or top <= usual else math.ceil(top / 10) * 10


def on_scale(v: float, scale: int) -> float:
    return round(100 * min(max(v, 0), scale) / scale, 2)


# --------------------------------------------------------------------------- the top of the page
def saved_players(folder: Path) -> dict[str, dict[str, str]]:
    try:
        return watchlist.load(folder)
    except ValueError as e:  # half-written or edited by hand: say so, and never write over it
        raise Problem(f"Your watchlist file is damaged, so it was left alone. It's {folder / watchlist.NAME}.") from e


def header(folder: Path, today: date | None = None) -> dict[str, Any]:
    """What the page needs before anything is searched, and anything wrong with the data."""
    board = open_board(folder)
    if board is None:
        return {"state": "empty"}
    if live.outdated(folder):
        return {"state": "outdated"}
    about, checked = board.about, live.status(folder)
    age = ((today or date.today()) - date.fromisoformat(about["latest_game"])).days
    warnings = []
    if age > STALE_DAYS:
        warnings.append(f"This data is {age} days old. The latest game here is from {day(about['latest_game'])}. If “Get the latest games” "
                        "finds nothing newer, either the source is behind or nobody has played since.")
    if checked.get("problem"):
        warnings.append(f"The refresh on {day(checked['failed_at'])} failed, so this is the last good board. "
                        f"What went wrong: {checked['problem']}")
    try:
        saved = len(saved_players(folder))
    except Problem as e:
        saved = 0
        warnings.append(str(e))
    return {
        "state": "ready", "built": str(board.built), "warnings": warnings, "saved": saved, "days": about["days"], "minutes": MIN_MINUTES,
        "about": f"Games through {day(about['latest_game'])}. {len(board.players):,} players on {about['teams']} teams.",
        "examples": [{"label": k, "query": v} for k, v in EXAMPLES.items()], "phrases": PHRASES, "filters": FILTERS,
        "schools": sorted(board.players["place"].dropna().unique()), "sorts": list(SORTS),
        "how": how_to_read(about),
        "checked": f"Source last checked {day(checked['checked_at'])}." if checked.get("checked_at") else "",
    }


def how_to_read(about: dict[str, Any]) -> list[list[str]]:
    test, start, full = about["test"], SCORING_CONFIG["reliability_prior"], SCORING_CONFIG["full_trust_minutes"]
    span = f"{number(test['edge'], '{:+.3f}')}, 95% interval {number(test['low'], '{:+.3f}')} to {number(test['high'], '{:+.3f}')}"
    return [
        ["Points and minutes come first", f"The ScoutAgent score {'beat' if test['beat'] else 'did not beat'} {BASELINE_NAME[test['baseline']]} "
         f"in the locked test on {test['players']} real players who moved up ({span}), so it never decides who shows up in a search."],
        ["No calls and no portal", "This page makes no sign, watch or pass call, and it doesn't know who is in the transfer portal."],
        ["It's a partial season", f"The test used full seasons. {about['still_pulled']:.0%} of players here are under {full} minutes, "
         f"and until then a score is pulled toward {start:.0f}."],
        ["Positions are partly estimated", "The source says guard, forward or center. Guards with more assists count as PG and the rest as SG, "
         "and forwards with more rebounds count as PF and the rest as SF."],
        ["Smaller conferences", "Everyone outside the ACC, Big 12, Big East, Big Ten, Pac-12 and SEC, whose teams rate well above the rest this season."],
        ["Not here", f"{about['left_out']} D1 players with no position listed, and anyone who hasn't played a minute. A height search leaves out "
         "anyone with no height listed."],
    ]


# --------------------------------------------------------------------------- lists
def average_rows(rows: pd.DataFrame, column: str, first: int, scale: int) -> list[dict[str, Any]]:
    """One row per player: the number the list is ranked by, and his points per game before and during his last five."""
    beside, others = other_columns(column)
    out = []
    for i, (_, p) in enumerate(rows.iterrows()):
        lately = pd.notna(p["trend"])
        out.append({
            "id": p["player_id"], "rank": first + i + 1, "name": p["name"], "sub": listed(p, p["place"]),
            "main": number(p[column], COLUMNS[column][1]),
            "side": number(p[beside]), "unit": "min" if beside == "minutes_pg" else "pts",
            "a": on_scale(p["earlier_points"], scale) if lately else None, "b": on_scale(p["last_points"], scale) if lately else None,
            "a_text": number(p["earlier_points"]), "b_text": number(p["last_points"]),
            "none": None if lately else f"{plural(int(p['games']), 'game')} so far",
            "more": [stat(p, c) for c in others],
        })
    return out


def other_columns(column: str) -> tuple[str, list[str]]:
    """What goes beside the ranked number: points (or minutes, if it is points), then three more where there's room."""
    beside = "minutes_pg" if column == "points_pg" else "points_pg"
    return beside, [c for c in ("minutes_pg", "rebounds_pg", "assists_pg", "three_pct") if c not in (column, beside)][:3]


def headings(column: str) -> dict[str, Any]:
    beside, others = other_columns(column)
    return {"main": COLUMNS[column][0], "beside": COLUMNS[beside][0], "more": [COLUMNS[c][0] for c in others]}


def active(rows: pd.DataFrame, about: dict[str, Any]) -> pd.Series:
    return pd.to_datetime(rows["last_game"]) > pd.Timestamp(about["latest_game"]) - pd.Timedelta(days=about["days"])


def ranked(rows: pd.DataFrame, column: str) -> pd.DataFrame:
    """Sort by a column from the menu. A percentage on too few tries goes last, so a 2-for-2 can't lead."""
    by = rows[column]
    if column in live.TRIES:
        tries, least = live.TRIES[column]
        by = by.where(rows[tries] >= least)
    return rows.assign(_by=by).sort_values(["_by", "minutes", "player_id"], ascending=[False, False, True], na_position="last").drop(columns="_by")


def search_page(board: Board, text: str = "", sort: str = "Best for this search", small: bool = False, recent: bool = False,
                first: int = 0, limit: int = 50, filters: str = "") -> dict[str, Any]:
    """Read the search, and return the players it found with what it used and what it couldn't."""
    text = text.strip()
    q = parse(text or START, board.players)
    if filters:
        try:
            q = pick(q, Picked.model_validate_json(filters))
        except ValidationError:
            raise Problem("That filter doesn't exist.") from None
    asked = bool(text or filters)
    out: dict[str, Any] = {"facts": in_words(q) if asked else [], "filters": in_use(q), "unused": q.unused if text else [], "rows": [], "total": 0, "warning": None,
                           "title": headline(q) if asked else "Top scorers outside the power conferences"}
    if q.lower_divisions:
        out["warning"] = (f"This data only covers D1, so nobody from {' or '.join(q.lower_divisions)} is here. "
                          "These are D1 players who match the rest.")
    if text and not filters and not q.understood():
        return out | {"title": None, "empty": ["That search didn't match anything here",
                                "Try a position, a height, a class, a school or conference, a number like “12+ points” or “38% from three”, or a player's name."]}
    rows, hidden = search(board.players, q, small=small)
    if recent:
        rows = rows[active(rows, board.about)]
    column, ranking = q.order()
    if SORTS[sort]:
        column, ranking = SORTS[sort], sort if sort in ("3P%", "ScoutAgent score") else sort.lower()
        rows = ranked(rows, column)
        if not asked and column != "points_pg":
            out["title"] = "Players outside the power conferences"
    if hidden:
        out["under"] = hidden
        out["hidden"] = f"{hidden:,} more {'has' if hidden == 1 else 'have'} under {MIN_MINUTES} minutes."
    if rows.empty:
        return out | {"empty": ["Nobody matches", "Loosen a filter" + (", or include small samples." if hidden else ".")]}
    scale = scale_for(rows[["earlier_points", "last_points"]].max(), AVERAGE_SCALE)
    return out | {"total": len(rows), "said": f"{plural(len(rows), 'player')}, ranked by {ranking}", **headings(column), "scale": scale, "rows": average_rows(rows.iloc[first:first + limit], column, first, scale)}


def latest_page(board: Board, days: int = 1, everywhere: bool = False, first: int = 0, limit: int = 50) -> dict[str, Any]:
    """The best scoring nights from the last days with games: that night's points beside his season average."""
    g = _nights(board.folder, board.built, days).merge(
        board.players[["player_id", "name", "position", "height_in", "year", "place", "conference", "points_pg"]], on="player_id")
    if not everywhere:
        g = g[~g["conference"].isin(POWER)]
    if g.empty:
        return {"rows": [], "total": 0, "empty": ["No games from these players", "Try a longer stretch, or players from everywhere."]}
    scale, rows = scale_for(g["points"], NIGHT_SCALE), []
    for i, (_, x) in enumerate(g.iloc[first:first + limit].iterrows()):
        rows.append({
            "id": x["player_id"], "rank": first + i + 1, "name": x["name"], "sub": listed(x, x["place"]),
            "game": f"{short_day(x['game_date'])} {opponent(x)}, {result(x)}", "main": f"{x['points']:.0f}", "side": number(x["points"] - x["points_pg"], "{:+.1f}"), "unit": "vs avg", "more": [],
            "a": on_scale(x["points_pg"], scale), "b": on_scale(x["points"], scale), "a_text": number(x["points_pg"]), "b_text": f"{x['points']:.0f}",
            "none": None, "tag": f"{x['points']:.0f} points {opponent(x).replace('vs ', 'against ', 1)} on {short_day(x['game_date'])}",
            "line": f"{x['minutes']:.0f} min, {x['rebounds']:.0f} reb, {x['assists']:.0f} ast, {x['steals']:.0f} stl, {x['blocks']:.0f} blk. "
                    f"{x['fgm']:.0f}-{x['fga']:.0f} shooting, {x['tpm']:.0f}-{x['tpa']:.0f} from three.",
        })
    return {"rows": rows, "total": len(g), "said": f"{plural(len(g), 'performance')}, highest scoring first", "main": "Points", "beside": "Vs average",
            "more": [], "scale": scale}


def watchlist_page(board: Board, folder: Path) -> dict[str, Any]:
    """Everyone saved, with notes. A player who has left the board keeps his note in the file."""
    saved = saved_players(folder)
    if not saved:
        return {"rows": [], "total": 0, "empty": ["Nobody on your watchlist yet", "Open a player and press “Add to watchlist”, or write a note on him."]}
    rows = ranked(board.players[board.players["player_id"].isin(saved)], "points_pg")
    missing = len(saved) - len(rows)
    warning = (f"{plural(missing, 'saved player')} {'isn' if missing == 1 else 'aren'}'t on this season's board right now. Your notes are kept."
               if missing else None)
    if rows.empty:
        return {"rows": [], "total": 0, "warning": warning}
    scale = scale_for(rows[["earlier_points", "last_points"]].max(), AVERAGE_SCALE)
    out = average_rows(rows, "points_pg", 0, scale)
    for r in out:
        r["note"] = saved[r["id"]]["note"]
    return {"rows": out, "total": len(out), "said": f"{plural(len(out), 'player')}, ranked by points per game", "warning": warning,
            **headings("points_pg"), "scale": scale}


# --------------------------------------------------------------------------- one player
def player_page(board: Board, folder: Path, player_id: str) -> dict[str, Any]:
    """Everything about one player."""
    p, about = board.player(player_id), board.about
    group, test = GROUP_NAME[p["group"]], about["test"]
    chart = [[NAMES[s], stat(p, s), round(p[f"pct_{s}"], 1), f"{p[f'pct_{s}']:.0f}"] for s in live.COMPARED if pd.notna(p[f"pct_{s}"])]
    chart.sort(key=lambda c: -c[2])
    left_out = [NAMES[s] for s in ("three_pct", "ft_pct") if pd.isna(p[f"pct_{s}"])]
    if chart:
        said = (f"The share of D1 {group} with {MIN_MINUTES}+ minutes that he beats, per game. The line down the middle is 50, the middle of the group."
                + (f" Too few tries to compare: {', '.join(left_out)}." if left_out else ""))
    else:
        said = f"The comparison starts at {MIN_MINUTES} minutes. He has {p['minutes']:.0f}."
    try:
        saved = saved_players(folder)
        mine = {"saved": player_id in saved, "note": saved.get(player_id, {}).get("note", ""), "problem": None}
    except Problem as e:
        mine = {"saved": False, "note": "", "problem": str(e)}
    return {
        "id": player_id, "name": p["name"], "meta": listed(p, p["school"], conference(p["conference"])),
        "small": f"Small sample: {p['minutes']:.0f} minutes" if p["sample"] == "small" else None,
        "facts": f"Started {p['starts']:.0f} of {plural(int(p['games']), 'game')}. Last played {day(p['last_game'])}.",
        "points": stat(p, "points_pg"),
        "box": [["Minutes", stat(p, "minutes_pg")], ["Rebounds", stat(p, "rebounds_pg")], ["Assists", stat(p, "assists_pg")], ["Turnovers", stat(p, "turnovers_pg")],
                ["FG%", percent(p["fg_pct"])], ["3P%", percent(p["three_pct"])], ["FT%", percent(p["ft_pct"])], ["TS%", percent(p["ts_pct"])]],
        "tries": f"A game: {number(p['fg_att_pg'])} shots, {number(p['three_att_pg'])} threes and {number(p['ft_att_pg'])} free throws. "
                 "TS% is points per shot, counting threes and free throws.",
        "lately": lately(p), "chart": chart, "chart_title": f"Against D1 {group}", "chart_note": said,
        "also": f"His team is stronger than {short_of_all(p['team_pct'])} of D1.",
        "score": number(p["score"]),
        "score_note": f"In a locked test on {test['players']} real players who moved up, this score {'beat' if test['beat'] else 'did not beat'} "
                      f"{BASELINE_NAME[test['baseline']]} at predicting who would earn minutes, so treat it as one more number, not a verdict.",
        "log": game_rows(live.game_log(live.current(folder), player_id)), "log_columns": [c for c, _ in LOG], **mine,
    }


def lately(p: pd.Series) -> dict[str, Any]:
    """His last five games beside the ones before, or why that can't be shown."""
    if pd.isna(p["trend"]):
        return {"none": f"This needs {2 * live.LAST} games: his last {live.LAST}, and at least {live.LAST} before them. He has played {p['games']:.0f}."}
    rows = [[name, number(p[f"last_{k}"]), number(p[f"earlier_{k}"]), number(p[f"last_{k}"] - p[f"earlier_{k}"], "{:+.1f}")]
            for name, k in (("Points", "points"), ("Minutes", "minutes"), ("Rebounds", "rebounds"), ("Assists", "assists"))]
    scale = scale_for(p[["earlier_points", "last_points"]].astype(float), AVERAGE_SCALE)
    return {"none": None, "change": number(p["trend"], "{:+.1f}"), "earlier_games": f"{p['earlier_games']:.0f}", "scale": scale,
            "a": on_scale(p["earlier_points"], scale), "b": on_scale(p["last_points"], scale),
            "a_text": number(p["earlier_points"]), "b_text": number(p["last_points"]), "rows": rows}


LOG = [  # heading, how to write it
    ("Min", lambda g: f"{g['minutes']:.0f}"), ("Pts", lambda g: f"{g['points']:.0f}"), ("Reb", lambda g: f"{g['rebounds']:.0f}"),
    ("Ast", lambda g: f"{g['assists']:.0f}"), ("FG", lambda g: f"{g['fgm']:.0f}-{g['fga']:.0f}"), ("3P", lambda g: f"{g['tpm']:.0f}-{g['tpa']:.0f}"),
    ("FT", lambda g: f"{g['ftm']:.0f}-{g['fta']:.0f}"), ("Stl", lambda g: f"{g['steals']:.0f}"), ("Blk", lambda g: f"{g['blocks']:.0f}"),
    ("TO", lambda g: f"{g['turnovers']:.0f}"),
]


def game_rows(log: pd.DataFrame) -> list[list[Any]]:
    """[date, opponent, result, [each number in LOG]] for every game with minutes, newest first."""
    return [[short_day(g["game_date"]), opponent(g), result(g), [write(g) for _, write in LOG]] for _, g in log.iterrows()]


def compare_page(board: Board, player_ids: list[str]) -> dict[str, Any]:
    """Two or three players side by side, with each number's percentile at his position group."""
    ids = list(dict.fromkeys(player_ids))
    if not 2 <= len(ids) <= MAX_COMPARED:
        raise Problem("Pick two or three players to compare.")
    people = [board.player(i) for i in ids]

    def cell(p: pd.Series, column: str) -> list[str | None]:
        rank = p.get(f"pct_{column}")
        return [stat(p, column), None if rank is None or pd.isna(rank) else ordinal(rank)]

    def plain(write: Any) -> list[list[str | None]]:
        return [[write(p), None] for p in people]

    rows = [["School", plain(lambda p: p["place"])], ["Conference", plain(lambda p: conference(p["conference"]))],
            ["Listed", plain(lambda p: listed(p) or "–")], ["Games", plain(lambda p: f"{p['games']:.0f}")], ["Minutes", plain(lambda p: stat(p, "minutes_pg"))]]
    rows += [[name, [cell(p, s) for p in people]] for name, s in (
        ("Points", "points_pg"), ("Rebounds", "rebounds_pg"), ("Assists", "assists_pg"), ("Steals", "steals_pg"), ("Blocks", "blocks_pg"),
        ("Turnovers", "turnovers_pg"), ("True shooting", "ts_pct"), ("3P%", "three_pct"), ("FT%", "ft_pct"), ("Assists per turnover", "ast_to"))]
    rows += [["Points, last 5 games", plain(lambda p: number(p["trend"], "{:+.1f}"))], ["ScoutAgent score", plain(lambda p: number(p["score"]))]]
    return {"players": [{"id": p["player_id"], "name": p["name"]} for p in people], "rows": rows,
            "note": f"The small number is his percentile among D1 guards, forwards or centers with {MIN_MINUTES}+ minutes, whichever he is. "
                    "“Points, last 5 games” is the change from his earlier games."}
