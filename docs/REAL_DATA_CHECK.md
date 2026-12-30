# Can ScoutAgent be tested on real transfers?

**Go.** All three stop conditions pass. One rule has to be fixed in the test plan first: how to treat players who had to sit out a year.

Checked 2026-12-30 on seasons 2014 to 2026 (a season is named for the year it ends). No outcomes were computed. "Arrived" means listed by the new team, whether or not he played. To test whether listings can be trusted, the script does check for blank minutes in two groups, through 2024 only: players who never changed teams, and players listed for two teams at once.

| Stop if | Result | |
|---|---|---|
| more than 10% of transfers change id | about 0.7%; 4.7% if every doubtful match counts | pass |
| fewer than 1,000 moves up arrive in 2016 to 2024 | 1,361 | pass |
| fewer than 250 arrive in 2026 | 458 | pass |

A move up is a player with 200+ minutes for a D1 team who is next listed, one or two seasons later, by a D1 team rated at least 15 percentile points higher. Both ratings are from the season before the move.

## The five questions

**1. Do player ids survive a transfer?** Yes. 5,901 D1-to-D1 transfers kept their id. Another 38 players vanished and came back under a new id with the same name and hometown, and allowing for blank hometowns makes that about 44. The reverse error is rare: the surname changes in 2 of the 5,901. In 20 cases checked by hand, all 10 same-id moves were consistent. Of 10 same-name, new-id pairs, 1 was the same person, 6 were different people and 3 were unclear. That check used only the source's own bio data, so it isn't outside proof.

**2. How many moves up are there?** 2,272, by 2,156 players.

| Arrival | 2015 | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Moves up | 61 | 78 | 75 | 104 | 103 | 130 | 131 | 195 | 245 | 300 | 392 | 458 |

Left out: 109 players listed for two teams in one season, 233 who went to a non-D1 team, and 21 where a team had no D1 rating the season before.

**3. Do the files match their documentation?** Every documented column is there in all 78 files. Differences that matter:
- The game rosters add almost nobody. Players who never played are already in the box scores.
- Team ratings cover 490 to 730 teams a season, so percentiles must be ranked among D1 teams only.
- `box_bpm` was fitted on 2025 and 2026, so that baseline has already seen the locked season.
- The bio file has one position label per player, not one per season. Of the moves up, 24 have no usable position and 30 have no height.
- Players are sometimes listed, usually for one game, by a team they weren't playing for. Only 2 of the 2,272 moves up look like this.

**4. Is there usable non-D1 data?** No. Only one non-D1 team has 20 or more games in any season (21, in 2021). A D2-to-D1 test isn't possible with this source.

**5. How complete is each season?** Box scores cover 99.3% to 100% of the games counted in the ratings, which come from the same publisher. All of Eastern Washington's 2017 games are missing. Minutes are blank in 34% to 39% of rows, nearly all marked as not playing; under 0.8% have no minutes and no such mark. **2021:** 347 of 357 D1 teams have games, with a median of 24 instead of about 32.

## To settle in the test plan

1. **Sit-out years.** Before 2021-22 many transfers had to sit out a year, and this source lists players who aren't playing. 545 of the 621 moves up arriving in 2016 to 2021 were listed the very next season. An unknown share were sitting out, and the draft rules would score them as 0 minutes. Suggested rule for those arrivals: if he has no minutes all season, use his next season at that school, or mark him unknown if there isn't one. Also report the result on 2022 and later alone. Without those 545, 2016 to 2024 would have 816 moves up, under the 1,000 limit.
2. **What to lock.** With 458 players, a true edge smaller than roughly 0.07 to 0.12 in rank correlation would usually be missed (a rough simulation, not part of the script). Locking 2025 and 2026 together (850) lowers that to about 0.05 to 0.09. This has to be decided before any outcome is opened.
3. **Shot attempts.** The shipped score estimates them, and the real data has them. Suggested: keep the estimate for the shipped score and use real attempts in the refitted one.
4. **Two teams in one season.** Suggested: ignore a listing that covers under a quarter of a team's games, and leave out anyone still on two teams.

## Check it yourself

```bash
.venv/bin/python -m scripts.fetch_real_data    # 94 MB into data/real/, checked against the published SHA-256
.venv/bin/python -m scripts.check_real_data    # prints every count above, in a few seconds
```

The 20 hand-checked cases are written to `data/real/hand_check.csv`, which is not committed because it names real people. File checksums are in [real_data_manifest.csv](real_data_manifest.csv).

Data: [SportsDataverse](https://github.com/sportsdataverse/sportsdataverse-data/releases) (sportsdataverse.org), CC BY 4.0. The underlying data comes from ESPN and the NCAA, whose own terms still apply. Commercial use is not cleared.
