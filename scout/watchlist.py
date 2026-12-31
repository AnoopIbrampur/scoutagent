"""Players Anoop is following, with notes. One small file in data/real/live/ (gitignored), so it never leaves this Mac.

It sits beside the board, not inside it, so a refresh can't touch it.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from scout.live import write_json

NAME = "watchlist.json"


def load(folder: Path) -> dict[str, dict[str, str]]:
    """{player_id: {"note": ..., "added": ...}}, in the order they were added.

    A damaged file raises instead of reading as empty, because the next save would then erase every note.
    """
    path = folder / NAME
    return json.loads(path.read_text()) if path.exists() else {}


def add(folder: Path, player_id: str, today: date | None = None) -> None:
    saved = load(folder)
    if player_id not in saved:
        write_json(folder / NAME, saved | {player_id: {"note": "", "added": (today or date.today()).isoformat()}})


def remove(folder: Path, player_id: str) -> None:
    write_json(folder / NAME, {k: v for k, v in load(folder).items() if k != player_id})


def set_note(folder: Path, player_id: str, note: str) -> None:
    """Save a note. Writing one also adds him, so a note can never be lost by forgetting to."""
    add(folder, player_id)
    saved = load(folder)
    saved[player_id]["note"] = note.strip()
    write_json(folder / NAME, saved)
