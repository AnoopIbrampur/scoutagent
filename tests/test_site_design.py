"""The site's design rules, checked on the files themselves, so a later edit can't quietly break them.

The last test opens the built pages in Google Chrome, because only a browser can say whether larger text still fits.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
from functools import partial
from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from itertools import product
from queue import Queue
from threading import Thread
from types import ModuleType

import pytest

from scout.config import PROJECT_ROOT
from scout.synergy import SYNERGY_COLUMNS
from scripts import real_page
from scripts.export_static import export

WEB = PROJECT_ROOT / "web"
SITE = "https://anoopibrampur.github.io/scoutagent/"
CSS = re.sub(r"/\*.*?\*/", "", (WEB / "style.css").read_text(), flags=re.S)
APP = (WEB / "app.js").read_text()
PAGES = sorted(p.name for p in WEB.glob("*.html"))


class Head(HTMLParser):
    """Collect <title>, <meta> and <link> from a page."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.meta, self.links, self.title, self._in_title = {}, {}, "", False
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            self.meta[a.get("name") or a.get("property")] = a.get("content")
        if tag == "link":
            self.links[a["rel"]] = a["href"]
        self._in_title = tag == "title"

    def handle_data(self, data):
        if self._in_title:
            self.title += data

    def handle_endtag(self, tag):
        self._in_title = False


# --------------------------------------------------------------------------- titles and preview pictures
def test_there_is_a_not_found_page() -> None:
    assert PAGES == ["404.html", "index.html", "real-players.html"]
    assert '<base href="/scoutagent/">' in (WEB / "404.html").read_text()  # it can be shown at any address


@pytest.mark.parametrize("page", PAGES)
def test_every_page_has_a_title_and_a_preview_picture(page, tmp_path) -> None:
    shutil.copy(WEB / page, tmp_path / page)
    if page == "real-players.html":
        real_page.fill(tmp_path / page)
    head = Head((tmp_path / page).read_text())
    assert head.title.strip() and "ScoutAgent" in head.title
    assert all(head.meta.get(k) for k in ("description", "og:title", "og:description", "og:image:alt"))
    assert head.meta["twitter:card"] == "summary_large_image" and head.meta["og:url"].startswith(SITE)
    picture = head.meta["og:image"]
    assert picture.startswith(SITE)  # apps that show previews need the whole address
    data = (WEB / picture.removeprefix(SITE)).read_bytes()
    size = struct.unpack(">II", data[16:24])
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and size == (1200, 630) and len(data) < 300_000
    assert (head.meta["og:image:width"], head.meta["og:image:height"]) == ("1200", "630")
    assert all((WEB / head.links[rel]).is_file() for rel in ("icon", "apple-touch-icon", "stylesheet"))


def test_titles_are_all_different() -> None:
    assert len({Head((WEB / p).read_text()).title for p in PAGES}) == len(PAGES)


# --------------------------------------------------------------------------- color
def tokens(dark: bool) -> dict[str, str]:
    light, night = (re.search(p, CSS, re.S)[1] for p in (r":root \{(.*?)\n\}", r"prefers-color-scheme: dark\) \{\s*:root \{(.*?)\n  \}"))
    return dict(re.findall(r"--([\w-]+):\s*([^;]+);", light + (night if dark else "")))


def rgb(value: str) -> tuple[float, ...]:
    h = value.strip().lstrip("#")
    h = "".join(c * 2 for c in h) if len(h) == 3 else h
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def mix(top, under, share: float) -> tuple[float, ...]:
    return tuple(a * share + b * (1 - share) for a, b in zip(top, under))


def contrast(a, b) -> float:
    def light(c):
        v = [x / 255 for x in c]
        v = [x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in v]
        return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]
    hi, lo = sorted((light(a), light(b)), reverse=True)
    return (hi + .05) / (lo + .05)


def share(value: str) -> float:
    return float(value.strip().rstrip("%")) / 100


