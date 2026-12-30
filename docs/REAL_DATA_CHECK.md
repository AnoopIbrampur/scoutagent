# Can ScoutAgent be tested on real transfers?

**Go.** All three stop conditions pass. The two rules this note raised, on sit-out years and two-team seasons, were approved on 2026-12-30 and are in `scout/transfers.py`.

Checked 2026-12-30 on seasons 2014 to 2026 (named for the year they end). No outcomes were computed: "arrived" means listed by the new team, whether or not he played.

| Stop if | Result | |
|---|---|---|
| more than 10% of transfers change id | about 0.7%; 4.7% if every doubtful match counts | pass |
| fewer than 1,000 moves up arrive in 2016 to 2024 | 1,361 | pass |
| fewer than 250 arrive in 2026 | 458 | pass |

A move up: 200+ minutes for a D1 team, then next listed, one or two seasons later, by a D1 team rated at least 15 percentile points higher. Both ratings are from the season before the move.

## The five questions

**1. Do ids survive a transfer?** Yes. Of about 18,100 players with 200+ minutes who left a D1 team, 6,243 reappear elsewhere under the same id, 5,901 of them at another D1 team. About 44 more came back to D1 under a new id, judging by name and hometown. In 20 cases checked by hand, all 10 same-id moves were consistent. Of 10 same-name, new-id pairs, 1 was the same person, 6 were not, and 3 were unclear. This used only the source's own bio data, so it isn't outside proof.

**2. How many moves up?** 2,272, by 2,156 players.

| Arrival | 2015 | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Moves up | 61 | 78 | 75 | 104 | 103 | 130 | 131 | 195 | 245 | 300 | 392 | 458 |

**3. Do the files match their documentation?** Every documented column is there in all 78 files. What differs:
- Game rosters add almost nobody. Players who never played are already in the box scores.
- Ratings cover 490 to 730 teams a season, so rank percentiles among D1 teams only.
- `box_bpm` was fitted on 2025 and 2026, so that baseline has already seen the locked season.
- Positions are mostly G, F and C, but a few are PG, SG, SF, PF, G-F, F-C, ATH or NA. Of the moves up, 24 have no usable position in the bio file and 30 have no height. The bio file has nearly the same label and height for a player in every season, so it looks like one later snapshot. The box scores' own label does change over time, so the loader uses that first. Only 1 move up is left without a position.
- Some players are listed, usually for one game, by a team they weren't playing for. Only 2 moves up look like this.

**4. Any usable non-D1 data?** No. One non-D1 team has 20+ games in one season (21, in 2021), so D2-to-D1 can't be tested here.

**5. How complete is each season?** Box scores cover at least 99.3% of the games counted in the ratings, which come from the same publisher. Eastern Washington's 2017 games are all missing. Minutes are blank in 34% to 39% of rows, nearly all marked as not playing. **2021:** 347 of 357 D1 teams have games, with a median of 24 instead of about 32.

## Decided before the table was built

1. **Sit-out years.** Until December 2020, many transfers had to sit out a year, and this source lists players who aren't playing. Of the 490 moves up arriving in 2016 to 2020, 425 were listed the very next season. An unknown share were sitting out, and the draft rules score them as 0 minutes. Without those 425, 2016 to 2024 would have 936, just under the limit. (With the two-team rule below: 434 of them, leaving 957.)
   *Rule, for those arrivals only:* if he has no minutes all season, use his next season at that school, or mark him unknown. This changes the rule that anyone who never played counts as 0, and it also excuses eligible players who never got in a game. So 2021 and later will be reported on their own too. Some second-time transfers also sat out until December 2023.
2. **Two teams in one season** (109 players, left out above). *Rule:* ignore a listing covering under a quarter of a team's games, and leave out anyone still on two teams. Of the 109, 10 are still left out. This adds 42 moves up and removes none: 2,314 in all, with 1,391 in 2016 to 2024, 395 in 2025 and 465 in 2026.

## To decide in the test plan

3. **What to lock.** *Corrected 2026-12-30:* this note first suggested 2026 alone, from a rough simulation that made the test look stronger than it is. It assumed our score and the baselines agree more than they do. With the real pre-move numbers (`scripts/power_check.py`), 2026 alone catches an edge of about 0.12 to 0.145 in rank correlation 80% of the time, not 0.07 to 0.12. Locking 2025 as well brings that to about 0.095 to 0.11, so `docs/REAL_TEST_PLAN.md` recommends locking both.

4. **Shot attempts.** The plan was to use real attempts where the source has them. The scoring code still uses its own formula, because with unrounded averages it gives the real count back: within 0.13 a game for every player from 2014 to 2024. That was a one-time check on the real files. The tests repeat it on made-up players only.

## Check it yourself

```bash
.venv/bin/python -m scripts.fetch_real_data    # 94 MB, checked against the published SHA-256
.venv/bin/python -m scripts.check_real_data    # prints the counts above in a few seconds
.venv/bin/python -m scripts.build_transfers    # rebuilds the table and compares it with these counts
```

The 20 hand-checked cases go to `data/real/hand_check.csv`, which isn't committed because it names real people. To test whether listings can be trusted, the script also looks for blank minutes, through 2024 only, among players who never changed teams or were listed for two at once.

Data: [SportsDataverse](https://github.com/sportsdataverse/sportsdataverse-data/releases) (sportsdataverse.org), CC BY 4.0. The underlying data comes from ESPN and the NCAA, whose own terms still apply. Commercial use is not cleared. Eligibility dates: [NCAA, December 2020](https://www.ncaa.org/news/2020/12/16/di-council-grants-waiver-to-allow-transfer-student-athletes-to-compete-immediately.aspx) and [CBS Sports, December 2023](https://www.cbssports.com/college-football/news/judge-issues-restraining-order-against-ncaa-temporarily-granting-eligibility-for-multi-time-transfers/).
