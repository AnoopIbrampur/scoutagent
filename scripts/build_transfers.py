"""Rebuild the table of real players who moved up, and check it against the Phase 0 counts.

    python -m scripts.fetch_real_data     # once
    python -m scripts.build_transfers

Writes data/real/moves_up.csv, which names real people and is gitignored. It holds who moved, the
team ratings from before the move, and ScoutAgent's score from before the move. No outcomes are
computed or saved here.
"""

from __future__ import annotations

import pandas as pd

from scout.sportsdataverse import REAL_DIR, connect, team_percentiles
from scout.transfers import LAST_SIT_OUT_ARRIVAL, STRAY_SHARE, add_scores, build_moves, find_moves, load_listings

PHASE_0 = {"2016-2024": 1361, "2025": 392, "2026": 458, "all": 2272}  # docs/REAL_DATA_CHECK.md


def counts(arrival: pd.Series) -> dict[str, int]:
    """Moves up per group of arrival seasons."""
    return {"2016-2024": int(arrival.between(2016, 2024).sum()), "2025": int((arrival == 2025).sum()),
            "2026": int((arrival == 2026).sum()), "all": len(arrival)}


def main() -> None:
    """Build the table, print the counts, and stop if Phase 0 can't be reproduced."""
    con = connect()
    before, old_funnel = find_moves(load_listings(con), team_percentiles(con))
    before = before[before["up"]]
    moves, funnel = build_moves(con)
    table = pd.DataFrame({"Phase 0 note": PHASE_0, "same rule, rebuilt": counts(before["arrival"]),
                          "with the two-team rule": counts(moves["arrival"])})
    print(table.to_string(), "\n")
    print(pd.DataFrame({"Phase 0 rule": old_funnel, "two-team rule": funnel}).to_string(), "\n")
    if counts(before["arrival"]) != PHASE_0:
        raise SystemExit("The Phase 0 counts were not reproduced: check the files against the manifest.")

    key = ["athlete_id", "season", "arrival", "to_team"]
    both = before[key].merge(moves[key], on=key, how="outer", indicator=True)["_merge"].value_counts()
    print(f"two-team rule: {both['both']:,} moves unchanged, {both['right_only']} added, {both['left_only']} removed")
    thin = moves["to_games_listed"] < STRAY_SHARE * moves["to_team_games"]
    print(f"listed for under a quarter of the new team's games, on no other team (kept): {thin.sum()}")
    could = moves["arrival"].between(2016, LAST_SIT_OUT_ARRIVAL) & (moves["gap"] == 1)
    print(f"the sit-out rule could apply to at most {could.sum()} arrivals; how many it does apply to is an outcome")

    moves = add_scores(con, moves)
    print(f"scored on the season before the move: {moves['translation_score'].notna().sum():,} of {len(moves):,}"
          " (the rest have no usable position)")
    path = REAL_DIR / "moves_up.csv"
    moves.to_csv(path, index=False)
    print(f"\nwrote {path.relative_to(path.parents[2])}: {', '.join(moves.columns)}")


if __name__ == "__main__":
    main()
