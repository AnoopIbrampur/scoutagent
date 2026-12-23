"""The static web version: only synthetic players, numbers formatted once, search that agrees."""

from __future__ import annotations

import json
import os
import shutil
import subprocess

import pytest

from scout.config import PROJECT_ROOT
from scripts.export_static import INDEX_COLUMNS, export, split_fact, synergy_cell


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    """A small build, made while the environment asks for real data (which must be ignored)."""
    tmp = tmp_path_factory.mktemp("static")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("SCOUT_DATASET", "real")
        assert export(tmp / "site", tmp / "parity.json", limit=4, workers=2) == 4
    return tmp


def read(path):
    return json.loads(path.read_text())


def test_only_the_synthetic_players_are_exported(site) -> None:
    index = read(site / "site/data/index.json")
    assert len(index["players"]) == 600
    assert all(len(row) == len(index["columns"]) for row in index["players"])
    assert index["columns"][:len(INDEX_COLUMNS)] == INDEX_COLUMNS
    from scripts.generate_seed_data import generate_players
    assert {row[1] for row in index["players"]} == set(generate_players()[0]["name"])


def test_player_page_agrees_with_its_report(site) -> None:
    for path in (site / "site/data/players").glob("*.json"):
        p = read(path)
        tiles = {label: value for label, value, _ in p["tiles"]}
        assert f"Translation {tiles['Translation']}, Underrated {tiles['Underrated']}" in p["report"]
        assert all(f"{what}: {detail}" in p["report"] for what, detail in p["reasons"])
        assert p["call"] in ("Sign", "Watch", "Pass") and p["fits"] and p["synergy"]["tables"]["offense"]
        assert "API key" not in json.dumps(p)  # server-side notes mean nothing on a static page


def test_patterns_have_no_syntax_old_safari_rejects(site) -> None:
    rules = json.dumps(read(site / "site/data/index.json")["rules"])
    assert "(?<!" not in rules and "(?<=" not in rules and "(?P" not in rules


def test_formatting_helpers() -> None:
    assert split_fact("Assists per 40 14.1: 99th percentile") == ["Assists per 40 14.1", "99th percentile"]
    assert [synergy_cell(k, v) for k, v in [("ppp", 1.0), ("ssm", 0.1), ("fg_pct", 0.5), ("ppp_rank", 92.0),
                                            ("poss", 12), ("rating", None)]] == ["1.000", "+0.10", "50.0%", "92%", "12", "–"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_page_search_matches_python(site) -> None:
    env = os.environ | {"SITE_DIR": str(site / "site"), "PARITY_FILE": str(site / "parity.json")}
    run = subprocess.run(["node", "--test", "tests/web/parity.test.mjs"], cwd=PROJECT_ROOT, env=env,
                         capture_output=True, text=True)
    assert run.returncode == 0, run.stdout[-3000:]
