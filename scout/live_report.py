"""Where a player's shots come from, and a written report on him, for the real-player page only.

Shots come from the play-by-play: what kind, where from, whether it went in and who passed. That isn't
Synergy. It can't see a pick-and-roll, a post-up or an isolation, so nothing here says it can.

The report is built by fixed rules, not a language model. Every number in it has to be one of the facts it was
given, already written the way the page shows them (report_facts), or the report isn't shown. It makes no
call on the player.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from scout import live, live_page
from scout.live_page import GROUP_NAME, MIN_MINUTES, NAMES, Board, conference, height, number, percent, plural, stat
from scout.report import check_numbers

ZONES = {"rim": "At the rim", "short": "Short twos", "long": "Long twos", "corner": "Corner threes", "arc": "Other threes"}
KINDS = {"rim": "At the rim", "jumper": "Other twos", "three": "Threes"}
KIND = {"rim": "rim", "short": "jumper", "long": "jumper", "corner": "three", "arc": "three"}
SHORT = 10     # feet from the hoop where a short two ends
CORNER = 8.75  # feet past the hoop: 14 from the baseline, the usual line for a corner three
ENOUGH = 10    # shots, or baskets, before a percentage is shown
SURE = 20      # shots from one place before the report will talk about it
APART = 0.05   # and how far from the others he has to be
HIGH, LOW = 75, 25


# --------------------------------------------------------------------------- shots
def count_shots(files: Path) -> pd.DataFrame:
    """Tries, makes and assisted makes for every player from every zone, in the games the box scores have.

    In the source x runs across the floor with the hoop at 25, and y runs away from it. The two files can
    be a day apart, so only games with a box score count. That keeps his shots and his season in step.
    """
    con = duckdb.connect()
    con.execute("set memory_limit='1GB'; set threads=4")
    return con.execute(f"""
        with played as (select distinct game_id, athlete_id, team_id from read_parquet($box) where minutes > 0),
        s as (select *, sqrt(pow(coordinate_x_raw - 25, 2) + pow(coordinate_y_raw, 2)) as feet from read_parquet($shots)
              where type_text <> 'MadeFreeThrow')
        select s.athlete_id_1 as athlete_id, s.team_id,
               case when score_value = 3 then case when coordinate_y_raw <= {CORNER} then 'corner' else 'arc' end
                    when type_text in ('LayUpShot', 'DunkShot', 'TipShot') then 'rim'
                    when feet < {SHORT} then 'short' else 'long' end as zone,
               count(*) as tries, count(*) filter (scoring_play) as made,
               count(*) filter (scoring_play and athlete_id_2 is not null) as passed
        from s join played p on p.game_id = s.game_id and p.athlete_id = s.athlete_id_1 and p.team_id = s.team_id
        group by all order by all""", {"box": str(files / live.FILES["box"][1]), "shots": str(files / live.FILES["shots"][1])}).df()


@lru_cache(maxsize=1)
def _shots(files: Path, built: int, changed: int, regulars: tuple[tuple[str, str], ...]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(each player's counts, the same counts for all guards, forwards and centers with enough minutes)."""
    t = count_shots(files)
    t["kind"] = t["zone"].map(KIND)
    t["key"] = t["athlete_id"].astype(str) + f"-{live.LIVE_SEASON}-" + t["team_id"].astype(str)
    everyone = t.assign(group=t["key"].map(dict(regulars))).dropna(subset=["group"])
    return t, everyone.groupby(["group", "zone", "kind"], as_index=False)[["tries", "made", "passed"]].sum()


def shots_of(board: Board, p: pd.Series) -> tuple[pd.DataFrame, pd.DataFrame] | None:
    """(his counts, his group's counts), or None if the shots file hasn't been downloaded yet."""
    files = live.current(board.folder)
    path = files / live.FILES["shots"][1]
    if not path.exists():
        return None
    full = board.players[board.players["sample"] == "full"]
    mine, groups = _shots(files, board.built, path.stat().st_mtime_ns, tuple(zip(full["player_id"], full["group"])))
    return mine[mine["key"] == p["player_id"]], groups[groups["group"] == p["group"]]


def share(a: float, b: float) -> float | None:
    return a / b if b else None


