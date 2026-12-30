"""What the live board shows, on a made-up 2027 season. No network, no real names."""

from __future__ import annotations

import json
import shutil
from datetime import date

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from scout import live, watchlist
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


# --------------------------------------------------------------------------- the page
@pytest.fixture()
def page(league, board, tmp_path, monkeypatch):
    """The page over a made-up board. Call it to run, with any changes to the board or the last check."""
    folder = tmp_path / "live"
    shutil.copytree(league[0], folder / "current")
    monkeypatch.setattr(live, "LIVE_DIR", folder)
    # half the league plays in a power conference
    known = [p | {"conference": "sec" if p["place"] in ("Place 1", "Place 2", "Place 3") else "mvc"} for p in board["players"]]

    def run(status: dict | None = None, today: date = LATEST, view: str = "Search", **changes) -> AppTest:
        (folder / "current" / "board.json").write_text(json.dumps(board | {"players": known} | changes))
        (folder / "status.json").write_text(json.dumps(status or {"checked_at": "2027-01-13T08:00:00-05:00"}))

        def script(today):
            from ui import live_board
            live_board.load.clear()
            live_board.show(today)

        app = AppTest.from_function(script, args=(today,), default_timeout=20)
        app.session_state["lb_page"] = view
        app.run()
        assert not app.exception
        return app

    return run


def words(app: AppTest) -> str:
    return " ".join(e.value for kind in (app.markdown, app.caption, app.warning) for e in kind)


def button(app: AppTest, label: str):
    return next(b for b in app.button if b.label == label)


def ask(app: AppTest, text: str) -> AppTest:
    app.text_input(key="lb_query").set_value(text)
    button(app, "Search").click().run()
    assert not app.exception
    return app


def test_opens_on_the_top_scorers_outside_the_power_conferences(page, board) -> None:
    app, t = page(), pd.DataFrame(board["players"])
    table = app.dataframe[0].value
    smaller = t[~t["place"].isin(["Place 1", "Place 2", "Place 3"])]
    assert len(table) == (smaller["sample"] == "full").sum() > 0 and set(table["Conference"]) == {"Missouri Valley"}
    assert table["PPG"].is_monotonic_decreasing and list(table.columns)[:3] == ["Name", "PPG", "Min"]
    assert "Outside the six power conferences" in words(app) and "Sorted by points per game" in words(app)


def test_searching_sorting_and_small_samples(page, board) -> None:
    t = pd.DataFrame(board["players"])
    app = ask(page(), "centers")
    centers = t[(t["position"] == "C") & (t["sample"] == "full")]
    assert set(app.dataframe[0].value["Pos"]) == {"C"} and len(app.dataframe[0].value) == len(centers)
    app.selectbox(key="lb_sort").set_value("Rebounds").run()
    assert app.dataframe[0].value["RPG"].is_monotonic_decreasing and "Sorted by Rebounds" in words(app)

    small = t[t["sample"] == "small"].iloc[0]
    app = ask(app, small["position"])
    assert small["name"] not in set(app.dataframe[0].value["Name"]) and "1 more has under 200 minutes" in words(app)
    app.toggle(key="lb_small").set_value(True)
    app = ask(app, small["position"])
    assert small["name"] in set(app.dataframe[0].value["Name"])

    app = ask(app, "lefty with a high motor")
    assert "couldn't use that search" in words(app) and not app.dataframe
    app = ask(app, "guard scoring 90+")
    assert "Nobody matches" in words(app) and not app.dataframe
    assert "only covers D1" in ask(app, "D2 guard").warning[0].value


def test_a_player_page_has_his_numbers_and_games(page, league) -> None:
    app = page()
    top = app.dataframe[0].value.iloc[0]
    shown = {m.label: m.value for m in app.metric}
    assert list(shown)[:2] == ["Points", "Minutes"] and shown["Points"] == f"{top['PPG']:.1f}" and shown["Minutes"] == f"{top['Min']:.1f}"
    assert top["Name"] in words(app)
    pid = app.text_area[0].key.removeprefix("lb-note-")
    app.segmented_control(key="lb_section").set_value("Game log").run()
    log = app.dataframe[1].value
    assert list(log["Pts"]) == list(live.game_log(league[0], pid)["points"]) and not app.exception
    app.segmented_control(key="lb_section").set_value("Last 5 games").run()
    assert list(app.dataframe[1].value["Per game"]) == ["Points", "Minutes", "Rebounds", "Assists"] and "small sample" in words(app)


