"""Phase 0: can real transfers be found in this data? Prints the counts in docs/REAL_DATA_CHECK.md.

    python -m scripts.fetch_real_data     # once
    python -m scripts.check_real_data

No outcomes are computed. "Arrived" means LISTED by the new team, in any role. Player minutes are
used for the season before a move, and to see whether a listing is blank, through 2024 only, for
players who never changed teams or were listed for two teams at once. For 2026, minutes are only
used to count blank cells and to see whether a game has a box score at all.

Prints no names. The 20 cases to check by hand go to data/real/hand_check.csv (gitignored).
"""

from __future__ import annotations

import re
import unicodedata

import duckdb
import pandas as pd

from scripts.fetch_real_data import FILES, REAL_DIR, SEASONS

FIRST, LAST = min(SEASONS), max(SEASONS)
MIN_PRE_MINUTES = 200
MIN_JUMP = 15.0  # percentile points among D1 teams
REAL_GAP = (1, 2)      # a transfer shows up again one or two seasons later
FAR_GAPS = [(4, 8), (-10, -7)]  # too far apart to be the same career: measures matches that are just luck


def connect() -> duckdb.DuckDBPyConnection:
    """In-memory DuckDB with one view per file type. team_id is text in some files: cast it."""
    con = duckdb.connect()
    con.execute("set memory_limit='2GB'; set threads=4")
    for view, stem in [("box", "player_box"), ("roster", "game_rosters"), ("core", "player_core"),
                       ("value", "mbb_player_value"), ("rating", "mbb_ratings"),
                       ("grp", "mbb_team_group_seasons")]:
        files = [str(REAL_DIR / f"{stem}_{s}.parquet") for s in SEASONS]
        con.execute(f"create view {view} as select * from read_parquet({files}, union_by_name=true)")
    return con


def clean_name(name: str) -> str:
    """Lowercase, no accents, punctuation or Jr./III, so spelling differences don't hide a match."""
    s = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z ]", "", s.replace("-", " "))
    return " ".join(w for w in s.split() if w not in {"jr", "sr", "ii", "iii", "iv", "v"})