@pytest.mark.parametrize("dark", [False, True])
def test_text_is_readable_on_every_color(dark) -> None:
    t = tokens(dark)
    page, text = rgb(t["page"]), rgb(t["text"])
    pressed = mix(text, page, float(t["fill"].split("/")[1].strip(" )")))
    picked = mix(rgb(t["accent"]), page, share(t["picked"]))
    pairs = {f"{ink} on the page": (rgb(t[ink]), page) for ink in ("text", "second", "accent", "good", "warn")}
    pairs |= {"white on button": ((255, 255, 255), rgb(t["accent-fill"])), "picked row": (text, picked),
              "chosen columns": (page, text)} | {f"{ink} on a pressed row": (rgb(t[ink]), pressed) for ink in ("text", "good", "warn", "accent")}
    assert {k: round(contrast(*v), 2) for k, v in pairs.items() if contrast(*v) < 4.5} == {}
    # shapes need 3 to 1: the Tab outline, the dots and lines, and the hollow dot's ring
    shapes = {(ink, name): contrast(rgb(t[ink]), back) for ink, (name, back) in
              product(("accent-fill", "bar", "context", "second"), {"page": page}.items())} | {("bar", "picked row"): contrast(rgb(t["bar"]), picked)}
    assert {k: round(v, 2) for k, v in shapes.items() if v < 3} == {}


def test_every_gray_is_the_same_kind_of_gray() -> None:
    colors = [rgb(h) for h in re.findall(r"#[0-9a-f]{3,6}\b", CSS)]
    colors += [tuple(map(int, m)) for m in re.findall(r"rgb\((\d+) (\d+) (\d+)", CSS)]
    grays = {c for c in colors if max(c) - min(c) < 12} - {(255, 255, 255), (0, 0, 0)}
    assert len(grays) >= 5 and all(r == g and 1 <= b - g <= 5 for r, g, b in grays), grays
    see_through = re.findall(r"rgb\((\d+ \d+ \d+) / (\.\d+)\)", CSS)  # thin black or white is a plain gray in disguise
    assert see_through and not [c for c, a in see_through if c in ("0 0 0", "255 255 255") and float(a) < .5]


def test_nothing_has_a_shadow() -> None:
    """Lines and space do that job. A shadow added later would need the color of whatever it falls on."""
    assert "shadow" not in CSS


# --------------------------------------------------------------------------- layout, type and motion
def test_nothing_scrolls_sideways() -> None:
    assert not re.search(r"overflow-x:\s*(auto|scroll)|overflow:\s*(auto|scroll)|overflow:\s*(auto|scroll) ", CSS)


def test_hover_is_only_for_a_mouse() -> None:
    """On a phone, :hover sticks to whatever was touched last, so rows would stay lit after scrolling."""
    mouse_only = "".join(re.findall(r"@media \(hover: hover\) \{(?:[^{}]*\{[^{}]*\})+\s*\}", CSS))
    assert CSS.count(":hover") - mouse_only.count(":hover") == CSS.count(".back:hover") == 1  # .back:hover only removes an underline


def test_button_text_stays_on_one_line() -> None:
    for name in (".primary {", ".idea, .quiet {", ".tabs button {", ".pick {", ".back {"):
        rules = re.findall(rf"\n *{re.escape(name)}([^}}]*)\}}", CSS)
        assert any("white-space: nowrap" in rule for rule in rules), name


def test_small_text_is_never_thin() -> None:
    assert not re.search(r"font-weight:\s*[123]\d\d|font-smoothing", CSS)
    assert min(float(x) for x in re.findall(r"font-size:\s*(\.?\d*\.?\d+)rem", CSS)) >= .75
    assert int(tokens(False)["small"]) >= 500


def test_motion_only_uses_what_a_browser_can_keep_smooth() -> None:
    moved = {part.split()[0] for t in re.findall(r"transition:([^;]+);", CSS) for part in re.split(r",(?![^(]*\))", t)}
    assert moved <= {"transform", "background-color", "none"} and "@keyframes" not in CSS
    assert re.findall(r"\.animate\(\{ (\w+):", APP) == ["transform", "opacity"]


