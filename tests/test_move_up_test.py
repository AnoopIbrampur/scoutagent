"""The real-player test itself, checked on made-up players: measures, refit, tie rules, and the locked run."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from scout import move_up_test as mt
from scout.config import BOX_SCORE_WEIGHTS, POSITION_WEIGHTS, SCORING_CONFIG
from scout.scoring import level_multiplier, score_players
from scout.transfers import build_moves, first_seasons
from scripts import develop_score, freeze_live_check, locked_test
from tests.league import League


def table(x, y, cell, **more) -> pd.DataFrame:
    """A minimal test table."""
    return pd.DataFrame({"x": x, "minutes_share": y, "cell": cell, "athlete_id": range(len(x)), **more}, dtype=float)


# --------------------------------------------------------------------------- the measures
def test_main_measure_matches_a_hand_worked_case_with_ties() -> None:
    # Group 1 is in perfect order. Group 2 has two players tied at 0 minutes: ranks 1.5, 1.5, 3 against 1, 2, 3 give 0.866.
    t = table([1, 2, 3, 4, 1, 2, 3], [0.1, 0.2, 0.3, 0.4, 0, 0, 0.5], [1, 1, 1, 1, 2, 2, 2])
    assert mt.measure(t["x"], t) == pytest.approx((4 * 1 + 3 * 0.8660254) / 7)


def test_groups_stop_a_score_from_winning_on_team_strength_alone() -> None:
    t = table([1, 2, 3, 11, 12, 13], [0.3, 0.2, 0.1, 0.9, 0.8, 0.7], [1, 1, 1, 2, 2, 2])
    assert t["x"].corr(t["minutes_share"]) > 0.7 and mt.measure(t["x"], t) == pytest.approx(-1)


def test_second_question_removes_what_minutes_already_explain() -> None:
    rng = np.random.default_rng(0)
    z, own = rng.normal(size=400), rng.normal(size=400)
    t = table(z + 0.01 * rng.normal(size=400), z + rng.normal(size=400), np.repeat([1, 2], 200), z=z, own=own)
    t["with_own"] = z + own
    t["minutes_share"] += own
    assert mt.measure(t["x"], t) > 0.4 and abs(mt.measure(t["x"], t, given="z")) < 0.12
    assert mt.measure(t["with_own"], t, given="z") > 0.5
    # The formula equals correlating what is left after a straight-line fit on the ranks.
    g = t[t["cell"] == 1].rank()
    left = [g[c] - np.polyval(np.polyfit(g["z"], g[c], 1), g["z"]) for c in ("with_own", "minutes_share")]
    assert mt.measure(t.loc[g.index, "with_own"], t.loc[g.index], given="z") == pytest.approx(np.corrcoef(*left)[0, 1])


def test_fast_bootstrap_equals_really_duplicating_players() -> None:
    rng = np.random.default_rng(1)
    t = table(rng.integers(0, 8, 60), rng.integers(0, 6, 60) / 10, np.repeat([1, 2, 3], 20))
    t["athlete_id"] = np.r_[np.arange(50), np.arange(10)]  # ten players moved up twice
    counts = mt.bootstrap_counts(t["athlete_id"], reps=5)
    assert (counts[:, :10] == counts[:, 50:]).all()  # both moves are drawn together
    assert (mt.bootstrap_counts(t["athlete_id"], reps=5) == counts).all()
    for r in range(5):
        real = t.loc[t.index.repeat(counts[r].astype(int))]
        by_hand = sum(len(g) * g["x"].rank().corr(g["minutes_share"].rank()) for _, g in real.groupby("cell")) / len(real)
        assert mt.measure_reps(t["x"], t, counts)[r] == pytest.approx(by_hand)
        top = real[real.groupby("cell")["x"].rank(pct=True) > 0.75]
        assert mt.top_quarter_reps(t["x"], t, counts)[r] == pytest.approx((top["minutes_share"] >= 0.375).mean())


def test_a_group_with_everyone_tied_is_skipped() -> None:
    t = table([1, 2, 3, 1, 2, 3], [0.1, 0.2, 0.3, 0, 0, 0], [1, 1, 1, 2, 2, 2])
    assert mt.measure(t["x"], t) == 1 and np.isfinite(mt.measure_reps(t["x"], t, np.ones((2, 6)) * [[1], [2]])).all()


def test_a_score_is_never_compared_on_different_players() -> None:
    t = table([1, 2, 3, 4], [0.1, np.nan, 0.3, 0.4], [1] * 4, status=np.nan, shipped=[1, 2, 3, np.nan], no_conference=1.0,
              pre_minutes_share=1.0, points_pg=1.0, box_bpm=1.0).astype({"status": object})
    t["status"] = ["played", "no box score", "played", "played"]
    kept, left_out = mt.keep_known(t)
    assert list(kept.index) == [0, 2] and left_out == {"no box score": 1, "no position or baseline": 1}


# --------------------------------------------------------------------------- the refit
def made_up_scored(n: int, seed: int) -> pd.DataFrame:
    """Random percentiles in the shape score_moves returns."""
    rng = np.random.default_rng(seed)
    d = pd.DataFrame({"position": rng.choice(list(BOX_SCORE_WEIGHTS), n), "season_minutes": rng.integers(200, 1100, n)})
    for _, stat in mt.STATS:
        d[f"pct_{stat}"] = rng.uniform(0, 100, n)
    return d


PLANTED = {pos: dict(zip(box, np.array([0.5, 0, 0.3, 0, 0.2, 0, 0, 0][:len(box)])))
           for pos, box in BOX_SCORE_WEIGHTS.items()}


def flat(weights) -> np.ndarray:
    return np.array([weights[p][s] for p, s in mt.STATS])


def test_the_fit_recovers_planted_weights_and_a_huge_penalty_returns_the_shipped_ones() -> None:
    d, cells = made_up_scored(4000, 0), pd.Series(np.arange(4000) % 6)
    X = mt.design(d)
    y = pd.Series(0.7 * X @ flat(PLANTED) + np.random.default_rng(1).normal(0, 3, 4000) + 10 * cells)
    free, held = mt.fit_weights(X, y, cells, 0), mt.fit_weights(X, y, cells, 1e9)
    assert np.abs(flat(free) - flat(PLANTED)).max() < 0.02
    assert np.abs(flat(held) - flat(BOX_SCORE_WEIGHTS)).max() < 1e-4
    for w in (free, held, mt.fit_weights(X, y, cells, 800)):
        assert flat(w).min() >= 0 and all(sum(box.values()) == pytest.approx(1) for box in w.values())


def test_the_fit_is_the_best_answer_nearby() -> None:
    """No allowed small change to the weights or the scale lowers the plan's formula, on noisy data."""
    d, cells = made_up_scored(300, 2), pd.Series(np.arange(300) % 3)
    X, k, w0 = mt.design(d), 50, flat(BOX_SCORE_WEIGHTS)
    y = pd.Series(np.random.default_rng(3).uniform(0, 100, 300) + 0.3 * X @ flat(PLANTED))
    center = lambda v: v - pd.Series(v).groupby(cells).transform("mean").to_numpy()  # noqa: E731

    def cost(w, b):
        return ((center(y.to_numpy()) - b * center(X @ w)) ** 2).sum() + mt.PCT_VARIANCE * k * ((b * w - b * w0) ** 2).sum()

    w = flat(mt.fit_weights(X, y, cells, k))
    s = center(X @ w)
    b = (center(y.to_numpy()) @ s) / (s @ s + mt.PCT_VARIANCE * k * ((w - w0) ** 2).sum())
    best, pos = cost(w, b), [p for p, _ in mt.STATS]
    for i in range(len(w)):
        for j in range(len(w)):
            if i != j and pos[i] == pos[j] and w[i] > 1e-6:
                moved, step = w.copy(), min(1e-3, w[i])
                moved[i], moved[j] = w[i] - step, w[j] + step
                assert cost(moved, b) >= best - 1e-6
    assert min(cost(w, b * 1.01), cost(w, b * 0.99)) >= best


