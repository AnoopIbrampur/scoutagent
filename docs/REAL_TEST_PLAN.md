# Test plan: does ScoutAgent's score predict who plays after moving up?

**Status: approved by Anoop on 2026-12-30,** before any outcome was computed. Any change after that is added at the bottom with its date and reason.

## The question

Among real D1 players who transferred to a stronger D1 program, does ScoutAgent's score, computed only from the season before the move, rank who earned minutes better than simple stats do?

A "no" is an acceptable answer and will be published the same way.

**What this can't show**
- Anything about D2, D3 or NAIA players. This is never evidence for a D2-to-D1 move.
- Anything about the Synergy part of the score (32% of its weight), or the Attention and Underrated scores. The source has none of that data.
- Whether the tool finds players nobody wanted. Everyone here was already picked by a stronger program.

## Decisions, approved by Anoop on 2026-12-30

**1. Arrivals in 2025 and 2026 stay locked together.** The data note first suggested 2026 alone, based on a rough simulation. A better one, using the real pre-move numbers, showed that test would be weaker:

| Locked | Players | True edge caught 80% of the time | Chance of a win if the true edge is 0.08 |
|---|---|---|---|
| 2026 | 465 | 0.12 to 0.145 | 32% to 43% |
| **2025 and 2026** | **860** | **0.095 to 0.11** | **54% to 67%** |

The edge is the difference in rank correlation between our score and a baseline. The ranges cover the first three baselines below. The fourth is nearly the same as the shipped score, so they don't apply to it. The simulation guesses that the baseline's own correlation is 0.3, and that the refitted score overlaps with it as much as today's score does.

The cost is losing 2025 as a separate check. That leaves 1,391 moves to develop on, and later seasons there can check earlier ones. **This can't be changed once any outcome is computed.**

**2. A rotation player** averages 15+ minutes over all the team's games, which is a minutes share of at least 37.5%.

**3. The top quarter** is picked inside each new-team strength group. A top quarter taken overall could look good just by favoring players who joined weaker teams.

**4. Shot attempts** keep the existing formula, and the win rule stays as written below.

## Who is in the test

- **Move up:** 200+ minutes for a D1 team, then next listed one or two seasons later by a different D1 team rated at least 15 percentile points higher. Both ratings are from before the move.
- **Counts:** 1,391 arrivals in 2016 to 2024, 395 in 2025 and 465 in 2026. The 63 arrivals in 2015 aren't used.
- **Comparison pool:** every D1 player with 200+ minutes that season. Seasons are never mixed.
- **Two teams in one season** *(approved)*: ignore listings that cover under a quarter of a team's games, and leave out anyone still on two teams.

## What is measured

**Outcome: minutes share in his first season at the new school.** His minutes divided by (40 × team games), counting only games where the team has recorded minutes.
- Listed but never played is 0.
- Listed only in games with no box score is unknown.
- **Sitting out** *(approved)*: a player who arrived in 2016 to 2020, the season right after his last one, and has no minutes all season is judged on his next season at that school. If that isn't his only team then, he is unknown.
- Unknown players, and players with no position, are left out of every comparison and counted.

**Main measure.** Within each arrival season, split the moves into three groups of about equal size by the new team's strength, keeping teammates together. In each group, take the Spearman rank correlation between a score and minutes share (ties share their average rank). Average the groups by size. Groups are set before outcomes are opened, and every score is judged on the same players.

**In plain English.** Of the top quarter by score (percentile rank above 0.75, ties sharing their average rank), how many became rotation players? Compared with all moves up, and with the top quarter by the baseline, with intervals from the bootstrap below.

**Extras, never the main result.** `box_bpm` after the move, which is tied to team strength, and `d1_production`, which reuses our own formula. Both cover only players who got real minutes, so they miss the ones who didn't work out.

## What is compared

**Shipped score.** Translation exactly as it is in the repo today.

