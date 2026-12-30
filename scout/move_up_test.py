"""Does the score rank who earns minutes after moving up? The rules are in docs/REAL_TEST_PLAN.md.

One set of functions does development (2016 to 2024) and the locked run (2025 and 2026), so the
code that gets frozen is the code that was tried out.

  load_pools        every D1 player with 200+ minutes, per pre-move season, plus the baselines
  score_moves       the score for each mover, through the real scoring code, for any weights and slope
  choose_settings   picks the penalty and conference slope by scoring later years from earlier ones
  fit_weights       the refit: least squares, weights >= 0 that add to 1, pulled toward the shipped ones
  measure           the main measure: rank correlation inside each group, averaged by group size
  bootstrap_counts  resamples players (or teams), using the same draws for every score
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator, Sequence

import duckdb
import numpy as np
import pandas as pd

from scout.config import BOX_SCORE_SHARE, BOX_SCORE_WEIGHTS, POSITION_WEIGHTS, SCORING_CONFIG, SYNERGY_WEIGHTS
from scout.scoring import score_players
from scout.sportsdataverse import season_pool
from scout.transfers import strength_groups

Weights = dict[str, dict[str, float]]

DEVELOP = range(2016, 2025)
LOCKED = range(2025, 2027)
CHECK_YEARS = range(2020, 2025)  # each is scored by weights fitted on the years before it
PENALTIES = [0, 50, 200, 800, 3200]
SLOPES = [0.0, 0.15, 0.30, 0.45, 0.60]
SHIPPED_SLOPE = 0.30
TIE = 0.005                      # settings this close to the best count as tied
PCT_VARIANCE = 100**2 / 12       # of an evenly spread 0-100 percentile
ROTATION_SHARE = 15 / 40
REPS, SEED = 2000, 20261230
BASELINES = {"pre_minutes_share": "pre-move minutes share", "points_pg": "points per game",
             "box_bpm": "box_bpm", "no_conference": "shipped score, no conference adjustment"}
SWAP = {"PG": "SG", "SG": "PG", "SF": "PF", "PF": "SF", "C": "C"}


# --------------------------------------------------------------------------- scores, all from before the move
def load_pools(con: duckdb.DuckDBPyConnection, seasons: Sequence[int]) -> dict[int, pd.DataFrame]:
    """season -> its comparison pool, with pre_minutes_share and box_bpm added."""
    out = {}
    for s in sorted(set(int(x) for x in seasons)):
        pool = season_pool(con, s)
        games = con.execute("""select team_id, count(*) as n from
                               (select team_id, game_id from box where season = ? group by 1, 2 having max(minutes) > 0)
                               group by 1""", [s]).df().set_index("team_id")["n"]
        bpm = con.execute("""select player_id::bigint as athlete_id, team_id::int as team_id, box_bpm
                             from value where season = ? order by 1, 2""", [s]).df()
        pool["pre_minutes"] = pool["games"] * pool["minutes_pg"]
        pool["pre_minutes_share"] = pool["pre_minutes"] / (40 * pool["team_id"].map(games))
        out[s] = pool.merge(bpm, on=["athlete_id", "team_id"], how="left", validate="one_to_one")
    return out


@contextmanager
def scoring_settings(weights: Weights | None = None, slope: float = SHIPPED_SLOPE) -> Iterator[None]:
    """Temporarily change the box-score weights and conference slope the scoring code uses."""
    saved_config = {k: SCORING_CONFIG[k] for k in ("conference_base", "conference_slope")}
    saved_weights = dict(POSITION_WEIGHTS)
    SCORING_CONFIG.update(conference_base=1 - slope / 2, conference_slope=slope)
    for pos, box in (weights or {}).items():
        POSITION_WEIGHTS[pos] = {stat: w * BOX_SCORE_SHARE for stat, w in box.items()} | SYNERGY_WEIGHTS
    try:
        yield
    finally:
        SCORING_CONFIG.update(saved_config)
        POSITION_WEIGHTS.update(saved_weights)


def score_moves(pools: dict[int, pd.DataFrame], moves: pd.DataFrame, weights: Weights | None = None,
                slope: float = SHIPPED_SLOPE, swap: bool = False) -> pd.DataFrame:
    """One row per move, same index: the score and everything that went into it. Blank if not in the pool."""
    parts = []
    with scoring_settings(weights, slope):
        for s in sorted(moves["season"].unique()):
            pool = pools[int(s)]
            parts.append(score_players(pool.assign(position=pool["position"].map(SWAP)) if swap else pool))
    scored = pd.concat(parts).set_index("player_id")
    return scored.reindex(moves["player_id"]).set_index(moves.index)


# --------------------------------------------------------------------------- the refit
STATS = [(pos, stat) for pos, box in BOX_SCORE_WEIGHTS.items() for stat in box]


def design(scored: pd.DataFrame) -> np.ndarray:
    """One column per position and stat, so that score = design @ weights, low-minute adjustment included."""
    trust = (scored["season_minutes"] / SCORING_CONFIG["full_trust_minutes"]).clip(upper=1.0)
    prior = (1 - trust) * SCORING_CONFIG["reliability_prior"]
    return np.column_stack([np.where(scored["position"] == pos, trust * scored[f"pct_{stat}"] + prior, 0.0)
                            for pos, stat in STATS])


def group_percentile(values: pd.Series, cells: pd.Series) -> pd.Series:
    """0-100 percentile of each value inside its group; ties share their average rank."""
    g = values.groupby(cells)
    return 100 * (g.rank() - 0.5) / g.transform("count")


def solve(H: np.ndarray, c: np.ndarray, A: np.ndarray, start: np.ndarray) -> np.ndarray:
    """Minimize u'Hu/2 - c'u with u >= 0 and Au = 0, from a feasible start (active-set method)."""
    scale = H.diagonal().mean()  # keeps the sums exact: H can be a billion times larger than A
    H, c = H / scale, c / scale
    u, free = start.copy(), start > 0
    for _ in range(1000):
        f = np.flatnonzero(free)
        kkt = np.block([[H[np.ix_(f, f)], A[:, f].T], [A[:, f], np.zeros((len(A), len(A)))]])
        sol = np.linalg.lstsq(kkt, np.concatenate([c[f], np.zeros(len(A))]), rcond=None)[0]
        target, mult = np.zeros_like(u), sol[len(f):]
        target[f] = sol[:len(f)]
        blocked = f[target[f] < -1e-12]
        if len(blocked):  # walk toward the answer until the first weight reaches 0, and hold it there
            steps = u[blocked] / (u[blocked] - target[blocked])
            u += steps.min() * (target - u)
            stop = blocked[steps.argmin()]
            u[stop], free[stop] = 0.0, False
            continue
        u = target
        gain = H @ u - c + A.T @ mult
        gain[free] = 0
        if gain.min() > -1e-9 * max(1.0, np.abs(c).max()):
            return u
        free[gain.argmin()] = True
    raise RuntimeError("the fit did not settle")


def fit_weights(X: np.ndarray, y: pd.Series, cells: pd.Series, k: float,
                shipped: Weights = BOX_SCORE_WEIGHTS) -> Weights:
    """Weights whose score best matches y (0-100 percentile of minutes share) inside each group."""
    center = lambda v: v - pd.DataFrame(v).groupby(cells.to_numpy()).transform("mean").to_numpy()  # noqa: E731
    Xc, yc = center(X), center(y.to_numpy()[:, None])[:, 0]
    w = np.array([shipped[pos][stat] for pos, stat in STATS])
    member = np.array([[p == pos for p, _ in STATS] for pos in shipped], dtype=float)  # which stats belong to whom
    # u = b * weights, and b is the sum of u for any one position, so |u - b*w|^2 is |M u|^2.
    M = np.eye(len(w)) - np.outer(w, member[0])
    H = Xc.T @ Xc + PCT_VARIANCE * k * M.T @ M
    u = solve(H, Xc.T @ yc, member[1:] - member[0], w)
    b = u @ member[0]
    if b <= 1e-9:
        raise RuntimeError("no weights rank players better than chance on these years")
    out: Weights = {pos: {} for pos in shipped}
    for (pos, stat), v in zip(STATS, u / b):
        out[pos][stat] = float(max(v, 0.0))
    return out


def rolling_scores(scored_by_slope: dict[float, pd.DataFrame], t: pd.DataFrame, slope: float, k: float) -> pd.Series:
    """Score each check year with weights fitted only on the years before it. Blank for earlier years."""
    X = design(scored_by_slope[slope])
    out = pd.Series(np.nan, index=t.index)
    for year in CHECK_YEARS:
        train, test = (t["arrival"] < year).to_numpy(), (t["arrival"] == year).to_numpy()
        if test.any():
            y = group_percentile(t.loc[train, "minutes_share"], t.loc[train, "cell"])
            weights = fit_weights(X[train], y, t.loc[train, "cell"], k)
            out[test] = X[test] @ [weights[pos][stat] for pos, stat in STATS]
    return out


def choose_settings(scored_by_slope: dict[float, pd.DataFrame], t: pd.DataFrame) -> tuple[float, float, pd.DataFrame]:
    """(slope, k, table of every pair). Ties go to the largest k, then the slope nearest today's, then the smaller."""
    check = t["arrival"].isin(CHECK_YEARS)
    rows = []
    for slope in SLOPES:
        for k in PENALTIES:
            s = rolling_scores(scored_by_slope, t, slope, k)
            rows.append({"slope": slope, "k": k, "measure": measure(s[check], t[check])})
    grid = pd.DataFrame(rows)
    return *pick(grid), grid


