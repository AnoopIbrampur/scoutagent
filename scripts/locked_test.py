"""The one final test, on players who arrived in 2025 and 2026. Run once, only with Anoop's yes.

    python -m scripts.locked_test --save-scores    # before outcomes: scores to data/real/, hash to docs/
    python -m scripts.locked_test --open-locked    # opens the outcomes and scores them

Both steps stop if any frozen file, data file or list of moves differs from docs/real_test_freeze.json.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path

import pandas as pd

from scout.config import PROJECT_ROOT
from scout.move_up_test import (BASELINES, LOCKED, add_extras, compare, keep_known, load_pools, pre_move_table, report,
                                score_moves, show)
from scout.sportsdataverse import MANIFEST, REAL_DIR, connect
from scout.transfers import build_moves, first_seasons

FREEZE = PROJECT_ROOT / "docs" / "real_test_freeze.json"
SCORES = REAL_DIR / "locked_scores.csv"
SCORES_HASH = PROJECT_ROOT / "docs" / "locked_scores.sha256"
RESULT = PROJECT_ROOT / "docs" / "real_test_result.json"
OUTCOMES = REAL_DIR / "locked_outcomes.csv"
CHOICES = ("baseline", "slope", "k", "weights")  # what development decided
CODE = ["scout/config.py", "scout/scoring.py", "scout/data_sources.py", "scout/sportsdataverse.py", "scout/transfers.py",
        "scout/move_up_test.py", "scripts/locked_test.py", "docs/real_data_manifest.csv"]


def sha(data: bytes) -> str:
    """SHA-256 as hex."""
    return hashlib.sha256(data).hexdigest()


def moves_hash(moves: pd.DataFrame) -> str:
    """Fingerprint of who moved where, without names."""
    return sha(moves[["player_id", "arrival", "to_team", "from_pct", "to_pct"]].round(6).to_csv(index=False).encode())


def choices_hash(frozen: dict) -> str:
    """Fingerprint of everything development decided, so none of it can change unnoticed."""
    return sha(json.dumps({c: frozen[c] for c in CHOICES}, sort_keys=True).encode())


def current_hashes(moves: pd.DataFrame) -> dict[str, str]:
    """What the freeze file records: the code, the data manifest and the list of moves."""
    return {f: sha((PROJECT_ROOT / f).read_bytes()) for f in CODE} | {"list of moves": moves_hash(moves)}


def changed_data(folder: Path = REAL_DIR, manifest: Path = MANIFEST) -> list[str]:
    """Data files that no longer match the committed manifest."""
    with manifest.open() as f:
        return [r["file"] for r in csv.DictReader(f)
                if not (folder / r["file"]).exists() or sha((folder / r["file"]).read_bytes()) != r["sha256"]]


def check_freeze(frozen: dict, moves: pd.DataFrame) -> None:
    """Stop unless everything is exactly as it was frozen."""
    now = current_hashes(moves)
    wrong = [name for name, h in frozen["hashes"].items() if now.get(name) != h] + changed_data()
    wrong += ["baseline, slope, k or weights"] if choices_hash(frozen) != frozen["choices_sha256"] else []
    if wrong or set(frozen["hashes"]) != set(now):
        raise SystemExit(f"Not the frozen version, so nothing was run. Changed: {wrong or ['list of frozen files']}")


def locked_scores(con, moves: pd.DataFrame, frozen: dict) -> pd.DataFrame:
    """Every score for the locked arrivals, from before their moves."""
    pools = load_pools(con, moves["season"].unique())
    t = pre_move_table(pools, moves)
    t["refitted"] = score_moves(pools, moves, frozen["weights"], frozen["slope"])["translation_score"]
    return t


def verdict(main: pd.DataFrame, baseline: str) -> str:
    """The win rule, in the plan's words."""
    r = main.set_index("score").loc["refitted"]
    numbers = f"difference {r['edge']:+.3f}, 95% interval {r['edge_low']:+.3f} to {r['edge_high']:+.3f}"
    return f"{'beat' if r['edge_low'] > 0 else 'did not beat'} {BASELINES[baseline]}: {numbers}"


def main() -> None:
    """Save the scores first; open the outcomes only with the flag."""
    ap = argparse.ArgumentParser()
    step = ap.add_mutually_exclusive_group(required=True)
    step.add_argument("--save-scores", action="store_true")
    step.add_argument("--open-locked", action="store_true")
    args = ap.parse_args()

    frozen = json.loads(FREEZE.read_text())
    con = connect()
    moves, _ = build_moves(con)
    check_freeze(frozen, moves)
    earlier = set(moves.loc[moves["arrival"].between(2016, 2024), "athlete_id"])
    moves = moves[moves["arrival"].isin(LOCKED)].reset_index(drop=True)

    if args.save_scores:
        locked_scores(con, moves, frozen).to_csv(SCORES, index=False)
        SCORES_HASH.write_text(sha(SCORES.read_bytes()) + "\n")
        print(f"saved scores for {len(moves)} locked arrivals. Commit {SCORES_HASH.name} before opening the outcomes.")
        return

    if RESULT.exists() or OUTCOMES.exists():  # the outcomes file is written first, so a crash counts as a run
        raise SystemExit("The locked outcomes have already been opened. A second run needs a written reason in the plan.")
    if sha(SCORES.read_bytes()) != SCORES_HASH.read_text().strip():
        raise SystemExit("The saved scores don't match their committed hash, so nothing was opened.")
    t = first_seasons(con, moves, open_locked=True)
    t = pd.read_csv(SCORES).merge(t[["player_id", "outcome_season", "status", "minutes_share"]], on="player_id", validate="one_to_one")
    status = t["status"].value_counts().to_dict()
    t.to_csv(OUTCOMES, index=False)
    t, left_out = keep_known(t)
    baseline, scores = frozen["baseline"], ["refitted", "shipped", *BASELINES]
    print(f"{len(moves)} arrivals: {status}. Left out: {left_out}")
    out = report(t, scores, baseline)
    out["2026 arrivals alone"] = compare(t[t["arrival"] == 2026], scores, baseline)
    out["Without players who also moved up in 2016 to 2024"] = compare(t[~t["athlete_id"].isin(earlier)], scores, baseline)
    extra = add_extras(con, t, open_locked=True)
    for col, name in (("bpm_after", "box_bpm after the move"), ("d1_production", "our own score after the move")):
        out[f"Extra, not a main result: {name}"] = compare(extra[extra[col].notna()], scores, baseline, outcome=col)
    for title in list(out)[-4:]:
        show(title, out[title])
    main_table = out["Main measure (edge = difference from the baseline)"]
    print(f"\nRESULT: the refitted score {verdict(main_table, baseline)}")
    RESULT.write_text(json.dumps({"verdict": verdict(main_table, baseline), "arrivals": len(moves), "status": status, "left_out": left_out}
                                 | {k: json.loads(v.astype({"part": str}).to_json(orient="records") if "part" in v else v.to_json(orient="records"))
                                    for k, v in out.items()}, indent=1) + "\n")


if __name__ == "__main__":
    main()