def shot_page(p: pd.Series, found: tuple[pd.DataFrame, pd.DataFrame] | None) -> dict[str, Any]:
    """The two shot tables."""
    if found is None:
        return {"none": "Shot locations haven't been downloaded yet. “Get the latest games” adds them, once a day at most."}
    mine, group = found
    total, who = int(mine["tries"].sum()), GROUP_NAME[p["group"]]
    if not total:
        return {"none": "The play-by-play has no shots from him this season."}

    def rows(by: str, names: dict[str, str], top: str, bottom: str) -> list[list[str]]:
        his, theirs = (t.groupby(by)[["tries", "made", "passed"]].sum().reindex(names, fill_value=0) for t in (mine, group))
        return [[name, *([percent(share(his.at[k, "tries"], total)) if total >= ENOUGH else "–"] if by == "zone" else []), f"{his.at[k, top]} of {his.at[k, bottom]}",
                 percent(share(his.at[k, top], his.at[k, bottom])) if his.at[k, bottom] >= ENOUGH else "–",
                 percent(share(theirs.at[k, top], theirs.at[k, bottom]))] for k, name in names.items()]

    season = int(round(p["fg_att_pg"] * p["games"]))
    missing = f"These are {total} of his {season} shots. The rest aren't in the play-by-play. " if total < season else ""
    return {
        "none": None,
        "from": {"title": "Where he shoots from", "columns": ["Shot", "Share", "Made", "FG%", f"D1 {who}"], "rows": rows("zone", ZONES, "made", "tries")},
        "passed": {"title": "Baskets a teammate set up", "columns": ["Shot", "Assisted", "Share", f"D1 {who}"], "rows": rows("kind", KINDS, "passed", "made")},
        "note": f"{missing}At the rim means layups, dunks and tip-ins. Short twos are other shots inside {SHORT} feet. A percentage needs {ENOUGH} shots. "
                f"The last column is every D1 {who[:-1]} with {MIN_MINUTES}+ minutes, added together.",
        "limits": "This is play-by-play, not Synergy. The spots are marked by the scorer, so they're close rather than exact, and there's no pick-and-roll, post-up or isolation.",
    }


# --------------------------------------------------------------------------- the report
def beats(p: pd.Series, column: str) -> str:
    """The share of his group he beats."""
    return live_page.short_of_all(p[f"pct_{column}"])


def report_facts(board: Board, p: pd.Series, found: tuple[pd.DataFrame, pd.DataFrame] | None) -> dict[str, Any]:
    """Everything the report may say, written as the page writes it."""
    facts: dict[str, Any] = {
        "player": {"height": height(p["height_in"])}, "d1_position_percentiles": {},
        "season": {c: stat(p, c) for c in (*live.COMPARED, "minutes_pg", "turnovers_pg", "three_att_pg", "fg_pct")},
        "games": f"{p['games']:.0f}", "starts": f"{p['starts']:.0f}", "minutes": f"{p['minutes']:.0f}", "team": live_page.short_of_all(p["team_pct"]),
        "beats": {c: beats(p, c) for c in live.COMPARED if pd.notna(p[f"pct_{c}"])},
        "rules": [live.LAST, 2 * live.LAST, MIN_MINUTES, HIGH, LOW],
    }
    if pd.notna(p["trend"]):
        facts["lately"] = {f"{when}_{s}": number(p[f"{when}_{s}"]) for when in ("last", "earlier") for s in ("points", "minutes")}
        facts["lately"] |= {"games": f"{p['earlier_games']:.0f}", "change": number(abs(p["trend"]))}
    if found is not None and found[0]["tries"].sum() >= ENOUGH:
        mine, group = found
        kinds = mine.groupby("kind")["tries"].sum().reindex(KINDS, fill_value=0)
        facts["shares"] = {k: f"{kinds[k] / kinds.sum():.0%}" for k in KINDS}
        his, theirs = mine.set_index("zone"), group.set_index("zone")
        gaps = {z: his.at[z, "made"] / his.at[z, "tries"] - theirs.at[z, "made"] / theirs.at[z, "tries"]
                for z in ZONES if z in his.index and z in theirs.index and his.at[z, "tries"] >= SURE}
        facts["zones"] = {z: {"his": percent(his.at[z, "made"] / his.at[z, "tries"]), "theirs": percent(theirs.at[z, "made"] / theirs.at[z, "tries"]),
                              "made": int(his.at[z, "made"]), "tries": int(his.at[z, "tries"])} for z in gaps}
        facts["good"] = max((z for z in gaps if gaps[z] >= APART), key=gaps.get, default=None)
        facts["bad"] = min((z for z in gaps if gaps[z] <= -APART), key=gaps.get, default=None)
        if mine["made"].sum() >= ENOUGH:
            facts["passed"] = {"his": f"{mine['passed'].sum() / mine['made'].sum():.0%}", "theirs": f"{group['passed'].sum() / group['made'].sum():.0%}"}
    return facts


WHERE = {"rim": "at the rim", "short": "on short twos", "long": "on long twos", "corner": "on corner threes", "arc": "on threes away from the corners"}