def pick(grid: pd.DataFrame) -> tuple[float, float]:
    """The tie rule from the plan."""
    tied = grid[grid["measure"] >= grid["measure"].max() - TIE - 1e-12].copy()
    tied["away"] = (tied["slope"] - SHIPPED_SLOPE).abs().round(6)
    best = tied.sort_values(["k", "away", "slope"], ascending=[False, True, True]).iloc[0]
    return float(best["slope"]), float(best["k"])


# --------------------------------------------------------------------------- the measures
def bootstrap_counts(clusters: pd.Series, reps: int = REPS, seed: int = SEED) -> np.ndarray:
    """reps x rows: how many times each row is drawn when whole clusters are resampled."""
    codes, names = pd.factorize(clusters)
    n = len(names)
    return np.random.default_rng(seed).multinomial(n, np.full(n, 1 / n), size=reps)[:, codes].astype(float)


def ranks(values: np.ndarray, counts: np.ndarray) -> np.ndarray:
    """Average ranks (reps x rows) as if each row appeared counts times."""
    distinct, where = np.unique(values, return_inverse=True)
    n_each = counts @ np.eye(len(distinct))[where]
    return (n_each.cumsum(1) - (n_each - 1) / 2)[:, where]


def correlation(a: np.ndarray, b: np.ndarray, counts: np.ndarray) -> np.ndarray:
    """Pearson correlation per rep, each row weighted by its count. Blank if either side is all one value."""
    n = np.maximum(counts.sum(1, keepdims=True), 1)
    a, b = a - (a * counts).sum(1, keepdims=True) / n, b - (b * counts).sum(1, keepdims=True) / n
    spread = np.sqrt((counts * a * a).sum(1) * (counts * b * b).sum(1))
    return np.divide((counts * a * b).sum(1), spread, out=np.full(len(counts), np.nan), where=spread > 1e-9)


