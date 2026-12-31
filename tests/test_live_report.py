"""The shot tables and the written report, on a made-up 2027 season. No network, no real names."""

from __future__ import annotations

import re
import shutil

import pandas as pd
import pytest

from scout import live, live_page, live_report


@pytest.fixture(scope="module")
def made_up(league, board, tmp_path_factory) -> live_page.Board:
    folder = tmp_path_factory.mktemp("report") / "live"
    shutil.copytree(league[0], folder / "current")
    live.write_json(folder / "current" / "board.json", board)
    return live_page.Board(folder, 1, {k: v for k, v in board.items() if k != "players"}, pd.DataFrame(board["players"]))


def page(b: live_page.Board, player_id: str) -> dict:
    return live_report.player_page(b, b.folder, player_id)


def said(report: dict) -> str:
    return " ".join(x if isinstance(x, str) else " ".join(x) for _, parts in report["sections"] for x in parts)


def test_the_shots_add_up_to_his_box_scores(made_up, league) -> None:
    box = pd.DataFrame(league[1].box)
    for athlete, team in ((1000, 1), (3004, 3), (8007, 8), (5, 2)):
        mine = box[(box["athlete_id"] == athlete) & (box["minutes"] > 0)]
        rows = {r[0]: [int(n) for n in r[2].split(" of ")] for r in page(made_up, f"{athlete}-2027-{team}")["shots"]["from"]["rows"]}
        assert sum(m for m, _ in rows.values()) == mine["field_goals_made"].sum() and sum(n for _, n in rows.values()) == mine["field_goals_attempted"].sum()
        assert rows["Corner threes"][0] + rows["Other threes"][0] == mine["three_point_field_goals_made"].sum()


def test_every_shot_lands_in_the_right_place(tmp_path, league) -> None:
    shutil.copytree(league[0], tmp_path / "f")
    game = int(pd.DataFrame(league[1].box).query("athlete_id == 1000")["game_id"].iloc[0])
    spots = [("LayUpShot", 2, 25, 3), ("JumpShot", 2, 25, 9), ("JumpShot", 2, 25, 11), ("JumpShot", 2, 10, 2), ("JumpShot", 3, 2, 5), ("JumpShot", 3, 25, 23), ("MadeFreeThrow", 1, 25, 19)]
    t = pd.DataFrame([{"game_id": game, "team_id": 1, "athlete_id_1": 1000, "type_text": k, "score_value": v, "scoring_play": True, "athlete_id_2": None,
                       "coordinate_x_raw": float(x), "coordinate_y_raw": float(y)} for k, v, x, y in spots]).astype({"athlete_id_2": "Int64"})
    late = t.head(1).assign(game_id=1)  # a game the box scores don't have yet
    _write(pd.concat([t, late]), tmp_path / "f" / live.FILES["shots"][1])
    assert live_report.count_shots(tmp_path / "f").set_index("zone")["tries"].to_dict() == {"rim": 1, "short": 1, "long": 2, "corner": 1, "arc": 1}


def _write(t: pd.DataFrame, path) -> None:
    con = live.duckdb.connect()
    con.register("t", t)
    con.execute(f"copy t to '{path}' (format parquet)")


def test_everyone_gets_a_report_that_checks_out(made_up) -> None:
    for player_id in made_up.players["player_id"]:
        report = page(made_up, player_id)["report"]
        assert report["none"] is None and not re.search(r"\bnan\b|\bNone\b|–|  ", said(report)), player_id
        assert not re.search(r"\b(sign him|watch him|pass on|draft|portal|must|elite)\b", said(report), re.IGNORECASE)


def test_a_wrong_number_stops_the_report(made_up, monkeypatch) -> None:
    write = live_report.write
    monkeypatch.setattr(live_report, "write", lambda p, facts: write(p, facts) + [["Extra", ["He averages 87.3 points."]]])
    assert "doesn't match" in page(made_up, "1000-2027-1")["report"]["none"]


def test_a_small_sample_is_not_compared(made_up) -> None:
    report = page(made_up, "1-2027-3")["report"]
    assert "better than" not in said(report).replace("better than average", "") and "starts at 200" in said(report)


def test_it_works_before_the_shots_are_downloaded(made_up, tmp_path) -> None:
    shutil.copytree(made_up.folder, tmp_path / "live")
    (tmp_path / "live" / "current" / live.FILES["shots"][1]).unlink()
    b = live_page.Board(tmp_path / "live", 1, made_up.about, made_up.players)
    got = page(b, "1000-2027-1")
    assert "Get the latest games" in got["shots"]["none"] and got["report"]["none"] is None and "How he scores" not in [t for t, _ in got["report"]["sections"]]


def test_an_older_board_without_shots_can_still_be_rebuilt(made_up, tmp_path, monkeypatch) -> None:
    folder = tmp_path / "live"
    shutil.copytree(made_up.folder, folder)
    (folder / "current" / live.FILES["shots"][1]).unlink()
    live.write_json(folder / "current" / "board.json", live.build_board(folder / "current"))
    monkeypatch.setattr(live, "require_frozen_check", lambda: None)
    assert "Rebuilt" in live.refresh(live.build_board, folder, rebuild=True)


def test_too_few_shots_get_no_shares(made_up) -> None:
    p, (mine, group) = made_up.player("1000-2027-1"), live_report.shots_of(made_up, made_up.player("1000-2027-1"))
    few = mine.head(1).assign(tries=live_report.ENOUGH - 1, made=2, passed=1), group
    assert "shares" not in live_report.report_facts(made_up, p, few)
    assert {r[1] for r in live_report.shot_page(p, few)["from"]["rows"]} == {"–"}


def test_no_team_is_stronger_than_everyone() -> None:
    assert [live_page.short_of_all(v) for v in (0, 0.2, 50, 99.7, 100)] == ["1%", "1%", "50%", "99%", "99%"]