def test_latest_games_lead_with_the_best_night(page, league) -> None:
    app = page(view="Latest games")
    table = app.dataframe[0].value
    assert table["Pts"].is_monotonic_decreasing and table["Date"].nunique() == 1
    assert not set(table["School"]) & {"Place 1", "Place 2", "Place 3"}  # the power conference
    app.segmented_control(key="lb_span").set_value("Last 7 days").run()
    app.segmented_control(key="lb_from").set_value("Everywhere").run()
    assert not app.exception and len(app.dataframe[0].value) > len(table) and "Place 1" in set(app.dataframe[0].value["School"])


def test_the_watchlist_saves_to_one_file_and_is_there_next_time(page) -> None:
    app = page()
    name = app.dataframe[0].value.iloc[0]["Name"]
    button(app, "Add to watchlist").click().run()
    app.text_area[0].set_value("Good feet. <b>Slow</b> release.").run()
    saved = json.loads((live.LIVE_DIR / "watchlist.json").read_text())
    assert [v["note"] for v in saved.values()] == ["Good feet. <b>Slow</b> release."]

    app = page(view="Watchlist")  # a new visit, and a rewritten board
    assert list(app.dataframe[0].value["Name"]) == [name]
    assert "&lt;b&gt;Slow&lt;/b&gt;" in words(app) and "<b>Slow" not in words(app)
    button(app, "Remove from watchlist").click().run()
    assert "Nobody on your watchlist yet" in words(app) and json.loads((live.LIVE_DIR / "watchlist.json").read_text()) == {}


def test_controls_keep_their_choice_when_you_leave_and_come_back(page) -> None:
    app = page()
    first = app.dataframe[0].proto.id
    app.segmented_control(key="lb_section").set_value("Game log").run()
    app.segmented_control(key="lb_page").set_value("Latest games").run()
    assert app.segmented_control(key="lb_section").value == "Game log" and len(app.dataframe) == 2
    app.segmented_control(key="lb_span").set_value("Last 7 days").run()
    app.segmented_control(key="lb_page").set_value("Search").run()
    app.segmented_control(key="lb_page").set_value("Latest games").run()
    assert app.segmented_control(key="lb_span").value == "Last 7 days"
    app.segmented_control(key="lb_page").set_value("Search").run()
    assert app.dataframe[0].proto.id != first  # a fresh list, so no tick is left over from the last visit
    app.segmented_control(key="lb_section").set_value(None).run()
    assert app.segmented_control(key="lb_section").value in (None, "Overview") and not app.exception


def test_the_notes_box_always_shows_the_file(page) -> None:
    app = page()
    pid = app.text_area[0].key.removeprefix("lb-note-")
    app.text_area[0].set_value("First look").run()
    watchlist.set_note(live.LIVE_DIR, pid, "Changed elsewhere")
    app.run()
    assert app.text_area[0].value == "Changed elsewhere"
    button(app, "Remove from watchlist").click().run()
    assert app.text_area[0].value == "" and watchlist.load(live.LIVE_DIR) == {}


def test_a_saved_player_who_left_the_board_keeps_his_note(page, board) -> None:
    watchlist.set_note(live.LIVE_DIR, "9-2027-9", "Hurt")
    app = page(view="Watchlist")
    assert "isn't on this season's board" in words(app) and watchlist.load(live.LIVE_DIR)["9-2027-9"]["note"] == "Hurt"


def test_a_damaged_watchlist_is_never_overwritten(tmp_path) -> None:
    (tmp_path / "watchlist.json").write_text('{"1-2027-1": {"note": "keep')
    with pytest.raises(json.JSONDecodeError):
        watchlist.add(tmp_path, "2-2027-1")
    assert (tmp_path / "watchlist.json").read_text().endswith("keep")