def measure_reps(score: pd.Series, t: pd.DataFrame, counts: np.ndarray, given: str | None = None,
                 outcome: str = "minutes_share") -> np.ndarray:
    """The main measure for every resample. given: a column whose ranks are first removed from both sides.

    A group with nothing to rank (everyone tied) is skipped. That only happens in tiny made-up groups.
    """
    x, y = score.to_numpy(float), t[outcome].to_numpy(float)
    total, weight = np.zeros(len(counts)), np.zeros(len(counts))
    for rows in t.reset_index(drop=True).groupby("cell").indices.values():
        c = counts[:, rows]
        rx, ry = ranks(x[rows], c), ranks(y[rows], c)
        r = correlation(rx, ry, c)
        if given:
            rz = ranks(t[given].to_numpy(float)[rows], c)
            xz, yz = correlation(rx, rz, c), correlation(ry, rz, c)
            left = np.sqrt((1 - xz**2) * (1 - yz**2))
            r = np.divide(r - xz * yz, left, out=np.full(len(r), np.nan), where=left > 1e-9)
        n = np.where(np.isnan(r), 0, c.sum(1))
        total, weight = total + n * np.nan_to_num(r), weight + n
    return np.divide(total, weight, out=np.full(len(total), np.nan), where=weight > 0)