**Refitted score.** The same stats per position and the same formula, with new weights.
- Weights are zero or more and add to 1 for each position.
- They are fitted by least squares to each player's percentile rank of minutes share within his group.
- A penalty pulls them toward the shipped weights, as if *k* extra players per position had fit those weights perfectly. It matters most for centers, who have only 63 moves. *k* is one of 0, 50, 200, 800 or 3,200, the same for every position.
- The conference slope is refitted too: 0, 0.15, 0.30 (today), 0.45 or 0.60. The base is 1 minus half the slope, so an average conference always counts as 1.
- *k* and the slope are chosen together. For each arrival year from 2020 to 2024, fit on 2016 up to the year before and score that year. The pair with the best main measure wins, averaged over those years by number of players. Among pairs within 0.005 of the best, take the largest *k*, then the slope nearest 0.30, and the smaller slope if two are equally near.
- The final weights are then fitted on all of 2016 to 2024.
- Exactly: minimize `|y - b*score|^2 + 833*k*sum over positions |u - b*w|^2`. Here `y` is the percentile rank, `w` the shipped box-score weights (`BOX_SCORE_WEIGHTS`, which add to 1), `b` one scale for everyone, and `u` the new weights times `b`. Group averages are removed from `y` and the score first. 833 is the variance of an evenly spread percentile.
- These stay fixed: the 600-minute trust rule, its prior of 40, and the three-point shrinkage.
- **The refitted score is the one tested,** even if the shipped one looks better in development.

**Baselines,** all from the season before the move:
1. minutes share
2. points per game
3. `box_bpm`
4. the shipped score without its conference adjustment

The one with the best main measure on 2016 to 2024 becomes the baseline to beat. It is named in this file before the locked test. `box_bpm` was fitted by its makers on 2025 and 2026, which could help it in the locked test, so any result against it will say so.

The source has its own transfer model (`fit_transfer.py` in sportsdataverse-py), which predicts `box_bpm` after a move from `box_bpm` before it. For ranking, that is the same as baseline 3. It isn't scored separately, because its published numbers were fitted on the 2025-to-2026 moves.

## The win rule

The refitted score wins if it beats the named baseline on the main measure and the 95% interval of the difference is above 0.
- **Interval:** paired bootstrap with 2,000 resamples, seed 20261230, 2.5th to 97.5th percentile. Players are resampled with all their moves, and groups stay as they were.
- **Locked result:** 2025 and 2026 pooled, six groups. 2026 alone is shown beside it but doesn't decide anything. So is the result without the 42 locked arrivals whose players also moved up in 2016 to 2024.
- **Anything else** is reported as "did not beat [baseline]", with the difference and its interval. That isn't proof the two are equal, so we never write "as good as" or "no better than".
- The shipped score is reported beside it either way.

**Second question, labeled as secondary:** does the refitted score add anything once you know his pre-move minutes? The shipped score is shown beside it. In each group, remove the part of both the score's ranks and the outcome's ranks that pre-move minutes explain, correlate what is left, and average by size. "Adds something" means the 95% interval is above 0.

**What I expect (a guess):** pre-move minutes or points per game will be hard to beat. The score is mostly built from per-40-minute rates, so it largely ignores how much a coach already trusted him. A real but small edge would probably be missed.

## Development on 2016 to 2024

Report all of these, good or bad. The refitted score is judged only on seasons it wasn't fitted on, 2020 to 2024, beside the baselines on those same seasons. (The baseline to beat is still chosen on all of 2016 to 2024.) Those numbers will still flatter it slightly, because the same seasons choose *k* and the slope.
- Every score and baseline on the main measure, and the conference adjustment on and off.
- 2016 to 2020 apart from 2021 to 2024, and the sit-out rule on and off.
- PG and SG swapped, and SF and PF swapped, to show how much the position rule matters.
- The bootstrap resampled by new team instead of by player, since teammates compete for the same minutes.
- Where it fails: by position, by size of the jump (under 27 points, 27 to 45, over 45), and by pre-move minutes (under 600, 600 to 900, over 900). These describe the result and don't test anything.

## Freeze, then one locked run

1. Before the locked run, commit the weights, slope, *k* and baseline name, with hashes of the weights file, the data manifest and the list of moves. **Then stop for Anoop's yes.**
2. Save the scores for every locked arrival and commit only that file's hash.
3. Open the outcomes and score once.
4. Recompute the main numbers with separate, simple code before believing them.
5. If a bug forces a second run, report both results and the fix.
6. The live check on 2027 gets its own written rule then.

The code will refuse to compute an outcome for a locked arrival without an explicit flag. That covers arrivals in 2025 and 2026, and was set before any development started. 2025 player stats stay readable, because they are the inputs for 2026 arrivals. 2027 files stay blocked.

## Smaller choices already in the code

- **Shot attempts** come from the existing formula, not the source's count. The two match within 0.13 a game for every player, 2014 to 2024.
- **Positions:** C stays C. Guards in the top half for assists per 40 are PG, the rest SG. Forwards in the top half for rebounds per 40 are PF, the rest SF. G-F counts as a guard and F-C as a forward. The box score's label comes before the bio file's.
- **No free throws taken:** he gets his position's average.
- **Conference strength:** percentile rank of the conference's average team rating, from the season before the move.

## What has been seen so far

