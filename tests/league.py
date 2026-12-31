"""A small made-up league written in the same file layout as the real data. No real names, no network."""

from __future__ import annotations

from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from scout import live
from scout.sportsdataverse import VIEWS, connect, file_name

TEAMS = range(1, 9)      # team 1 is the weakest, 8 the strongest: each step is 12.5 percentile points
NON_D1 = 99
GAMES = 10
BOX_STATS = ["field_goals_made", "field_goals_attempted", "three_point_field_goals_made",
             "three_point_field_goals_attempted", "free_throws_made", "free_throws_attempted",
             "rebounds", "assists", "steals", "blocks", "turnovers", "points"]


class League:
    """Eight D1 teams in four conferences, eight regulars each, ten games a season."""

    def __init__(self, seasons: range, seed: int = 0) -> None:
        self.seasons, self.rng = seasons, np.random.default_rng(seed)
        self.box: list[dict] = []
        self.roster: list[dict] = []
        self.bio: dict[int, dict] = {}
        self.no_box: set[tuple[int, int, int]] = set()  # (season, team, game) without recorded minutes
        for s in seasons:
            for t in TEAMS:
                for i in range(8):
                    self.play(1000 * t + i, s, t)

    def play(self, athlete: int, season: int, team: int, minutes: float | None = 25.0,
             games: range = range(GAMES), label: str | None = None) -> None:
        """List a player in games for a team. minutes=None: on the bench, never played."""
        label = label or ["G", "G", "G", "G", "F", "F", "F", "C"][athlete % 8]
        self.bio.setdefault(athlete, {"position_abbreviation": label, "height": 70.0 + athlete % 12})
        for g in games:
            row = {"season": season, "game_id": season * 10_000 + team * 100 + g, "team_id": team,
                   "athlete_id": athlete, "athlete_display_name": f"Player {athlete}",
                   "team_display_name": f"Team {team}", "athlete_position_abbreviation": label,
                   "game_date": pd.Timestamp(season - 1, 11, 10) + pd.Timedelta(days=7 * g),
                   "did_not_play": minutes is None, "minutes": minutes}
            r = self.rng
            two, three, ft = r.integers(0, 6), r.integers(0, 3), r.integers(0, 4)
            stats = [two + three, two + three + r.integers(1, 7), three, three + r.integers(0, 3), ft, ft + r.integers(0, 2),
                     r.integers(0, 9), r.integers(0, 7), r.integers(0, 3), r.integers(0, 3), r.integers(0, 4),
                     2 * two + 3 * three + ft]
            row |= dict(zip(BOX_STATS, stats if minutes is not None else [None] * len(BOX_STATS)))
            self.box.append(row)

    def files(self) -> dict[str, pd.DataFrame]:
        """One table per file type, all seasons together."""
        box = pd.DataFrame(self.box)
        lost = pd.Series([(s, t, g % 100) in self.no_box for s, t, g in zip(box["season"], box["team_id"], box["game_id"])])
        box.loc[lost, ["minutes", *BOX_STATS]] = np.nan
        box.loc[lost, "did_not_play"] = True
        roster = pd.concat([box[["season", "game_id", "team_id", "athlete_id", "athlete_display_name"]], pd.DataFrame(self.roster)])
        teams = pd.DataFrame([(s, str(t)) for s in self.seasons for t in TEAMS], columns=["season", "team_id"])
        n = teams["team_id"].astype(int)
        return {
            "box": box, "roster": roster,
            "core": pd.DataFrame([{"season": s, "athlete_id": a, **b} for s in self.seasons for a, b in self.bio.items()]),
            "value": self.values(box),
            "rating": pd.concat([teams.assign(adj_em=n * 3.0, rank=9 - n, games=GAMES),
                                 pd.DataFrame({"season": list(self.seasons), "team_id": str(NON_D1), "adj_em": 99.0, "rank": 1, "games": 1})]),
            "grp": teams.assign(team_name="Team " + teams["team_id"], subdivision_id="mbb:d1",
                                conference_id="mbb:conf" + ((n + 1) // 2).astype(str)),
        }

    @staticmethod
    def values(box: pd.DataFrame) -> pd.DataFrame:
        """A made-up box_bpm for everyone listed."""
        v = box[["season", "athlete_id", "team_id"]].drop_duplicates()
        return pd.DataFrame({"season": v["season"], "player_id": v["athlete_id"].astype(str), "team_id": v["team_id"].astype(str),
                             "min": 1.0, "box_bpm": np.random.default_rng(5).normal(0, 3, len(v))})

    def add_movers(self, arrivals: range, each: int = 24) -> None:
        """A crowd of players who move up each season, from teams 1-3 to teams 5-8, and play a random amount."""
        for a in arrivals:
            for i in range(each):
                athlete = a * 100 + i
                self.play(athlete, a - 1, 1 + i % 3, minutes=float(self.rng.integers(21, 36)))
                self.play(athlete, a, 5 + i % 4, minutes=[None, *range(3, 37)][self.rng.integers(0, 35)])

    def connect(self, folder: Path, files: dict[str, pd.DataFrame] | None = None) -> duckdb.DuckDBPyConnection:
        """Write one parquet file per type and season, then open them the way the real ones are opened."""
        folder.mkdir(parents=True, exist_ok=True)
        out = duckdb.connect()
        for view, table in (files or self.files()).items():
            for s in self.seasons:
                part = table[table["season"] == s]
                out.register("part", part)
                out.execute(f"copy part to '{folder / file_name(VIEWS[view], s)}' (format parquet)")
        return connect(folder, self.seasons)


def shots(box: pd.DataFrame) -> pd.DataFrame:
    """A play-by-play that adds up to the box scores: every shot, and a few free throws to be ignored."""
    rng, out = np.random.default_rng(3), []
    for r in box[box["minutes"] > 0].itertuples():
        threes, tpm = int(r.three_point_field_goals_attempted), int(r.three_point_field_goals_made)
        two_made = int(r.field_goals_made) - tpm
        twos = max(int(r.field_goals_attempted) - threes, two_made)  # the random box can make more twos than it tried
        threes = int(r.field_goals_attempted) - twos
        for n, made, value in ((twos, two_made, 2), (threes, tpm, 3), (int(r.free_throws_made), int(r.free_throws_made), 1)):
            for i in range(n):
                near = value == 2 and rng.random() < 0.5
                kind = "MadeFreeThrow" if value == 1 else ["LayUpShot", "DunkShot", "TipShot"][rng.integers(3)] if near else "JumpShot"
                x, y = ((3.0, 4.0) if rng.random() < 0.3 else (25.0, 23.0)) if value == 3 else (25.0, 2.0) if near else (25.0, float(rng.integers(4, 20)))
                out.append({"game_id": r.game_id, "team_id": r.team_id, "athlete_id_1": r.athlete_id, "type_text": kind, "score_value": value,
                            "scoring_play": i < made, "athlete_id_2": 7 if i < made and value > 1 and rng.random() < 0.5 else None,
                            "coordinate_x_raw": x, "coordinate_y_raw": y})
    return pd.DataFrame(out).astype({"athlete_id_2": "Int64"})


def write_live(folder: Path, league: League) -> None:
    """The files the live board reads, for a made-up 2027. The shared writer refuses that season."""
    folder.mkdir(parents=True, exist_ok=True)
    tables = league.files()
    box = tables["box"] = tables["box"].assign(game_date=tables["box"]["game_date"].dt.date)  # a plain date, as in the source
    opponent = box["team_id"] % 8 + 1  # added here, so the random numbers behind every other test stay the same
    tables["box"] = box = box.assign(
        starter=box["athlete_id"] % 8 < 5, home_away=np.where(box["game_id"] % 2, "home", "away"),
        team_location="Place " + box["team_id"].astype(str), opponent_team_location="Place " + opponent.astype(str),
        team_winner=box["game_id"] % 3 == 0, team_score=70, opponent_team_score=65)
    tables["listing"] = box[["athlete_id", "team_id"]].drop_duplicates().assign(experience_display_value="Junior")
    tables["shots"] = shots(box)
    con = duckdb.connect()
    for view, (_, name) in live.FILES.items():
        con.register("part", tables[view])
        con.execute(f"copy part to '{folder / name}' (format parquet)")