def measure(score: pd.Series, t: pd.DataFrame, given: str | None = None, outcome: str = "minutes_share") -> float:
    """The main measure: Spearman inside each arrival-season and team-strength group, averaged by size."""
    return float(measure_reps(score, t, np.ones((1, len(t))), given, outcome)[0])


def top_quarter_reps(score: pd.Series, t: pd.DataFrame, counts: np.ndarray) -> np.ndarray:
    """Share of the top quarter by score, picked inside each group, who became rotation players."""
    x, hit = score.to_numpy(float), (t["minutes_share"] >= ROTATION_SHARE).to_numpy(float)
    top, good = np.zeros(len(counts)), np.zeros(len(counts))
    for rows in t.reset_index(drop=True).groupby("cell").indices.values():
        c = counts[:, rows]
        chosen = c * (ranks(x[rows], c) > 0.75 * c.sum(1, keepdims=True))
        top += chosen.sum(1)
        good += (chosen * hit[rows]).sum(1)
    return good / top


def interval(reps: np.ndarray) -> tuple[float, float]:
    """95% percentile interval."""
    return float(np.percentile(reps, 2.5)), float(np.percentile(reps, 97.5))


def compare(t: pd.DataFrame, scores: Sequence[str], baseline: str, clusters: pd.Series | None = None,
            given: str | None = None, outcome: str = "minutes_share") -> pd.DataFrame:
    """Main measure of each score, and its difference from the baseline, with paired intervals."""
    counts = bootstrap_counts(t["athlete_id"] if clusters is None else clusters)
    base_point, base_reps = measure(t[baseline], t, given, outcome), measure_reps(t[baseline], t, counts, given, outcome)
    rows = []
    for s in scores:
        point, reps = measure(t[s], t, given, outcome), measure_reps(t[s], t, counts, given, outcome)
        low, high = interval(reps)
        row = {"score": s, "players": len(t), "measure": point, "low": low, "high": high}
        if s != baseline:
            row |= dict(zip(("edge", "edge_low", "edge_high"), (point - base_point, *interval(reps - base_reps))))
        rows.append(row)
    return pd.DataFrame(rows)


def compare_top_quarter(t: pd.DataFrame, scores: Sequence[str], baseline: str) -> pd.DataFrame:
    """Rotation-player rate for everyone, and for each score's top quarter, with paired intervals."""
    counts, one = bootstrap_counts(t["athlete_id"]), np.ones((1, len(t)))
    hit = (t["minutes_share"] >= ROTATION_SHARE).to_numpy(float)
    everyone = {"score": "all moves up", "rate": hit.mean()} | dict(zip(("low", "high"), interval(counts @ hit / counts.sum(1))))
    base_point, base_reps = top_quarter_reps(t[baseline], t, one)[0], top_quarter_reps(t[baseline], t, counts)
    rows = [everyone]
    for s in scores:
        point, reps = top_quarter_reps(t[s], t, one)[0], top_quarter_reps(t[s], t, counts)
        row = {"score": s, "rate": point} | dict(zip(("low", "high"), interval(reps)))
        if s != baseline:
            row |= dict(zip(("edge", "edge_low", "edge_high"), (point - base_point, *interval(reps - base_reps))))
        rows.append(row)
    return pd.DataFrame(rows)


