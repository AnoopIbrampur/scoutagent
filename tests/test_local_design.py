"""The real-player page follows the same design rules as the site. The colors and type are web/style.css's own,
so this checks what the page adds on top."""

from __future__ import annotations

import re

import pytest

from local_app import server
from scout.config import PROJECT_ROOT
from tests.test_site_design import CSS as SITE_CSS
from tests.test_site_design import contrast, mix, rgb, share, tokens

HERE = PROJECT_ROOT / "local_app"
CSS = re.sub(r"/\*.*?\*/", "", (HERE / "local.css").read_text(), flags=re.S)
APP, PAGE = (HERE / "app.js").read_text(), (HERE / "index.html").read_text()


def test_it_uses_the_sites_colors_and_adds_none() -> None:
    assert not re.search(r"#[0-9a-f]{3,8}\b|rgba?\(|hsla?\(|gradient|shadow", CSS)
    used = set(re.findall(r"var\(--([\w-]+)", CSS))
    assert used <= set(re.findall(r"--([\w-]+):", SITE_CSS)), used


@pytest.mark.parametrize("dark", [False, True])
def test_its_own_color_pairs_are_readable(dark) -> None:
    t = tokens(dark)
    page = rgb(t["page"])
    picked, pressed = mix(rgb(t["accent"]), page, share(t["picked"])), mix(rgb(t["text"]), page, float(t["fill"].split("/")[1].strip(" )")))
    assert contrast(rgb(t["warn"]), page) >= 4.5 and contrast(rgb(t["second"]), page) >= 4.5
    assert contrast(rgb(t["text"]), picked) >= 4.5 and contrast(rgb(t["text"]), pressed) >= 4.5
    assert contrast(rgb(t["second"]), page) >= 3  # the edges of the menu, the notes box and the outlined button


def test_nothing_scrolls_sideways_and_small_text_is_never_thin() -> None:
    assert not re.search(r"overflow(-x)?:\s*(auto|scroll)", CSS)
    assert not re.search(r"font-weight:\s*[123]\d\d|font-smoothing", CSS)
    assert min(float(x) for x in re.findall(r"font-size:\s*(\.?\d*\.?\d+)rem", CSS)) >= .75


def test_buttons_stay_on_one_line_and_keep_the_outline() -> None:
    assert re.search(r"\.outline \{[^}]*white-space: nowrap", CSS)
    assert not re.search(r"outline:\s*(none|0)", CSS)
    assert ":hover" not in CSS  # nothing of its own to get stuck on a phone


def test_the_only_motion_is_a_press() -> None:
    assert "@keyframes" not in CSS and set(re.findall(r"transition:\s*(\w+)", CSS)) == {"transform"}
    assert re.search(r"prefers-reduced-motion: reduce\) \{ \.outline:active \{ transform: none", CSS)


def test_it_opens_in_its_final_layout() -> None:
    """first.js settles the layout before anything is drawn, so a reload doesn't flash the headline and jump."""
    assert PAGE.index('src="first.js"') < PAGE.index("<header") and 'src="first.js" defer' not in PAGE
    assert "/first.js" in server.FILES


def test_problems_are_said_in_words() -> None:
    assert "isn't running" in APP and "Not saved" in APP and "Three is the most that fit side by side" in APP


def test_the_page_loads_nothing_from_another_site() -> None:
    links = re.findall(r'(?:src|href)="(https?:[^"]+)"', PAGE)
    assert all("sportsdataverse" in u for u in links), links  # a link you can click, not something that loads
    assert not re.search(r"https?://", CSS) and not re.search(r"(?:fetch|import)\([\"'`]https?:", APP)


def test_the_title_never_names_a_player() -> None:
    """Titles end up in the browser's history, which can sync to other devices."""
    assert "<title>Real D1 players · ScoutAgent</title>" in PAGE
    titles = re.search(r"document\.title = (.+)", APP)[1]
    assert ".name" not in titles and ".title" not in titles, titles