def test_comparing_two_players(board) -> None:
    def script(rows):
        from ui import live_board
        live_board.compare(rows)
    t = pd.DataFrame(board["players"])
    two = t[t["sample"] == "full"].head(2).assign(name="Same Name")
    app = AppTest.from_function(script, args=(two,), default_timeout=20).run()
    table = app.dataframe[0].value
    assert not app.exception and table.shape[1] == 2 and table.columns[0] == "Same Name" and table.columns[1].startswith("Same Name (")
    assert table.loc["Points"].iloc[0].startswith(f"{two.iloc[0]['points_pg']:.1f}  (")
    assert list(table.index).index("Minutes") < list(table.index).index("ScoutAgent score") == len(table) - 1


def test_says_how_the_test_went_and_makes_no_call(page, board) -> None:
    app = page()
    said = words(app)
    assert said.count("did not beat points per game") == 2 and "-0.044 to +0.053" in said and "860" in said  # his page, and the notes
    assert "transfer portal" in said and "partial season" in said and "CC BY 4.0" in said
    assert not any(w in said for w in ("Underrated", "Attention", "validated", "as good as", "Watch\"", "Sign\"", "Pass\""))
    assert " beat points per game" in words(page(test=board["test"] | {"beat": True}))


def test_warns_about_old_data_and_failed_refreshes(page) -> None:
    assert not page(today=date(2027, 1, 15)).warning  # 3 days old
    assert "4 days old" in page(today=date(2027, 1, 16)).warning[0].value
    failed = page({"checked_at": "2027-01-13T08:00:00-05:00", "failed_at": "2027-01-14T08:00:00-05:00", "problem": "no network"})
    assert "January 14, 2027 failed" in failed.warning[0].value and "no network" in failed.warning[0].value


def test_the_button_checks_once_and_says_what_happened(page, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(live, "refresh", lambda build, folder, rebuild=False: calls.append((folder, rebuild)) or "Already checked today.")
    app = page()
    assert not calls  # opening the page downloads nothing
    button(app, "Get the latest games").click().run()
    assert calls == [(live.LIVE_DIR, False)] and "Already checked today." in words(app)

    def fails(*a, **k):
        raise live.LiveBoardError("No network.")
    monkeypatch.setattr(live, "refresh", fails)
    button(app, "Get the latest games").click().run()
    assert "That didn't work. No network." in words(app) and not app.exception and len(app.dataframe[0].value)


def test_a_board_from_older_code_offers_a_rebuild(page) -> None:
    app = page(version=1)
    assert "has changed since" in app.warning[0].value and not app.dataframe and button(app, "Rebuild")


@pytest.mark.parametrize("address, built, expect", [
    ("localhost", True, "real"), ("127.0.0.1", True, "real"), (None, True, "hidden"), ("0.0.0.0", True, "hidden"),
    ("localhost", False, "nothing"), (None, False, "nothing")])
def test_the_app_only_shows_it_on_this_mac(board, league, tmp_path, monkeypatch, address, built, expect) -> None:
    from ui import live_board
    monkeypatch.setattr(live, "LIVE_DIR", tmp_path)
    monkeypatch.setattr(live_board.st, "get_option", lambda name: address)
    if built:
        shutil.copytree(league[0], tmp_path / "current")
        (tmp_path / "current" / "board.json").write_text(json.dumps(board))
        (tmp_path / "status.json").write_text("{}")
    app = AppTest.from_file(str(PROJECT_ROOT / "ui" / "app.py"), default_timeout=60).run()

    def real() -> bool:
        return "Find real D1 players" in words(app) or "Player 1" in words(app) or any("Get the latest" in b.label for b in app.button)

    assert not app.exception and any("hidden" in i.value for i in app.info) == (expect == "hidden")
    assert any(b.key == "view" for b in app.button_group) == real() == (expect == "real")
    if expect == "real":  # the demo is one click away, and turning the control off still means real players
        app.segmented_control(key="view").set_value(None).run()
        assert not app.exception and real()
        app.segmented_control(key="view").set_value("Made-up demo").run()
        assert not app.exception and not real()
    assert "Find the players attention missed" in words(app)
