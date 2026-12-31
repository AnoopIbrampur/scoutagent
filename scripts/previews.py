"""Draw the pictures that show when someone shares a link to the site (web/previews/*.png).

Run:  python -m scripts.previews      (needs Google Chrome; set CHROME to use another Chromium)

They use the site's own styles, the made-up players and the committed test result, so they match the
pages. The finished files are committed, because the build that publishes the site has no browser.
Run this again after changing the headline, the colors or the demo players.
"""

from __future__ import annotations

import os

os.environ["ANTHROPIC_API_KEY"] = ""  # before scout.config loads .env: no paid calls from here

import html  # noqa: E402
import json  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402

from scout.config import PROJECT_ROOT  # noqa: E402
from scout.search import DuckDBSearchBackend  # noqa: E402
from scout.service import ScoutService, ensure_database  # noqa: E402
from scripts import real_page  # noqa: E402
from scripts.export_static import embed_font  # noqa: E402

WEB = PROJECT_ROOT / "web"
CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
TONE = {"Sign": "good", "Pass": "warn"}
CARD = """
html { font-size: 27px; }
body { width: 1200px; height: 630px; padding: 48px 72px 52px; overflow: hidden; display: flex; flex-direction: column; }
.brand { display: flex; align-items: center; gap: 16px; font-size: 38px; }
.brand svg { width: 46px; height: 46px; }
h1 { font-size: 82px; margin-top: 22px; white-space: nowrap; }
.lede { font-size: 28px; margin-top: 12px; max-width: none; display: flex; justify-content: space-between; align-items: center; }
.lede .key { font-size: 23px; }
#shortlist, .results { margin-top: auto; } .results li { min-height: 78px; }
"""


def card(body: str) -> str:
    icon = (WEB / "icon.svg").read_text()
    css = embed_font((WEB / "style.css").read_text()).replace("(prefers-color-scheme: dark)", "not all")  # light, whatever this Mac is set to
    return (f"<!doctype html><meta charset='utf-8'><style>{css}{CARD}</style>"
            f"<p class='brand'>{icon}ScoutAgent</p>{body}")


def row(place: int, p: dict) -> str:
    """One player, drawn the way app.js draws him in the shortlist."""
    s, call = p["summary"], p["agency"]["call"]
    a, t = s["attention_score"], s["translation_score"]
    if a > t:
        raise SystemExit("The preview shows overlooked players, so Translation should be above Attention.")
    return (f"<li><a><span class='rank'>{place}</span><span class='who'><span class='name'>{html.escape(s['name'])}</span>"
            f"<span class='sub'>{s['height']} {s['division']} {s['position']}, {html.escape(s['school'])}</span></span>"
            f"<span class='gap' style='--a:{a};--t:{t}'><span class='run'></span><span class='dot hollow a'></span><span class='dot t'></span>"
            f"<span class='at a low'>{a:.1f}</span><span class='at t high'>{t:.1f}</span></span>"
            f"<span class='under num'>{s['underrated_score']:.1f}</span><span class='call {TONE.get(call, '')}'>{call}</span></a></li>")


def home_card() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "synthetic.duckdb"
        ensure_database(db)
        backend = DuckDBSearchBackend(db, dataset="synthetic")
        svc = ScoutService(backend=backend, db_path=db)
        players = [svc.player(r["player_id"]) for r in svc.search("")["results"][:3]]  # the same three that top the home page
    return card("<h1>Find the players attention missed.</h1><div class='lede'>A demo with made-up players"
                "<p class='key'><span><i class='dot hollow'></i>Attention</span><span><i class='dot'></i>Stats against D1</span><span>Underrated</span></p></div>"
                f"<section id='shortlist'><ol>{''.join(row(i, p) for i, p in enumerate(players, 1))}</ol></section>")


def real_card() -> str:
    v = real_page.values(json.loads(real_page.RESULT.read_text()))  # stops if the wording no longer fits the result
    return card("<h1>Does it work on real players?</h1><p class='lede'>The score did not beat points per game.</p>"
                f"<ul class='results'>{v['chart']}</ul><div class='axis'><span></span><span class='ends'><span>‹ Worse</span>"
                f"<span class='zero' style='--at:{v['zero']}%'>Points per game</span><span>Better ›</span></span><span></span></div>")


def icon_card() -> str:
    svg = (WEB / "icon.svg").read_text().replace('rx="14"', 'rx="0"')  # phones round the corners themselves
    return f"<!doctype html><style>*{{margin:0}}svg{{display:block;width:180px;height:180px}}</style>{svg}"


def draw(page: str, out: Path, width: int, height: int) -> None:
    with tempfile.TemporaryDirectory() as tmp:  # a throwaway profile: never the person's own browser
        source = Path(tmp) / "card.html"
        source.write_text(page)
        subprocess.run([CHROME, "--headless", "--disable-gpu", "--hide-scrollbars", "--no-first-run", f"--user-data-dir={tmp}/profile",
                        "--force-device-scale-factor=1", f"--window-size={width},{height}", f"--screenshot={out}", source.as_uri()],
                       check=True, capture_output=True, timeout=60)


def main() -> None:
    out = WEB / "previews"
    out.mkdir(exist_ok=True)
    draw(home_card(), out / "home.png", 1200, 630)
    draw(real_card(), out / "real-players.png", 1200, 630)
    draw(icon_card(), out / "icon.png", 180, 180)
    print(*(f"{f.name}: {f.stat().st_size / 1000:.0f} KB" for f in sorted(out.glob("*.png"))), sep="\n")


if __name__ == "__main__":
    main()
