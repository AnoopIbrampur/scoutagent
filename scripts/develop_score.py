"""Phase 2 development: fit and compare on 2016 to 2024 arrivals only.

    python -m scripts.develop_score            # print every development result
    python -m scripts.develop_score --freeze   # also write docs/real_test_freeze.json

Opens no 2025 or 2026 file while it develops. Prints combined numbers only, never a name.
"""

from __future__ import annotations

import argparse
import json

import pandas as pd

from scout.config import BOX_SCORE_WEIGHTS
from scout.move_up_test import (BASELINES, CHECK_YEARS, DEVELOP, SLOPES, STATS, add_extras, choose_settings, compare, design,
                                fit_weights, group_percentile, keep_known, load_pools, measure, pre_move_table, report,
                                rolling_scores, score_moves, show)
from scout.sportsdataverse import SEASONS, connect
from scout.transfers import build_moves, first_seasons
from scripts.locked_test import FREEZE, changed_data, current_hashes, sha


def main() -> None:
    """Everything the plan's development section lists."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--freeze", action="store_true")
    args = ap.parse_args()
    if changed_data():
        raise SystemExit(f"data files differ from the manifest: {changed_data()}")

    con = connect(seasons=range(SEASONS.start, DEVELOP.stop))
    moves = build_moves(con)[0]
    moves = moves[moves["arrival"].isin(DEVELOP)].reset_index(drop=True)
    pools = load_pools(con, moves["season"].unique())
    before = pre_move_table(pools, moves)
    outcomes = ["outcome_season", "status", "sat_out", "minutes_share"]
    t_all = before.join(first_seasons(con, moves)[outcomes])
    t, left_out = keep_known(t_all)
    print(f"{len(moves)} arrivals: {t_all['status'].value_counts().to_dict()}")
    print(f"judged on the season after a sit-out: {int((t['sat_out'] & t['minutes_share'].notna()).sum())}. Left out: {left_out}")

    # The baseline to beat: best main measure on all of 2016 to 2024.
    baseline = max(BASELINES, key=lambda b: measure(t[b], t))
    fixed = ["shipped", *BASELINES]
    print(f"\nBASELINE TO BEAT: {BASELINES[baseline]}")
    show("2016 to 2024, every fixed score", compare(t, fixed, baseline))
    show("Does the conference adjustment help? 2016 to 2024", compare(t, ["shipped", "no_conference"], "no_conference"))

    by_slope = {s: score_moves(pools, moves, slope=s).loc[t.index] for s in SLOPES}
    slope, k, grid = choose_settings(by_slope, t)
    show("Settings tried: main measure on 2020 to 2024, each year scored from earlier years only",
         grid.pivot(index="slope", columns="k", values="measure").reset_index())
    print(f"chosen: slope {slope}, k {k:g}")
    t = t.assign(refitted=rolling_scores(by_slope, t, slope, k))
    late = t[t["arrival"].isin(CHECK_YEARS)]
    print("\n===== 2020 to 2024, refitted score from earlier years only =====")
    scores = ["refitted", *fixed]
    report(late, scores, baseline)
    show("Refitted against shipped", compare(late, ["refitted", "shipped"], "shipped"))
    show("Resampling new teams instead of players", compare(late, scores, baseline, clusters=late["arrival"] * 100_000 + late["to_team"]))
    show("2020 only", compare(t[t["arrival"] == 2020], scores, baseline))
    show("2021 to 2024", compare(t[t["arrival"] > 2020], scores, baseline))

    print("\n===== fixed scores, other checks =====")
    show("2016 to 2020", compare(t[t["arrival"] <= 2020], fixed, baseline))
    off = keep_known(before.join(first_seasons(con, moves, sit_out_rule=False)[outcomes]))[0]
    show("2016 to 2020 with the sit-out rule off", compare(off[off["arrival"] <= 2020], fixed, baseline))
    swapped = {s: score_moves(pools, moves, slope=s, swap=True).loc[t.index] for s in {slope, 0.30}}
    sw = t.assign(shipped_swapped=swapped[0.30]["translation_score"])
    show("PG/SG and SF/PF swapped, 2016 to 2024", compare(sw, ["shipped", "shipped_swapped"], "shipped"))
    X = design(swapped[slope])
    refit_swapped = pd.Series(float("nan"), index=t.index)
    for year in CHECK_YEARS:
        train, test = (t["arrival"] < year).to_numpy(), (t["arrival"] == year).to_numpy()
        w = fit_weights(design(by_slope[slope])[train], group_percentile(t.loc[train, "minutes_share"], t.loc[train, "cell"]),
                        t.loc[train, "cell"], k)
        refit_swapped[test] = X[test] @ [w[p][s] for p, s in STATS]
    sw = t.assign(refitted_swapped=refit_swapped)[t["arrival"].isin(CHECK_YEARS)]
    show("The same swap for the refitted score, 2020 to 2024", compare(sw, ["refitted", "refitted_swapped"], "refitted"))
    extra = add_extras(con, late)
    for col, name in (("bpm_after", "box_bpm after the move"), ("d1_production", "our own score after the move")):
        show(f"Extra, not a main result: {name}, 200+ minutes only", compare(extra[extra[col].notna()], scores, baseline, outcome=col))

    X = design(by_slope[slope])
    weights = fit_weights(X, group_percentile(t["minutes_share"], t["cell"]), t["cell"], k)
    show("Final weights, fitted on 2016 to 2024", pd.DataFrame(
        [{"position": p, "stat": s, "shipped": BOX_SCORE_WEIGHTS[p][s], "refitted": weights[p][s]} for p, s in STATS]))
    if args.freeze:
        weights = {p: {s: round(v, 6) for s, v in box.items()} for p, box in weights.items()}
        all_moves, _ = build_moves(connect())
        same = all_moves[all_moves["arrival"].isin(DEVELOP)].reset_index(drop=True)
        pd.testing.assert_frame_equal(same, moves)  # leaving the locked files closed changed nothing
        FREEZE.write_text(json.dumps({
            "baseline": baseline, "slope": slope, "k": k, "weights": weights,
            "weights_sha256": sha(json.dumps(weights, sort_keys=True).encode()), "hashes": current_hashes(all_moves)}, indent=1) + "\n")
        print(f"\nwrote {FREEZE.name}")


if __name__ == "__main__":
    main()
