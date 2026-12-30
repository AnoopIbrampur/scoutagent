"""Moves up, pre-move scores, and minutes after the move, on a made-up league with planted cases."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scout import transfers
from scout.sportsdataverse import ProtectedSeasonError, season_pool, team_percentiles
from scout.transfers import add_scores, build_moves, find_moves, first_seasons, load_listings, strength_groups
from tests.league import BOX_STATS, GAMES, NON_D1, League

SEASONS = range(2018, 2024)


def planted() -> League:
    """Each player is one case. Team 1 is the weakest and 8 the strongest."""
    lg = League(SEASONS)
    lg.play(101, 2018, 2, label="ATH"), lg.play(101, 2019, 6)             # an ordinary move up,
    lg.bio[101]["position_abbreviation"] = "G"                            # with a position only in the bio file
    lg.play(102, 2018, 2), lg.play(102, 2020, 7)                          # sat out a year, listed nowhere
    lg.play(103, 2020, 3), lg.play(103, 2021, 8, minutes=None)            # joined and never played
    lg.play(104, 2021, 3), lg.play(104, 2022, 7, minutes=None, games=range(2))  # listed only in games with no box score
    lg.no_box |= {(2022, 7, 0), (2022, 7, 1)}
    lg.play(105, 2018, 3), lg.play(105, 2019, 8, minutes=None), lg.play(105, 2020, 8, minutes=20)  # sat out while listed
    lg.play(106, 2018, 3), lg.play(106, 2019, 8, minutes=None)            # sat out while listed, then gone
    lg.play(107, 2018, 3), lg.play(107, 2020, 8, minutes=None)            # away a year, then never played
    lg.play(108, 2018, 1), lg.play(108, 2018, 8, minutes=None, games=range(1)), lg.play(108, 2019, 5)  # stray listing before
    lg.play(109, 2018, 1), lg.play(109, 2019, 1, minutes=None, games=range(1)), lg.play(109, 2019, 5)  # stray listing after
    lg.play(110, 2018, 1), lg.play(110, 2019, 5, games=range(5)), lg.play(110, 2019, 6, games=range(5, 10))  # really two teams
    lg.play(111, 2018, 1), lg.play(111, 2019, 1), lg.play(111, 2019, 8, minutes=None, games=range(1))  # stayed, with a stray listing
    lg.play(112, 2018, 3), lg.play(112, 2019, 4)                          # up, but only 12.5 points
    lg.play(113, 2018, 6), lg.play(113, 2019, 2)                          # moved down
    lg.play(114, 2018, 1), lg.play(114, 2021, 8)                          # gone three seasons
    lg.play(115, 2018, 1, minutes=19), lg.play(115, 2019, 8)              # 190 minutes: too few
    lg.play(116, 2018, 1), lg.play(116, 2019, NON_D1), lg.play(116, 2020, 8)  # somewhere else in between
    lg.play(117, 2018, 1), lg.play(117, 2019, 8, games=range(2))          # few games, but on no other team: kept
    lg.play(118, 2018, 3), lg.play(118, 2019, 8, minutes=None)            # sat out while listed, then left,
    lg.play(118, 2020, 8, minutes=None, games=range(1)), lg.play(118, 2020, 5)  # with a stray listing at the old school
    return lg


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    return planted().connect(tmp_path_factory.mktemp("league"))


@pytest.fixture(scope="module")
def moves(con):
    return build_moves(con)[0].set_index("athlete_id", drop=False)


@pytest.fixture(scope="module")
def after(con, moves):
    return first_seasons(con, moves)


# --------------------------------------------------------------------------- who moved up
def test_finds_exactly_the_planted_moves(moves) -> None:
    assert sorted(moves.index) == [101, 102, 103, 104, 105, 106, 107, 108, 109, 117, 118]
    assert moves["player_id"].is_unique


def test_a_player_who_sat_out_a_year_is_found(moves) -> None:
    m = moves.loc[102]
    assert (m["season"], m["arrival"], m["gap"], m["team_id"], m["to_team"]) == (2018, 2020, 2, 2, 7)


def test_two_teams_in_one_season(con, moves) -> None:
    assert (moves.loc[108, "team_id"], moves.loc[108, "to_team"]) == (1, 5)  # one stray game before the move
    assert (moves.loc[109, "team_id"], moves.loc[109, "to_team"]) == (1, 5)  # one stray game after it
    assert 110 not in moves.index  # really on two teams
    assert 111 not in moves.index  # never left
    old, funnel = find_moves(load_listings(con), team_percentiles(con))  # Phase 0: no stray rule
    assert not {108, 109} & set(old[old["up"]]["athlete_id"]) and funnel["  set aside: listed for two teams in one season"] == 2


def test_table_has_no_outcomes(con, moves) -> None:
    cols = set(add_scores(con, moves.reset_index(drop=True)).columns)
    assert cols == set(transfers.MOVE_COLUMNS) | {"position", "conference_strength", "translation_score"}


def test_strength_groups_are_thirds_within_a_season_and_keep_teammates_together() -> None:
    m = pd.DataFrame({"arrival": [2020] * 9 + [2021] * 3, "to_pct": [30, 40, 50, 60, 60, 60, 60, 80, 90, 95, 96, 97]})
    g = strength_groups(m)
    assert g[m["to_pct"] == 60].nunique() == 1
    assert g.tolist()[:3] == [1, 1, 1] and g.tolist()[7:] == [3, 3, 1, 2, 3]


# --------------------------------------------------------------------------- nothing leaks back
def scramble_from(files: dict[str, pd.DataFrame], season: int) -> dict[str, pd.DataFrame]:
    """Change everything from `season` on except who was listed where."""
    rng = np.random.default_rng(1)
    out = {k: v.copy() for k, v in files.items()}
    box = out["box"]
    late = box["season"] >= season
    for c in ["minutes", *BOX_STATS]:
        box[c] = box[c].astype(float)
        box.loc[late, c] = rng.integers(1, 40, late.sum()).astype(float)
    box.loc[late, "athlete_position_abbreviation"] = rng.choice(["G", "F", "C"], late.sum())
    for table, cols in {"core": ["position_abbreviation", "height"], "rating": ["adj_em"], "grp": ["conference_id"]}.items():
        rows = out[table]["season"] >= season
        for c in cols:
            out[table].loc[rows, c] = rng.permutation(out[table].loc[rows, c].to_numpy())
    return out


def before_move(con, arrival: int) -> pd.DataFrame:
    """The full table with scores, for one arrival season."""
    m = add_scores(con, build_moves(con)[0])
    return m[m["arrival"] == arrival].reset_index(drop=True)


@pytest.mark.parametrize("arrival", [2019, 2020, 2021, 2022])
def test_nothing_from_after_the_move_reaches_the_inputs(tmp_path, arrival) -> None:
    lg = planted()
    files = lg.files()
    before, after = lg.connect(tmp_path / "real", files), lg.connect(tmp_path / "changed", scramble_from(files, arrival))
    real = before_move(before, arrival)
    assert len(real) and real["translation_score"].notna().all()
    pd.testing.assert_frame_equal(real, before_move(after, arrival))
    # Every stat, position and height of everyone he was compared with, not only his own score.
    pd.testing.assert_frame_equal(season_pool(before, arrival - 1), season_pool(after, arrival - 1))


def test_the_leak_check_notices_a_leak(tmp_path, monkeypatch) -> None:
    """Same comparison with ratings taken a season late: it has to fail, or the test above proves nothing."""
    late = lambda con: team_percentiles(con).assign(season=lambda r: r["season"] - 1)  # noqa: E731
    monkeypatch.setattr(transfers, "team_percentiles", late)
    lg = planted()
    files = lg.files()
    real = before_move(lg.connect(tmp_path / "real", files), 2019)
    changed = before_move(lg.connect(tmp_path / "changed", scramble_from(files, 2019)), 2019)
    assert not real.equals(changed)


# --------------------------------------------------------------------------- minutes after the move
def test_minutes_share_counts_the_whole_team_season(after) -> None:
    m = after.loc[101]
    assert (m["status"], m["outcome_season"]) == ("played", 2019)
    assert m["minutes_share"] == pytest.approx(25 / 40) and m["minutes_pg"] == 25
    assert after.loc[117, "minutes_share"] == pytest.approx(2 * 25 / (40 * GAMES))


def test_joined_and_never_played_is_kept_as_zero(after) -> None:
    assert (after.loc[103, "status"], after.loc[103, "minutes_share"], after.loc[103, "minutes_pg"]) == ("never played", 0, 0)


def test_listed_only_without_a_box_score_is_unknown_and_counted(after) -> None:
    assert after.loc[104, "status"] == "no box score" and np.isnan(after.loc[104, "minutes_share"])
    assert after["status"].value_counts().to_dict() == {
        "played": 6, "never played": 2, "no box score": 1, "sat out, then left": 2}


def test_games_without_a_box_score_do_not_count_against_anyone(tmp_path) -> None:
    lg = planted()
    lg.no_box |= {(2019, 6, g) for g in range(4)}
    con = lg.connect(tmp_path)
    m = first_seasons(con, build_moves(con)[0]).set_index("athlete_id").loc[101]
    assert m["minutes_share"] == pytest.approx(25 / 40)


def test_a_sit_out_season_is_skipped_for_arrivals_through_2020(after) -> None:
    m = after.loc[105]
    assert (m["status"], m["sat_out"], m["outcome_season"]) == ("played", True, 2020)
    assert m["minutes_share"] == pytest.approx(20 / 40)
    for left in (106, 118):
        assert after.loc[left, "status"] == "sat out, then left" and np.isnan(after.loc[left, "minutes_share"])
    # He had already been away a year, so an empty season is a real zero.
    assert (after.loc[107, "status"], after.loc[107, "sat_out"], after.loc[107, "minutes_share"]) == ("never played", False, 0)


def test_sit_out_rule_can_be_switched_off(con, moves) -> None:
    off = first_seasons(con, moves, sit_out_rule=False)
    assert (off.loc[[105, 106, 118], "status"] == "never played").all() and (off.loc[[105, 106, 118], "minutes_share"] == 0).all()
    assert not off["sat_out"].any()


def test_the_locked_season_stays_closed(tmp_path) -> None:
    lg = League(range(2023, 2027))
    for i, arrival in enumerate((2024, 2025, 2026)):
        lg.play(201 + i, arrival - 1, 2), lg.play(201 + i, arrival, 7)
    con = lg.connect(tmp_path)
    moves = build_moves(con)[0]
    assert sorted(moves["arrival"]) == [2024, 2025, 2026] and load_listings(con).query("season == 2026")["minutes"].isna().all()
    for locked in (moves, moves[moves["arrival"] == 2025], moves[moves["arrival"] == 2026]):
        with pytest.raises(ProtectedSeasonError, match="locked"):
            first_seasons(con, locked)
    assert first_seasons(con, moves[moves["arrival"] == 2024])["minutes_share"].tolist() == [pytest.approx(25 / 40)]
    assert first_seasons(con, moves, open_locked=True)["minutes_share"].notna().all()
