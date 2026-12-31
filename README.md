# ScoutAgent

ScoutAgent searches college basketball players in plain English and scores how their stats might carry over to a stronger team. I tested that score on real transfers, and it did not beat points per game.

## What the real test found

**The score did not beat points per game.** I took 860 real players who moved to a stronger D1 program in 2025 or 2026, scored each one on the season before he moved, and checked who earned minutes. The new weights and the number to beat came from earlier moves, 2016 to 2024. Those and the rules were fixed before I opened any 2025 or 2026 outcome, and the test ran once.

| Top quarter by | Became rotation players |
|---|---|
| Minutes share before the move | 77% |
| Points per game | 75% |
| ScoutAgent, weights refitted on 2016 to 2024 moves | 74% |
| ScoutAgent, original weights | 65% |
| Everyone who moved up | 58% |

A rotation player averaged 15 or more minutes over all of his new team's games.

On the main measure, rank correlation with minutes at the new school, the refitted score's difference from points per game was +0.002, with a 95% interval from -0.044 to +0.053. A win needed the whole interval above zero. The original weights did worse than points per game, by 0.080 [-0.151, -0.008].

These were all moves within D1, so they say nothing about D2, D3 or NAIA players. The [results page](https://anoopibrampur.github.io/scoutagent/real-players.html) has the charts, and [docs/REAL_RESULTS.md](docs/REAL_RESULTS.md) has every number and what the test can't show. The next check, on players who moved up for the 2027 season, is [already frozen](docs/LIVE_CHECK_2027.md).

That result changed the tool. On real players, points per game and minutes come first and the score comes last.

## Two versions

**[The web demo](https://anoopibrampur.github.io/scoutagent/)** runs in your browser with nothing to install. Every player and school in it is made up.

[![A search for a D2 point guard. The headline and search box are at the top. Below them, the matching players are on the left, and the open player's leverage points and best-fit D1 programs are on the right.](docs/screenshot.png)](https://anoopibrampur.github.io/scoutagent/)

**[The real-player app](#real-players-on-your-own-computer)** runs on my own computer with this season's D1 players. It has the same kind of search, plus shot tables, written reports, game logs, the latest games and a watchlist. It makes no sign, watch or pass calls. The names and data stay out of this repo.

In the demo, type something like "Find a D2 point guard who'd translate to D1, strong passer, under 6'3"" and you get a ranked shortlist. Two scores drive it:

- **Translation:** how do his level-adjusted stats compare with D1 players at his position?
- **Underrated:** how much better is he than the attention he gets?

Open a player and you'll see a Sign, Watch or Pass call, the D1 programs where he'd fit, and the numbers to lead with when you talk to them. He also gets a written scouting report, and every number in it is checked against his data. The calls and fits exist only for made-up players.

It can also read real Synergy exports. None are in this repo. It started as a practice build for a hackathon, and the notes from that are in [docs/hackathon-notes.md](docs/hackathon-notes.md).

## The agency view

Each player also gets the view a representation agency needs, in `scout/agency.py`.

- **Representation call: Sign, Watch or Pass.** Sign means Translation of at least 75 and Underrated of at least 65 (his adjusted stats are well above the D1 average, and the market hasn't noticed). Watch means Translation of at least 55. Everything else is Pass. The thresholds live in `config.REPRESENTATION_RULES`. On the synthetic data that's 8 Signs, 171 Watches and 421 Passes out of 600.
- **Best-fit destinations.** D1 programs ranked by fit: 60% need and 40% style. Need is half "minutes opening up" (the share of the program's minutes at his position held by seniors) and half "edge" (whether he projects above their best returning player at his position). Programs with nobody at his position are skipped: in the synthetic data that only happens because positions were dealt out at random, and no real D1 program lacks a point guard. Style is how closely the program's play-type mix matches his, scaled across programs. Each program comes with one plain reason, like "2 seniors leaving at PG (56% of PG minutes); projects above their best returning PG (Translation 62.3); runs P&R Ball Handler on 19.3% of possessions, his most-used play type."
- **Leverage points.** His strongest stats against D1 players at his position (85th percentile and up), plus marketability when it's high: the numbers to lead with when talking to a program or a collective.

Reports include all three as their own sections, and the fact-check covers them too.

The programs in the demo are synthetic, so their rosters and styles are invented. The style ranking is only as good as the play-type data, which in the synthetic set comes from each roster's position mix. With real rosters and team Synergy exports, the same code ranks real destinations.

## How the scoring works

Every constant lives in `scout/config.py` (`SCORING_CONFIG` and `POSITION_WEIGHTS`). They're guesses that are likely to change, not facts.

1. **Derived stats.** The data has no field-goal-attempts column, so FGA is recovered from the points identity. Points are 2 × FGM + 3PM + FTM, which gives FGM = (PTS − FTM − 3PM) / 2 and FGA = FGM / FG%. From there it computes true shooting (TS% = PTS / (2 × (FGA + 0.44 × FTA))), assist-to-turnover, and per-40 rates. Three-point percentage is pulled toward the D1 position average using 50 phantom attempts, so a center who went 3-for-5 doesn't look like an elite shooter.

2. **Level adjustment.** The multiplier is `level_factor × (0.85 + 0.30 × conference_strength)`. The level factors are D1 1.00, D2 0.80, D3 0.65 and NAIA 0.70, and an average conference leaves the level factor unchanged. Counting stats are multiplied by it and turnovers are divided by it. Percentages can't simply be scaled (60% × 0.8 = 48% makes no sense), so only the part above the D1 position average gets discounted. Strong numbers against weak competition are trusted less, and weak numbers get no free pass.

3. **Translation (0 to 100).** Adjusted stats become percentiles against D1 players at the same position, then a weighted average. Percentiles always read as higher is better. For turnovers and points allowed, the percentile is the share of D1 players he beats.
   - 68% comes from the box score. Point guards lean on assist-to-turnover, assists per 40, TS% and 3P%. Bigs lean on rebounding, blocks and TS%.
   - 32% comes from Synergy: points per possession (10%), shot-making over expected (8%), turnover rate (4%) and points allowed per possession on defense (10%). Small samples are pulled toward the D1 average first, using 50 phantom possessions on offense and 100 on defense.
   - Players without Synergy data are scored on the box-score part alone.
   - Players with under 600 season minutes are pulled toward 40.

4. **Attention (0 to 100).** How much the recruiting world already knows about him: a blend of percentiles, 60% recruiting stars and 40% news mentions over 90 days. Social followers are left out on purpose. For an NIL-focused agency a following is something to sell, so it gets its own **Marketability** score (the follower percentile) instead of counting against him.

5. **Underrated (0 to 100)** is `(Translation − Attention + 100) / 2`. A score of 50 means fairly rated.

6. **Ranking gate.** When sorting by Underrated, only players with Translation of at least 50 are eligible. Without this, a player can rank high just for being unknown. The UI says how many players are hidden and lets you show them.

7. **Explanations.** The top three factors are ranked by `weight × (percentile − 50)`. The top concern is the weakest stat, turnover rate included.

### How we check the code

The demo has 600 made-up players, and 15 of them are good ones hidden on purpose, to see if the scoring finds them. All 15 planted gems rank in the top 50 (the target was 10), and all of them sit in the top 22. Three of the 10 decoys still reach the top 50, down from five when followers still counted toward Attention. With only two coarse attention signals left (stars and news), many players share an attention score, which spreads the gems out a little more than before. This shows the pipeline is wired correctly and the adjustments push the right way. It doesn't show the weights are right. The gems were built with an efficiency edge, and the weights reward efficiency, so passing was always likely. The [real test](#what-the-real-test-found) is what checks them, and there they lost to points per game.

## Checking the small-school adjustments

The real test covered moves within D1. Whether the D2, D3 and NAIA adjustments are right is still open, because it takes players who actually moved from those levels up to D1. `scripts/validate_transfers.py` takes one row per move-up (his last small-school season and his first D1 season) and answers two questions.

**Are the level factors right?** For each division it compares the production that actually carried over to D1 with what the factors predicted, and suggests a corrected factor with a 95% interval. It also accounts for the conference he came from and the one he joined.

**Does Translation predict who succeeds?** It reports the rank correlation between his pre-transfer scores and two D1 outcomes: minutes per game (the coaches' verdict) and D1 production. Translation is compared against raw points per game and against itself with the level adjustment turned off. The minutes result is the one to trust. D1 production reuses the Translation formula, so Translation has a built-in edge there.

Before trusting it on real data, the harness was tested on simulated transfers from a world where the true factors were deliberately different from the config (D2 0.72, D3 0.58, NAIA 0.66, against configured 0.80, 0.65 and 0.70). It suggested 0.707, 0.589 and 0.651, and each true value sat inside its 95% interval. Run `python -m scripts.validate_transfers --simulate` to see it.

To run it on real players:

1. `python -m scripts.validate_transfers --template data/transfers.csv` writes an empty file with the 36 columns. `docs/transfers_example.csv` shows two made-up rows, including how to enter a player who never got on the floor at D1.
2. Fill in real move-ups. Transfer-portal lists show who went where, and each school's athletics site has season stats. Copy them by hand or export them from Synergy; don't write a scraper. Aim for at least 15 players per division, because fewer than that and the intervals are too wide to mean much, and the report says so.
3. `python -m scripts.validate_transfers --transfers data/transfers.csv` prints the report.

Two things will bias the result, and the report says so. Players who barely played at D1 drop out of the level-factor check, which makes the factors look better than they are. And only the players good enough to move up are in the data at all, which narrows the range and pulls the correlations down.

## The report fact-check

The report prompt sees only a JSON of pre-rounded facts and must cite only those numbers. Then `check_numbers()` runs over the output:

- It pulls out every number and ignores ones that are part of a name or phrase, like "D1", "per 40", "3-and-D" and "90 days".
- It checks each remaining number against the input at the precision the report used, so 61.6% can be written as 62%. Percentile complements like "top 1%" are allowed.
- Heights have to match exactly.
- Spelled-out numbers count too. "Eight" has to round from a real value such as 7.6.
- Fractions and multiples ("a third", "twice", "half of") are always flagged, since the data never contains them and a writer only gets one by doing math.

`check_comparisons()` flags sentences that rank the player against people outside his data, like "the steepest discount on this board" or "best shooter in the conference". Each report sees one player, so it can't support those claims. Comparing him to D1 percentiles is fine.

If anything is flagged or a section is missing, Claude gets one retry with the problems listed. Anything still flagged shows up in the UI as a warning. All 600 template reports pass, and planted fakes like `31.7 PPG` and `6'4"` get caught.

**A test round.** Claude wrote reports for the top five players from the exact inputs the app would send. All five passed the original digit-only check. Reading them by hand turned up an invented fraction ("usage drops by a third") and six comparisons to other players, one of them false: it called a 0.74 multiplier the steepest when another player's was 0.69. Those sentences are now regression tests in `tests/test_report.py`.

## Synergy-format data

Each player has offense and defense tables laid out like Synergy's Player Details > Overall export. That's 12 situations (All Possessions, Transition, Half Court, Out of Bounds End and Side, After Time Outs, Last 4 Sec., against Man and Zone, and Press with its splits) across 22 columns: POSS, %TIME, %TIME RANK, PTS, PPP, PPP RANK, RATING, FG ATT/MADE/MISS, FG%, EFG%, SSQ, PPS, SSM, TS%, TSA, TO%, %FT, FTA/FGA, %SF and SCORE%. Only the layout came from a real export. There are no real numbers in this repo.

- **Synthetic tables.** `scout/synergy.py` builds integer counts from each player's season totals and splits them into situations. The tables follow every rule found in real exports: PPP = PTS / POSS, SSM = PPS − SSQ, TS% = PTS / (2 × TSA), %TIME = POSS / parent, Transition plus Half Court equals All, Man plus Zone equals Half Court, and To Transition plus To Half Court equals Press. `check_identities()` verifies all 14,400 rows on every rebuild.
- **Real exports.** Save a player's Overall page (offense and defense) as a PDF into a folder outside the repo, then run `python -m scripts.import_synergy_pdfs <folder>`. It parses each file and checks the same rules. With `--load` it stores the tables in DuckDB. The `data/` folder and `*.pdf` are both gitignored. On real exports it found zero rule violations.
- **Play types.** Each player also has offense and defense play-type tables: Transition, Spot Up, P&R Ball Handler, Isolation, Post Up, P&R Roll Man, Cut, Off Screen, Hand Off, Offensive Rebound and Miscellaneous (defense has no Transition). They add up exactly to All Possessions, the mix depends on position, and cuts, roll men and putbacks never take threes. The layout is an assumption: no real play-type export has been checked yet, so it's guessed to match the Overall view. The parser also accepts alternate names like "Post-Up", "Putbacks" and "Misc". Reports mention a player's three most-used play types.
- **RATING cutoffs.** They live in `config.SYNERGY_RATING_CUTOFFS` (Excellent at 85 and up, Very Good 65, Good 45, Average 30, Below Average 10). Synergy's public docs confirm the six tiers and the 10-possession minimum for ranks, but not the cutoffs. So `import_synergy_pdfs` prints the range each cutoff has to fall in, given every rank and rating pair in your exports, and lists any rating the current cutoffs get wrong. The two exports used so far put Excellent between 80 and 89 and Below Average between 2 and 26. More exports will narrow that.

### Real players: roster plus exports

The Overall export has no height, position, division, minutes or rebounds, so real players need a roster CSV (`scout/roster.py`).

1. `python -m scripts.load_real_players --pdfs <folder> --template data/roster.csv` writes one row per exported player. Synergy fills in games, points per game (PTS / games), FG%, free throw attempts per game ((TSA − FGA) / 0.44), FT% ((PTS − PPS × FGA) / FTA) and turnovers per game (TO% × POSS).
2. Fill in the blanks: height (6'2", 6-2 or 74), position, division, conference, minutes, rebounds, assists, steals, blocks, 3PA and 3P%. Conference strength defaults to 0.5. The attention columns are optional. A blank means unknown, not zero, and Underrated shows "n/a" instead of rewarding missing data.
3. `python -m scripts.load_real_players --pdfs <folder> --roster data/roster.csv` validates everything and names every blank cell it finds. Then it stores the players and prints their rankings.
4. `SCOUT_DATASET=real uvicorn api.main:app --port 8000` serves them, and the UI shows a "Real players" pill.

Percentiles need D1 players to compare against, so real players are measured against the synthetic D1 pool until real D1 data is loaded. The UI, the explanations and the reports all say so.

The Synergy ranks shown in the app are percentiles across all 600 synthetic players with no level adjustment, the way Synergy does it. Scoring uses its own level-adjusted D1 percentiles.

## Known limitations

- The data is synthetic. Names and schools are generated, and any resemblance to real ones is coincidence. The distributions look plausible but aren't calibrated to real NCAA data.
- The box-score weights are judgment calls, and they lost a real test. On 860 real players who moved up within D1, this score ranked who would earn minutes worse than plain points per game did ([results](docs/REAL_RESULTS.md)).
- The D2, D3 and NAIA level factors, and the Synergy weights, still haven't been tested against real outcomes.
- It's one season of box-score and Synergy stats. There's no tracking data, no schedule strength beyond one conference number, and nothing on age, injuries or film.
- The attention data is crude. Real follower and news counts would each need their own source.
- The fact-check works by pattern. It catches wrong numbers and out-of-scope rankings. It won't catch a wrong claim that has no number in it ("elite defender"), or a real player's name in the archetype. A spelled-out number also passes if any value in the input rounds to it, so "thirty-four" slips through when he plays 33.5 minutes. The word checks catch most invented numbers, but not all.
- The keyword fallback is regex-based. It handles common phrasings and nothing like the range Claude can.
- The Claude paths have never run against the real API, because there was no key during development. Mocked tests cover them. Once you have a key, run `try_queries` and generate a report to see them work.

## How it fits together

```mermaid
flowchart LR
    subgraph Data
        G[Synthetic generator] --> DB[(DuckDB)]
        PDF[Synergy PDF exports<br/>+ roster CSV] -. real players, local only .-> DB
    end
    subgraph Core["scout/ package"]
        DB --> SC[scoring.py<br/>Translation · Attention · Underrated]
        SC --> SB[search.py<br/>filter and rank]
        QP[query_parser.py<br/>Claude or keywords] --> SB
        SC --> AG[agency.py<br/>call · fits · leverage]
        AG --> RP[report.py<br/>Claude or template<br/>+ number check]
        SB & AG & RP --> SV[service.py]
    end
    SV --> EX[export_static.py] --> WEB[Web page<br/>GitHub Pages]
    SV --> UI[Streamlit app]
    SV --> API[FastAPI, optional]
```

`scout/service.py` handles every search, player page and report for both the Streamlit app and the API. The web export starts from the same code and saves the results as files.

## Running it yourself

You need Python 3.12 or newer. The web version's search test also needs Node 22.

```bash
git clone https://github.com/AnoopIbrampur/scoutagent
cd scoutagent
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/streamlit run ui/app.py                    # UI at http://localhost:8501
```

That's the whole app in one process. If there's no database yet, it builds the synthetic one on first load, which takes a few seconds.

The FastAPI service is optional. Run it when another program needs HTTP access, or to run the UI against it:

```bash
.venv/bin/uvicorn api.main:app --port 8000           # API, docs at http://localhost:8000/docs
SCOUT_MODE=api .venv/bin/streamlit run ui/app.py     # UI talks to the API instead of running in process
```

Both paths call the same code in `scout/service.py`, so they return the same results.

### Real players, on your own computer

This season's real D1 players have a page of their own, in the same design as the web version. It runs on your computer and isn't on the public site, because it needs data that never enters this repo.

```bash
.venv/bin/python -m local_app                        # opens at http://localhost:8622
```

![A search for guards on the real-player page, here with a made-up league. The list is on the left, and where the first player shoots from is on the right.](docs/real-player-page.png)

The players in this picture are made up. The page answers only the computer it runs on, loads nothing from other sites, and keeps searches and names out of its addresses and titles.

- **Search in plain English**, such as "6'5 wing from a smaller conference who shoots 38% from three". Fixed rules read it (`scout/live_search.py`), nothing is sent anywhere, and the page lists any words it couldn't use.
- **Player pages** show his season, how he compares with other D1 guards, forwards or centers, his last five games against the ones before, and every game he has played.
- **Shots** shows where he shoots from, how often they go in, and how many baskets a teammate set up, next to other D1 guards, forwards or centers. It comes from play-by-play, not Synergy, so there are no play types.
- **Report** puts his season into words: what he does well, where he's behind, how he scores and what to check on film. Fixed rules write it (`scout/live_report.py`), and it only shows if every number in it matches his stats.
- **Latest games** lists the best nights from the last day, three days or week with games.
- **Watchlist and compare**: save players with notes, or tick two or three to see them side by side. Notes save as you type, in one ignored file on your computer.

Results are sorted by points per game unless the search asks for a skill. The ScoutAgent score is shown last on each player, because it [did not beat points per game](docs/REAL_RESULTS.md) in the locked test. There are no sign, watch or pass calls on real people.

"Get the latest games" checks the source at most once a day, and finished games usually show up a day later. `python -m scripts.refresh_live_board` does the same from a terminal. If a download fails or the new files look broken, the last good board stays. The rules are in `scout/live.py`.

A refresh needs this project's private frozen scores for the [2027 live check](docs/LIVE_CHECK_2027.md), so it won't run from a fresh clone. That keeps 2027 data closed until the check is safely frozen.

### With or without an API key

Everything runs without one. Queries go through a keyword parser and reports come from a fixed template. The UI says which one produced each result. To use Claude, copy `.env.example` to `.env` and add your `ANTHROPIC_API_KEY`. Cached template reports get replaced with Claude reports the next time someone asks for them.

### Commands

| Command | What it does |
|---|---|
| `python -m scripts.generate_seed_data` | Rebuilds the 600-player dataset and loads DuckDB. Prints summaries and the planted rows. |
| `python -m scripts.evaluate_scoring` | Checks how many planted gems land in the top 50, and prints the top 10 with explanations. |
| `python -m scripts.try_queries ["query"]` | Parses and searches from the terminal. |
| `python -m scripts.warm_cache [n]` | Writes reports for the top n players ahead of a demo. |
| `python -m scripts.import_synergy_pdfs <folder> [--load]` | Reads real Synergy PDF exports (Overall and play types), checks them against the rules, and shows what they imply about the RATING cutoffs. |
| `python -m scripts.load_real_players --pdfs <folder> --template data/roster.csv` | Makes a roster CSV, pre-filled from the exports. |
| `python -m scripts.load_real_players --pdfs <folder> --roster data/roster.csv` | Loads real players from the roster and exports, scores them, and previews the rankings. |
| `SCOUT_DATASET=real uvicorn api.main:app --port 8000` | Runs the API on real players instead of synthetic ones. |
| `python -m scripts.validate_transfers --simulate` | Self-test of the transfer check on simulated data with known level factors. |
| `python -m scripts.validate_transfers --transfers data/transfers.csv` | Checks the scoring against real players who moved up to D1. |
| `python -m local_app` | Opens the real-player page, on this computer only. |
| `python -m scripts.export_static` | Builds the web version into `build/site`, including the page on the real-player test. |
| `python -m scripts.previews` | Redraws the pictures that show when someone shares a link to the site (needs Chrome). |
| `pytest -q` | Runs all the tests. One is skipped unless you have real Synergy exports. |

## The web version

https://anoopibrampur.github.io/scoutagent/ is a plain website on GitHub Pages. It opens right away, never goes to sleep, and rebuilds itself after every push.

GitHub Pages can't run Python, so the Python runs ahead of time. `scripts/export_static.py` scores all 600 players, writes and fact-checks their reports, and saves the results as files. The page in `web/` only reads those files. To build it and look at it locally:

```bash
.venv/bin/python -m scripts.export_static --parity build/parity.json
node --test tests/web/parity.test.mjs
python3 -m http.server 8530 --directory build/site   # then open http://localhost:8530
```

Search is the one part that has to run in the browser, so `web/search.js` is a second copy of the keyword parser and the ranking. Two copies can drift apart. To limit that, the patterns, weights and cutoff are exported from Python instead of retyped, and every build compares the two on 523 searches. If they disagree on a filter, a count or the order of players, nothing gets published. The build also stops if any report fails the fact-check.

The export generates its players from scratch every time and never loads real rosters or Synergy exports, so those can't end up on the public page. A test runs it with real mode switched on and checks that only the generated players come out.

There's no AI model behind the page. Reports come from the template, and searches go through the keyword parser. It can't import Synergy PDFs either. For any of that, run the Python app.

### Running the Python app

The Streamlit app and the real-player page run on your own computer, with the commands [above](#running-it-yourself). The web page is the only public version.

## UI design

### The web page and the real-player page

The web page (`web/`) is built around one picture. A hollow dot is the attention a player gets, a solid dot is his Translation, and the line between them is how overlooked he is. Every row of the list has one, a larger one sits at the top of each player's page, and it slides to the next player's numbers when you switch. The percentile chart and the real-player results use the same dots and lines.

- Before you search, the page shows the 12 most overlooked players in the demo. A search changes only the heading and the list, and everything above them stays put. Filter buttons over the list fill in from what was typed, and clicking them changes the search without knowing its words. Picking a player opens him beside the list. On a phone, he opens as his own screen with a Back link that returns to the same spot in the list. Every search and player has its own link you can send someone.
- Headlines, names and big numbers are in Big Shoulders ([SIL Open Font License](web/fonts/OFL.txt)). It's built into the stylesheet, so nothing loads from another site. Everything else uses the system font, whose digits line up in columns.
- Rows are separated by thin lines and space instead of cards. A call is always a word, with green for Sign and orange for Pass.
- The real-player page (`local_app/`) uses the same stylesheet. Its picture is points a game: a hollow dot for his earlier games and a solid one for his last five. `scout/live_page.py` works out every number, so the page only draws them.
- `tests/test_site_design.py` and `tests/test_local_design.py` check the rules: text is readable on every color in light and dark, every gray leans the same way, nothing scrolls sideways (Synergy's 22 columns show a few at a time), button text stays on one line, the keyboard outline is never hidden, problems are said in words, and every page has its own title and preview picture.

### The Streamlit app

The local app (`ui/app.py`, styles in `ui/style.css`) follows Apple's interface principles.

- The path is search, shortlist, player. The shortlist and the player sit side by side and the top match opens on its own. Synergy tables and the report sit one level down behind a segmented control, and the gate option lives in an Options menu.
- Text uses the system font, with tight spacing on the big headline, normal spacing on body text, and tabular numbers so stats line up.
- The search bar floats as a blurred, translucent layer that content scrolls under. Cards are soft fills, not boxes.
- The example searches rotate. A fresh page always shows the same three, so demos are predictable. After each search, or when you click More ideas, they swap to others from a pool of 14 that each show something different the search understands (a messy request, a height range, "D1-ready" sorting, a school name). Every one was checked to return real results.
- Buttons shrink slightly when pressed. Status shows up as small pills colored by meaning (green for fact-checked, orange for a concern, red for unverified) instead of full-width alert boxes.
- Colors are Apple's system colors for light and dark, set in `.streamlit/config.toml`, so the app follows your OS setting. Surfaces take their tint from the text color, so they stay readable even if Streamlit's theme and the OS disagree.
- The list and player stack when there isn't room for both, and the metric tiles wrap instead of truncating.
- It respects reduced motion, reduced transparency and higher contrast settings, and buttons are at least 44pt tall.
