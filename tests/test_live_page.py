"""The real-player page's data and its server, on a made-up 2027 season. No network, no real names."""

from __future__ import annotations

import json
import re
import shutil
from datetime import date

import pandas as pd
import pytest
from starlette.testclient import TestClient

from local_app import server
from scout import live, live_page, watchlist
from scout.config import PROJECT_ROOT

LATEST = date(2027, 1, 12)  # the league plays weekly from November 10
HOME = "http://127.0.0.1:8622"
SAVE = {server.OURS: "1"}


@pytest.fixture()
def site(league, board, tmp_path, monkeypatch):
    """The server over a made-up board. Call it to open the page, with any changes to the board or the last check."""
    folder = tmp_path / "live"
    shutil.copytree(league[0], folder / "current")
    monkeypatch.setattr(live, "LIVE_DIR", folder)
    # half the league plays in a power conference
    known = [p | {"conference": "sec" if p["place"] in ("Place 1", "Place 2", "Place 3") else "mvc"} for p in board["players"]]

    def open_it(status: dict | None = None, today: date = LATEST, headers: dict | None = None, who: str = "127.0.0.1", at: str = HOME, **changes) -> TestClient:
        live_page._load.cache_clear()
        live_page._nights.cache_clear()
        (folder / "current" / "board.json").write_text(json.dumps(board | {"players": known} | changes))
        (folder / "status.json").write_text(json.dumps(status or {"checked_at": "2027-01-13T08:00:00-05:00"}))
        return TestClient(server.create_app(lambda: today), base_url=at, client=(who, 50000), headers=headers or {}, raise_server_exceptions=False)

    return open_it


@pytest.fixture()
def players(board) -> pd.DataFrame:
    return pd.DataFrame(board["players"])


