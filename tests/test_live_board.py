"""What the live board shows, on a made-up 2027 season. No network, no real names."""

from __future__ import annotations

import json
import shutil
from datetime import date

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from scout import live
from scout.config import PROJECT_ROOT, SCORING_CONFIG
from scout.move_up_test import score_moves
from scout.sportsdataverse import season_pool
from tests.league import BOX_STATS, League, write_live

LATEST = date(2027, 1, 12)  # the league plays weekly from November 10
FROZEN = json.loads(live.FREEZE.read_text())


@pytest.fixture(scope="module")
def players(board):
    return pd.DataFrame(board["players"]).assign(athlete=lambda t: t["player_id"].str.split("-").str[0].astype(int)).set_index("athlete")


def test_full_sample_scores_are_the_tested_ones(league, players) -> None:
    pool = season_pool(live.connect_live(league[0]), 2027, open_locked=True)
    tested = score_moves({2027: pool}, pool, FROZEN["weights"], FROZEN["slope"]).set_axis(pool["player_id"])
    full = players[players["sample"] == "full"].set_index("player_id")
    assert set(full.index) == set(pool["player_id"]) and len(full) == 8 * 8 + 2
    assert np.allclose(full["score"], tested["translation_score"][full.index])
    assert set(SCORING_CONFIG["level_factor"]) == {"D1", "D2", "D3", "NAIA"} and SCORING_CONFIG["level_factor"]["D2"] < 1


def test_small_samples_are_marked_and_move_nobody(league, players, tmp_path) -> None:
    assert players.loc[1, "sample"] == "small" and players.loc[1, "minutes"] == 50
    lg = League(range(2027, 2028))
    for a in range(20, 40):
        lg.play(a, 2027, 4, minutes=1)
        for row in lg.box[-10:]:
            row["points"] = 40
    write_live(tmp_path, lg)
    with_them = pd.DataFrame(live.build_board(tmp_path)["players"]).set_index("player_id")
    write_live(tmp_path, League(range(2027, 2028)))
    without = pd.DataFrame(live.build_board(tmp_path)["players"]).set_index("player_id")
    assert (with_them["sample"] == "small").sum() == 20
    assert np.allclose(with_them.loc[without.index, "score"], without["score"])


def test_a_small_sample_gets_no_lower_division_discount(tmp_path) -> None:
    lg = League(range(2027, 2028))
    first = {row["athlete_id"]: row for row in lg.box if row["game_id"] % 100 == 0}
    for a in range(5000, 5008):  # the same line as a teammate every night, in 3 games instead of 10
        lg.play(a + 100, 2027, 5, games=range(3), label=first[a]["athlete_position_abbreviation"])
    for row in lg.box:
        row |= {s: first[row["athlete_id"] - 100 * (row["athlete_id"] in range(5100, 5108))][s] for s in BOX_STATS}
    write_live(tmp_path, lg)
    t = live.add_scores(live.everyone(live.connect_live(tmp_path)), FROZEN).set_index("athlete_id")
    full, small = t.loc[range(5000, 5008)], t.loc[range(5100, 5108)]
    assert set(small["sample"]) == {"small"} and list(small["position"]) == list(full["position"])
    assert np.allclose(small["before_pull"], full["before_pull"], atol=1.0)


def test_everyone_who_played_is_there_with_the_right_totals(league, board, players) -> None:
    box = pd.DataFrame(league[1].box)
    assert not {2, 3, 4} & set(players.index) and board["left_out"] == 1  # only the one without a position is "left out"
    for athlete in (1, 5, 1000, 8007):
        mine = box[(box["athlete_id"] == athlete) & (box["minutes"] > 0)]
        row = players.loc[athlete]
        assert row["minutes"] == pytest.approx(mine["minutes"].sum()) and row["games"] == len(mine)
        assert row["points_pg"] == pytest.approx(mine["points"].mean())
        assert row["last_game"] == mine["game_date"].max().strftime("%Y-%m-%d")
    assert board["latest_game"] == LATEST.isoformat() and board["teams"] == board["d1_teams"] == 8
    assert players.loc[8000, "team_pct"] == 100 and players.loc[1000, "team_pct"] == 12.5 and set(players["year"]) == {"Junior"}


def test_change_ignores_minutes_piling_up(tmp_path) -> None:
    lg = League(range(2027, 2028))
    first = {row["athlete_id"]: row for row in lg.box if row["game_id"] % 100 == 0}
    for row in lg.box:  # everyone repeats his first game all season: only the minutes grow
        row |= {s: first[row["athlete_id"]][s] for s in BOX_STATS}
    write_live(tmp_path, lg)
    t = pd.DataFrame(live.build_board(tmp_path)["players"])
    assert t["change"].notna().all() and t["change"].abs().max() < 1e-6
    con = live.connect_live(tmp_path, date(2026, 12, 29))
    then = live.add_scores(live.everyone(con), FROZEN).set_index("player_id")["score"]
    assert (t.set_index("player_id")["score"] - then).abs().max() > 1  # the plain difference would have moved


def test_change_is_blank_when_there_is_nothing_to_compare(players) -> None:
    assert players.loc[[1, 5, 6], "change"].isna().all()  # too few minutes, no game since, too few back then
    assert players.loc[1000, "change"] == players.loc[1000, "change"] and players["change"].abs().max() > 0.1


