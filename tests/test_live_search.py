"""Plain-English search over the live board. Every player here is made up."""

from __future__ import annotations

import pandas as pd
import pytest

from scout.live import COMPARED
from scout.live_page import PHRASES
from scout.live_search import CONFERENCES, POWER, Picked, headline, in_use, in_words, parse, pick, search

DEFAULT = {"position": "SG", "height_in": 76.0, "year": "Junior", "place": "Alder", "conference": "mvc", "conference_strength": 0.7, "team_pct": 60.0,
           "games": 12, "starts": 12, "minutes": 360.0, "minutes_pg": 30.0, "points_pg": 12.0, "rebounds_pg": 4.0, "assists_pg": 2.0,
           "steals_pg": 1.0, "blocks_pg": 0.3, "turnovers_pg": 1.5, "fg_pct": 0.45, "fg_att_pg": 9.0, "three_pct": 0.35, "three_att_pg": 5.0,
           "ft_pct": 0.75, "ft_att_pg": 3.0, "ts_pct": 0.55, "ast_to": 1.3, "trend": 0.0, "sample": "full", "score": 50.0}
PLAYERS = [
    {"name": "Wing Shooter", "height_in": 77.0, "three_pct": 0.3796, "points_pg": 14.0},           # shown as 38.0%
    {"name": "Wing Nearmiss", "height_in": 77.0, "three_pct": 0.3794, "points_pg": 19.0},          # shown as 37.9%
    {"name": "Wing Fluke", "height_in": 77.0, "three_pct": 0.9, "three_att_pg": 0.4, "points_pg": 9.0},
    {"name": "Wing Power", "height_in": 77.0, "three_pct": 0.45, "conference": "sec", "place": "Kansas", "points_pg": 17.0},
    {"name": "Wing Bench", "height_in": 77.0, "three_pct": 0.5, "sample": "small", "minutes": 90.0, "starts": 1, "points_pg": 6.0},
    {"name": "Pat Point", "position": "PG", "height_in": 73.0, "assists_pg": 6.1, "turnovers_pg": 1.96, "year": "Senior", "points_pg": 14.96},
    {"name": "Lee Low", "position": "PG", "height_in": 71.0, "assists_pg": 5.0, "conference": "swac", "conference_strength": 0.1, "team_pct": 20.0,
     "year": "Freshman", "trend": 6.0, "place": "Arkansas Pine Bluff"},
    {"name": "Big Blocker", "position": "C", "height_in": 85.0, "blocks_pg": 3.1, "rebounds_pg": 6.6, "place": "Miami (OH)", "conference": "mac"},
    {"name": "José O'Neal-Strong Jr.", "position": "PF", "height_in": 80.0, "rebounds_pg": 10.0, "ft_pct": 0.9, "place": "Texas A&M", "conference": "sec"},
]


@pytest.fixture(scope="module")
def t() -> pd.DataFrame:
    rows = pd.DataFrame([DEFAULT | p | {"player_id": f"{i}-2027-1"} for i, p in enumerate(PLAYERS)])
    for c in COMPARED:
        rows[f"pct_{c}"] = rows[c].rank(pct=True) * 100
    return rows


def found(t: pd.DataFrame, text: str, **kw) -> list[str]:
    return [n.split()[-1] if "José" not in n else "José" for n in search(t, parse(text, t), **kw)[0]["name"]]


def test_the_example_he_was_promised(t) -> None:
    q = parse("6'5 wing from a smaller conference who shoots 38% from three", t)
    assert (q.positions, q.height_min, q.height_max, q.level) == (["SG", "SF"], 76, 78, "smaller")
    assert q.limits == [("three_pct", ">=", 38.0)] and not q.skills and not q.unused
    rows, small = search(t, q)
    assert list(rows["name"]) == ["Wing Shooter"] and small == 1  # not the 37.9%, the 2-for-3, the SEC wing; one had too few minutes
    assert "At least 2 three-point tries a game" in q.chips() and "Outside the six power conferences" in q.chips()


