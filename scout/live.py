"""A private board of this season's D1 players, for the local app only.

The only code that may open 2027 files. scout.sportsdataverse still refuses them, because that season
is saved for the live check in docs/LIVE_CHECK_2027.md. This board opens them under three rules:

  * Only after the live check is frozen: its record is committed and the private scores match its hash.
  * Only the files Anoop approved: box scores, rosters, bios, ratings, conferences and shots.
  * Nothing here feeds back. No weights change, and nothing is compared with 2026 scores.

refresh() downloads what changed, builds the board in a side folder, and swaps it in only if everything
worked, so a failure leaves the last good board alone. Everything stays in data/real/live/ (gitignored).

Data: SportsDataverse (sportsdataverse.org), CC BY 4.0.
https://github.com/sportsdataverse/sportsdataverse-data/releases
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

import duckdb
import httpx
import numpy as np
import pandas as pd

from scout.config import PROJECT_ROOT, SCORING_CONFIG
from scout.move_up_test import scoring_settings
from scout.scoring import percentile_against, score_players, true_shooting
from scout.sportsdataverse import REAL_DIR, REPO, published, season_pool, team_percentiles

LIVE_SEASON = 2027
VERSION = 2  # of board.json: raise it when the fields change, so an old board gets rebuilt
LIVE_DIR = REAL_DIR / "live"
FROZEN_CHECK = PROJECT_ROOT / "docs" / "live_check_2027.json"
FROZEN_SCORES = REAL_DIR / "live_check_2027_scores.csv"
FREEZE = PROJECT_ROOT / "docs" / "real_test_freeze.json"
RESULT = PROJECT_ROOT / "docs" / "real_test_result.json"
DAYS = 14
LAST = 5  # "lately" means his last 5 games, against at least 5 before them
GROUP = {"PG": "G", "SG": "G", "SF": "F", "PF": "F", "C": "C"}
COMPARED = ["points_pg", "rebounds_pg", "assists_pg", "steals_pg", "blocks_pg", "ts_pct", "three_pct", "ft_pct", "ast_to"]
TRIES = {"three_pct": ("three_att_pg", 2), "ft_pct": ("ft_att_pg", 1), "fg_pct": ("fg_att_pg", 3)}  # a game, or the % means little
FILES = {  # view -> (release, file)
    "box": ("espn_mens_college_basketball_player_boxscores", f"player_box_{LIVE_SEASON}.parquet"),
    "listing": ("espn_mens_college_basketball_rosters", f"rosters_{LIVE_SEASON}.parquet"),
    "core": ("espn_mens_college_basketball_player_core", f"player_core_{LIVE_SEASON}.parquet"),
    "rating": ("mbb_ratings", f"mbb_ratings_{LIVE_SEASON}.parquet"),
    "grp": ("mbb_groups", f"mbb_team_group_seasons_{LIVE_SEASON}.parquet"),
    "shots": ("espn_mens_college_basketball_shots", f"shots_{LIVE_SEASON}.parquet"),  # only for scout/live_report.py: the board never uses it
}


class LiveBoardError(RuntimeError):
    """The board could not be refreshed. The last good one is still in place."""


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: Any) -> None:
    """Write a file in one step, so a crash can't leave half of one."""
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, indent=1))
    os.replace(temp, path)


def require_frozen_check() -> None:
    """Refuse 2027 data until the live check is frozen, and if its private scores have changed since."""
    if not FROZEN_CHECK.exists() or not FROZEN_SCORES.exists():
        raise LiveBoardError("The 2027 live check isn't frozen, so 2027 files stay closed.")
    if sha(FROZEN_SCORES) != json.loads(FROZEN_CHECK.read_text())["scores_sha256"]:
        raise LiveBoardError("The live check's saved scores don't match their committed hash.")


# --------------------------------------------------------------------------- refresh
def current(folder: Path) -> Path | None:
    """Where the last good board is: 'previous' only matters if a swap was cut off halfway."""
    return next((folder / d for d in ("current", "previous") if (folder / d / "board.json").exists()), None)