def test_tie_rules_for_the_settings() -> None:
    def grid(*rows):
        return pd.DataFrame(rows, columns=["slope", "k", "measure"])
    assert mt.pick(grid((0.0, 0, 0.30), (0.3, 50, 0.296), (0.3, 200, 0.29))) == (0.3, 50)     # within 0.005: larger k
    assert mt.pick(grid((0.0, 50, 0.30), (0.45, 50, 0.299), (0.15, 50, 0.298))) == (0.15, 50)  # equally near: smaller slope
    assert mt.pick(grid((0.0, 0, 0.30), (0.3, 3200, 0.29))) == (0.0, 0)                        # not a tie


def test_scores_for_a_year_do_not_use_that_year_or_later() -> None:
    d = made_up_scored(900, 4)
    rng = np.random.default_rng(5)
    arrival = np.repeat(np.arange(2016, 2025), 100)
    t = pd.DataFrame({"arrival": arrival, "cell": arrival * 10 + rng.integers(1, 4, 900), "minutes_share": rng.uniform(0, 1, 900)})
    before = mt.rolling_scores({0.3: d}, t, 0.3, 50)
    changed = t.assign(minutes_share=np.where(t["arrival"] >= 2022, rng.permutation(t["minutes_share"]), t["minutes_share"]))
    after = mt.rolling_scores({0.3: d}, changed, 0.3, 50)
    early, late = t["arrival"].between(2020, 2022), t["arrival"] > 2022
    pd.testing.assert_series_equal(before[early], after[early])
    assert not before[late].equals(after[late]) and before[t["arrival"] < 2020].isna().all()


