"""The static web version: only synthetic players, numbers formatted once, search that agrees."""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess

import duckdb
import pytest

from scout.config import PROJECT_ROOT
from scout.sportsdataverse import REAL_DIR
from scripts import real_page
from scripts.export_static import INDEX_COLUMNS, add_version, export, split_fact, synergy_cell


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
        assert f"Translation {p['scores']['translation']}, Underrated {p['scores']['underrated']}" in p["report"]
        assert f"Attention {p['scores']['attention']} from " in " ".join(p["notes"])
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


def test_every_file_link_carries_the_same_version(site) -> None:
    pages = {p.name: p.read_text() for p in (site / "site").glob("*.html")}
    links = [link for text in pages.values() for link in re.findall(r'(?:href|src)="((?!https?:|data:|#)[^"]+\.(?:css|js|json)[^"]*)"', text)]
    links += re.findall(r'from "\./([^"]+)"', (site / "site/app.js").read_text())
    assert len(links) == 13 and len({link.partition("?v=")[2] for link in links}) == 1 and all("?v=" in link for link in links)
    assert all((site / "site" / link.partition("?")[0]).is_file() for link in links)
    assert "fetch(path + version)" in (site / "site/app.js").read_text()


def test_the_version_changes_with_any_file(tmp_path) -> None:
    def build(folder, styles: str) -> str:
        shutil.copytree(PROJECT_ROOT / "web", folder)
        (folder / "style.css").write_text(styles)
        return add_version(folder)
    assert build(tmp_path / "a", "a") == build(tmp_path / "b", "a") != build(tmp_path / "c", "b")


# --------------------------------------------------------------------------- the real-player test page
def test_the_real_player_page_shows_the_committed_result(site) -> None:
    page = re.sub("</?code>", "", html.unescape((site / "site/real-players.html").read_text()))
    r = read(real_page.RESULT)
    main, quarter = real_page.by_score(r, real_page.MAIN), real_page.by_score(r, real_page.QUARTER)
    assert "{{" not in page and "did not beat points per game" in page and "860 real players" in page
    for s, label in real_page.LABELS.items():
        line = next(x for x in page.splitlines() if f'<th scope="row">{label}</th>' in x)
        assert f"{main[s]['measure']:.3f} [" in line and f"{100 * quarter[s]['rate']:.0f}% [" in line
    assert "trailed by 0.080 in rank correlation (95% interval 0.008 to 0.151 worse)" in page and "+0.002 (95% interval −0.044 to +0.053)" in page
    assert "(0.216, 95% interval 0.145 to 0.282)" in page and "(0.147, 95% interval 0.075 to 0.216)" in page
    for home in ("index.html", "real-players.html"):  # claims the test doesn't support
        text = (site / "site" / home).read_text().lower()
        assert not [w for w in ("hold up at d1", "should translate", "as good as", "no better than", "matched", "tied ", "proven") if w in text]
    assert 'href="real-players.html"' in (site / "site/index.html").read_text()


def test_only_named_totals_can_reach_the_page(tmp_path) -> None:
    r = read(real_page.RESULT)
    r["players"] = [{"name": "Planted Realname"}]
    r[real_page.MAIN][0]["best_player"] = "Planted Realname"
    r["Planted Realname"] = 1
    (tmp_path / "result.json").write_text(json.dumps(r))
    shutil.copy(PROJECT_ROOT / "web/real-players.html", tmp_path)
    real_page.fill(tmp_path / "real-players.html", tmp_path / "result.json")
    assert "Planted" not in (tmp_path / "real-players.html").read_text()


@pytest.mark.parametrize("change", ["missing score", "missing file", "a win", "off the chart", "stray blank"])
def test_a_page_that_would_be_wrong_stops_the_build(tmp_path, change) -> None:
    r = read(real_page.RESULT)
    refitted = real_page.by_score(r, real_page.MAIN)["refitted"]
    if change == "missing score":
        r[real_page.MAIN] = [x for x in r[real_page.MAIN] if x["score"] != "box_bpm"]
    if change == "a win":
        refitted["edge_low"] = 0.01
    if change == "off the chart":
        refitted["edge_high"] = 0.5
    if change != "missing file":
        (tmp_path / "result.json").write_text(json.dumps(r))
    page = (PROJECT_ROOT / "web/real-players.html").read_text()
    (tmp_path / "page.html").write_text(page + ("{{oops}}" if change == "stray blank" else ""))
    with pytest.raises(real_page.PageError):
        real_page.fill(tmp_path / "page.html", tmp_path / "result.json")


def real_names_in(folder, names: set[str]) -> dict[str, set[str]]:
    """File -> the real names in it. Compares runs of 2 to 5 words, so it is quick over many files."""
    found = {}
    for f in folder.rglob("*"):
        if f.is_file() and f.suffix != ".png":  # pictures are drawn from the made-up players: scripts/previews.py
            words = re.findall(r"[^\W_][\w'’.-]*", html.unescape(f.read_text()))
            runs = {" ".join(words[i:i + n]).rstrip(".,'’-") for n in range(2, 6) for i in range(len(words) - n + 1)}
            if hit := runs & names:
                found[str(f.relative_to(folder))] = hit
    return found


def test_the_name_scan_finds_a_planted_name(tmp_path) -> None:
    (tmp_path / "a.json").write_text('{"t":["Someone Else","D\'Planted O&#39;Real-Name Jr."]}')
    assert real_names_in(tmp_path, {"D'Planted O'Real-Name Jr", "Not Here"}) == {"a.json": {"D'Planted O'Real-Name Jr"}}


@pytest.mark.skipif(not list(REAL_DIR.glob("player_box_*.parquet")), reason="needs the real rosters, which stay on one Mac")
def test_no_real_player_name_reaches_the_site(site) -> None:
    files = [str(f) for f in [*REAL_DIR.glob("player_box_*.parquet"), *REAL_DIR.glob("live/current/player_box_*.parquet")]]
    names = {n.strip().rstrip(".") for (n,) in duckdb.sql(
        f"select distinct athlete_display_name from read_parquet({files}, union_by_name=true) where athlete_display_name is not null").fetchall()}
    names = {n for n in names if " " in n and all(re.search(r"[^\W\d_]", w) for w in n.split())}  # the source has fillers like "3 3"
    assert len(names) > 50_000 and real_names_in(site / "site", names) == {}