def status(folder: Path) -> dict[str, Any]:
    """When the source was last checked, and the last problem if that came later."""
    path = folder / "status.json"
    return json.loads(path.read_text()) if path.exists() else {}


def collect(folder: Path, staging: Path) -> list[str]:
    """Fill the staging folder with every file at its published version. Returns the names that changed."""
    have = current(folder)

    def one(item: tuple[str, str]) -> str | None:
        tag, name = item
        asset = published(tag)[name]
        want, new = asset["digest"].removeprefix("sha256:"), staging / name
        if new.exists() and sha(new) == want:  # already fetched by a refresh that failed later on
            return name
        if have and (have / name).exists() and sha(have / name) == want:
            shutil.copy2(have / name, new)
            return None
        url = f"https://github.com/{REPO}/releases/download/{tag}/{name}"
        new.write_bytes(httpx.get(url, timeout=120, follow_redirects=True).raise_for_status().content)
        if sha(new) != want:
            new.unlink()
            raise LiveBoardError(f"{name}: checksum does not match the published one")
        return name

    with ThreadPoolExecutor(len(FILES)) as pool:
        return [n for n in pool.map(one, FILES.values()) if n]


def swap(folder: Path, staging: Path) -> None:
    """Make the staging folder current. The board before it is kept as 'previous'."""
    if (folder / "current").exists():
        shutil.rmtree(folder / "previous", ignore_errors=True)
        (folder / "current").rename(folder / "previous")
    staging.rename(folder / "current")


def outdated(folder: Path) -> bool:
    """True if the board was built by an older version of this file."""
    have = current(folder)
    return bool(have) and json.loads((have / "board.json").read_text()).get("version") != VERSION


def refresh(build: Callable[[Path], dict[str, Any]], folder: Path = LIVE_DIR, rebuild: bool = False,
            now: datetime | None = None) -> str:
    """Check the source at most once a day and rebuild if a file changed. Returns what happened.

    A failed try doesn't use up the day. rebuild=True rebuilds from the files already here, offline.
    An outdated board is rebuilt either way: from new files, or from these if today's check is used up.
    """
    require_frozen_check()
    now = now or datetime.now().astimezone()
    folder.mkdir(parents=True, exist_ok=True)
    seen, have, staging = status(folder), current(folder), folder / "next"
    if not rebuild and have and seen.get("checked_at", "")[:10] == now.date().isoformat():
        if not outdated(folder):
            return "Already checked today, so nothing was downloaded."
        rebuild = True
    try:
        staging.mkdir(exist_ok=True)
        if rebuild:
            if not have:
                raise LiveBoardError("There are no files here to rebuild from.")
            for _, name in FILES.values():
                if name != FILES["shots"][1] or (have / name).exists():  # boards from before shots were added don't have it
                    shutil.copy2(have / name, staging / name)
            changed = []
        else:
            changed = collect(folder, staging)
            if not changed and have and not outdated(folder):
                shutil.rmtree(staging)
                write_json(folder / "status.json", {"checked_at": now.isoformat(timespec="seconds")})
                return "Checked: the source hasn't changed."
        board = build(staging)
        old = json.loads((have / "board.json").read_text()) if have else None
        check_board(board, old)
        write_json(staging / "board.json", board)
    except Exception as e:  # whatever went wrong, the last good board stays and says so
        write_json(folder / "status.json", seen | {"failed_at": now.isoformat(timespec="seconds"), "problem": str(e)[:300]})
        raise LiveBoardError(f"{e} The last good board was kept." if have else str(e)) from e
    swap(folder, staging)
    if rebuild:  # not a check, so the last check and any failure since stay on record
        return f"Rebuilt from the files already here: {len(board['players']):,} players."
    write_json(folder / "status.json", {"checked_at": now.isoformat(timespec="seconds")})
    return f"Downloaded {len(changed)} changed file(s): {len(board['players']):,} players, games through {board['latest_game']}."


