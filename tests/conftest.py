"""Shared by the real-player tests. No test may touch the real watchlist, or use up the one download a day."""

from __future__ import annotations

import pytest

from scout import live
from tests.league import League, write_live


@pytest.fixture(autouse=True)
def not_the_real_data(tmp_path_factory, monkeypatch) -> None:
    monkeypatch.setattr(live, "LIVE_DIR", tmp_path_factory.mktemp("no-real-data") / "live")


@pytest.fixture(scope="module")
def league(tmp_path_factory):
    lg = League(range(2027, 2028))
    lg.play(1, 2027, 3, minutes=5)                       # 50 minutes
    lg.play(2, 2027, 8, minutes=None)                    # listed, never played
    lg.play(3, 2027, 3, label="NA")                      # no position anywhere
    lg.play(4, 2027, 99)                                 # not a D1 team
    lg.play(5, 2027, 2, minutes=30, games=range(7))      # last played December 22,
    lg.play(5, 2027, 2, minutes=None, games=range(7, 10))  # then listed but on the bench
    lg.play(6, 2027, 2, minutes=30, games=range(3, 10))  # only 150 minutes two weeks ago
    folder = tmp_path_factory.mktemp("live") / "current"
    write_live(folder, lg)
    return folder, lg


@pytest.fixture(scope="module")
def board(league):
    return live.build_board(league[0])
