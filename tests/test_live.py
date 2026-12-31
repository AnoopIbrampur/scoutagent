"""The live board's refresh, tested with a fake download server. No network, no real names."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta

import pytest

from scout import live, watchlist

NOW = datetime(2027, 1, 2, 9, 0).astimezone()


class Source:
    """Stands in for GitHub: file contents, plus a list of what was downloaded."""

    def __init__(self) -> None:
        self.files = {name: f"{name} v1".encode() for _, name in live.FILES.values()}
        self.downloads: list[str] = []
        self.broken: set[str] = set()
        self.lying: set[str] = set()

    def published(self, tag: str) -> dict[str, dict]:
        return {n: {"digest": "sha256:" + hashlib.sha256(self.files[n]).hexdigest()} for t, n in live.FILES.values() if t == tag}

    def get(self, url: str, **_):
        name = url.rsplit("/", 1)[1]
        self.downloads.append(name)
        if name in self.broken:
            raise live.httpx.ConnectError("no network")
        body = b"tampered" if name in self.lying else self.files[name]
        return live.httpx.Response(200, content=body, request=live.httpx.Request("GET", url))


def build(folder) -> dict:
    text = (folder / "player_box_2027.parquet").read_text()
    return {"version": live.VERSION, "players": [{"text": text}] * 100, "teams": 360, "d1_teams": 364, "latest_game": "2027-01-01"}


@pytest.fixture()
def source(tmp_path, monkeypatch):
    s = Source()
    monkeypatch.setattr(live, "published", s.published)
    monkeypatch.setattr(live.httpx, "get", s.get)
    monkeypatch.setattr(live, "FROZEN_CHECK", tmp_path / "check.json")
    monkeypatch.setattr(live, "FROZEN_SCORES", tmp_path / "scores.csv")
    (tmp_path / "scores.csv").write_text("frozen")
    (tmp_path / "check.json").write_text(json.dumps({"scores_sha256": hashlib.sha256(b"frozen").hexdigest()}))
    return s


def shown(folder) -> str:
    return json.loads((live.current(folder) / "board.json").read_text())["players"][0]["text"]


def test_only_the_approved_files_are_listed() -> None:
    assert sorted(n for _, n in live.FILES.values()) == [
        "mbb_ratings_2027.parquet", "mbb_team_group_seasons_2027.parquet", "player_box_2027.parquet",
        "player_core_2027.parquet", "rosters_2027.parquet", "shots_2027.parquet"]


@pytest.mark.parametrize("damage", ["check.json", "scores.csv", "edit"])
def test_nothing_is_downloaded_until_the_live_check_is_frozen(source, tmp_path, damage) -> None:
    (tmp_path / "scores.csv").write_text("changed") if damage == "edit" else (tmp_path / damage).unlink()
    with pytest.raises(live.LiveBoardError, match="live check"):
        live.refresh(build, tmp_path / "live", now=NOW)
    assert not source.downloads and not (tmp_path / "live").exists()


def test_one_check_a_day_and_only_changed_files(source, tmp_path) -> None:
    folder = tmp_path / "live"
    live.refresh(build, folder, now=NOW)
    assert sorted(source.downloads) == sorted(source.files)

    source.files["player_box_2027.parquet"] = b"v2"
    assert "Already checked today" in live.refresh(build, folder, now=NOW + timedelta(hours=5))
    assert len(source.downloads) == 6

    source.downloads.clear()
    live.refresh(build, folder, now=NOW + timedelta(days=1))
    assert source.downloads == ["player_box_2027.parquet"] and shown(folder) == "v2"

    source.downloads.clear()
    assert "hasn't changed" in live.refresh(build, folder, now=NOW + timedelta(days=2))
    assert not source.downloads and live.status(folder)["checked_at"][:10] == "2027-01-04"


def test_notes_survive_every_kind_of_refresh(source, tmp_path) -> None:
    folder = tmp_path / "live"
    live.refresh(build, folder, now=NOW)
    watchlist.set_note(folder, "1-2027-1", "Left hand is better than it looks")
    saved = (folder / "watchlist.json").read_bytes()
    kept = lambda: (folder / "watchlist.json").read_bytes() == saved  # noqa: E731

    source.files["player_box_2027.parquet"] = b"v2"
    live.refresh(build, folder, now=NOW + timedelta(days=1))
    assert shown(folder) == "v2" and kept()                                   # new files swapped in
    live.refresh(build, folder, now=NOW + timedelta(days=2))
    assert kept()                                                             # nothing new
    live.refresh(build, folder, rebuild=True, now=NOW + timedelta(days=2))
    assert kept()                                                             # rebuilt offline
    source.files["player_box_2027.parquet"] = b"v3"
    source.broken.add("player_box_2027.parquet")
    with pytest.raises(live.LiveBoardError):
        live.refresh(build, folder, now=NOW + timedelta(days=3))
    assert shown(folder) == "v2" and kept()                                   # failed halfway


@pytest.mark.parametrize("trouble", ["network", "digest", "build", "older", "fewer", "teams"])
def test_any_failure_keeps_the_last_good_board(source, tmp_path, trouble) -> None:
    folder, later = tmp_path / "live", NOW + timedelta(days=1)
    live.refresh(build, folder, now=NOW)
    good = {f.name: f.read_bytes() for f in (folder / "current").iterdir()}
    source.files |= {"player_box_2027.parquet": b"v2", "rosters_2027.parquet": b"r2"}
    source.downloads.clear()
    source.broken = {"rosters_2027.parquet"} if trouble == "network" else set()
    source.lying = {"rosters_2027.parquet"} if trouble == "digest" else set()
    bad = {"build": lambda f: 1 / 0, "older": lambda f: build(f) | {"latest_game": "2026-12-01"},
           "fewer": lambda f: build(f) | {"players": [{}] * 90}, "teams": lambda f: build(f) | {"teams": 200}}

    with pytest.raises(live.LiveBoardError, match="last good board was kept"):
        live.refresh(bad.get(trouble, build), folder, now=later)
    assert {f.name: f.read_bytes() for f in (folder / "current").iterdir()} == good
    assert live.status(folder)["failed_at"][:10] == "2027-01-03" and live.status(folder)["checked_at"][:10] == "2027-01-02"

    # Trying again the same day works, and doesn't fetch what already arrived safely.
    source.broken, source.lying = set(), set()
    source.downloads.clear()
    live.refresh(build, folder, now=later + timedelta(hours=1))
    assert source.downloads == (["rosters_2027.parquet"] if trouble in ("network", "digest") else [])
    assert shown(folder) == "v2" and "problem" not in live.status(folder)


def test_a_board_from_older_code_is_rebuilt(source, tmp_path) -> None:
    folder = tmp_path / "live"
    live.refresh(lambda f: build(f) | {"version": live.VERSION - 1}, folder, now=NOW)
    assert live.outdated(folder)
    source.downloads.clear()
    assert "Rebuilt" in live.refresh(build, folder, now=NOW + timedelta(hours=1))  # today's check is used up
    assert not live.outdated(folder) and not source.downloads
    live.refresh(lambda f: build(f) | {"version": live.VERSION - 1}, folder, rebuild=True, now=NOW)
    assert "Downloaded 0" in live.refresh(build, folder, now=NOW + timedelta(days=1))  # a new day: checked and rebuilt
    assert not live.outdated(folder) and not source.downloads and live.status(folder)["checked_at"][:10] == "2027-01-03"


def test_a_swap_cut_off_halfway_still_shows_a_board(source, tmp_path) -> None:
    folder = tmp_path / "live"
    live.refresh(build, folder, now=NOW)
    (folder / "current").rename(folder / "previous")
    assert "v1" in shown(folder)
    source.files["player_box_2027.parquet"] = b"v2"
    live.refresh(build, folder, now=NOW + timedelta(days=1))
    assert shown(folder) == "v2"


def test_rebuild_uses_no_network_and_does_not_count_as_a_check(source, tmp_path) -> None:
    folder = tmp_path / "live"
    live.refresh(build, folder, now=NOW)
    source.downloads.clear()
    live.refresh(lambda f: build(f) | {"note": "new code"}, folder, rebuild=True, now=NOW + timedelta(days=1))
    assert json.loads((folder / "current" / "board.json").read_text())["note"] == "new code"
    assert not source.downloads and live.status(folder)["checked_at"][:10] == "2027-01-02"
