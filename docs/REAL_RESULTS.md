# Result: does ScoutAgent's score predict who plays after moving up?

**The refitted score did not beat points per game.** On 860 real players who moved to a stronger D1 program in 2025 or 2026, the difference was +0.002 in rank correlation, with a 95% interval from -0.044 to +0.053. A win needed the whole interval above zero.

**ScoutAgent's shipped score did worse than points per game,** by 0.080 [-0.151, -0.008].

The rules were written and approved before any outcome was computed (`docs/REAL_TEST_PLAN.md`). The weights, baseline and code were frozen first (`docs/real_test_freeze.json`), and so were the scores (`docs/locked_scores.sha256`). The test was run once, on 2026-12-30.

"Did not beat" isn't proof that the two are equal. This test could easily miss a small edge, in either direction.

## The main measure

Rank correlation between each score, taken from the season before the move, and the player's share of minutes at the new school. It is worked out inside groups of similar new-team strength, so nobody gains from joining a weaker team. 0 means no relationship and 1 means a perfect ranking. Brackets are 95% intervals.

| Score | Rank correlation | Difference from points per game |
|---|---|---|
| **Refitted score** | **0.318 [0.253, 0.378]** | **+0.002 [-0.044, 0.053]** |
| Minutes share | 0.317 [0.252, 0.375] | +0.001 [-0.058, 0.057] |
| **Points per game** (named in advance as the one to beat) | **0.316 [0.251, 0.372]** | |
| Shipped score | 0.235 [0.171, 0.299] | -0.080 [-0.151, -0.008] |
| Shipped, no conference adjustment | 0.211 [0.144, 0.275] | -0.104 [-0.176, -0.036] |
| `box_bpm` | 0.042 [-0.022, 0.108] | -0.273 [-0.364, -0.182] |

`box_bpm` was fitted by its makers on 2025 and 2026, which could have helped it here. It still came last.

## In plain English

58% of the 860 became rotation players, meaning 15+ minutes averaged over all of the team's games. Among the top quarter by each score:

| Top quarter by | Became rotation players | Difference from points per game |
|---|---|---|
| Minutes share | 77% [70, 83] | +2 [-4, 9] |
| Points per game | 75% [68, 80] | |
| Refitted score | 74% [68, 80] | -1 [-6, 6] |
| Shipped score | 65% [59, 72] | -10 [-16, -2] |
| Shipped, no conference adjustment | 64% [57, 70] | -11 [-18, -4] |
| `box_bpm` | 57% [50, 64] | -18 [-26, -9] |

## The second question

**Does the refitted score add anything once you know his pre-move minutes? Yes.** With minutes accounted for, it still tracks playing time: 0.216 [0.145, 0.282]. The shipped score does too (0.167 [0.101, 0.232]), and so does points per game (0.147 [0.075, 0.216]). This was a secondary question. It doesn't change the main result.

## Who was counted

860 moves up: 395 arrivals in 2025 and 465 in 2026. Every one had a score and a known outcome, so nobody was left out. 53 never played and count as 0 minutes.

- **2026 alone:** refitted 0.301, points per game 0.284, a difference of +0.016 [-0.055, 0.087]. Minutes share did best that year (0.349).
- **Without the 42 arrivals whose players also moved up in 2016 to 2024:** +0.004 [-0.047, 0.055].

## Where it works and fails

Correlation inside each part. These describe the result and don't test anything, and the small parts are noisy.

| | Players | Refitted | Shipped | Points per game |
|---|---|---|---|---|
| PG | 296 | 0.23 | 0.29 | 0.20 |
| SG | 240 | 0.22 | 0.14 | 0.30 |
| SF | 102 | 0.47 | 0.38 | 0.34 |
| PF | 176 | 0.40 | 0.21 | 0.32 |
| C | 46 | 0.48 | 0.67 | 0.40 |
| Jump up to 27 points | 297 | 0.25 | 0.19 | 0.30 |
| Jump 27 to 45 | 306 | 0.34 | 0.24 | 0.34 |
| Jump over 45 | 257 | 0.36 | 0.24 | 0.35 |
| Under 600 minutes before | 185 | 0.26 | 0.24 | 0.42 |
| 600 to 900 | 347 | 0.20 | 0.12 | 0.07 |
| Over 900 | 328 | 0.26 | 0.20 | 0.21 |

For players with under 600 minutes, points per game was ahead of the refitted score here and in development.

## Extras, not main results

Among the 682 players with 200+ minutes at the new school:
- **`box_bpm` after the move:** the shipped score tracked it better than points per game did (0.203 against 0.010), and so did the refitted score (0.104). `box_bpm` before the move tracked it best (0.536). It is tied to team strength.
- **Our own formula applied to the season after the move:** 0.290 shipped, 0.285 refitted, 0.224 points per game. This reuses our formula, so it naturally favors our scores.
- **Refitted against shipped,** a comparison that wasn't in the plan and was added after seeing the result: the refitted score is ahead by 0.083 [0.021, 0.140].

## What this can't show

- **Nothing about D2, D3 or NAIA players.** This is never evidence for a D2-to-D1 move.
- **Nothing about the Synergy part of the score** (32% of its weight), or the Attention and Underrated scores. The source has none of that data.
- **Nothing about finding players nobody wanted.** Everyone here was already picked by a stronger program.
- **Minutes aren't the same as playing well.** They show what a coach decided, which also depends on who else is on the team.

## Checks

- **Recomputed with separate code** that shares none with this project, from the raw box scores up. The list of who moved where came from the saved file; a separately written query had already found the same 2,314 moves. Every refitted, shipped, points and minutes score matched to within 0.012 points out of 100, and the main measure and top-quarter rates came out the same. Its own bootstrap gave [-0.049, 0.052]. The no-conference score and `box_bpm` were taken from the saved file. The second question and the breakdowns were not recomputed.
- **Run once.** There was no crash and no second run.
- **Order of events:** the hash of the scores was pushed to GitHub before the outcomes were opened. The commit times there are the only outside record of that order.

To check the frozen files, look at commit `8c247f5`, the last one before the outcomes were opened. There they match the fingerprints in `docs/real_test_freeze.json`. Later work may change them. The full output is in `docs/real_test_result.json`.

Data: [SportsDataverse](https://github.com/sportsdataverse/sportsdataverse-data/releases) (sportsdataverse.org), CC BY 4.0. The underlying data comes from ESPN and the NCAA, whose own terms still apply. Commercial use is not cleared.