@pytest.mark.parametrize("text, limits", [
    ("averages 15 points", [("points_pg", ">=", 15)]), ("15+ ppg", [("points_pg", ">=", 15)]), ("over 15 points a game", [("points_pg", ">", 15)]),
    ("averaging 18", [("points_pg", ">=", 18)]), ("scores more than 20 a night", [("points_pg", ">", 20)]),
    ("12 to 15 points", [("points_pg", ">=", 12), ("points_pg", "<=", 15)]), ("6-7 rebounds", [("rebounds_pg", ">=", 6), ("rebounds_pg", "<=", 7)]),
    ("under 2 turnovers", [("turnovers_pg", "<", 2)]), ("2 turnovers", [("turnovers_pg", "<=", 2)]), ("at most 30 minutes", [("minutes_pg", "<=", 30)]),
    ("80% from the line", [("ft_pct", ">=", 80)]), ("50% shooter", [("fg_pct", ">=", 50)]), ("3P% over 40", [("three_pct", ">", 40)]),
    ("40 percent or better from deep", [("three_pct", ">=", 40)]), ("38.5% from beyond the arc", [("three_pct", ">=", 38.5)]),
    ("grabs 8 boards and dishes 5 dimes", [("rebounds_pg", ">=", 8), ("assists_pg", ">=", 5)]),
    ("D2 point guard", []), ("a 6-5 point guard", []), ("6'5 point guard", []), ("3-point shooter", []), ("top 10 guards", []), ("3 pointers", [])])
def test_numbers(t, text, limits) -> None:
    assert parse(text, t).limits == limits


@pytest.mark.parametrize("text, low, high", [
    ("a 6-5 point guard", 76, 78), ("under 6'3", None, 74), ("6-7 or taller forward", 79, None), ("7-footer", 84, None), ("seven footers", 84, None),
    ("6-7 rebounds", None, None), ("6-7 forward with 6-7 rebounds", 78, 80), ("guard 6'2 to 6'6", 74, 78), ("between 6-2 and 6-6", 74, 78),
    ("6 ft 2 to 6 ft 6", 74, 78), ("over 6'8 and under 7'0", 81, 83), ("6'2 and 5+ assists", 73, 75), ("6'2 to 6'6 with 2 to 3 assists", 74, 78)])
def test_heights(t, text, low, high) -> None:
    q = parse(text, t)
    assert (q.height_min, q.height_max) == (low, high)


@pytest.mark.parametrize("text, want", [
    ("mid-major guard", {"level": "smaller"}), ("small school big", {"level": "smaller"}), ("low-major guard", {"level": "low"}),
    ("high-major wing", {"level": "power"}), ("guards in the Big Ten", {"conferences": ["big-ten"], "level": None}),
    ("A-10 or MAAC forward", {"conferences": ["atlantic-10", "maac"]}), ("American conference guards", {"conferences": ["american"]}),
    ("an American guard", {"conferences": [], "unused": ["American"]}), ("Kansas guards", {"school": "Kansas"}),
    ("Arkansas Pine Bluff", {"school": "Arkansas Pine Bluff"}), ("who should I watch at Miami (OH)?", {"school": "Miami (OH)", "unused": []}),
    ("Texas A&M seniors", {"school": "Texas A&M", "years": ["Senior"]}), ("underclassmen", {"years": ["Freshman", "Sophomore"]}),
    ("a C who rebounds", {"positions": ["C"], "skills": ["rebounding"]}), ("scorers off the bench", {"skills": ["scoring"], "role": "bench"}),
    ("three point specialist", {"skills": ["shooting"], "unused": []}), ("lockdown defenders", {"skills": ["defense"]}),
    ("guard on a weaker team", {"team": "weaker"}), ("who is heating up", {"lately": True, "unused": []}),
    ("lefty from the transfer portal", {"unused": ["lefty", "transfer", "portal"]}), ("NAIA or D3 big", {"lower_divisions": ["NAIA", "D3"], "positions": ["PF", "C"]}),
    ("D1 guard", {"lower_divisions": []})])
def test_words(t, text, want) -> None:
    q = parse(text, t)
    assert {k: getattr(q, k) for k in want} == want


@pytest.mark.parametrize("text, who", [
    ("wing bench", ["Bench"]), ("jose oneal", ["José"]), ("José O'Neal-Strong", ["José"]), ("Blocker", ["Blocker"]), ("show me Pat Point at Alder", ["Point"]),
    ("nobody by this name", None)])
def test_names(t, text, who) -> None:
    q = parse(text, t)
    assert (found(t, text) == who) if who else (q.name is None and q.unused)


def test_order_is_points_unless_a_skill_is_asked_for(t) -> None:
    assert found(t, "guards")[:3] == ["Nearmiss", "Power", "Point"]
    assert found(t, "passers")[:2] == ["Point", "Low"] and found(t, "rim protector")[0] == "Blocker"
    assert found(t, "shooters")[0] == "Power" and "Fluke" not in found(t, "shooters")
    assert found(t, "who is trending up") == ["Low"]
    both = parse("rim protector who can pass", t)
    assert both.order()[0] == "skills" and set(both.skills) == {"passing", "rim_protection"}
    assert "score" not in {parse(x, t).order()[0] for x in ("", "guards", "best players", "scorers", "efficient")}


