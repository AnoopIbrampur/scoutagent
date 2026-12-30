"""The real-data loader, tested on a made-up league and a fake download server."""

from __future__ import annotations

import hashlib

import numpy as np
import pytest

from scout import sportsdataverse as sdv
from scout.config import PLAYER_COLUMNS
from scout.scoring import estimate_fga, score_players
from tests.league import GAMES, League


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    lg = League(range(2018, 2020))
    lg.play(1, 2018, 3, minutes=19)              # 190 minutes: too few to be in the pool
    lg.play(2, 2018, 3, label="PG")
    lg.play(3, 2018, 3, label="F-C")
    lg.play(4, 2018, 3, label="ATH")
    lg.bio[4]["position_abbreviation"] = "C"     # no use in the box score, but the bio file says C
    lg.play(8, 2018, 3, label="C")
    lg.bio[8]["position_abbreviation"] = "G"     # they disagree: the box score wins
    lg.play(5, 2018, 3, label="NA")              # no usable label anywhere
    lg.play(6, 2018, 3)
    lg.play(7, 2018, 99)                         # not a D1 team
    for row in lg.box:
        if row["athlete_id"] == 6:
            row |= {"free_throws_made": 0, "free_throws_attempted": 0, "three_point_field_goals_made": 0,
                    "three_point_field_goals_attempted": 0, "points": 2 * row["field_goals_made"]}
    return lg.connect(tmp_path_factory.mktemp("league"))


@pytest.fixture(scope="module")
def pool(con):
    return sdv.season_pool(con, 2018).set_index("athlete_id", drop=False)


def test_one_valid_row_per_player_season_and_team(pool) -> None:
    assert list(pool.columns[:len(PLAYER_COLUMNS)]) == list(PLAYER_COLUMNS)
    assert pool["player_id"].is_unique and pool.loc[2, "player_id"] == "2-2018-3"
    assert len(pool) == 8 * 8 + 5 and set(pool["division"]) == {"D1"}
    assert not {1, 5, 7} & set(pool.index)  # too few minutes, no position, not D1
    assert pool.loc[2, "games"] == GAMES and pool.loc[2, "minutes_pg"] == 25


def test_positions_follow_the_written_rule(pool) -> None:
    assert pool.loc[2, "position"] in ("PG", "SG") and pool.loc[3, "position"] in ("PF", "SF")
    assert pool.loc[4, "position"] == "C" and pool.loc[8, "position"] == "C"
    pg, sg = (pool[pool["position"] == p]["assists_pg"] for p in ("PG", "SG"))
    pf, sf = (pool[pool["position"] == p]["rebounds_pg"] for p in ("PF", "SF"))
    assert pg.min() >= sg.max() and pf.min() >= sf.max()


def test_unknown_fields_stay_blank_and_never_make_a_player_look_overlooked(pool) -> None:
    blank = ["weight_lb", "recruiting_stars", "social_followers", "news_mentions_90d"]
    assert pool[blank].isna().all().all()
    scored = score_players(pool.reset_index(drop=True))
    assert scored["translation_score"].notna().all()
    assert scored[["attention_score", "marketability_score", "underrated_score"]].isna().all().all()


def test_formula_recovers_the_real_shot_attempts(con, pool) -> None:
    real = con.execute("select athlete_id, sum(field_goals_attempted) / count(*) as fga from box "
                       "where season = 2018 and minutes > 0 group by 1").df().set_index("athlete_id")["fga"]
    assert np.allclose(estimate_fga(pool), real.loc[pool.index])


def test_players_with_no_attempts_get_an_average_not_a_zero(pool) -> None:
    others = pool[(pool["position"] == pool.loc[6, "position"]) & (pool["ft_att_pg"] > 0)]
    assert pool.loc[6, "ft_pct"] == pytest.approx(others["ft_pct"].mean())
    assert pool.loc[6, "three_pct"] == 0.0 and pool.loc[6, "three_att_pg"] == 0
    scored = score_players(pool.reset_index(drop=True)).set_index("athlete_id")
    assert 0 < scored.loc[6, "ts_pct"] < 1


def test_conference_strength_runs_from_weakest_to_strongest(con) -> None:
    s = sdv.conference_strength(con, 2018)
    assert list(s.sort_values().index) == [f"mbb:conf{i}" for i in (1, 2, 3, 4)] and s.max() == 1.0


def test_ratings_are_ranked_among_d1_teams_only(con) -> None:
    r = sdv.team_percentiles(con)
    assert 99 not in set(r["team_id"]) and r.groupby("season")["pctile"].max().eq(100).all()


# --------------------------------------------------------------------------- protected seasons
def test_2027_is_refused_everywhere(tmp_path, monkeypatch) -> None:
    def no_network(*a, **k):
        raise AssertionError("asked the network for a blocked season")
    monkeypatch.setattr(sdv.httpx, "get", no_network)
    for attempt in (lambda: sdv.file_name("player_box_{season}.parquet", 2027),
                    lambda: sdv.download(range(2026, 2028), tmp_path, tmp_path / "m.csv"),
                    lambda: sdv.connect(tmp_path, [2027])):
        with pytest.raises(sdv.ProtectedSeasonError, match="blocked"):
            attempt()
    assert 2027 not in sdv.SEASONS


def test_2026_player_stats_need_an_explicit_flag(tmp_path) -> None:
    con = League(range(2025, 2027)).connect(tmp_path)
    with pytest.raises(sdv.ProtectedSeasonError, match="locked"):
        sdv.season_pool(con, 2026)
    assert len(sdv.season_pool(con, 2025)) and len(sdv.season_pool(con, 2026, open_locked=True))


# --------------------------------------------------------------------------- download
class FakeGitHub:
    """Answers like GitHub does: a release listing with digests, and the files themselves."""

    def __init__(self) -> None:
        self.body, self.digest_of, self.calls = b"data", b"data", 0

    def get(self, url: str, **_):
        fake = self

        class Response:
            content = fake.body

            def raise_for_status(self):
                return self

            def json(self):
                digest = "sha256:" + hashlib.sha256(fake.digest_of).hexdigest()
                return {"assets": [{"name": p.format(season=2024), "digest": digest, "updated_at": "2026-01-01"}
                                   for p in sdv.FILES.values()]}
        self.calls += "/download/" in url
        return Response()


def test_download_checks_every_file_and_keeps_a_manifest(tmp_path, monkeypatch) -> None:
    fake, folder, manifest = FakeGitHub(), tmp_path / "real", tmp_path / "manifest.csv"
    monkeypatch.setattr(sdv.httpx, "get", fake.get)
    rows = sdv.download([2024], folder, manifest)
    assert len(rows) == 6 and fake.calls == 6 and len(manifest.read_text().splitlines()) == 7
    sdv.download([2024], folder, manifest)
    assert fake.calls == 6  # nothing is downloaded twice
    (folder / "player_box_2024.parquet").write_bytes(b"replaced")
    with pytest.raises(RuntimeError, match="player_box_2024.parquet"):
        sdv.download([2024], folder, manifest)


def test_download_rejects_a_bad_checksum(tmp_path, monkeypatch) -> None:
    fake = FakeGitHub()
    fake.digest_of = b"something else"
    monkeypatch.setattr(sdv.httpx, "get", fake.get)
    with pytest.raises(RuntimeError, match="checksum"):
        sdv.download([2024], tmp_path / "real", tmp_path / "manifest.csv")
    assert not list((tmp_path / "real").iterdir())