def breakdown(t: pd.DataFrame, scores: Sequence[str], by: pd.Series) -> pd.DataFrame:
    """Where a score works and fails. Subgroups are too small to rank inside each group (63 centers over
    27 groups), so players are ranked inside their group among everyone, then those ranks are correlated."""
    y = group_percentile(t["minutes_share"], t["cell"])
    ranked = {s: group_percentile(t[s], t["cell"]) for s in scores}
    return pd.DataFrame([{"part": name, "players": len(idx), **{s: float(np.corrcoef(ranked[s][idx], y[idx])[0, 1]) for s in scores}}
                         for name, idx in t.groupby(by, observed=True).groups.items()])


# --------------------------------------------------------------------------- tables
def pre_move_table(pools: dict[int, pd.DataFrame], moves: pd.DataFrame) -> pd.DataFrame:
    """One row per move with its group, every baseline and the shipped score. Nothing from after the move."""
    shipped = score_moves(pools, moves)
    t = moves[["player_id", "athlete_id", "season", "arrival", "gap", "team_id", "to_team"]].copy()
    t["cell"] = t["arrival"] * 10 + strength_groups(moves)
    t["jump"] = moves["to_pct"] - moves["from_pct"]
    t[["position", "pre_minutes", "pre_minutes_share", "points_pg", "box_bpm"]] = shipped[
        ["position", "pre_minutes", "pre_minutes_share", "points_pg", "box_bpm"]]
    t["shipped"] = shipped["translation_score"]
    t["no_conference"] = score_moves(pools, moves, slope=0.0)["translation_score"]
    return t


def keep_known(t: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    """Players every score can be judged on, plus how many were left out and why."""
    no_score = t[["shipped", *BASELINES]].isna().any(axis=1)
    why = t["status"].where(t["minutes_share"].isna()).fillna("").mask(no_score, "no position or baseline")
    return t[why == ""], why[why != ""].value_counts().to_dict()


def add_extras(con: duckdb.DuckDBPyConnection, t: pd.DataFrame, open_locked: bool = False) -> pd.DataFrame:
    """OUTCOMES, never the main one: box_bpm and our own score in the season he was judged on, 200+ minutes only."""
    t = t.assign(after_id=[f"{a}-{s}-{to}" for a, s, to in zip(t["athlete_id"], t["outcome_season"], t["to_team"])])
    parts = []
    for s in sorted(t["outcome_season"].unique()):
        pool = score_players(season_pool(con, int(s), open_locked=open_locked)).set_index("player_id")
        bpm = con.execute("select player_id || '-' || season || '-' || team_id as id, box_bpm from value where season = ?",
                          [int(s)]).df().set_index("id")["box_bpm"]
        parts.append(pd.DataFrame({"d1_production": pool["translation_score"], "bpm_after": bpm.reindex(pool.index)}))
    after = pd.concat(parts)
    return t.assign(**{c: after[c].reindex(t["after_id"]).to_numpy() for c in after}).drop(columns="after_id")


JUMP_CUTS = pd.IntervalIndex.from_breaks([0, 27, 45, 100])
MINUTE_CUTS = pd.IntervalIndex.from_breaks([0, 600, 900, 2000], closed="left")


def show(title: str, table: pd.DataFrame) -> None:
    """Print one result table with three decimals."""
    print(f"\n{title}")
    print(table.to_string(index=False, na_rep="", float_format=lambda v: f"{v:.3f}"))


def report(t: pd.DataFrame, scores: Sequence[str], baseline: str) -> dict[str, pd.DataFrame]:
    """The results both development and the locked run print."""
    out = {
        "Main measure (edge = difference from the baseline)": compare(t, scores, baseline),
        "Rotation players in the top quarter": compare_top_quarter(t, scores, baseline),
        "Second question: what is left once pre-move minutes are known":
            compare(t, [s for s in scores if s != "pre_minutes_share"], "shipped", given="pre_minutes_share")
            .drop(columns=["edge", "edge_low", "edge_high"], errors="ignore"),
        "Where it works, by position": breakdown(t, scores, t["position"]),
        "By size of the jump": breakdown(t, scores, pd.Series(pd.cut(t["jump"], JUMP_CUTS), index=t.index)),
        "By pre-move minutes": breakdown(t, scores, pd.Series(pd.cut(t["pre_minutes"], MINUTE_CUTS), index=t.index)),
    }
    for title, table in out.items():
        show(title, table)
    return out
