"""Download the SportsDataverse files used to test ScoutAgent on real players.

    python -m scripts.fetch_real_data

Files go to data/real/ (gitignored: they name real people). What gets committed is
docs/real_data_manifest.csv: each file's size, SHA-256 and download date, because the
source replaces its files over time. Every file is checked against the SHA-256 GitHub
publishes for it, and an existing file is never silently replaced by a newer one.

Data: SportsDataverse (sportsdataverse.org), CC BY 4.0.
https://github.com/sportsdataverse/sportsdataverse-data/releases
"""

from __future__ import annotations

import csv
import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import httpx

from scout.config import DATA_DIR, PROJECT_ROOT

REAL_DIR = DATA_DIR / "real"
MANIFEST = PROJECT_ROOT / "docs" / "real_data_manifest.csv"
REPO = "sportsdataverse/sportsdataverse-data"
SEASONS = range(2014, 2027)  # a season is named for the year it ends
FIRST_BLOCKED_SEASON = 2027  # being played now; saved for the live check
FILES = {
    "espn_mens_college_basketball_player_boxscores": "player_box_{season}.parquet",
    "espn_mens_college_basketball_game_rosters": "game_rosters_{season}.parquet",
    "espn_mens_college_basketball_player_core": "player_core_{season}.parquet",
    "mbb_player_value": "mbb_player_value_{season}.parquet",
    "mbb_ratings": "mbb_ratings_{season}.parquet",
    "mbb_groups": "mbb_team_group_seasons_{season}.parquet",
}


def file_name(tag: str, season: int) -> str:
    """Name of one release file. Refuses the season being played now."""
    if season >= FIRST_BLOCKED_SEASON:
        raise ValueError(f"season {season} is blocked: it is saved for the live check")
    return FILES[tag].format(season=season)


def published(tag: str) -> dict[str, dict]:
    """GitHub's own record (size, digest, update time) of each file in a release."""
    url = f"https://api.github.com/repos/{REPO}/releases/tags/{tag}"
    r = httpx.get(url, timeout=60, follow_redirects=True).raise_for_status()
    return {a["name"]: a for a in r.json()["assets"]}


def fetch(tag: str, season: int, asset: dict) -> dict:
    """Download one file if we don't have it, check it, and return its manifest row."""
    path = REAL_DIR / file_name(tag, season)
    if not path.exists():
        url = f"https://github.com/{REPO}/releases/download/{tag}/{path.name}"
        body = httpx.get(url, timeout=120, follow_redirects=True).raise_for_status().content
        if f"sha256:{hashlib.sha256(body).hexdigest()}" != asset["digest"]:
            raise RuntimeError(f"{path.name}: checksum does not match the published one")
        path.write_bytes(body)
    return {"release": tag, "file": path.name, "bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "source_updated": asset["updated_at"], "downloaded": date.today().isoformat()}


def main() -> None:
    """Download everything missing, then write the manifest (or check against it)."""
    REAL_DIR.mkdir(parents=True, exist_ok=True)
    known = {}
    if MANIFEST.exists():
        with MANIFEST.open() as f:
            known = {r["file"]: r for r in csv.DictReader(f)}
    assets = {tag: published(tag) for tag in FILES}
    jobs = [(tag, season, assets[tag][file_name(tag, season)]) for tag in FILES for season in SEASONS]
    with ThreadPoolExecutor(6) as pool:
        rows = list(pool.map(lambda job: fetch(*job), jobs))
    changed = [r["file"] for r in rows if r["file"] in known and known[r["file"]]["sha256"] != r["sha256"]]
    if changed:
        raise SystemExit(f"These files differ from the committed manifest: {changed}")
    if not known:
        with MANIFEST.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
    print(f"{len(rows)} files, {sum(r['bytes'] for r in rows) / 1e6:.1f} MB, all match")


if __name__ == "__main__":
    main()