def test_the_tab_outline_is_never_removed() -> None:
    assert ":focus-visible { outline: 3px solid" in CSS
    assert re.findall(r"([^{}\n]+)\{[^{}]*outline:\s*(?:none|0)", CSS) == [".title:focus "]  # a heading, which Tab never reaches
    assert re.search(r'class: "title", tabindex: "-1"', APP)


def test_zeros_in_code_have_a_slash() -> None:
    assert re.search(r"code[^{]*\{[^}]*slashed-zero", CSS)


def test_the_page_opens_the_way_it_will_stay() -> None:
    """The first ideas are in the page itself, so nothing pops in when the data arrives."""
    from html import unescape
    from urllib.parse import unquote_plus
    page = (WEB / "index.html").read_text()
    pills = [(unquote_plus(q), unescape(label)) for q, label in re.findall(r'class="idea" href="\?q=([^"]+)">([^<]+)<', page)]
    assert pills == [(e["query"], e["label"]) for e in json.loads((WEB / "examples.json").read_text())[:3]]
    assert all(len(e["label"]) <= 30 for e in json.loads((WEB / "examples.json").read_text()))  # fits the smallest phone


def test_a_search_changes_nothing_above_the_results() -> None:
    """The headline, search box and ideas look the same before and after a search. Only a player on a phone covers them."""
    local = (PROJECT_ROOT / "local_app/local.css").read_text()
    assert "searched" not in CSS + local + APP
    hides = re.findall(r"\.reading[^{}\n]*(?:\.top|\.intro|\.asked|\.searchbar)[^{}\n]*\{[^}]*\}", CSS + local)
    phone = CSS[CSS.index("@media (max-width: 899px)"):]
    assert len(hides) == 1 and hides[0] in phone


def test_every_synergy_column_is_in_one_group() -> None:
    block = APP[APP.index("const COLUMN_GROUPS"):APP.index("/** Curly")]
    groups = [re.findall(r'"([^"]+)"', g) for g in re.findall(r'\["[^"\[]+", (\[[^\]]+\])\]', block)]
    assert sorted(c for g in groups for c in g) == sorted(label for _, label in SYNERGY_COLUMNS)
    assert max(map(len, groups)) <= 4  # what fits beside the row names on a phone


def test_problems_are_said_in_words() -> None:
    for words in ("Describe the player first", "That player isn't in this demo", "No players match", "Couldn't load the players",
                  "Couldn't load this player", "Biggest concern"):
        assert words in APP, words


# --------------------------------------------------------------------------- larger text, set in the browser
def test_the_layout_follows_the_text_size() -> None:
    """In a media query em is the text size set in the browser, and rem is in a container query. A limit in px ignores that setting."""
    article = CSS[CSS.index(".article section {"):]
    assert "(max-width: 56.1875em)" in article and "(max-width: 40em)" in article and not re.search(r"width: [\d.]+px\)", article)
    assert set(re.findall(r"@container \w+ \((?:min|max)-width: [\d.]+(\w+)\)", CSS)) == {"rem"}
    # The search page's switch stays in px, because the script and the styles have to agree on it.
    assert re.findall(r'"\(max-width: ([^)]+)\)"', APP) == ["899px"] and "@media (max-width: 899px)" in CSS and "@media (min-width: 900px)" in CSS
    # Hiding what sticks out would pass the test below and still cut the text off.
    assert not re.search(r"(?:^|[\s,}])(?:html|body|main)\b[^{}]*\{[^}]*overflow(?:-x)?:\s*(?:hidden|clip)", CSS)