def test_nothing_the_board_must_not_say(board) -> None:
    """No calls, no made-up attention numbers, nothing from last season, and no hint of who moved."""
    fields = set(board["players"][0])
    assert not [f for f in fields if any(w in f for w in ("call", "underrated", "attention", "2026", "previous", "old_", "moved", "stars", "follower"))]
    assert {"player_id", "name", "school", "conference", "points_pg", "score", "trend", "pct_points_pg"} <= fields


def test_season_lines_match_the_box_scores(league, players) -> None:
    box = pd.DataFrame(league[1].box)
    for athlete in (1000, 3004, 8007, 5):
        mine, row = box[(box["athlete_id"] == athlete) & (box["minutes"] > 0)], players.loc[athlete]
        assert row["games"] == len(mine) and row["rebounds_pg"] == pytest.approx(mine["rebounds"].mean())
        for stat, made, tried in (("fg_pct", "field_goals_made", "field_goals_attempted"),
                                  ("three_pct", "three_point_field_goals_made", "three_point_field_goals_attempted"),
                                  ("ft_pct", "free_throws_made", "free_throws_attempted")):
            assert row[stat] == pytest.approx(mine[made].sum() / mine[tried].sum())
        shots = 2 * (mine["field_goals_attempted"].sum() + 0.44 * mine["free_throws_attempted"].sum())
        assert row["ts_pct"] == pytest.approx(mine["points"].sum() / shots)
        assert row["starts"] == (len(mine) if athlete % 8 < 5 else 0)


def test_lately_is_the_last_five_games_against_the_ones_before(league, players) -> None:
    box = pd.DataFrame(league[1].box)
    mine = box[box["athlete_id"] == 1000].sort_values("game_date")
    row = players.loc[1000]
    assert row["earlier_games"] == 5 and row["last_points"] == pytest.approx(mine["points"].tail(5).mean())
    assert row["trend"] == pytest.approx(mine["points"].tail(5).mean() - mine["points"].head(5).mean())
    assert players.loc[[5, 6], ["trend", "last_minutes", "earlier_points"]].isna().all().all()  # 7 games: 2 before the last 5


def test_a_percentage_with_no_tries_is_blank(tmp_path) -> None:
    lg = League(range(2027, 2028))
    for row in lg.box:
        if row["athlete_id"] == 1000:
            row |= {"three_point_field_goals_made": 0, "three_point_field_goals_attempted": 0, "free_throws_made": 0, "free_throws_attempted": 0}
    write_live(tmp_path, lg)
    him = pd.DataFrame(live.build_board(tmp_path)["players"]).set_index("player_id").loc["1000-2027-1"]
    assert him[["three_pct", "ft_pct", "pct_three_pct", "pct_ft_pct"]].isna().all() and him["pct_points_pg"] >= 0


def test_he_is_compared_with_guards_forwards_or_centers(players) -> None:
    full = players[players["sample"] == "full"]
    for g, positions in (("G", ["PG", "SG"]), ("F", ["SF", "PF"]), ("C", ["C"])):
        mine = full[full["position"].isin(positions)]
        assert set(mine["group"]) == {g}
        best, worst = mine["points_pg"].idxmax(), mine["points_pg"].idxmin()
        assert mine.loc[best, "pct_points_pg"] > 80 and mine.loc[worst, "pct_points_pg"] < 20
        few = mine[mine["three_att_pg"] < 2]
        assert few["pct_three_pct"].isna().all()
    assert players.loc[1, [f"pct_{s}" for s in live.COMPARED]].isna().all()  # a small sample is compared with nobody


def test_the_game_log_is_his_games_newest_first(league) -> None:
    box = pd.DataFrame(league[1].box)
    mine = box[box["athlete_id"] == 1000].sort_values("game_date", ascending=False)
    log = live.game_log(league[0], "1000-2027-1")
    assert list(log["points"]) == list(mine["points"]) and list(log["fga"]) == list(mine["field_goals_attempted"])
    assert set(log["opponent"]) == {"Place 2"} and log["game_date"].is_monotonic_decreasing
    assert live.game_log(league[0], "1000-2027-2").empty and len(live.game_log(league[0], "5-2027-2")) == 7  # bench games left out


def test_latest_games_are_the_last_days_with_games(league) -> None:
    box = pd.DataFrame(league[1].box)
    box = box[box["minutes"] > 0]
    days = sorted(box["game_date"].unique())
    one, three = live.latest_games(league[0], 1), live.latest_games(league[0], 3)
    assert set(pd.to_datetime(one["game_date"])) == {pd.Timestamp(days[-1])}
    assert set(pd.to_datetime(three["game_date"])) == {pd.Timestamp(d) for d in days[-3:]}
    assert one["points"].is_monotonic_decreasing and len(one) == (box["game_date"] == days[-1]).sum()
    assert not one["player_id"].duplicated().any()


# --------------------------------------------------------------------------- the demo app
def test_the_streamlit_demo_never_shows_real_players(league, board, tmp_path, monkeypatch) -> None:
    """They have their own page (local_app), which only this computer can open. The demo stays made up."""
    monkeypatch.setattr(live, "LIVE_DIR", tmp_path)
    shutil.copytree(league[0], tmp_path / "current")
    (tmp_path / "current" / "board.json").write_text(json.dumps(board))
    app = AppTest.from_file(str(PROJECT_ROOT / "ui" / "app.py"), default_timeout=60).run()
    said = " ".join(e.value for kind in (app.markdown, app.caption, app.warning, app.info) for e in kind)
    assert not app.exception and "Find the players attention missed" in said and "Player 1" not in said
    assert "live_board" not in (PROJECT_ROOT / "ui" / "app.py").read_text()
