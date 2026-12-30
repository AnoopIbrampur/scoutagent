# Live check: players who move up for 2027

**Written and frozen on 2026-12-30, while the 2026-27 season was already under way.** No 2027 file had been downloaded or opened. The scores use 2026 stats only.

This is a second look at the same frozen weights on a season nobody had seen in this project. It can't overturn the locked test (`docs/REAL_RESULTS.md`), whatever it says.

## What is frozen

Every D1 player with 200+ minutes for one team in 2026, scored with the frozen weights, the shipped weights and each baseline. The file stays private because it lists real players. Its hash and date are in `docs/live_check_2027.json`.

## How it will be scored

After the 2027 season ends in April 2027, once, by these rules:

- **Who counts:** players in the frozen file who are next listed in 2027 by a different D1 team, rated at least 15 percentile points higher than the old one. Both ratings are from 2026, using the file recorded in `docs/real_data_manifest.csv`. Moves after a year away are left out, because their last stats aren't from 2026.
- **Two teams in one season, unknown players and players who never played:** the same rules as `docs/REAL_TEST_PLAN.md`. The sit-out rule doesn't apply to 2027.
- **Outcome:** share of the new team's minutes in 2027.
- **Main measure:** rank correlation inside three groups by new-team strength, averaged by size.
- **Win rule:** the refitted score beats points per game, with the 95% interval of the difference above zero. Same bootstrap: 2,000 resamples of players, seed 20261230. Anything else is reported as "did not beat points per game".
- **Also reported:** the shipped score, every baseline, the top-quarter rates and the second question.
- **Files:** the 2027 files used are recorded with their hashes and download date on the day it is scored.

**What to expect:** about 450 players counted this way in 2026, so the interval will be wider than in the locked test. Most likely it will read "did not beat".

Until this has been scored, no weight changes using 2027 data. The live board may open 2027 files, but it doesn't feed back into this check.