def write(p: pd.Series, facts: dict[str, Any]) -> list[list[Any]]:
    """[heading, [paragraph or list of points]] in reading order."""
    who, season, name = GROUP_NAME[p["group"]], facts["season"], p["name"]
    year = f"{p['year'].lower()} " if isinstance(p["year"], str) else ""
    tall = f"{facts['player']['height']} " if facts["player"]["height"] else ""
    small = p["sample"] == "small"

    def line(c: str) -> str:
        each = "" if c.endswith("_pct") or c == "ast_to" else " a game"
        return f"{NAMES[c]}: {season[c]}{each}, better than {facts['beats'][c]} of D1 {who}."

    ranked = sorted(facts["beats"], key=lambda c: -p[f"pct_{c}"])
    good, bad = [c for c in ranked if p[f"pct_{c}"] >= HIGH][:4], [c for c in reversed(ranked) if p[f"pct_{c}"] <= LOW][:4]
    out: list[list[Any]] = [["Who he is", [
        f"{name} is a {tall}{year}{who[:-1]} at {p['school']} ({conference(p['conference'])}). He started {facts['starts']} of {plural(int(p['games']), 'game')} "
        f"and averages {season['points_pg']} points, {season['rebounds_pg']} rebounds and {season['assists_pg']} assists in {season['minutes_pg']} minutes.",
        f"His team rates stronger than {facts['team']} of D1."]]]
    if small:
        out.append(["How he compares", [f"He has played {facts['minutes']} minutes. The comparison with other D1 {who} starts at {MIN_MINUTES}, so there isn't one yet."]])
    else:
        out.append(["What he does well", [[line(c) for c in good]] if good else [f"Nothing here is better than {HIGH}% of D1 {who}."]])
        out.append(["Where he's behind", [[line(c) for c in bad]] if bad else [f"Nothing here is in the bottom {LOW}% of D1 {who}."]])

    if "shares" in facts:
        s, text = facts["shares"], []
        text.append(f"{s['rim']} of his shots are at the rim, {s['jumper']} are other twos and {s['three']} are threes.")
        for key, word in (("good", "better"), ("bad", "worse")):
            if facts[key]:
                z = facts["zones"][facts[key]]
                text.append(f"He shoots {word} than average {WHERE[facts[key]]}: {z['his']} ({z['made']} of {z['tries']}), against {z['theirs']} for D1 {who}.")
        if "passed" in facts:
            text.append(f"A teammate set up {facts['passed']['his']} of his baskets. For D1 {who} it's {facts['passed']['theirs']}.")
        out.append(["How he scores", [" ".join(text)]])

    if "lately" in facts:
        n = facts["lately"]
        moved = "about the same as" if n["change"] == "0.0" else f"{'up' if p['trend'] > 0 else 'down'} {n['change']} from"
        out.append(["Lately", [f"He averaged {n['last_points']} points in his last {live.LAST} games, {moved} the {n['games']} before "
                               f"({n['earlier_points']}). His minutes " + (f"stayed at {n['last_minutes']}." if n["last_minutes"] == n["earlier_minutes"]
                                                                            else f"went from {n['earlier_minutes']} to {n['last_minutes']}.")]])
    else:
        out.append(["Lately", [f"He has played {plural(int(p['games']), 'game')}. Comparing his last {live.LAST} with the ones before needs {2 * live.LAST}."]])
    out.append(["What to check on film", [questions(p, facts)]])
    return out


def questions(p: pd.Series, facts: dict[str, Any]) -> list[str]:
    """What the numbers raise and can't answer, most specific first. The last one is always there."""
    ask, season = [], facts["season"]
    if pd.notna(p["trend"]) and abs(p["trend"]) >= 3:
        more = p["last_minutes"] - p["earlier_minutes"]
        if more * p["trend"] > 0 and abs(more) >= 3:
            ask.append(f"His scoring and his minutes both went {'up' if more > 0 else 'down'} lately. What changed in his role?")
        else:
            ask.append("Is the recent change in scoring from different shots, or the same shots going in more or less often?")
    if pd.notna(p["pct_three_pct"]) and p["pct_three_pct"] >= HIGH and pd.notna(p["pct_ft_pct"]) and p["pct_ft_pct"] <= LOW:
        ask.append(f"Will the threes hold up? He makes {season['three_pct']} of them but only {season['ft_pct']} of his free throws.")
    if "passed" in facts:
        his = float(facts["passed"]["his"].rstrip("%"))
        if his >= 65:
            ask.append("Can he score when nobody sets him up?")
        elif his <= 35:
            ask.append("How good are the shots he makes for himself against strong defenders?")
    if pd.notna(p["pct_steals_pg"]) and p["pct_steals_pg"] >= HIGH:
        ask.append("Do the steals come from staying in position, or from gambling?")
    return ask[:3] + ["How does he defend his man? Box scores and play-by-play barely show it."]


def report_page(board: Board, p: pd.Series, found: tuple[pd.DataFrame, pd.DataFrame] | None) -> dict[str, Any]:
    facts = report_facts(board, p, found)
    sections = write(p, facts)
    text = "\n".join(x if isinstance(x, str) else "\n".join(x) for _, parts in sections for x in parts)
    for words in (p["name"], p["school"], conference(p["conference"])):  # a "Big 12" or a "III" isn't a stat
        text = text.replace(words, " ")
    if check_numbers(text, facts):
        return {"none": "This report had a number that doesn't match his stats, so it isn't shown."}
    return {"none": None, "sections": sections, "note": "Fixed rules wrote this from the stats on this page, and every number was checked against them. "
            "No AI wrote it, and it makes no call on whether to sign him."}


def player_page(board: Board, folder: Path, player_id: str) -> dict[str, Any]:
    """Everything about one player, with his shots and the report."""
    page, p = live_page.player_page(board, folder, player_id), board.player(player_id)
    found = shots_of(board, p)
    return page | {"shots": shot_page(p, found), "report": report_page(board, p, found)}