def test_limits_use_the_numbers_on_the_page(t) -> None:
    assert "Point" in found(t, "15 points")                    # 14.96 is shown as 15.0
    assert "Point" not in found(t, "under 2 turnovers guard")  # 1.96 is shown as 2.0


def test_small_samples_are_counted_but_hidden(t) -> None:
    rows, small = search(t, parse("", t))
    assert small == 1 and "Wing Bench" not in set(rows["name"]) and len(rows) == len(t) - 1
    rows, small = search(t, parse("", t), small=True)
    assert small == 0 and len(rows) == len(t)


def test_every_power_conference_has_a_name() -> None:
    assert POWER <= set(CONFERENCES) and len(CONFERENCES) == 32


@pytest.mark.parametrize("text, chip", [("low-major guard", "Weaker half of conferences"), ("mid-major guard", "Outside the six power conferences"),
                                        ("high-major guard", "Six power conferences")])
def test_every_level_says_what_it_did(t, text, chip) -> None:
    assert chip in parse(text, t).chips()


def test_low_major_is_the_weaker_half(t) -> None:
    assert found(t, "low-major players") == ["Low"]


@pytest.mark.parametrize("phrase", PHRASES)
def test_it_understands_everything_the_box_suggests(t, phrase) -> None:
    q = parse(phrase, t)
    assert q.understood() and not q.unused and not q.name


@pytest.mark.parametrize("text, title", [
    ("freshman wing who can shoot", "Freshman wings who can shoot"), ("freshmen scoring 12+", "Freshmen with 12+ points"),
    ("6'5 wing from a smaller conference who shoots 38% from three", "Wings 6'4\" to 6'6\" from smaller conferences shooting 38%+ from three"),
    ("point guards with 5+ assists and under 3 turnovers", "Point guards with 5+ assists and under 3 turnovers"),
    ("guards in the SEC", "Guards in the SEC"), ("starting centers at least 6'10", "Starting centers 6'10\" or taller"), ("bench sophomores", "Bench sophomore players"),
    ("12 to 15 points", "Players with 12 to 15 points"), ("bigs at Kansas who rebound, protects the rim", "Bigs at Kansas who can rebound and protect the rim"),
    ("mid-major guards heating up lately", "Guards from smaller conferences heating up lately"), ("Pat Point", "Players named “Pat Point”")])
def test_the_heading_says_what_was_asked(t, text, title) -> None:
    assert headline(parse(text, t)) == title


@pytest.mark.parametrize("phrase", PHRASES)
def test_every_suggestion_makes_a_heading(t, phrase) -> None:
    title = headline(parse(phrase, t))
    assert title[0].isupper() and "  " not in title and title != "Players"


def test_the_filters_show_what_the_words_said(t) -> None:
    now = in_use(parse("freshman guards over 10 points with under 3 turnovers", t))
    assert now["positions"] == ["PG", "SG"] and now["years"] == ["Freshman"] and now["stats"] == {"points_pg": 10.1, "turnovers_pg": 2.9}
    assert len(in_words(parse("freshman guards under 10 points", t))) == 1  # no box for a most, so it's said in words


def test_a_clicked_filter_replaces_only_its_own_part(t) -> None:
    q = pick(parse("freshman guards in the SEC with 5+ assists", t), Picked(years=["Senior"], stats={"points_pg": 12}))
    assert q.years == ["Senior"] and q.positions == ["PG", "SG"] and q.conferences == ["sec"]
    assert q.limits == [("assists_pg", ">=", 5), ("points_pg", ">=", 12)]
    assert not pick(q, Picked(stats={"points_pg": None, "assists_pg": None})).limits and not pick(q, Picked(where="")).conferences


@pytest.mark.parametrize("text", ["freshman wing who can shoot", "guards over 10 points with under 3 turnovers", "point guards with 5+ assists", "bench sophomores heating up lately", "6'5 wing, 38% from three"])
def test_filters_filled_in_from_words_find_the_same_players(t, text) -> None:
    """Sending back what the filters show changes nothing, so a click only ever changes the thing clicked."""
    q = parse(text, t)
    now = {k: v for k, v in in_use(q).items() if k != "where_text"}
    assert list(search(t, pick(q, Picked(**now)))[0]["player_id"]) == list(search(t, q)[0]["player_id"])