def get(app: TestClient, path: str, **params) -> dict:
    r = app.get(f"/api/{path}", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def words(x) -> str:
    """Every piece of text in an answer."""
    if isinstance(x, dict):
        return " ".join(words(v) for v in x.values())
    return " ".join(map(words, x)) if isinstance(x, list) else str(x)


# --------------------------------------------------------------------------- the lists
def test_opens_on_the_top_scorers_outside_the_power_conferences(site, players) -> None:
    page = get(site(), "search", limit=500)
    smaller = players[~players["place"].isin(["Place 1", "Place 2", "Place 3"]) & (players["sample"] == "full")]
    assert page["total"] == len(page["rows"]) == len(smaller) > 0 and {r["id"] for r in page["rows"]} == set(smaller["player_id"])
    points = [float(r["main"]) for r in page["rows"]]
    assert points == sorted(points, reverse=True) and page["main"] == "Points" and page["beside"] == "Minutes"
    assert page["facts"] == [] and "outside the power conferences" in page["title"] and "ranked by points per game" in page["said"]


def test_searching_sorting_and_small_samples(site, players) -> None:
    app = site()
    page = get(app, "search", q="centers", sort="Rebounds", limit=500)
    centers = players[(players["position"] == "C") & (players["sample"] == "full")]
    assert {r["id"] for r in page["rows"]} == set(centers["player_id"]) and page["facts"] == [] and page["filters"]["positions"] == ["C"]
    boards = [float(r["main"]) for r in page["rows"]]
    assert boards == sorted(boards, reverse=True) and page["main"] == "Rebounds" and "ranked by rebounds" in page["said"]

    small = players[players["sample"] == "small"].iloc[0]
    page = get(app, "search", q=small["position"], limit=500)
    assert small["player_id"] not in {r["id"] for r in page["rows"]} and page["hidden"] == "1 more has under 200 minutes."
    assert small["player_id"] in {r["id"] for r in get(app, "search", q=small["position"], small=True, limit=500)["rows"]}
    recent = get(app, "search", q="guards and forwards", recent=True, limit=500)["rows"]
    old = players[players["last_game"] < "2026-12-30"]
    assert len(old) and recent and not {r["id"] for r in recent} & set(old["player_id"])


def test_every_filter_works_and_an_unknown_one_is_refused(site, players) -> None:
    app = site()
    for group in get(app, "start")["filters"]:
        for part in group["parts"]:
            for value, *_ in part["options"]:
                sent = {part["key"]: [value] if part["kind"] == "many" else {value: 5} if part["kind"] == "numbers" else value or ("" if part["key"] == "where" else None)}
                page = get(app, "search", f=json.dumps(sent))
                assert page["title"] and (page["rows"] or page["empty"])
    page = get(app, "search", q="guards", f=json.dumps({"positions": ["C"]}), limit=500)
    assert {r["id"] for r in page["rows"]} == set(players[(players["position"] == "C") & (players["sample"] == "full")]["player_id"]) and page["title"] == "Centers"
    for bad in ('{"positions": ["X"]}', '{"where": "nowhere"}', '{"name": "x"}', "not json", '{"stats": {"points_pg": "NaN"}}'):
        assert app.get("/api/search", params={"f": bad}).status_code == 409


def test_every_menu_choice_ranks_by_what_it_says(site, players) -> None:
    app, by_id = site(), players.set_index("player_id")
    for label, column in live_page.SORTS.items():
        rows = get(app, "search", q="guards", sort=label, limit=500)["rows"]
        values = by_id.loc[[r["id"] for r in rows], column or "points_pg"].astype(float)
        if column in live.TRIES:  # a percentage on too few tries goes last
            tries, least = live.TRIES[column]
            values = values.where(by_id.loc[values.index, tries] >= least)
        assert values.dropna().is_monotonic_decreasing and values.isna().sum() == values.isna().tail(values.isna().sum()).sum(), label
    assert app.get("/api/search", params={"sort": "Vibes"}).status_code == 409


def test_a_search_it_cannot_use_says_so(site) -> None:
    app = site()
    page = get(app, "search", q="lefty with a high motor")
    assert "didn't match anything" in page["empty"][0] and "lefty" in page["unused"] and not page["rows"]
    assert get(app, "search", q="guard scoring 90+")["empty"][0] == "Nobody matches"
    assert "only covers D1" in get(app, "search", q="D2 guard")["warning"]
    assert get(app, "search", q="guard with bounce")["unused"] == ["bounce"]


def test_more_rows_carry_on_where_the_list_stopped(site) -> None:
    app = site()
    whole = get(app, "search", limit=30)["rows"]
    assert get(app, "search", limit=10)["rows"] + get(app, "search", first=10, limit=20)["rows"] == whole
    assert [r["rank"] for r in whole] == list(range(1, 31))


def test_the_picture_shows_earlier_games_and_the_last_five(site, players) -> None:
    app, by_id = site(), players.set_index("player_id")
    page = get(app, "search", q="everyone in the sec or mvc", small=True, limit=500)
    assert page["scale"] >= players[["earlier_points", "last_points"]].max().max()
    drawn = blank = 0
    for r in page["rows"]:
        p = by_id.loc[r["id"]]
        if pd.isna(p["trend"]):
            blank += 1
            assert r["a"] is None and r["none"].endswith("so far")
        else:
            drawn += 1
            assert r["a"] == pytest.approx(100 * p["earlier_points"] / page["scale"], abs=.01) and r["b_text"] == f"{p['last_points']:.1f}"
    assert drawn and blank


def test_latest_games_lead_with_the_best_night(site, league) -> None:
    app = site()
    one, week = get(app, "latest", limit=500), get(app, "latest", days=7, everywhere=True, limit=500)
    points = [int(r["main"]) for r in one["rows"]]
    assert points == sorted(points, reverse=True) and len({r["game"][:6] for r in one["rows"]}) == 1
    assert not any(place in r["sub"] for r in one["rows"] for place in ("Place 1,", "Place 2,", "Place 3,"))  # the power conference
    assert week["total"] == len(week["rows"]) > len(one["rows"]) and any("Place 1," in r["sub"] for r in week["rows"])
    best, box = one["rows"][0], pd.DataFrame(league[1].box)
    his = box[(box["athlete_id"] == int(best["id"].split("-")[0])) & (box["minutes"] > 0)].sort_values("game_date").iloc[-1]
    assert best["main"] == f"{his['points']:.0f}" and f"{his['rebounds']:.0f} reb, {his['assists']:.0f} ast" in best["line"]
    assert best["tag"] == f"{his['points']:.0f} points {best['game'][7:].split(',')[0].replace('vs', 'against')} on Jan 12"


# --------------------------------------------------------------------------- one player, and side by side
def test_a_player_page_has_his_numbers_and_games(site, league, players) -> None:
    app = site()
    top = get(app, "search")["rows"][0]
    page, p = get(app, f"player/{top['id']}"), players.set_index("player_id").loc[top["id"]]
    assert page["points"] == top["main"] == f"{p['points_pg']:.1f}" and page["name"] == p["name"]
    assert page["box"][0] == ["Minutes", f"{p['minutes_pg']:.1f}"] and [k for k, _ in page["box"]][-1] == "TS%" and len(page["box"]) == 8
    assert page["facts"].startswith(f"Started {p['starts']} of {p['games']} games") and page["meta"].endswith("Missouri Valley, junior")
    log = live.game_log(league[0], top["id"])
    assert [int(g[3][1]) for g in page["log"]] == list(log["points"]) and page["log_columns"][1] == "Pts"
    assert [r[0] for r in page["lately"]["rows"]] == ["Points", "Minutes", "Rebounds", "Assists"]
    assert page["lately"]["rows"][0][1:3] == [f"{p['last_points']:.1f}", f"{p['earlier_points']:.1f}"]
    assert {c[0] for c in page["chart"]} | set(re.findall(r"3P%|FT%", page["chart_note"])) == set(live_page.NAMES.values())


def test_a_small_sample_is_said_in_words(site, players) -> None:
    small = players[players["sample"] == "small"].iloc[0]
    page = get(site(), f"player/{small['player_id']}")
    assert page["small"] == f"Small sample: {small['minutes']:.0f} minutes" and page["chart"] == []
    assert "comparison starts at 200 minutes" in page["chart_note"]
    seven = get(site(), "player/5-2027-2")["lately"]
    assert "needs 10 games" in seven["none"] and "He has played 7" in seven["none"]


def test_an_unknown_player_is_a_sentence_not_a_crash(site) -> None:
    app = site()
    for r in (app.get("/api/player/9-2027-9"), app.get("/api/player/nobody"), app.put("/api/watchlist/9-2027-9", headers=SAVE)):
        assert r.status_code == 409 and "isn't on this season's board" in r.json()["problem"]


def test_comparing_two_or_three_players(site, players) -> None:
    app = site()
    full = players[players["sample"] == "full"].head(3)
    page = get(app, "compare", ids=",".join(full["player_id"]))
    rows = dict(page["rows"])
    assert [p["name"] for p in page["players"]] == list(full["name"]) and all(len(cells) == 3 for cells in rows.values())
    p = full.iloc[0]
    assert rows["Points"][0] == [f"{p['points_pg']:.1f}", live_page.ordinal(p["pct_points_pg"])]
    order = list(rows)
    assert order.index("Minutes") < order.index("Points") < order.index("ScoutAgent score") == len(order) - 1
    for ids in (p["player_id"], f"{p['player_id']},{p['player_id']}", ",".join(players["player_id"].head(4))):
        assert "two or three" in app.get("/api/compare", params={"ids": ids}).json()["problem"]


# --------------------------------------------------------------------------- the watchlist and notes
def test_the_watchlist_saves_to_one_file_and_is_there_next_time(site) -> None:
    app = site()
    him = get(app, "search")["rows"][0]
    assert app.put(f"/api/watchlist/{him['id']}", headers=SAVE).json() == {"saved": True, "note": "", "count": 1}
    note = "Good feet. <b>Slow</b> release."
    assert app.put(f"/api/note/{him['id']}", headers=SAVE, json={"note": note}).json() == {"saved": True, "note": note, "count": 1}
    assert [v["note"] for v in json.loads((live.LIVE_DIR / "watchlist.json").read_text()).values()] == [note]

    app = site()  # a new visit, and a rewritten board
    page = get(app, "watchlist")
    assert [(r["name"], r["note"]) for r in page["rows"]] == [(him["name"], note)] and get(app, "start")["saved"] == 1
    assert get(app, f"player/{him['id']}")["note"] == note
    assert app.delete(f"/api/watchlist/{him['id']}", headers=SAVE).json() == {"saved": False, "note": "", "count": 0}
    assert get(app, "watchlist")["empty"][0] == "Nobody on your watchlist yet" and watchlist.load(live.LIVE_DIR) == {}


def test_a_note_also_adds_him_and_two_saves_at_once_both_count(site) -> None:
    from concurrent.futures import ThreadPoolExecutor
    app = site()
    ids = [r["id"] for r in get(app, "search")["rows"][:20]]
    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(lambda i: app.put(f"/api/note/{i}", headers=SAVE, json={"note": f"About {i}"}).status_code, ids))
    assert answers == [200] * 20 and {k: v["note"] for k, v in watchlist.load(live.LIVE_DIR).items()} == {i: f"About {i}" for i in ids}


