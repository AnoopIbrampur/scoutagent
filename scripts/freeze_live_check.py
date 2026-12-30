"""Freeze scores for the 2027 live check: every eligible D1 player, scored from his 2026 stats.

    python -m scripts.freeze_live_check

The rule for scoring them later is in docs/LIVE_CHECK_2027.md. The scores name no one but stay in
data/real/ (gitignored); only their hash and date are committed. Runs once: it won't replace a frozen file.
"""

from __future__ import annotations

import json
from datetime import date

import pandas as pd

from scout.config import PROJECT_ROOT
from scout.move_up_test import score_moves
from scout.sportsdataverse import LOCKED_SEASON, REAL_DIR, connect, season_pool, team_percentiles
from scripts.locked_test import FREEZE, RESULT, sha

SCORES = REAL_DIR / "live_check_2027_scores.csv"
RECORD = PROJECT_ROOT / "docs" / "live_check_2027.json"
COLUMNS = ["player_id", "athlete_id", "team_id", "position", "team_pct", "pre_minutes", "pre_minutes_share", "points_pg",
           "box_bpm", "no_conference", "shipped", "refitted"]


def live_scores(con, frozen: dict) -> pd.DataFrame:
    """One row per D1 player with 200+ minutes for a team in 2026: the frozen scores and every baseline."""
    # load_pools refuses 2026 and is one of the frozen files, so the same two columns are added here.
    pool = season_pool(con, LOCKED_SEASON, open_locked=True)
    games = con.execute("""select team_id, count(*) as n from (select team_id, game_id from box where season = ?
                           group by 1, 2 having max(minutes) > 0) group by 1""", [LOCKED_SEASON]).df().set_index("team_id")["n"]
    bpm = con.execute("""select player_id || '-' || season || '-' || team_id as id, box_bpm from value
                         where season = ?""", [LOCKED_SEASON]).df().set_index("id")["box_bpm"]
    pct = team_percentiles(con).query("season == @LOCKED_SEASON").set_index("team_id")["pctile"]
    pools = {LOCKED_SEASON: pool}
    out = pool.assign(pre_minutes=pool["games"] * pool["minutes_pg"], team_pct=pool["team_id"].map(pct),
                      box_bpm=pool["player_id"].map(bpm),
                      shipped=score_moves(pools, pool)["translation_score"],
                      no_conference=score_moves(pools, pool, slope=0.0)["translation_score"],
                      refitted=score_moves(pools, pool, frozen["weights"], frozen["slope"])["translation_score"])
    out["pre_minutes_share"] = out["pre_minutes"] / (40 * out["team_id"].map(games))
    return out[COLUMNS]


def main() -> None:
    """Score, save privately, and record the hash."""
    if not RESULT.exists():
        raise SystemExit("Run the locked test first: this opens 2026 player stats.")
    if RECORD.exists() or SCORES.exists():
        raise SystemExit("The live check is already frozen.")
    frozen = json.loads(FREEZE.read_text())
    t = live_scores(connect(), frozen)
    t.to_csv(SCORES, index=False)
    RECORD.write_text(json.dumps({"frozen_on": date.today().isoformat(), "players": len(t), "stats_from": LOCKED_SEASON,
                                  "scores_sha256": sha(SCORES.read_bytes()), "choices_sha256": frozen["choices_sha256"],
                                  "baseline": frozen["baseline"], "files_from_2027_opened": 0}, indent=1) + "\n")
    print(f"froze scores for {len(t):,} players; blanks: {t.isna().sum()[lambda n: n > 0].to_dict()}")


if __name__ == "__main__":
    main()
