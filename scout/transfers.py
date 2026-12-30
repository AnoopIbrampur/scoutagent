"""Real D1 players who moved up to a stronger D1 team, and how much they played there.

Two halves that are kept apart on purpose:

build_moves / add_scores   Who moved up, and what ScoutAgent said about him the season BEFORE.
                           Reads who was listed where, never what he did after the move.
first_seasons              The outcome: his share of the minutes at the new school. It refuses
                           arrivals in the locked seasons unless the caller passes open_locked=True.

Definitions
  Move up      200+ minutes for a D1 team, then next listed one or two seasons later by a different
               D1 team rated 15+ percentile points higher. Both ratings are from before the move.
  Two teams    ESPN sometimes lists a player for a team he wasn't on, usually for one game. When a
               player is listed for several teams in one season, listings that cover under a quarter
               of a team's games are ignored. Anyone still on two teams that season is left out.
  Minutes      his minutes / (40 x team games), counting only games where the team has recorded
               minutes. Listed but never played is 0. Listed only in games without a box score is
               unknown, not 0.
  Sitting out  Until December 2020 many transfers had to sit out a year. If a player arriving by 2020,
               and listed the very next season, has no minutes all season, his following season at that
               school is used; if that isn't his only team then, he is unknown. This also excuses eligible players
               who never got in a game. It doesn't apply after a gap, which already includes a year away.
"""

from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd

from scout.scoring import score_players
from scout.sportsdataverse import LOCKED_SEASON, MIN_MINUTES, ProtectedSeasonError, season_pool, team_percentiles

FIRST_LOCKED_ARRIVAL = 2025  # outcomes of 2025 and 2026 arrivals wait for the one final test
MIN_JUMP = 15.0        # percentile points among D1 teams
MAX_GAP = 2            # seasons between his last one at the old school and first listing at the new one
STRAY_SHARE = 0.25     # of a team's games
LAST_SIT_OUT_ARRIVAL = 2020