def test_a_saved_player_who_left_the_board_keeps_his_note(site) -> None:
    app = site()
    watchlist.set_note(live.LIVE_DIR, "9-2027-9", "Hurt")
    page = get(app, "watchlist")
    assert "1 saved player isn't on this season's board" in page["warning"] and watchlist.load(live.LIVE_DIR)["9-2027-9"]["note"] == "Hurt"


def test_a_damaged_watchlist_is_never_overwritten(site) -> None:
    app = site()
    him, file = get(app, "search")["rows"][0]["id"], live.LIVE_DIR / "watchlist.json"
    file.write_text('{"1-2027-1": {"note": "keep')
    for r in (app.put(f"/api/watchlist/{him}", headers=SAVE), app.put(f"/api/note/{him}", headers=SAVE, json={"note": "x"}), app.get("/api/watchlist")):
        assert r.status_code == 409 and "damaged" in r.json()["problem"]
    assert file.read_text().endswith("keep") and any("damaged" in w for w in get(app, "start")["warnings"])
    assert "damaged" in get(app, f"player/{him}")["problem"]  # his page still opens


def test_a_note_that_is_too_long_says_so(site) -> None:
    app = site()
    him = get(app, "search")["rows"][0]["id"]
    r = app.put(f"/api/note/{him}", headers=SAVE, json={"note": "x" * 5001})
    assert r.status_code == 400 and "too long" in r.json()["problem"] and watchlist.load(live.LIVE_DIR) == {}