CHROME = next(filter(None, map(shutil.which, (os.environ.get("CHROME", ""), "google-chrome", "chromium", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))), None)
TEXT = {"16px": "100%", "20px": "125%", "24px": "150%", "32px": "200%"}
WIDTHS = [320, 390, 768, 1024, 1280, 1440]
MEASURE = """<!doctype html><meta charset="utf-8"><body><script type="module">
const found = [];
for (const [page, ready] of %s) for (const width of %s) {
  const frame = Object.assign(document.createElement("iframe"), { src: page, width, height: 900 }), loaded = new Promise((done) => { frame.onload = done; });
  document.body.append(frame);
  await loaded;
  const inside = frame.contentDocument, root = inside.documentElement;
  for (let tries = 0; tries < 800 && !inside.querySelector(ready); tries++) await new Promise((next) => { setTimeout(next, 25); });
  await inside.fonts.ready;
  const styled = getComputedStyle(inside.body).marginTop === "0px", list = inside.querySelector("#shortlist");
  const over = [root.scrollWidth - inside.body.offsetWidth]; // against the body, which stops where the room kept for a scrollbar begins
  if (list && getComputedStyle(list).overflowX !== "visible") over.push(list.scrollWidth - list.clientWidth); // after a search the list has its own edges, and would cut text off
  found.push([page, width, getComputedStyle(root).fontSize, styled && inside.querySelector(ready) ? Math.max(...over) : "never loaded"]);
  frame.remove();
}
await fetch("/found", { method: "POST", body: JSON.stringify(found) });
</script>"""


class Site(SimpleHTTPRequestHandler):
    """Serves the built site, and takes in what measure.html found."""

    def do_POST(self) -> None:
        self.server.found.put(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(204)
        self.end_headers()

    def log_message(self, *args) -> None:
        pass


class Server(ThreadingHTTPServer):
    request_queue_size = 128  # four browsers ask at once, and the usual 5 would turn some of them away


@pytest.mark.skipif(CHROME is None, reason="Google Chrome is not installed")
def test_larger_text_never_scrolls_a_page_sideways(tmp_path, monkeypatch) -> None:
    # The Streamlit tests leave their app as the main program, and on a Mac the build's helpers would start by running it.
    monkeypatch.setitem(sys.modules, "__main__", ModuleType("__main__"))
    site = tmp_path / "scoutagent"  # the not-found page asks for its files at /scoutagent/
    export(site, limit=1, workers=1)
    player = next((site / "data/players").glob("*.json")).stem
    pages = [("index.html", "#shortlist a"), ("index.html?q=D2+guard", "#shortlist a"), ("index.html?q=zzzz", "#shortlist a"), ("real-players.html", "table"), ("404.html", ".lede")]
    pages += [(f"index.html?q=D2+guard&p={player}&s={tab}", ".tabs") for tab in ("overview", "fit", "synergy", "report")]
    (site / "measure.html").write_text(MEASURE % (json.dumps(pages), WIDTHS))
    with Server(("127.0.0.1", 0), partial(Site, directory=tmp_path)) as server:
        server.found = Queue()
        Thread(target=server.serve_forever, daemon=True).start()
        browsers = [subprocess.Popen([CHROME, "--headless", "--disable-gpu", "--hide-scrollbars", "--no-first-run", "--use-mock-keychain",  # a throwaway profile, never the person's own
                                      f"--user-data-dir={tmp_path / size}", f"--blink-settings=defaultFontSize={size.removesuffix('px')}", f"http://127.0.0.1:{server.server_port}/scoutagent/measure.html"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for size in TEXT]
        try:
            rows = [row for _ in browsers for row in server.found.get(timeout=90)]
        finally:
            for browser in browsers:
                browser.terminate()
                browser.wait(timeout=30)
            server.shutdown()
    assert sorted((page, width, size) for page, width, size, _ in rows) == sorted((page, width, size) for (page, _), width, size in product(pages, WIDTHS, TEXT))
    assert {f"{page} at {width}px wide with {TEXT[size]} text": over for page, width, size, over in rows if over != 0} == {}
