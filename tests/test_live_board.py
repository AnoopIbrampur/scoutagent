"""What the live board shows, on a made-up 2027 season. No network, no real names."""

from __future__ import annotations

import json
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
def league(tmp_path_factory):
    lg = League(range(2027, 2028))
    lg.play(1, 2027, 3, minutes=5)                       # 50 minutes
    lg.play(2, 2027, 8, minutes=None)                    # listed, never played
    lg.play(3, 2027, 3, label="NA")                      # no position anywhere
    lg.play(4, 2027, 99)                                 # not a D1 team
    lg.play(5, 2027, 2, minutes=30, games=range(7))      # last played December 22,
    lg.play(5, 2027, 2, minutes=None, games=range(7, 10))  # then listed but on the bench
    lg.play(6, 2027, 2, minutes=30, games=range(3, 10))  # only 150 minutes two weeks ago
    folder = tmp_path_factory.mktemp("live") / "current"
    write_live(folder, lg)
    return folder, lg


@pytest.fixture(scope="module")
def board(league):
    return live.build_board(league[0])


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
    assert set(board["players"][0]) == {"player_id", "name", "school", "team_pct", "position", "height_in", "year", "games",
                                        "minutes", "points_pg", "score", "change", "last_game", "sample"}


# --------------------------------------------------------------------------- the page
@pytest.fixture()
def page(league, board, tmp_path, monkeypatch):
    """The page over a made-up board. Call it to run, with any changes to the board or the last check."""
    folder = tmp_path / "live"
    (folder / "current").mkdir(parents=True)
    monkeypatch.setattr(live, "LIVE_DIR", folder)

    def run(status: dict | None = None, today: date = LATEST, **changes) -> AppTest:
        (folder / "current" / "board.json").write_text(json.dumps(board | changes))
        (folder / "status.json").write_text(json.dumps(status or {"checked_at": "2027-01-13T08:00:00-05:00"}))

        def script(today):
            import streamlit as st

            from ui import live_board
            live_board.load.clear()
            live_board.show(lambda items: st.markdown(" | ".join(text for text, _ in items)), today)

        app = AppTest.from_function(script, args=(today,), default_timeout=20).run()
        assert not app.exception
        return app

    return run


def words(app: AppTest) -> str:
    return " ".join(e.value for kind in (app.markdown, app.caption, app.warning) for e in kind)


def test_opens_on_high_scores_at_weaker_teams_sorted_by_points(page, board) -> None:
    app = page()
    table, t = app.dataframe[0].value, pd.DataFrame(board["players"])
    want = t[(t["team_pct"] <= 50) & (t["score"] >= board["top_quarter"] - 0.1) & (t["sample"] == "full")]
    assert 0 < len(table) <= len(want) and table["PPG"].is_monotonic_decreasing and table["Team"].max() <= 50
    assert table["Score"].min() >= board["top_quarter"] - 0.1

    app.slider(key="lb_score").set_value(0.0).run()
    app.slider(key="lb_team").set_value((0, 100)).run()
    assert len(app.dataframe[0].value) == len(t) - 1  # still without the small sample

    app.button[1].click().run()  # Everyone
    table = app.dataframe[0].value
    assert len(table) == len(t) and (table["Sample"] == "Small").sum() == 1
    app.pills(key="lb_pos").select("C").run()
    assert set(app.dataframe[0].value["Pos"]) == {"C"}


def test_says_how_the_test_went(page, board) -> None:
    said = words(page())
    assert "did not beat points per game" in said and "-0.044 to +0.053" in said and "860" in said
    assert "transfer portal" in said and "partial season" in said and "CC BY 4.0" in said
    assert not any(w in said for w in ("Underrated", "Attention", "validated", "as good as"))
    won = page(test=board["test"] | {"beat": True})
    assert "The score beat points per game" in words(won) and won.dataframe[0].value["Score"].is_monotonic_decreasing


def test_warns_about_old_data_and_failed_refreshes(page) -> None:
    assert not page(today=date(2027, 1, 15)).warning  # 3 days old
    assert "4 days old" in page(today=date(2027, 1, 16)).warning[0].value
    failed = page({"checked_at": "2027-01-13T08:00:00-05:00", "failed_at": "2027-01-14T08:00:00-05:00", "problem": "no network"})
    assert "January 14, 2027 failed" in failed.warning[0].value and "no network" in failed.warning[0].value


@pytest.mark.parametrize("address, built, expect", [
    ("localhost", True, "control"), ("127.0.0.1", True, "control"), (None, True, "hidden"), ("0.0.0.0", True, "hidden"),
    ("localhost", False, "nothing"), (None, False, "nothing")])
def test_the_app_only_offers_it_on_this_mac(board, tmp_path, monkeypatch, address, built, expect) -> None:
    from ui import live_board
    monkeypatch.setattr(live, "LIVE_DIR", tmp_path)
    monkeypatch.setattr(live_board.st, "get_option", lambda name: address)
    if built:
        (tmp_path / "current").mkdir()
        (tmp_path / "current" / "board.json").write_text(json.dumps(board))
    app = AppTest.from_file(str(PROJECT_ROOT / "ui" / "app.py"), default_timeout=60).run()
    assert not app.exception
    offered = any(b.key == "view" for b in app.button_group)
    assert offered == (expect == "control") and any("hidden" in i.value for i in app.info) == (expect == "hidden")
    assert "Find the players attention missed" in words(app) and not any("Player 1000" in w for w in words(app).split("|"))