# --------------------------------------------------------------------------- what it says about the data
def test_says_how_the_test_went_and_makes_no_call(site, board) -> None:
    app = site()
    start, him = get(app, "start"), get(app, f"player/{get(app, 'search')['rows'][0]['id']}")
    said = words(start) + words(him)
    assert said.count("did not beat points per game") == 2 and "−0.044 to +0.053" in said and "860" in said  # his page, and the notes
    assert "transfer portal" in said and "partial season" in said
    everything = said + words(get(app, "search")) + words(get(app, "latest")) + "".join(f.read_text() for f in (PROJECT_ROOT / "local_app").glob("*.[hjc]*"))
    for banned in ("Underrated", "Attention", "Translation", "validated", "as good as", "Marketability", "overlooked"):
        assert banned not in everything, banned
    assert not re.search(r"\b(Sign|Watch|Pass)\b(?! or)", re.sub(r"[Ss]ign, watch or pass", "", everything))
    better = get(site(test=board["test"] | {"beat": True}), "start")
    assert "score beat points per game" in words(better)


def test_warns_about_old_data_and_failed_refreshes(site) -> None:
    assert not get(site(today=date(2027, 1, 15)), "start")["warnings"]  # 3 days old
    assert "4 days old" in get(site(today=date(2027, 1, 16)), "start")["warnings"][0]
    failed = get(site({"checked_at": "2027-01-13T08:00:00-05:00", "failed_at": "2027-01-14T08:00:00-05:00", "problem": "no network"}), "start")
    assert "January 14, 2027 failed" in failed["warnings"][0] and "no network" in failed["warnings"][0]