# --------------------------------------------------------------------------- before the move
def load_listings(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """One row per player, season and team he was listed for, in any role.

    `minutes` is only there to find players with enough of them before a move. It is never read
    for the season he arrives, and it is blank for the locked season.
    """
    df = con.execute(f"""
        with listed as (
            select season, athlete_id, team_id, athlete_display_name as name, game_date as d, game_id from box
            union all
            select r.season, r.athlete_id, r.team_id, r.athlete_display_name, g.d, r.game_id
            from roster r left join (select game_id, min(game_date) d from box group by 1) g using (game_id)),
        teams as (select season, team_id, count(distinct game_id) as team_games from box group by 1, 2),
        mins as (select season, athlete_id, team_id, sum(minutes) as minutes from box
                 where season < {LOCKED_SEASON} group by 1, 2, 3),
        d1 as (select distinct season, team_id::int as team_id from grp where subdivision_id = 'mbb:d1')
        select l.season, l.athlete_id, l.team_id, min(l.name) as name, min(l.d) as first_game, max(l.d) as last_game,
               count(distinct l.game_id) as games_listed, any_value(t.team_games) as team_games,
               bool_or(d1.team_id is not null) as d1, any_value(m.minutes) as minutes
        from listed l
        left join teams t on t.season = l.season and t.team_id = l.team_id
        left join mins m on m.season = l.season and m.team_id = l.team_id and m.athlete_id = l.athlete_id
        left join d1 on d1.season = l.season and d1.team_id = l.team_id
        where l.athlete_id is not null and l.team_id is not null
        group by 1, 2, 3 order by 1, 2, 3""").df()
    return df


def drop_stray_listings(listed: pd.DataFrame) -> pd.DataFrame:
    """For players listed by several teams in one season, ignore the ones that barely list him."""
    several = listed.groupby(["athlete_id", "season"])["team_id"].transform("nunique") > 1
    stray = several & (listed["games_listed"] < STRAY_SHARE * listed["team_games"])
    return listed[~stray]


def find_moves(listed: pd.DataFrame, ratings: pd.DataFrame, min_minutes: float = MIN_MINUTES) -> tuple[pd.DataFrame, dict]:
    """D1 player-seasons whose next listing is on another D1 team, plus a count of every exclusion."""
    seasons = listed.groupby(["athlete_id", "season"]).agg(teams=("team_id", "nunique")).reset_index()
    seasons = seasons.sort_values(["athlete_id", "season"])
    seasons["next_season"] = seasons.groupby("athlete_id")["season"].shift(-1)
    pre = listed[listed["d1"] & (listed["minutes"].fillna(0) >= min_minutes)].merge(seasons, on=["athlete_id", "season"])
    pre["gap"] = pre["next_season"] - pre["season"]
    nxt = listed[["athlete_id", "season", "team_id", "d1", "name", "games_listed", "team_games"]].rename(columns={
        "season": "next_season", "team_id": "to_team", "d1": "to_d1", "name": "to_name",
        "games_listed": "to_games_listed", "team_games": "to_team_games"})
    nxt["to_teams"] = nxt.groupby(["athlete_id", "next_season"])["to_team"].transform("nunique")
    m = pre[pre["gap"].between(1, MAX_GAP)].drop(columns="team_games").merge(nxt, on=["athlete_id", "next_season"])
    m["same"] = m["to_team"] == m["team_id"]
    m = m[~m.groupby(["athlete_id", "season", "team_id"])["same"].transform("any")]
    funnel = {"left for another team, 1 or 2 seasons later": len(m.drop_duplicates(["athlete_id", "season"]))}
    two = (m["teams"] > 1) | (m["to_teams"] > 1)
    funnel["  set aside: listed for two teams in one season"] = len(m[two].drop_duplicates(["athlete_id", "season"]))
    m = m[~two]
    funnel["  went to a non-D1 team"] = int((~m["to_d1"]).sum())
    m = m[m["to_d1"]]
    funnel["D1 to D1"] = len(m)
    m = m.merge(ratings.rename(columns={"pctile": "from_pct"}), how="left", on=["season", "team_id"])
    m = m.merge(ratings.rename(columns={"pctile": "to_pct", "team_id": "to_team"}), how="left", on=["season", "to_team"])
    funnel["  a team had no D1 rating the season before"] = int((m["from_pct"].isna() | m["to_pct"].isna()).sum())
    m = m.sort_values(["season", "athlete_id"], ignore_index=True)
    m["up"] = (m["to_pct"] - m["from_pct"]) >= MIN_JUMP
    m["arrival"], m["gap"] = m["next_season"].astype(int), m["gap"].astype(int)
    funnel[f"moves up ({MIN_JUMP:.0f}+ percentile points)"] = int(m["up"].sum())
    return m, funnel


MOVE_COLUMNS = ["player_id", "athlete_id", "name", "season", "team_id", "arrival", "gap", "to_team",
                "to_games_listed", "to_team_games", "from_pct", "to_pct"]


def build_moves(con: duckdb.DuckDBPyConnection) -> tuple[pd.DataFrame, dict]:
    """The moves-up table: one row per move, nothing about what happened after it."""
    moves, funnel = find_moves(drop_stray_listings(load_listings(con)), team_percentiles(con))
    up = moves[moves["up"]].copy()
    # The same id season_pool gives his pre-move season, so the two can be joined.
    up["player_id"] = [f"{a}-{s}-{t}" for a, s, t in zip(up["athlete_id"], up["season"], up["team_id"])]
    return up[MOVE_COLUMNS].reset_index(drop=True), funnel


def add_scores(con: duckdb.DuckDBPyConnection, moves: pd.DataFrame) -> pd.DataFrame:
    """Add what ScoutAgent said about each player the season before he moved.

    Everyone eligible that season is scored together, then the movers are picked out. A mover
    with no usable position isn't in the pool, so his score is blank.
    """
    keep = ["player_id", "position", "conference_strength", "translation_score"]
    scored = [score_players(season_pool(con, int(s)))[keep] for s in sorted(moves["season"].unique())]
    return moves.merge(pd.concat(scored), how="left", on="player_id", validate="one_to_one")


def strength_groups(moves: pd.DataFrame) -> pd.Series:
    """1, 2 or 3: weakest to strongest third of new teams, within each arrival season.

    Uses ratings from before the move. Teammates always share a group, so sizes can be slightly uneven.
    """
    rank = moves.groupby("arrival")["to_pct"].rank(pct=True)
    return np.ceil(3 * rank).astype(int)


# --------------------------------------------------------------------------- after the move
def first_seasons(con: duckdb.DuckDBPyConnection, moves: pd.DataFrame, open_locked: bool = False,
                  sit_out_rule: bool = True) -> pd.DataFrame:
    """OUTCOMES. Adds outcome_season, status, sat_out, minutes_share and minutes_pg to each move.

    status is "played", "never played" (a real 0), "no box score" or "sat out, then left"
    (both unknown: blank minutes, to be left out and counted).
    sit_out_rule=False counts a blank first season as 0 whenever it was, to show what the rule changes.
    """
    if len(moves) and moves["arrival"].max() >= FIRST_LOCKED_ARRIVAL and not open_locked:
        raise ProtectedSeasonError(f"arrivals from {FIRST_LOCKED_ARRIVAL} on are locked until the final test")
    con.register("wanted", moves[["athlete_id", "to_team", "arrival"]].drop_duplicates())
    seen = con.execute(f"""
        with recorded as (select season, team_id, game_id from box group by 1, 2, 3 having max(minutes) > 0),
        games as (select season, team_id, count(*) as team_games from recorded group by 1, 2),
        listed as (select season, team_id, game_id, athlete_id, max(minutes) as minutes
                   from (select season, team_id, game_id, athlete_id, minutes from box
                         union all select season, team_id, game_id, athlete_id, null from roster) group by 1, 2, 3, 4)
        select w.athlete_id, w.to_team, w.arrival, l.season, any_value(g.team_games) as team_games,
               count(r.game_id) as games_listed, count(*) filter (where l.minutes > 0) as games_played,
               coalesce(sum(l.minutes), 0) as minutes
        from wanted w
        join listed l on l.athlete_id = w.athlete_id and l.team_id = w.to_team
             and (l.season = w.arrival or (l.season = w.arrival + 1 and w.arrival <= {LAST_SIT_OUT_ARRIVAL}))
        left join recorded r on r.season = l.season and r.team_id = l.team_id and r.game_id = l.game_id
        left join games g on g.season = l.season and g.team_id = l.team_id
        group by 1, 2, 3, 4""").df()
    con.unregister("wanted")
    seasons = {(r.athlete_id, r.to_team, r.season): r for r in seen.itertuples()}
    # The two-team rule applies to the season after a sit-out too.
    kept = drop_stray_listings(load_listings(con))
    kept = kept[kept["athlete_id"].isin(moves["athlete_id"]) & (kept["season"] <= LAST_SIT_OUT_ARRIVAL + 1)]
    teams = kept.groupby(["athlete_id", "season"])["team_id"].agg(set).to_dict()

    def outcome(m) -> tuple:
        first = seasons[m.athlete_id, m.to_team, m.arrival]
        if first.games_listed == 0:
            return m.arrival, "no box score", False, np.nan, np.nan
        used, sat_out = first, False
        if sit_out_rule and first.minutes == 0 and m.gap == 1 and m.arrival <= LAST_SIT_OUT_ARRIVAL:
            if teams.get((m.athlete_id, m.arrival + 1)) != {m.to_team}:
                return m.arrival, "sat out, then left", True, np.nan, np.nan
            used, sat_out = seasons[m.athlete_id, m.to_team, m.arrival + 1], True
            if used.games_listed == 0:
                return m.arrival + 1, "no box score", True, np.nan, np.nan
        share = used.minutes / (40 * used.team_games)
        return (used.season, "played" if used.minutes > 0 else "never played", sat_out, share,
                used.minutes / max(used.games_played, 1))

    cols = ["outcome_season", "status", "sat_out", "minutes_share", "minutes_pg"]
    out = pd.DataFrame([outcome(m) for m in moves.itertuples()], columns=cols, index=moves.index)
    return pd.concat([moves, out], axis=1)
