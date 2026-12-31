"""Refresh the private live board of this season's D1 players.

    python -m scripts.refresh_live_board             # checks the source at most once a day
    python -m scripts.refresh_live_board --rebuild   # rebuild from the files already here, no download

Then open the page, which only this computer can reach:

    python -m local_app

See scout/live.py for the rules it follows.
"""

from __future__ import annotations

import argparse

from scout.live import LiveBoardError, build_board, refresh


def main() -> None:
    """Refresh, and say in one line what happened."""
    parser = argparse.ArgumentParser(description="Refresh the live board")
    parser.add_argument("--rebuild", action="store_true", help="rebuild from the files already here")
    try:
        print(refresh(build_board, rebuild=parser.parse_args().rebuild))
    except LiveBoardError as e:
        raise SystemExit(f"Not refreshed. {e}") from e


if __name__ == "__main__":
    main()