# --------------------------------------------------------------------------- the real scoring path
@pytest.fixture(scope="module")
def league(tmp_path_factory):
    lg = League(range(2015, 2027), seed=3)
    lg.add_movers(range(2016, 2027))
    folder = tmp_path_factory.mktemp("league")
    return folder, lg.connect(folder)


def test_design_and_settings_reproduce_the_shipped_score(league) -> None:
    _, con = league
    moves = build_moves(con)[0].query("arrival == 2020").reset_index(drop=True)
    pools = mt.load_pools(con, [2019])
    scored = mt.score_moves(pools, moves)
    plain = score_players(pools[2019]).set_index("player_id")["translation_score"]
    assert np.allclose(scored["translation_score"], plain.loc[moves["player_id"]])
    assert np.allclose(mt.design(scored) @ flat(BOX_SCORE_WEIGHTS), scored["translation_score"])
    other = mt.score_moves(pools, moves, PLANTED, slope=0.6)
    assert np.allclose(mt.design(other) @ flat(PLANTED), other["translation_score"])
    assert not np.allclose(other["translation_score"], scored["translation_score"])
    assert SCORING_CONFIG["conference_slope"] == 0.30 and SCORING_CONFIG["conference_base"] == 0.85
    assert np.allclose([POSITION_WEIGHTS[p][s] / 0.68 for p, s in mt.STATS], flat(BOX_SCORE_WEIGHTS))  # all put back


@pytest.mark.parametrize("slope", mt.SLOPES)
def test_an_average_conference_counts_as_one_at_every_slope(slope) -> None:
    with mt.scoring_settings(slope=slope):
        assert level_multiplier("D1", 0.5) == pytest.approx(1.0)
        assert level_multiplier("D1", 1.0) - level_multiplier("D1", 0.0) == pytest.approx(slope)