def load_listings(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """One row per player, season and team: who was listed where. No stats."""
    df = con.execute("""
        select season, athlete_id, team_id, min(name) as name, min(d) as first_game, max(d) as last_game,
               count(distinct game_id) as games_listed
        from (select season, athlete_id, team_id, athlete_display_name as name, game_date as d, game_id from box
              union all
              select r.season, r.athlete_id, r.team_id, r.athlete_display_name, g.d, r.game_id
              from roster r left join (select game_id, min(game_date) d from box group by 1) g using (game_id))
        where athlete_id is not null and team_id is not null group by 1, 2, 3 order by 1, 2, 3""").df()
    d1 = con.execute("select season, team_id::int as team_id, true as d1 from grp where subdivision_id = 'mbb:d1'").df()
    df = df.merge(d1, how="left", on=["season", "team_id"])
    df["d1"] = df["d1"].fillna(False).astype(bool)
    df["key"] = df["name"].map(clean_name)
    # Minutes from seasons that can come BEFORE a move. The last season is excluded on purpose.
    mins = con.execute("select season, athlete_id, team_id, sum(minutes) as minutes from box "
                       f"where season < {LAST} group by 1, 2, 3").df()
    return df.merge(mins, how="left", on=["season", "athlete_id", "team_id"])


def load_ratings(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Percentile (0-100) of each team's rating among that season's D1 teams only."""
    r = con.execute("""select r.season, r.team_id::int as team_id, r.adj_em from rating r
                       join grp g on g.season = r.season and g.team_id = r.team_id and g.subdivision_id = 'mbb:d1'""").df()
    r["pctile"] = r.groupby("season")["adj_em"].rank(pct=True) * 100
    return r[["season", "team_id", "pctile"]]


def find_moves(listed: pd.DataFrame, ratings: pd.DataFrame, min_minutes: float = MIN_PRE_MINUTES) -> tuple[pd.DataFrame, dict]:
    """D1 player-seasons whose next listing is on another D1 team, plus a count of every exclusion."""
    seasons = listed.groupby(["athlete_id", "season"]).agg(teams=("team_id", "nunique")).reset_index()
    seasons = seasons.sort_values(["athlete_id", "season"])
    seasons["next_season"] = seasons.groupby("athlete_id")["season"].shift(-1)
    pre = listed[listed["d1"] & (listed["minutes"].fillna(0) >= min_minutes)].merge(seasons, on=["athlete_id", "season"])
    pre["gap"] = pre["next_season"] - pre["season"]
    nxt = listed[["athlete_id", "season", "team_id", "d1", "name", "games_listed"]].rename(columns={
        "season": "next_season", "team_id": "to_team", "d1": "to_d1", "name": "to_name", "games_listed": "to_games_listed"})
    nxt["to_teams"] = nxt.groupby(["athlete_id", "next_season"])["to_team"].transform("nunique")
    m = pre[pre["gap"].isin(REAL_GAP)].merge(nxt, on=["athlete_id", "next_season"])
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


def new_id_matches(listed: pd.DataFrame, bio: pd.DataFrame, gap: tuple[int, int], min_minutes: float,
                   on: list[str]) -> pd.DataFrame:
    """Players whose id vanishes from a D1 team, matched to ids that first appear on another D1 team
    `gap` seasons later. One row per vanished player, noting whether the hometowns agree."""
    span = listed.groupby("athlete_id")["season"].agg(first="min", last="max").reset_index()
    df = listed[listed["d1"]].merge(span, on="athlete_id").merge(bio, how="left", on="athlete_id")
    df["surname"] = df["key"].str.split().str[-1]
    gone = df[(df["season"] == df["last"]) & (df["minutes"].fillna(0) >= min_minutes)]
    # ids that start in the first season of the data didn't necessarily start there
    new = df[(df["season"] == df["first"]) & (df["season"] > FIRST)]
    p = gone.dropna(subset=on).merge(new.dropna(subset=on), on=on, suffixes=("", "_new"))
    p = p[(p["athlete_id"] != p["athlete_id_new"]) & (p["team_id"] != p["team_id_new"])
          & (p["season_new"] - p["season"]).between(*gap)].copy()
    if "town" not in on:
        p["hometown"] = "unknown"
        p.loc[p["town"].notna() & p["town_new"].notna(), "hometown"] = "different"
        p.loc[p["town"] == p["town_new"], "hometown"] = "same"
        p["order"] = p["hometown"].map({"same": 0, "unknown": 1, "different": 2})  # keep the likeliest match per player
        p = p.sort_values(["order", "athlete_id", "athlete_id_new"])
    return p.sort_values(["athlete_id", "season"], kind="stable").drop_duplicates(["athlete_id", "season"])


def check_ids(listed: pd.DataFrame, bio: pd.DataFrame, moves: pd.DataFrame, min_minutes: float, label: str) -> None:
    """How many D1-to-D1 transfers would we miss because the player got a new id?"""
    hits = new_id_matches(listed, bio, REAL_GAP, min_minutes, ["key"])
    far = pd.concat([new_id_matches(listed, bio, g, min_minutes, ["key"]) for g in FAR_GAPS])
    known, far_known = hits[hits["hometown"] != "unknown"], far[far["hometown"] != "unknown"]
    rate = (known["hometown"] == "same").mean()
    t = hits.groupby(["season", "hometown"]).size().unstack(fill_value=0)
    t.insert(0, "same_id", moves.groupby("season").size())
    t["est_missed"] = t["same"] + rate * t["unknown"]
    t["missed_pct"] = 100 * t["est_missed"] / (t["est_missed"] + t["same_id"])
    names = t[["same", "unknown", "different"]].sum(axis=1)
    t["ceiling_pct"] = 100 * names / (names + t["same_id"])
    print(f"\n   {label}, by last season at the old school")
    print(t.round(1).to_string())
    est, same_id = t["est_missed"].sum(), t["same_id"].sum()
    print(f"   same name AND hometown under a new id: {t['same'].sum():.0f}; share of matches with the same hometown: "
          f"{100 * rate:.0f}% (unrelated seasons: {100 * (far_known['hometown'] == 'same').mean():.0f}%)")
    print(f"   estimated missed: {est:.0f} of {est + same_id:.0f} = {100 * est / (est + same_id):.1f}%   "
          f"ceiling, if every name match were a changed id: {100 * names.sum() / (names.sum() + same_id):.1f}%")
    other = new_id_matches(listed, bio, REAL_GAP, min_minutes, ["surname", "town"])
    other = other[(other["key"] != other["key_new"]) & ((other["height"] - other["height_new"]).abs() <= 1)]
    total = names.sum() + len(other)
    print(f"   adding every pair with the same surname, hometown and height but another first name ({len(other)}, "
          f"brothers included): {100 * total / (total + same_id):.1f}%")


def check_listings(con: duckdb.DuckDBPyConnection, listed: pd.DataFrame, up: pd.DataFrame) -> None:
    """Can a listing be trusted as 'he was on this team'? Uses seasons to 2024 and players who never moved."""
    games = con.execute("select season, team_id, count(distinct game_id) as team_games from box group by 1, 2").df()
    old = listed[(listed["season"] <= 2024) & listed["d1"]].copy()
    old["empty"] = old["minutes"].fillna(0) == 0
    one_team = old[old.groupby("athlete_id")["team_id"].transform("nunique") == 1]
    print(f"   players who never changed teams, listed all season without a minute: {100 * one_team['empty'].mean():.0f}%")
    two = old.merge(old, on=["athlete_id", "season"], suffixes=("", "_b"))
    two = two[(two["team_id"] != two["team_id_b"]) & (two["first_game"] <= two["last_game_b"]) & (two["first_game_b"] <= two["last_game"])]
    stray = two[two["empty"] & ~two["empty_b"]].merge(games, on=["season", "team_id"])
    few = stray["games_listed"] < 0.25 * stray["team_games"]
    print(f"   listed for two D1 teams on overlapping dates: {len(two) // 2}; one of the two has no minutes in {len(stray)}, "
          f"and {100 * few.mean():.0f}% of those stray listings cover under a quarter of the games")
    dest = up.merge(games.rename(columns={"season": "next_season", "team_id": "to_team"}), on=["next_season", "to_team"])
    print(f"   moves up listed for under a quarter of the new team's games: {(dest['to_games_listed'] < 0.25 * dest['team_games']).sum()} of {len(up):,}")


def check_coverage(con: duckdb.DuckDBPyConnection) -> None:
    """Whole-file completeness per season. Nothing here is per player."""
    q = """
    with g as (select season, team_id, game_id, count(*) filter (where minutes > 0) as played from box group by 1, 2, 3),
    d as (select season, team_id::int as team_id from grp where subdivision_id = 'mbb:d1'),
    t as (select d.season, d.team_id, count(g.game_id) as games, count(g.game_id) filter (where played >= 5) as good
          from d left join g using (season, team_id) group by 1, 2),
    r as (select season, team_id::int as team_id, games as rated from rating)
    select t.season, count(*) as d1_teams, count(*) filter (where good > 0) as with_box, median(good) as median_games,
           sum(good)::int as box_games, sum(rated)::int as rated_games, round(100 * sum(good) / sum(rated), 1) as covered_pct
    from t left join r using (season, team_id) group by 1 order by 1"""
    cov = con.execute(q).df().set_index("season")
    rows = con.execute("""select season, round(100 * avg((minutes is null)::int), 1) as blank_pct,
        round(100 * avg((not did_not_play and coalesce(minutes, 0) = 0)::int), 2) as blank_or_0_not_flagged_pct
        from box group by 1""").df().set_index("season")
    non = con.execute("""select season, count(*) as non_d1_teams, max(g) as most_games, count(*) filter (where g >= 20) as with_20
        from (select b.season, b.team_id, count(distinct b.game_id) as g from box b
              left join grp d on d.season = b.season and d.team_id::int = b.team_id
              where d.team_id is null and b.team_id is not null group by 1, 2) group by 1""").df().set_index("season")
    print(cov.join(rows).join(non).to_string())


def check_columns(con: duckdb.DuckDBPyConnection) -> None:
    """Are the documented columns there, in every season?"""
    want = {"player_box": "athlete_id team_id game_id season minutes field_goals_made field_goals_attempted "
            "three_point_field_goals_made three_point_field_goals_attempted free_throws_made free_throws_attempted "
            "rebounds assists steals blocks turnovers points did_not_play active",
            "game_rosters": "athlete_id team_id game_id season", "player_core": "athlete_id position_abbreviation height",
            "mbb_player_value": "player_id team_id season min box_bpm", "mbb_ratings": "season team_id adj_em rank games",
            "mbb_team_group_seasons": "season team_id team_name subdivision_id conference_id"}
    assert len(want) == len(FILES)
    for stem, cols in want.items():
        for s in SEASONS:
            have = {r[0] for r in con.execute(f"describe select * from '{REAL_DIR / f'{stem}_{s}.parquet'}'").fetchall()}
            if missing := set(cols.split()) - have:
                print(f"   {stem} {s}: missing {sorted(missing)}")
    print("   checked every documented column in all 78 files")
    print("   positions:", ", ".join(r[0] for r in con.execute("select distinct position_abbreviation from core order by 1").fetchall()))


def write_hand_check(con: duckdb.DuckDBPyConnection, listed: pd.DataFrame, bio: pd.DataFrame, up: pd.DataFrame) -> None:
    """20 random cases with names, for a person to look at. Stays in data/real/."""
    team = listed.merge(bio, how="left", on="athlete_id")
    career = listed.sort_values("season").groupby("athlete_id")["season"].agg(lambda s: f"{s.min()}-{s.max()}")
    same = up.sample(10, random_state=0)
    a = pd.DataFrame({"kind": "same id, moved up", "name": same["name"], "name_after": same["to_name"], "id": same["athlete_id"],
                      "id_after": same["athlete_id"], "from_team": same["team_id"], "to_team": same["to_team"],
                      "last_season": same["season"], "next_season": same["arrival"]})
    hits = new_id_matches(listed, bio, REAL_GAP, MIN_PRE_MINUTES, ["key"]).sample(10, random_state=0)
    b = pd.DataFrame({"kind": "same name, new id", "name": hits["name"], "name_after": hits["name_new"], "id": hits["athlete_id"],
                      "id_after": hits["athlete_id_new"], "from_team": hits["team_id"], "to_team": hits["team_id_new"],
                      "last_season": hits["season"], "next_season": hits["season_new"]})
    out = pd.concat([a, b])
    info = team.drop_duplicates("athlete_id").set_index("athlete_id")
    for side in ("id", "id_after"):
        for c in ("height", "town", "position"):
            out[f"{c}_{side}"] = out[side].map(info[c])
        out[f"seasons_{side}"] = out[side].map(career)
    names = con.execute("select team_id, max(team_display_name) t from box group by 1").df().set_index("team_id")["t"]
    out["from_team"], out["to_team"] = out["from_team"].map(names), out["to_team"].map(names)
    out.to_csv(REAL_DIR / "hand_check.csv", index=False)


def main() -> None:
    """Print every count used in the note."""
    con = connect()
    listed, ratings = load_listings(con), load_ratings(con)
    bio = con.execute("""select athlete_id::int as athlete_id, max(height) as height, max(position_abbreviation) as position,
                         max(birth_city || ', ' || coalesce(birth_state, birth_country, '')) as town from core group by 1 order by 1""").df()
    moves, funnel = find_moves(listed, ratings)
    up = moves[moves["up"]]

    print("1. DO IDS SURVIVE A TRANSFER?  (D1 to D1)")
    check_ids(listed, bio, moves, MIN_PRE_MINUTES, f"players with {MIN_PRE_MINUTES}+ minutes (the ones the test uses)")
    check_ids(listed, bio, find_moves(listed, ratings, 0)[0], 0, "everyone listed")
    surname = lambda s: s.map(clean_name).str.split().str[-1]  # noqa: E731
    span = listed.groupby("athlete_id")["season"].agg(lambda s: s.max() - s.min() + 1)
    print(f"\n   one id, two people? surname changes in {(surname(moves['name']) != surname(moves['to_name'])).sum()} of {len(moves):,} moves; "
          f"{(moves['athlete_id'].map(span) >= 8).sum()} moves belong to an id spanning 8+ seasons")

    last = listed.groupby("athlete_id")["season"].transform("max")
    ended = listed[listed["d1"] & (listed["minutes"].fillna(0) >= MIN_PRE_MINUTES) & (listed["season"] == last)]
    print(f"   players with {MIN_PRE_MINUTES}+ minutes whose id is never listed again after that season: {len(ended):,}")

    print("\n2. MOVES UP")
    for k, v in funnel.items():
        print(f"   {k:50s} {v:>6,}")
    by = pd.DataFrame({"d1_to_d1": moves.groupby("arrival").size(), "moves_up": up.groupby("arrival").size(),
                       "d1_to_d1_after_a_gap_pct": 100 * (moves["gap"] == 2).groupby(moves["arrival"]).mean()}).round(1)
    print(by.to_string())
    count = up["arrival"].value_counts()
    print(f"   2016-2024: {count[count.index.isin(range(2016, 2025))].sum():,}   2025: {count[2025]}   2026: {count[2026]}   "
          f"players: {up['athlete_id'].nunique():,}")
    early = up[up["arrival"].between(2016, 2020)]
    print(f"   arriving 2016-2020: {len(early)}, of whom listed the very next season: {(early['gap'] == 1).sum()}")
    value = con.execute(f"select season, player_id::int as athlete_id, team_id::int as team_id, box_bpm from value where season < {LAST}").df()
    print(f"   with a box_bpm the season before: {100 * up.merge(value, how='left', on=['season', 'athlete_id', 'team_id'])['box_bpm'].notna().mean():.1f}%")

    print("\n   Can a listing be trusted?")
    check_listings(con, listed, up)
    print("\n3. COLUMNS")
    check_columns(con)
    print("\n4 and 5. NON-D1 TEAMS AND COVERAGE")
    check_coverage(con)
    write_hand_check(con, listed, bio, up)


if __name__ == "__main__":
    main()
