"""Real D1 player seasons from SportsDataverse, in the shape the scoring code expects.

Two seasons are protected:
  * 2027 is being played now and is saved for a live check. Nothing here will download or open it
    (scout.live may, for a private board, now that the check is frozen).
  * 2026 is half of the locked test. Its player stats are the outcomes of players who arrived that
    year, so season_pool refuses it unless the caller passes open_locked=True. The other half is
    2025 arrivals: season_pool allows 2025, because those stats are the inputs for 2026 arrivals,
    but scout.transfers.first_seasons refuses to compute what 2025 arrivals did.

Files live in data/real/ (gitignored, they name real people). docs/real_data_manifest.csv records
each file's size, SHA-256 and download date, because the source replaces its files over time.

Data: SportsDataverse (sportsdataverse.org), CC BY 4.0.
https://github.com/sportsdataverse/sportsdataverse-data/releases
"""

from __future__ import annotations

import csv
import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Iterable

import duckdb
import httpx
import numpy as np
import pandas as pd

from scout.config import DATA_DIR, PROJECT_ROOT
from scout.data_sources import validate_players

REAL_DIR = DATA_DIR / "real"
MANIFEST = PROJECT_ROOT / "docs" / "real_data_manifest.csv"
REPO = "sportsdataverse/sportsdataverse-data"
SEASONS = range(2014, 2027)  # a season is named for the year it ends
LOCKED_SEASON = 2026
BLOCKED_SEASON = 2027
FILES = {
    "espn_mens_college_basketball_player_boxscores": "player_box_{season}.parquet",
    "espn_mens_college_basketball_game_rosters": "game_rosters_{season}.parquet",
    "espn_mens_college_basketball_player_core": "player_core_{season}.parquet",
    "mbb_player_value": "mbb_player_value_{season}.parquet",
    "mbb_ratings": "mbb_ratings_{season}.parquet",
    "mbb_groups": "mbb_team_group_seasons_{season}.parquet",
}
VIEWS = dict(zip(("box", "roster", "core", "value", "rating", "grp"), FILES.values()))
MIN_MINUTES = 200  # for one D1 team in one season, to be compared or to count as a mover

# Labels in the files -> the group a player is ranked in. Mixed labels follow the one listed first.
POSITION_GROUP = {"G": "G", "PG": "G", "SG": "G", "G-F": "G", "F": "F", "SF": "F", "PF": "F", "F-C": "F", "C": "C"}


class ProtectedSeasonError(ValueError):
    """Raised instead of opening a season that is saved for a later test."""


def file_name(pattern: str, season: int) -> str:
    """Name of one release file. The one place names are built, so nothing can ask for 2027."""
    if season >= BLOCKED_SEASON:
        raise ProtectedSeasonError(f"season {season} is blocked: it is saved for the live check")
    return pattern.format(season=season)


# --------------------------------------------------------------------------- download
def published(tag: str) -> dict[str, dict]:
    """GitHub's own record (size, digest, update time) of each file in a release."""
    r = httpx.get(f"https://api.github.com/repos/{REPO}/releases/tags/{tag}", timeout=60, follow_redirects=True)
    return {a["name"]: a for a in r.raise_for_status().json()["assets"]}