def test_the_whole_run_from_development_to_the_locked_test(league, tmp_path, monkeypatch, capsys) -> None:
    folder, con = league
    for name in ("FREEZE", "SCORES", "SCORES_HASH", "RESULT", "OUTCOMES"):
        monkeypatch.setattr(locked_test, name, tmp_path / name.lower())
    monkeypatch.setattr(develop_score, "FREEZE", tmp_path / "freeze")
    opened = []

    def fake_connect(seasons=range(2015, 2027)):
        opened.append(max(seasons))
        lg_seasons = [s for s in seasons if s >= 2015]
        from scout.sportsdataverse import connect
        return connect(folder, lg_seasons)

    for module in (develop_score, locked_test):
        monkeypatch.setattr(module, "connect", fake_connect)
    monkeypatch.setattr(develop_score, "changed_data", lambda: [])
    monkeypatch.setattr(locked_test, "changed_data", lambda: [])

    def run(module, *args):
        monkeypatch.setattr("sys.argv", ["x", *args])
        module.main()
        return capsys.readouterr().out

    run(develop_score)
    assert opened == [2024] and not (tmp_path / "freeze").exists()  # development never opens a locked file
    text = run(develop_score, "--freeze")
    assert "BASELINE TO BEAT" in text and "Player" not in text
    frozen = json.loads((tmp_path / "freeze").read_text())

    with pytest.raises((SystemExit, FileNotFoundError)):
        run(locked_test, "--open-locked")  # scores must be saved first
    run(locked_test, "--save-scores")
    saved = (tmp_path / "scores").read_text()
    assert not {"minutes_share", "status", "outcome_season", "name"} & set(saved.splitlines()[0].split(","))

    (tmp_path / "scores").write_text(saved + "\n")
    with pytest.raises(SystemExit, match="committed hash"):
        run(locked_test, "--open-locked")
    (tmp_path / "scores").write_text(saved)

    for broken in ({**frozen, "hashes": {**frozen["hashes"], "scout/scoring.py": "x"}},
                   {**frozen, "hashes": {k: h for k, h in frozen["hashes"].items() if k != "scout/scoring.py"}},
                   {**frozen, "baseline": "no_conference"}, {**frozen, "slope": 0.45}, {**frozen, "k": 999},
                   {**frozen, "weights": {**frozen["weights"], "C": frozen["weights"]["C"] | {"ts_pct": 0.9}}}):
        (tmp_path / "freeze").write_text(json.dumps(broken))
        with pytest.raises(SystemExit, match="Not the frozen version"):
            run(locked_test, "--open-locked")
    (tmp_path / "freeze").write_text(json.dumps(frozen))

    monkeypatch.setattr(locked_test, "report", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        run(locked_test, "--open-locked")
    monkeypatch.setattr(locked_test, "report", mt.report)
    with pytest.raises(SystemExit, match="already been opened"):
        run(locked_test, "--open-locked")  # a crash after opening the outcomes still counts as the one run
    (tmp_path / "outcomes").unlink()

    text = run(locked_test, "--open-locked")
    assert "RESULT: the refitted score" in text and "Player" not in text
    result = json.loads((tmp_path / "result").read_text())
    assert result["arrivals"] == 48 and ("beat" in result["verdict"])
    (tmp_path / "outcomes").unlink()
    with pytest.raises(SystemExit, match="already been opened"):
        run(locked_test, "--open-locked")


def test_the_verdict_needs_the_whole_interval_above_zero() -> None:
    def words(low):
        return locked_test.verdict(pd.DataFrame({"score": ["refitted"], "edge": [0.05], "edge_low": [low], "edge_high": [0.1]}), "points_pg")
    assert words(0.001).startswith("beat points per game") and words(-0.001).startswith("did not beat points per game")
    assert words(0.0).startswith("did not beat")


def test_live_check_scores_everyone_once_and_matches_the_test_code(league, tmp_path, monkeypatch) -> None:
    folder, con = league
    frozen = {"weights": PLANTED, "slope": 0.45, "baseline": "points_pg", "choices_sha256": "x"}
    for name in ("FREEZE", "RESULT", "SCORES", "RECORD"):
        monkeypatch.setattr(freeze_live_check, name, tmp_path / name.lower())
    monkeypatch.setattr(freeze_live_check, "connect", lambda: con)
    (tmp_path / "freeze").write_text(json.dumps(frozen))
    with pytest.raises(SystemExit, match="locked test first"):
        freeze_live_check.main()
    (tmp_path / "result").write_text("{}")
    freeze_live_check.main()
    saved = pd.read_csv(tmp_path / "scores")
    assert saved["player_id"].is_unique and saved["player_id"].str.contains("-2026-").all() and "name" not in saved
    assert saved.notna().all().all() and len(saved) > 60
    with pytest.raises(SystemExit, match="already frozen"):
        freeze_live_check.main()

    # Same numbers as the code used in the test, on a season that code may open.
    monkeypatch.setattr(freeze_live_check, "LOCKED_SEASON", 2024)
    live = freeze_live_check.live_scores(con, frozen).set_index("player_id")
    pools = mt.load_pools(con, [2024])
    p = pools[2024].set_index("player_id")
    assert np.allclose(live["refitted"], mt.score_moves(pools, pools[2024], PLANTED, 0.45)["translation_score"])
    assert all(np.allclose(live[c], p[c]) for c in ("pre_minutes_share", "points_pg", "box_bpm", "pre_minutes"))