def check_board(board: dict[str, Any], old: dict[str, Any] | None) -> None:
    """Refuse a board that looks broken: too few teams, or fewer players or older games than the last one."""
    if board["teams"] < 0.95 * board["d1_teams"]:
        raise LiveBoardError(f"Only {board['teams']} of {board['d1_teams']} D1 teams have games in the new files.")
    if old and board["latest_game"] < old["latest_game"]:
        raise LiveBoardError(f"The new files stop at {board['latest_game']}, before the last board's {old['latest_game']}.")
    if old and len(board["players"]) < 0.95 * len(old["players"]):
        raise LiveBoardError(f"The new files have {len(board['players']):,} players, down from {len(old['players']):,}.")


# --------------------------------------------------------------------------- build
def connect_live(files: Path, through: date | None = None) -> duckdb.DuckDBPyConnection:
    """The live files as views. With a date, only games up to that day exist."""
    con = duckdb.connect()
    con.execute("set memory_limit='2GB'; set threads=4")
    for view, (_, name) in FILES.items():
        if view == "shots":
            continue
        cut = f" where game_date <= '{through}'" if view == "box" and through else ""
        con.execute(f"create view {view} as select * from read_parquet('{files / name}'){cut}")
    return con


def everyone(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Every D1 player with a minute played. sample is 'full' for 200+ minutes, else 'small'.

    The 200+ group comes straight from season_pool, as in the locked test. Everyone else gets his
    position and any missing FT% from that group's cutoffs, so the small samples never move it.
    """
    pool = season_pool(con, LIVE_SEASON, open_locked=True)
    small = season_pool(con, LIVE_SEASON, open_locked=True, min_minutes=0)
    small = small[~small["player_id"].isin(pool["player_id"])].reset_index(drop=True)
    for stat, high, low in (("assists_pg", "PG", "SG"), ("rebounds_pg", "PF", "SF")):
        mine, peers = small["position"].isin([high, low]), pool[pool["position"].isin([high, low])]
        share = percentile_against(small.loc[mine, stat] / small.loc[mine, "minutes_pg"],
                                   (peers[stat] / peers["minutes_pg"]).to_numpy(dtype=float))
        small.loc[mine, "position"] = np.where(share > 50, high, low)
    no_fta = small["ft_att_pg"] == 0
    small.loc[no_fta, "ft_pct"] = small["position"].map(pool.groupby("position")["ft_pct"].mean())[no_fta]
    return pd.concat([pool.assign(sample="full"), small.assign(sample="small")], ignore_index=True)


def add_scores(players: pd.DataFrame, frozen: dict[str, Any]) -> pd.DataFrame:
    """The frozen refitted score, comparing everyone with the 200+ minute players only.

    Scoring compares against division 'D1', so small samples are passed as 'D2' with no D2 discount.
    before_pull is the score before a low-minute player is pulled toward the starting value.
    """
    factors = SCORING_CONFIG["level_factor"]
    with scoring_settings(frozen["weights"], frozen["slope"]):
        SCORING_CONFIG["level_factor"] = factors | {"D2": factors["D1"]}
        try:
            s = score_players(players.assign(division=players["sample"].map({"full": "D1", "small": "D2"})))
        finally:
            SCORING_CONFIG["level_factor"] = factors
    trust = (s["season_minutes"] / SCORING_CONFIG["full_trust_minutes"]).clip(upper=1.0)
    start = SCORING_CONFIG["reliability_prior"]
    return players.assign(minutes=s["season_minutes"], score=s["translation_score"], trust=trust,
                          before_pull=(s["translation_score"] - (1 - trust) * start) / trust)


def recent_change(files: Path, players: pd.DataFrame, latest: date, frozen: dict[str, Any]) -> pd.Series:
    """How each score moved in the last DAYS days, against the same players and with today's minutes pull.

    A plain difference would mostly show minutes piling up: until 600 minutes every score is still being
    let go from the starting value, so nearly every good player's rises. Blank for anyone under 200
    minutes back then, or with no game since.
    """
    then = season_pool(connect_live(files, latest - timedelta(days=DAYS)), LIVE_SEASON, open_locked=True)
    now = players.set_index("player_id").loc[then["player_id"]].reset_index()
    then["position"] = now["position"]  # a guard can cross from SG to PG, which changes the weights
    a, b = (add_scores(p.assign(sample="full"), frozen) for p in (then, now))
    change = (b["trust"] * (b["before_pull"] - a["before_pull"])).where(b["games"] > a["games"])
    return players["player_id"].map(change.set_axis(now["player_id"]))


def season_lines(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Each player's plain season stats, and his last LAST games next to the ones before.

    A percentage with no attempts stays blank. (season_pool fills it in, because the score needs a number.)
    """
    t = con.execute(f"""
        with g as (select *, row_number() over (partition by athlete_id, team_id order by game_date desc, game_id desc) as back
                   from box where minutes > 0 and athlete_id is not null)
        select athlete_id, team_id, max(team_location) as place, count(*) as games, count(*) filter (starter) as starts,
               sum(minutes) as minutes, avg(minutes) as minutes_pg, avg(points) as points_pg, avg(rebounds) as rebounds_pg,
               avg(assists) as assists_pg, avg(steals) as steals_pg, avg(blocks) as blocks_pg, avg(turnovers) as turnovers_pg,
               avg(field_goals_attempted) as fg_att_pg, avg(three_point_field_goals_attempted) as three_att_pg,
               avg(free_throws_attempted) as ft_att_pg,
               sum(field_goals_made) / nullif(sum(field_goals_attempted), 0) as fg_pct,
               sum(three_point_field_goals_made) / nullif(sum(three_point_field_goals_attempted), 0) as three_pct,
               sum(free_throws_made) / nullif(sum(free_throws_attempted), 0) as ft_pct,
               sum(assists) / nullif(sum(turnovers), 0) as ast_to,
               greatest(count(*) - {LAST}, 0) as earlier_games,
               {", ".join(f"avg({s}) filter (back <= {LAST}) as last_{s}, avg({s}) filter (back > {LAST}) as earlier_{s}"
                          for s in ("minutes", "points", "rebounds", "assists"))}
        from g group by 1, 2 order by 1, 2""").df()
    t["ts_pct"] = true_shooting(t["points_pg"], t["fg_att_pg"], t["ft_att_pg"]).where(t["fg_att_pg"] + t["ft_att_pg"] > 0)
    recent = [c for c in t if c.startswith(("last_", "earlier_")) and c != "earlier_games"]
    t.loc[t["earlier_games"] < LAST, recent] = np.nan
    t["trend"] = t["last_points"] - t["earlier_points"]
    return t


def add_comparisons(t: pd.DataFrame) -> pd.DataFrame:
    """pct_* = the share of D1 guards, forwards or centers with 200+ minutes that he beats on that stat.

    Three groups, not five positions: PG and SG are told apart by assists, and SF and PF by rebounds, so
    ranking a point guard's assists against point guards would be circular. Small samples stay blank.
    """
    t = t.assign(group=t["position"].map(GROUP))
    for stat in COMPARED:
        tries, least = TRIES.get(stat, (stat, 0))
        ranked = (t["sample"] == "full") & t[stat].notna() & (t[tries] >= least)
        for g in ("G", "F", "C"):
            mine = t.loc[ranked & (t["group"] == g), stat].astype(float)
            t.loc[mine.index, f"pct_{stat}"] = percentile_against(mine, mine.to_numpy())
    return t


def game_log(files: Path, player_id: str) -> pd.DataFrame:
    """One player's games for one team, newest first, read from the box scores when his page is opened."""
    athlete, _, team = player_id.split("-")
    con = duckdb.connect()
    return con.execute("""
        select game_date, home_away, opponent_team_location as opponent, team_winner as won, team_score, opponent_team_score, starter,
               minutes, points, rebounds, assists, steals, blocks, turnovers, field_goals_made as fgm, field_goals_attempted as fga,
               three_point_field_goals_made as tpm, three_point_field_goals_attempted as tpa,
               free_throws_made as ftm, free_throws_attempted as fta
        from read_parquet(?) where minutes > 0 and athlete_id = ? and team_id = ?
        order by game_date desc, game_id desc""", [str(files / FILES["box"][1]), int(athlete), int(team)]).df()


def latest_games(files: Path, days: int) -> pd.DataFrame:
    """Every D1 player's games from the last `days` days that had any, best scoring nights first."""
    con = connect_live(files)
    return con.execute("""
        with d as (select distinct game_date from box where minutes > 0 order by 1 desc limit $days)
        select b.athlete_id || '-' || b.season || '-' || b.team_id as player_id, b.game_date, b.home_away, b.opponent_team_location as opponent,
               b.team_winner as won, b.team_score, b.opponent_team_score, b.minutes, b.points, b.rebounds, b.assists, b.steals, b.blocks,
               b.field_goals_made as fgm, b.field_goals_attempted as fga, b.three_point_field_goals_made as tpm,
               b.three_point_field_goals_attempted as tpa
        from box b join d using (game_date)
        where b.minutes > 0 and b.athlete_id is not null order by b.points desc, b.minutes, player_id""", {"days": days}).df()


def build_board(files: Path) -> dict[str, Any]:
    """Everything the page shows, from the live files."""
    frozen, result = json.loads(FREEZE.read_text()), json.loads(RESULT.read_text())
    test = next(r for r in result["Main measure (edge = difference from the baseline)"] if r["score"] == "refitted")
    con = connect_live(files)
    t = add_scores(everyone(con), frozen)
    latest = con.execute("select max(game_date) from box where minutes > 0").fetchone()[0]
    d1_teams = con.execute("select count(*) from grp where subdivision_id = 'mbb:d1'").fetchone()[0]
    d1_players = con.execute("""select count(*) from (select distinct athlete_id, team_id from box
                                where minutes > 0 and athlete_id is not null) b
                                join grp g on g.team_id::int = b.team_id and g.subdivision_id = 'mbb:d1'""").fetchone()[0]
    last = con.execute("""select athlete_id, team_id, max(game_date) as last_game from box
                          where minutes > 0 and athlete_id is not null group by 1, 2""").df()
    lines = season_lines(con)
    listing = con.execute("""select athlete_id, team_id, max(experience_display_value) as year
                             from listing group by 1, 2""").df()  # shown only, never scored
    t["change"] = recent_change(files, t, latest, frozen)
    t["team_pct"] = t["team_id"].map(team_percentiles(con).set_index("team_id")["pctile"])
    t = t.merge(last, on=["athlete_id", "team_id"], how="left").merge(listing, on=["athlete_id", "team_id"], how="left")
    t["last_game"] = pd.to_datetime(t["last_game"]).dt.strftime("%Y-%m-%d")
    ids = ["athlete_id", "team_id"]
    t = t[[*ids, "player_id", "name", "school", "conference", "conference_strength", "team_pct", "position", "height_in", "year",
           "score", "change", "last_game", "sample"]].merge(lines, on=ids, how="left", validate="one_to_one")
    rows = add_comparisons(t).drop(columns=ids).sort_values("player_id")
    return {
        "version": VERSION, "season": LIVE_SEASON, "latest_game": latest.isoformat(), "days": DAYS,
        "teams": int(t["team_id"].nunique()), "d1_teams": d1_teams, "left_out": d1_players - len(t),
        "still_pulled": float((t["minutes"] < SCORING_CONFIG["full_trust_minutes"]).mean()),
        "test": {"baseline": frozen["baseline"], "players": result["arrivals"], "beat": test["edge_low"] > 0,
                 "edge": test["edge"], "low": test["edge_low"], "high": test["edge_high"]},
        "players": json.loads(rows.to_json(orient="records", double_precision=6)),
    }


def load_board(folder: Path = LIVE_DIR) -> dict[str, Any] | None:
    """The last good board, or None if there isn't one."""
    have = current(folder)
    return json.loads((have / "board.json").read_text()) if have else None