def fetch(tag: str, name: str, asset: dict, folder: Path) -> dict:
    """Download one file if we don't have it, check it, and return its manifest row."""
    path = folder / name
    if not path.exists():
        url = f"https://github.com/{REPO}/releases/download/{tag}/{name}"
        body = httpx.get(url, timeout=120, follow_redirects=True).raise_for_status().content
        if f"sha256:{hashlib.sha256(body).hexdigest()}" != asset["digest"]:
            raise RuntimeError(f"{name}: checksum does not match the published one")
        path.write_bytes(body)
    return {"release": tag, "file": name, "bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "source_updated": asset["updated_at"], "downloaded": date.today().isoformat()}


def download(seasons: Iterable[int] = SEASONS, folder: Path = REAL_DIR, manifest: Path = MANIFEST) -> list[dict]:
    """Download whatever is missing. Writes the manifest once; after that, files must match it."""
    names = [(tag, file_name(pattern, s)) for tag, pattern in FILES.items() for s in seasons]
    folder.mkdir(parents=True, exist_ok=True)
    assets = {tag: published(tag) for tag in FILES}
    with ThreadPoolExecutor(6) as pool:
        rows = list(pool.map(lambda n: fetch(n[0], n[1], assets[n[0]][n[1]], folder), names))
    if not manifest.exists():
        with manifest.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
        return rows
    with manifest.open() as f:
        known = {r["file"]: r["sha256"] for r in csv.DictReader(f)}
    changed = [r["file"] for r in rows if known.get(r["file"]) != r["sha256"]]
    if changed:
        raise RuntimeError(f"these files differ from the committed manifest: {changed}")
    return rows


# --------------------------------------------------------------------------- read
def connect(folder: Path = REAL_DIR, seasons: Iterable[int] = SEASONS) -> duckdb.DuckDBPyConnection:
    """In-memory DuckDB with one view per file type. team_id is text in some files: cast it."""
    con = duckdb.connect()
    con.execute("set memory_limit='2GB'; set threads=4")
    for view, pattern in VIEWS.items():
        files = [str(folder / file_name(pattern, s)) for s in seasons]
        con.execute(f"create view {view} as select * from read_parquet({files}, union_by_name=true)")
    return con


def team_percentiles(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Percentile (0-100) of each team's rating among that season's D1 teams only."""
    r = con.execute("""select r.season, r.team_id::int as team_id, r.adj_em from rating r
                       join grp g on g.season = r.season and g.team_id = r.team_id and g.subdivision_id = 'mbb:d1'
                       order by 1, 2""").df()
    r["pctile"] = r.groupby("season")["adj_em"].rank(pct=True) * 100
    return r[["season", "team_id", "pctile"]]


def conference_strength(con: duckdb.DuckDBPyConnection, season: int) -> pd.Series:
    """0 to 1 per conference: percentile rank of its teams' average rating that season."""
    avg = con.execute("""select g.conference_id, avg(r.adj_em) as em from grp g
                         join rating r on r.season = g.season and r.team_id = g.team_id
                         where g.season = ? and g.subdivision_id = 'mbb:d1' group by 1 order by 1""", [season]).df()
    return avg.set_index("conference_id")["em"].rank(pct=True)


def season_pool(con: duckdb.DuckDBPyConnection, season: int, open_locked: bool = False,
                min_minutes: float = MIN_MINUTES) -> pd.DataFrame:
    """Every D1 player with min_minutes+ for one team that season: PLAYER_COLUMNS, plus source ids.

    Score the whole result in one score_players call, so each player is compared with that
    season's real D1 players. Choices worth knowing:
      * Only games where he has minutes count. Averages are not rounded, so estimate_fga gets
        the real shot attempts back exactly.
      * Class year, weight, stars, followers and news are blank because the source doesn't have
        them (or only has today's value). Blank means unknown; 0 would read as "nobody knows him".
      * No three-point tries: 3P% is 0, which the volume adjustment turns into the position average.
        No free throws: FT% is the position average, so he is neither rewarded nor punished.
      * Guards in the top half for assists per 40 are PG, the rest SG. Forwards in the top half for
        rebounds per 40 are PF, the rest SF. Players with no usable label are left out.
      * The box score label comes first because it changes from season to season. The bio file has
        nearly the same label and height for a player in every season, so it looks like one later
        snapshot. It fills in missing labels, and it is the only source of height.
    """
    if season >= LOCKED_SEASON and not open_locked:
        raise ProtectedSeasonError(f"season {season} player stats are locked until the final test")
    df = con.execute("""
        with played as (
            select athlete_id, team_id, min(athlete_display_name) as name, max(team_display_name) as school,
                   mode(athlete_position_abbreviation order by athlete_position_abbreviation) as box_label, count(*) as games, sum(minutes) as minutes,
                   sum(points) as pts, sum(rebounds) as reb, sum(assists) as ast, sum(steals) as stl,
                   sum(blocks) as blk, sum(turnovers) as tov,
                   sum(field_goals_made) as fgm, sum(field_goals_attempted) as fga,
                   sum(three_point_field_goals_made) as tpm, sum(three_point_field_goals_attempted) as tpa,
                   sum(free_throws_made) as ftm, sum(free_throws_attempted) as fta
            from box where season = $season and minutes > 0 and athlete_id is not null
            group by 1, 2 having sum(minutes) >= $floor)
        select p.*, g.conference_id, c.position_abbreviation as bio_label, c.height
        from played p
        join grp g on g.season = $season and g.team_id::int = p.team_id and g.subdivision_id = 'mbb:d1'
        left join core c on c.season = $season and c.athlete_id = p.athlete_id
        order by p.athlete_id, p.team_id""", {"season": season, "floor": min_minutes}).df()

    group = df["box_label"].map(POSITION_GROUP).fillna(df["bio_label"].map(POSITION_GROUP))
    df, group = df[group.notna()].reset_index(drop=True), group[group.notna()].reset_index(drop=True)
    top_half = {"G": (df["ast"] / df["minutes"], "PG", "SG"), "F": (df["reb"] / df["minutes"], "PF", "SF")}
    position = group.copy()
    for g, (rate, high, low) in top_half.items():
        rows = group == g
        position[rows] = np.where(rate[rows].rank(pct=True) > 0.5, high, low)

    out = pd.DataFrame({
        "player_id": [f"{a}-{season}-{t}" for a, t in zip(df["athlete_id"], df["team_id"])],
        "name": df["name"], "school": df["school"],
        "conference": df["conference_id"].str.removeprefix("mbb:"), "division": "D1",
        "conference_strength": df["conference_id"].map(conference_strength(con, season)),
        "position": position, "height_in": df["height"], "class_year": "", "games": df["games"],
        "fg_pct": (df["fgm"] / df["fga"].replace(0, np.nan)).fillna(0.0),
        "three_pct": (df["tpm"] / df["tpa"].replace(0, np.nan)).fillna(0.0),
        "ft_pct": df["ftm"] / df["fta"].replace(0, np.nan),
    })
    for src, dst in {"minutes": "minutes_pg", "pts": "points_pg", "reb": "rebounds_pg", "ast": "assists_pg",
                     "stl": "steals_pg", "blk": "blocks_pg", "tov": "turnovers_pg", "tpa": "three_att_pg",
                     "fta": "ft_att_pg"}.items():
        out[dst] = df[src] / df["games"]
    out["ft_pct"] = out["ft_pct"].fillna(out.groupby("position")["ft_pct"].transform("mean"))
    for unknown in ("weight_lb", "recruiting_stars", "social_followers", "news_mentions_90d"):
        out[unknown] = np.nan
    ids = df[["athlete_id", "team_id"]].astype(int).assign(season=season)
    return pd.concat([validate_players(out), ids], axis=1)
