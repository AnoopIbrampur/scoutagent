# Development results, 2016 to 2024 arrivals

**In development, ScoutAgent's score did not beat points per game.** The shipped score is clearly behind it. New weights close most of the gap, but not all of it.

Run on 2026-12-30 under `docs/REAL_TEST_PLAN.md`, after the plan was approved. These are development numbers, not the final test. Arrivals in 2025 and 2026 were still closed when this was written; they were opened later that day, and the final result is in `docs/REAL_RESULTS.md`. Real D1 players only: this says nothing about D2, D3 or NAIA players.

## Who was counted

1,391 players moved up. 1,378 are in every comparison below. Left out: 12 who sat out a season and weren't at that school the next year, and 1 with no usable position. 53 never played and count as 0 minutes. 225 were judged on the season after a sit-out year.

## The main measure

Rank correlation with minutes share, inside groups of similar new-team strength. 0 means no relationship and 1 means a perfect ranking. Brackets are 95% intervals.

| Score, all from before the move | 2016 to 2024 | 2020 to 2024 | Difference from points per game, 2020 to 2024 |
|---|---|---|---|
| **Points per game** | **0.345** | **0.346** | |
| Minutes share | 0.316 | 0.303 | -0.042 [-0.094, 0.006] |
| **Refitted score** | n/a | **0.298** | **-0.047 [-0.098, 0.006]** |
| Shipped score | 0.224 | 0.192 | -0.153 [-0.220, -0.087] |
| Shipped, no conference adjustment | 0.200 | 0.177 | -0.169 [-0.232, -0.103] |
| `box_bpm` | 0.063 | 0.036 | -0.310 [-0.392, -0.214] |

The refitted score is only judged on years it wasn't fitted on, which is why it starts in 2020. Its number is still slightly flattering, because the same years chose its settings.

**The baseline to beat is points per game,** the best of the four on 2016 to 2024.

## In plain English

Of the players who moved up in 2020 to 2024, 59% became rotation players (15+ minutes over all team games). In the top quarter by each score:

| Top quarter by | Became rotation players | Difference from points per game |
|---|---|---|
| Points per game | 77% [72, 83] | |
| Minutes share | 76% [69, 80] | -1 [-8, 4] |
| Refitted score | 75% [69, 81] | -2 [-8, 3] |
| Shipped score | 72% [65, 77] | -5 [-13, 0] |
| Shipped, no conference adjustment | 68% [61, 73] | -9 [-16, -3] |
| `box_bpm` | 59% [52, 64] | -18 [-27, -12] |

## What else we learned

- **The refit helped.** It beats the shipped score by 0.106 [0.061, 0.152] on years it wasn't fitted on.
- **The conference adjustment helps a little:** 0.024 [0.006, 0.040] on the shipped score. In the refit, how strong it is barely mattered: with no penalty, all five slopes scored 0.290 to 0.298. The one we already use, 0.30, came out on top.
- **The score knows something minutes don't.** With pre-move minutes accounted for, the refitted score still tracks playing time (0.205 [0.143, 0.263]). So does points per game (0.199 [0.134, 0.262]), and the shipped score does less (0.112 [0.049, 0.172]).
- **The shipped weights lean on the wrong stats for this question.** The refit takes weight away from true shooting and three-point percentage at every position that uses them. Guards and power forwards get much more on scoring. Every position but PG gets more on assist-to-turnover ratio.
- **The penalty was turned off** (k = 0): the least restricted fit did best, by a hair. k = 50 missed the 0.005 tie rule by 0.0004. The final weights are therefore free to be lopsided. Centers get 60% on assist-to-turnover ratio, which rests on 63 players and shouldn't be read as a finding.

## Where it works and fails

Correlation inside each part, 2020 to 2024. These describe the result and don't test anything.

| | Players | Refitted | Shipped | Points per game |
|---|---|---|---|---|
| PG | 341 | 0.29 | 0.19 | 0.29 |
| SG | 270 | 0.23 | 0.16 | 0.27 |
| SF | 146 | 0.36 | 0.36 | 0.36 |
| PF | 214 | 0.29 | 0.17 | 0.35 |
| C | 48 | 0.17 | 0.07 | 0.16 |
| Jump up to 27 points | 339 | 0.25 | 0.20 | 0.28 |
| Jump 27 to 45 | 341 | 0.27 | 0.12 | 0.37 |
| Jump over 45 | 339 | 0.37 | 0.24 | 0.44 |
| Under 600 minutes before | 322 | 0.18 | 0.16 | 0.33 |
| 600 to 900 | 401 | 0.23 | 0.09 | 0.25 |
| Over 900 | 296 | 0.32 | 0.20 | 0.23 |

The refitted score is weakest, compared with points per game, for players with under 600 minutes. It is ahead of points per game for players with over 900 minutes, and by a hair for PG, SF and C. Those gaps have no intervals, so they may be noise.

## Checks

- **Resampling whole teams** instead of players barely moves the refitted score's interval: -0.047 [-0.101, 0.006].
- **2016 to 2020, fixed scores:** shipped 0.275 against 0.353 for points per game, a difference of -0.078 [-0.171, 0.023].
- **By period:** the refitted score trails by 0.128 in 2020 (130 players) and 0.036 in 2021 to 2024 (889).
- **The sit-out rule matters a lot.** Counting blank first seasons as 0 drops every score in 2016 to 2020 to between -0.03 and 0.09, because so many players were sitting out. Points per game still comes first.
- **Swapping PG with SG and SF with PF** changes little: shipped +0.022 [-0.006, 0.049], refitted -0.009 [-0.045, 0.028].
- **Extras, not main results:** among players who got 200+ minutes, both of our scores track `box_bpm` after the move better than points per game does (0.109 and 0.120, against -0.021). `box_bpm` before the move tracks it best (0.566). Our own formula applied to the season after the move, which naturally favors our scores, gives 0.283 refitted, 0.266 shipped and 0.204 for points per game.
- **Recomputed separately:** the outcomes, points per game, minutes share, groups and main measure came out the same from the raw files with separate code, and so did the refit with a different solver. The player percentiles inside the score come from the project's own code in both.

## What to expect from the final test

Most likely "did not beat points per game". A win needs the whole interval above zero, and here the refitted score is behind. Even if its true edge were +0.006, the top of its interval, the chance of a win would be only a few percent. That is a rough estimate, read between the simulation's results for an edge of 0 (3%) and 0.04 (18%).

```bash
.venv/bin/python -m scripts.develop_score    # about 10 seconds
```

That prints every result above except the 0.0004 margin, the win estimate and the separate recomputation, which were one-time checks.

Data: [SportsDataverse](https://github.com/sportsdataverse/sportsdataverse-data/releases) (sportsdataverse.org), CC BY 4.0.