- Who was listed for which team, in every season including 2026.
- Player stats through 2025, for data checks and to build pre-move scores. Those files hold the stats of players who had just moved up, but nobody's minutes after a move have been compared with his score from before it.
- An exception, for 46 cases of a player moving up twice: the season after his first move is also the season before his second, so its stats were used as inputs for the second. 21 of them are 2025 arrivals who moved up again in 2026.
- Another: for players listed by two teams at once, through 2024, Phase 0 checked whether each listing had any minutes at all.
- For 2026, minutes were used only to count blank cells and to see which games have a box score.
- No 2027 file has been downloaded or opened.

## Check the numbers

```bash
.venv/bin/python -m scripts.build_transfers    # the counts
.venv/bin/python -m scripts.power_check        # the simulation, about 12 seconds
```

## Added after approval

**2026-12-30, details the plan left open.** Settled before any outcome was computed:
- **Breakdowns** by position, jump and minutes can't rank players inside each group, because 63 centers over 27 groups is about 2 each. Players are ranked inside their group among everyone, and those ranks are then correlated within each part.
- **Resampling by new team** means one school in one season.
- **Sit-out rule off** means a blank first season counts as 0.
- **Position swaps** relabel the whole comparison pool, then score everyone again with the same weights.
- **2016 to 2019** has no refitted score to report, because every year needs earlier years to fit on. The refitted score is shown for 2020 alone and for 2021 to 2024.
- **A group where everyone is tied** has nothing to rank, so it is skipped.

**2026-12-30, the baseline to beat is points per game,** the best of the four on 2016 to 2024 (0.345). Named before the locked test, as required above.

**2026-12-30, frozen for the locked test** in `docs/real_test_freeze.json`: the refitted weights, conference slope 0.30, *k* = 0, the baseline, and fingerprints of the code, data manifest and list of moves (choices `e0d95d1f...`). The locked run stops if any of them changes. Development results are in `docs/REAL_DEVELOPMENT.md`. The locked run waits for Anoop's yes.

**2026-12-30, the locked test was run once,** with Anoop's yes. The refitted score did not beat points per game: +0.002 [-0.044, 0.053]. See `docs/REAL_RESULTS.md`. The 2027 live check was frozen the same day, under the rule in `docs/LIVE_CHECK_2027.md`.

**2026-12-30, a later step: a live board for the current season.** Asked for by Anoop with his approval. It is built after Phase 3 and before the public page. It changes nothing above, including the locked run.

- **Freeze first.** The 2027 live check must be finished: players scored from their 2026 stats, with the file's hash and the scoring rule committed. Only then are 2027 files unblocked, and only for this board. No weight changes using 2027 data until that check has been scored.
- **Data:** the 2027 files for player box scores, rosters, player bios, team ratings and conferences. Fetched at most once a day, only if changed, and kept in `data/real/live/`.
- **What it shows,** in the local app: every D1 player with his score from this season's stats, team strength, position, height, class year, last game played, and score change over the last 14 days. It opens on high scores at weaker programs, with filters.
- **If the score didn't beat the baseline** in Phase 3, the board says so and sorts by that baseline.
- **Labels:** the data's date, a warning when it is over 3 days old, and a small-sample mark under 200 minutes. No Attention or Underrated score, and no Sign, Watch or Pass. It says it doesn't know who is in the transfer portal.
- **Refreshing:** one command. If a download fails, the last good board stays. Anoop is asked before it is scheduled.
- **Real names stay on his Mac.** Options for a public version, including ESPN's and the NCAA's terms, come once it works.
- **Done when** it shows the latest games in the source and five players match their box scores by hand.

**2026-12-30, the live board is built.** Two choices the request left open:
- **It shows the refitted score,** with the frozen weights. The public demo keeps the shipped ones.
- **The 14-day change leaves out the rise that comes only from playing more minutes.** Every score is pulled toward 40 until 600 minutes. A plain difference would have shown 98% of the strong players going up. So both dates use today's minutes adjustment and the same group of players.

Checks: the board's date matches the latest game in the source, and five players matched their box-score rows added up by hand. Separate code matched the totals for all 5,330 players, and the scores of the 2,513 with 200+ minutes to within 0.04 points.

**2026-12-30, the public version is combined results only.** Anoop chose this over a board with or without names. The page is `web/real-players.html`, filled in from `docs/real_test_result.json` when the site is built. The demo keeps the shipped weights, because the refitted score did not win.

Data: [SportsDataverse](https://github.com/sportsdataverse/sportsdataverse-data/releases) (sportsdataverse.org), CC BY 4.0.
