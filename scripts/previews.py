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

WEB = PROJECT_ROOT / "web"
CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
QUERY = "D2 point guard under 6'3\" who can really pass"
TONE = {"Sign": "good", "Pass": "warn"}
CARD = """
body { width: 1200px; height: 630px; max-width: none; padding: 60px 72px; overflow: hidden; display: flex; flex-direction: column; font-size: 26px; font-weight: 500; }
.brand { display: flex; align-items: center; gap: 16px; font-size: 30px; font-weight: 600; }
.brand svg { width: 48px; height: 48px; }
h1 { font-size: 67px; margin-top: 24px; white-space: nowrap; }
.lede { font-size: 30px; font-weight: 400; margin-top: 10px; max-width: none; }
.search { margin-top: auto; padding: 16px 28px; border-radius: 22px; box-shadow: 0 0 0 2px var(--line), 0 12px 40px rgb(var(--shadow) / .08); font-size: 28px; }
.list { margin: 10px 28px -8px; }
.list li { display: grid; grid-template-columns: 1fr 1fr 120px 90px; gap: 24px; align-items: center; padding: 12px 0; }
.list li + li { border-top: 2px solid var(--line); }
.list .chip { font-size: 22px; padding: 4px 16px; justify-self: start; }
.list .name { font-size: 28px; } .list .sub { font-size: 24px; } .list .num { font-size: 28px; font-weight: 600; text-align: right; }
.gaps { margin-top: auto; background: var(--surface); border-radius: 22px; padding: 18px 28px; }
.gaps li { grid-template-columns: 430px 1fr; gap: 32px; min-height: 66px; font-size: 26px; }
.gaps .value { display: none; }
.gap { background-size: 3px 100%; } .gap::before { height: 4px; top: calc(50% - 2px); }
.gap::after { width: 22px; height: 22px; left: calc(var(--dot) - 11px); top: calc(50% - 11px); box-shadow: 0 0 0 4px var(--surface); }
.gaps .axis { margin: 0; font-size: 22px; } .gaps .axis .ends { grid-column: 2; }
"""


def card(body: str) -> str:
    icon = (WEB / "icon.svg").read_text()
    return (f"<!doctype html><meta charset='utf-8'><style>{(WEB / 'style.css').read_text()}{CARD}</style>"
            f"<p class='brand'>{icon}ScoutAgent</p>{body}")


def home_card() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "synthetic.duckdb"
        ensure_database(db)
        backend = DuckDBSearchBackend(db, dataset="synthetic")
        svc = ScoutService(backend=backend, db_path=db)
        rows = [svc.player(r["player_id"]) for r in svc.search(QUERY)["results"][:3]]
    items = "".join(
        f"<li><span class='name'>{html.escape(p['summary']['name'])}</span>"
        f"<span class='sub'>{p['summary']['position']} · {p['summary']['height']} · {html.escape(p['summary']['school'])}</span>"
        f"<span class='chip {TONE.get(p['agency']['call'], '')}'>{p['agency']['call']}</span>"
        f"<span class='num'>{p['summary']['underrated_score']:.1f}</span></li>" for p in rows)
    return card(f"<h1>Find the players attention missed.</h1><p class='lede'>Demo with made-up players</p>"
                f"<p class='search'>{html.escape(QUERY)}</p><ul class='list'>{items}</ul>")


def real_card() -> str:
    v = real_page.values(json.loads(real_page.RESULT.read_text()))  # stops if the wording no longer fits the result
    axis = (f"<li class='axis'><span class='ends'><span>‹ Worse</span><span class='zero' style='--at:{v['zero']}%'>"
            "Points per game</span><span>Better ›</span></span></li>")
    return card("<h1>Does it work on real players?</h1><p class='lede'>The score did not beat points per game.</p>"
                f"<ul class='gaps'>{v['chart']}{axis}</ul>")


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
