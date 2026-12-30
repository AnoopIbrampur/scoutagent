"""How big an edge could the locked test detect? Run before any outcome is opened.

    python -m scripts.power_check

Takes the real pre-move numbers of players who moved up, invents their minutes afterwards with a
known edge for ScoutAgent's score over a baseline, and counts how often the test would call it a win.
Reads nothing about what anyone did after a move.

Assumes the baseline's true rank correlation with minutes is 0.3 and that the refitted score overlaps
with each baseline about as much as the shipped score does. Both are guesses.
"""

from __future__ import annotations

from statistics import NormalDist

import numpy as np
import pandas as pd

from scout.scoring import score_players
from scout.sportsdataverse import connect, season_pool
from scout.transfers import build_moves, strength_groups

BASELINES = {"minutes_share": "pre-move minutes share", "points_pg": "points per game", "box_bpm": "box_bpm"}
EDGES = [0.0, 0.04, 0.06, 0.08, 0.10, 0.12, 0.14, 0.16]
BASELINE_RHO, REPS, SEED = 0.3, 4000, 1


def pre_move_table(con) -> pd.DataFrame:
    """Every 2025 and 2026 arrival with the shipped score and the baselines, all from before the move."""
    moves, _ = build_moves(con)
    moves = moves[moves["arrival"] >= 2025].assign(group=strength_groups)
    parts = []
    for s in sorted(int(x) for x in moves["season"].unique()):
        p = score_players(season_pool(con, s))
        games = con.execute("""select team_id, count(*) as n from (select team_id, game_id from box where season = ?
                               group by 1, 2 having max(minutes) > 0) group by 1""", [s]).df().set_index("team_id")["n"]
        value = con.execute("""select player_id::bigint as athlete_id, team_id::int as team_id, box_bpm
                               from value where season = ?""", [s]).df()
        p["minutes_share"] = p["season_minutes"] / (40 * p["team_id"].map(games))
        parts.append(p.merge(value, on=["athlete_id", "team_id"])[["player_id", "translation_score", *BASELINES]])
    return moves.merge(pd.concat(parts), on="player_id").dropna(subset=["translation_score", *BASELINES])


def ranks(x: np.ndarray) -> np.ndarray:
    """Centered ranks along the last axis (made-up outcomes have no ties)."""
    return x.argsort(-1).argsort(-1) - (x.shape[-1] - 1) / 2


def win_rates(t: pd.DataFrame, baseline: str, rng: np.random.Generator) -> tuple[float, dict[float, float]]:
    """Overlap of the score with a baseline, and the chance of a win for each true edge."""
    cells = list(t.reset_index(drop=True).groupby(["arrival", "group"]).indices.values())
    x = np.zeros((2, len(t)))
    for i, col in enumerate(["translation_score", baseline]):
        for c in cells:
            r = t[col].iloc[c].rank(method="first").to_numpy()
            x[i, c] = [NormalDist().inv_cdf((v - 0.5) / len(c)) for v in r]
    overlap = float(np.corrcoef(x)[0, 1])

    def measure(z: np.ndarray, y: np.ndarray) -> np.ndarray:
        total = 0.0
        for c in cells:
            a, b = ranks(z[c]), ranks(y[:, c])
            total = total + len(c) * (b @ a) / np.sqrt((a @ a) * (b * b).sum(1))
        return total / len(t)

    out = {}
    for edge in EDGES:
        rho = np.array([BASELINE_RHO + edge, BASELINE_RHO])
        w = np.linalg.solve([[1, overlap], [overlap, 1]], rho)
        y = w @ x + np.sqrt(1 - w @ rho) * rng.standard_normal((REPS, len(t)))
        d = measure(x[0], y) - measure(x[1], y)
        out[edge] = float((d > 1.96 * d.std()).mean())
    return overlap, out


def main() -> None:
    """Print the chance of a win for each baseline, locking 2026 alone or 2025 and 2026 together."""
    table = pre_move_table(connect())
    rng = np.random.default_rng(SEED)
    rows = []
    for label, first in (("2026 only", 2026), ("2025 and 2026", 2025)):
        t = table[table["arrival"] >= first]
        for col, name in BASELINES.items():
            overlap, rates = win_rates(t, col, rng)
            edge80 = np.interp(0.8, list(rates.values()), EDGES)
            rows.append({"locked": label, "players": len(t), "baseline": name, "overlap": round(overlap, 2),
                         **{f"{e:.2f}": f"{r:.0%}" for e, r in rates.items()}, "80% at": round(float(edge80), 3)})
    print("Chance of a win, by the score's true edge in rank correlation:")
    print(pd.DataFrame(rows).to_string(index=False))


if __name__ == "__main__":
    main()