def test_the_button_checks_once_and_says_what_happened(site, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(live, "refresh", lambda build, folder, rebuild=False: calls.append((folder, rebuild)) or "Already checked today.")
    app = site()
    get(app, "start"), get(app, "search")
    assert not calls  # opening the page downloads nothing
    assert app.post("/api/refresh", headers=SAVE).json() == {"ok": True, "said": "Already checked today."} and calls == [(live.LIVE_DIR, False)]
    app.post("/api/refresh", headers=SAVE, params={"rebuild": True})
    assert calls[-1] == (live.LIVE_DIR, True)
    with server.refreshing:  # pressed twice
        assert "Already checking" in app.post("/api/refresh", headers=SAVE).json()["problem"]

    def fails(*a, **k):
        raise live.LiveBoardError("No network.")
    monkeypatch.setattr(live, "refresh", fails)
    assert app.post("/api/refresh", headers=SAVE).json() == {"ok": False, "said": "That didn't work. No network."} and get(app, "search")["rows"]


def test_a_board_from_older_code_or_no_board_is_said_plainly(site) -> None:
    app = site(version=1)
    assert get(app, "start") == {"state": "outdated"} and app.get("/api/search").status_code == 409
    shutil.rmtree(live.LIVE_DIR / "current")
    assert get(app, "start") == {"state": "empty"} and app.get("/api/search").status_code == 409


def test_a_refresh_shows_up_without_a_restart(site, board) -> None:
    app = site()
    before = get(app, "start")
    file = live.LIVE_DIR / "current" / "board.json"
    new = json.loads(file.read_text())
    new["players"] = new["players"][:5]
    file.write_text(json.dumps(new))
    after = get(app, "start")
    assert before["built"] != after["built"] and after["about"].startswith("Games through January 12, 2027. 5 players")


# --------------------------------------------------------------------------- private
ASKS = [("GET", "/"), ("GET", "/app.js"), ("GET", "/api/start"), ("GET", "/api/search"), ("GET", "/api/watchlist"), ("POST", "/api/refresh")]


@pytest.mark.parametrize("why, change", [
    ("another device", {"who": "192.168.1.20"}), ("another device, IPv6", {"who": "fe80::1"}), ("another name", {"at": "http://mymac.local:8622"}),
    ("this Mac's address on the network", {"at": "http://192.168.1.5:8622"}), ("a name that points here", {"at": "http://localhost.evil.com"}),
    ("a tunnel", {"headers": {"X-Forwarded-For": "8.8.8.8"}}), ("a proxy", {"headers": {"Forwarded": "for=8.8.8.8"}})])
def test_only_this_computer_gets_an_answer(site, monkeypatch, why, change) -> None:
    monkeypatch.setattr(live, "refresh", lambda *a, **k: pytest.fail("reached the refresh"))
    app = site(**change)
    for method, path in ASKS:
        r = app.request(method, path, headers=SAVE)
        assert r.status_code == 403 and "Player" not in r.text, (why, path)


@pytest.mark.parametrize("at", ["http://localhost:8622", "http://127.0.0.1:8622", "http://[::1]:8622"])
def test_every_name_for_this_computer_works(site, at) -> None:
    assert site(at=at, who="::1" if "[" in at else "127.0.0.1").get("/api/search").status_code == 200


def test_other_websites_cannot_read_or_save(site) -> None:
    app = site()
    him = get(app, "search")["rows"][0]["id"]
    assert app.get("/api/search", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert app.get("/api/search", headers={"Sec-Fetch-Site": "same-site"}).status_code == 403  # another program on this computer
    assert app.get("/", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200  # a link to the page is fine
    for headers in ({}, SAVE | {"Origin": "https://evil.com"}, SAVE | {"Origin": "http://localhost:8501"}, SAVE | {"Origin": "null"}):
        assert app.put(f"/api/watchlist/{him}", headers=headers).status_code == 403
    assert watchlist.load(live.LIVE_DIR) == {} and app.put(f"/api/watchlist/{him}", headers=SAVE | {"Origin": HOME}).status_code == 200
    r = app.options("/api/refresh", headers={"Origin": "https://evil.com", "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": server.OURS})
    assert r.status_code == 403 and not [h for h in r.headers if h.startswith("access-control")]


def test_nothing_is_kept_by_the_browser_or_loaded_from_elsewhere(site) -> None:
    app = site()
    for path in [*server.FILES, "/api/start", "/api/search", "/api/nothing"]:
        r = app.get(path)
        assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer", path
        assert "default-src 'none'" in r.headers["content-security-policy"] and "http" not in r.headers["content-security-policy"]
    for path in ("/server.py", "/../scout/config.py", "/data/real/live/current/board.json", "/%2e%2e/README.md", "/docs", "/openapi.json"):
        assert app.get(path).status_code == 404, path


def test_the_public_site_never_includes_it(tmp_path) -> None:
    """The public build copies web/. Nothing about this page may be in there."""
    from scripts import export_static
    assert export_static.WEB_DIR == PROJECT_ROOT / "web" and not server.HERE.is_relative_to(export_static.WEB_DIR)
    public = [f for f in export_static.WEB_DIR.rglob("*") if f.suffix in (".html", ".js", ".css", ".json")]
    assert public and not [f.name for f in public if re.search(r"local_app|8622|api/(?:search|player|watchlist)", f.read_text())]
    assert "local_app" not in (PROJECT_ROOT / ".github" / "workflows" / "pages.yml").read_text()
