"""Download the SportsDataverse files used to test ScoutAgent on real players.

    python -m scripts.fetch_real_data

See scout/sportsdataverse.py for what is downloaded, what is refused, and the credit line.
"""

from __future__ import annotations

from scout.sportsdataverse import download


def main() -> None:
    """Download everything missing and check every file against the committed manifest."""
    rows = download()
    print(f"{len(rows)} files, {sum(r['bytes'] for r in rows) / 1e6:.1f} MB, all match")


if __name__ == "__main__":
    main()
