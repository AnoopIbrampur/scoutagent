"""A private board of this season's D1 players, for the local app only.

The only code that may open 2027 files. scout.sportsdataverse still refuses them, because that season
is saved for the live check in docs/LIVE_CHECK_2027.md. This board opens them under three rules:

  * Only after the live check is frozen: its record is committed and the private scores match its hash.
  * Only the files Anoop approved: box scores, rosters, bios, ratings and conferences.
  * Nothing here feeds back. No weights change, and nothing is compared with 2026 scores.

refresh() downloads what changed, builds the board in a side folder, and swaps it in only if everything
worked, so a failure leaves the last good board alone. Everything stays in data/real/live/ (gitignored).

Data: SportsDataverse (sportsdataverse.org), CC BY 4.0.
https://github.com/sportsdataverse/sportsdataverse-data/releases
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import httpx

from scout.config import PROJECT_ROOT
from scout.sportsdataverse import REAL_DIR, REPO, published

LIVE_SEASON = 2027
LIVE_DIR = REAL_DIR / "live"
FROZEN_CHECK = PROJECT_ROOT / "docs" / "live_check_2027.json"
FROZEN_SCORES = REAL_DIR / "live_check_2027_scores.csv"
FILES = {  # view -> (release, file)
    "box": ("espn_mens_college_basketball_player_boxscores", f"player_box_{LIVE_SEASON}.parquet"),
    "listing": ("espn_mens_college_basketball_rosters", f"rosters_{LIVE_SEASON}.parquet"),
    "core": ("espn_mens_college_basketball_player_core", f"player_core_{LIVE_SEASON}.parquet"),
    "rating": ("mbb_ratings", f"mbb_ratings_{LIVE_SEASON}.parquet"),
    "grp": ("mbb_groups", f"mbb_team_group_seasons_{LIVE_SEASON}.parquet"),
}


class LiveBoardError(RuntimeError):
    """The board could not be refreshed. The last good one is still in place."""


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: Any) -> None:
    """Write a file in one step, so a crash can't leave half of one."""
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, indent=1))
    os.replace(temp, path)


def require_frozen_check() -> None:
    """Refuse 2027 data until the live check is frozen, and if its private scores have changed since."""
    if not FROZEN_CHECK.exists() or not FROZEN_SCORES.exists():
        raise LiveBoardError("The 2027 live check isn't frozen, so 2027 files stay closed.")
    if sha(FROZEN_SCORES) != json.loads(FROZEN_CHECK.read_text())["scores_sha256"]:
        raise LiveBoardError("The live check's saved scores don't match their committed hash.")


# --------------------------------------------------------------------------- refresh
def current(folder: Path) -> Path | None:
    """Where the last good board is: 'previous' only matters if a swap was cut off halfway."""
    return next((folder / d for d in ("current", "previous") if (folder / d / "board.json").exists()), None)


def status(folder: Path) -> dict[str, Any]:
    """When the source was last checked, and the last problem if that came later."""
    path = folder / "status.json"
    return json.loads(path.read_text()) if path.exists() else {}


def collect(folder: Path, staging: Path) -> list[str]:
    """Fill the staging folder with every file at its published version. Returns the names that changed."""
    have = current(folder)

    def one(item: tuple[str, str]) -> str | None:
        tag, name = item
        asset = published(tag)[name]
        want, new = asset["digest"].removeprefix("sha256:"), staging / name
        if new.exists() and sha(new) == want:  # already fetched by a refresh that failed later on
            return name
        if have and (have / name).exists() and sha(have / name) == want:
            shutil.copy2(have / name, new)
            return None
        url = f"https://github.com/{REPO}/releases/download/{tag}/{name}"
        new.write_bytes(httpx.get(url, timeout=120, follow_redirects=True).raise_for_status().content)
        if sha(new) != want:
            new.unlink()
            raise LiveBoardError(f"{name}: checksum does not match the published one")
        return name

    with ThreadPoolExecutor(len(FILES)) as pool:
        return [n for n in pool.map(one, FILES.values()) if n]


def swap(folder: Path, staging: Path) -> None:
    """Make the staging folder current. The board before it is kept as 'previous'."""
    if (folder / "current").exists():
        shutil.rmtree(folder / "previous", ignore_errors=True)
        (folder / "current").rename(folder / "previous")
    staging.rename(folder / "current")


def refresh(build: Callable[[Path], dict[str, Any]], folder: Path = LIVE_DIR, rebuild: bool = False,
            now: datetime | None = None) -> str:
    """Check the source at most once a day and rebuild if a file changed. Returns what happened.

    A failed try doesn't use up the day. rebuild=True rebuilds from the files already here, offline.
    """
    require_frozen_check()
    now = now or datetime.now().astimezone()
    folder.mkdir(parents=True, exist_ok=True)
    seen, have, staging = status(folder), current(folder), folder / "next"
    if not rebuild and have and seen.get("checked_at", "")[:10] == now.date().isoformat():
        return "Already checked today, so nothing was downloaded."
    try:
        staging.mkdir(exist_ok=True)
        if rebuild:
            if not have:
                raise LiveBoardError("There are no files here to rebuild from.")
            for _, name in FILES.values():
                shutil.copy2(have / name, staging / name)
            changed = []
        else:
            changed = collect(folder, staging)
            if not changed and have:
                shutil.rmtree(staging)
                write_json(folder / "status.json", {"checked_at": now.isoformat(timespec="seconds")})
                return "Checked: the source hasn't changed."
        board = build(staging)
        old = json.loads((have / "board.json").read_text()) if have else None
        check_board(board, old)
        write_json(staging / "board.json", board)
    except Exception as e:  # whatever went wrong, the last good board stays and says so
        write_json(folder / "status.json", seen | {"failed_at": now.isoformat(timespec="seconds"), "problem": str(e)[:300]})
        raise LiveBoardError(f"{e} The last good board was kept." if have else str(e)) from e
    swap(folder, staging)
    if rebuild:  # not a check, so the last check and any failure since stay on record
        return f"Rebuilt from the files already here: {len(board['players']):,} players."
    write_json(folder / "status.json", {"checked_at": now.isoformat(timespec="seconds")})
    return f"Downloaded {len(changed)} changed file(s): {len(board['players']):,} players, games through {board['latest_game']}."


def check_board(board: dict[str, Any], old: dict[str, Any] | None) -> None:
    """Refuse a board that looks broken: too few teams, or fewer players or older games than the last one."""
    if board["teams"] < 0.95 * board["d1_teams"]:
        raise LiveBoardError(f"Only {board['teams']} of {board['d1_teams']} D1 teams have games in the new files.")
    if old and board["latest_game"] < old["latest_game"]:
        raise LiveBoardError(f"The new files stop at {board['latest_game']}, before the last board's {old['latest_game']}.")
    if old and len(board["players"]) < 0.95 * len(old["players"]):
        raise LiveBoardError(f"The new files have {len(board['players']):,} players, down from {len(old['players']):,}.")
