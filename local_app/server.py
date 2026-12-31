"""The real-player page, served to this computer and nowhere else.

    .venv/bin/python -m local_app          # then open http://localhost:8622

The names it shows can't be published, so it is kept apart from the public site in two ways. It isn't in
web/, which is the folder the public build copies. And it refuses anything that didn't come from a browser
on this computer: it listens on 127.0.0.1 only, and if someone starts it another way, puts a tunnel in
front of it, or gets another website to call it, every request is turned away before it reaches the data.

What the page shows is worked out in scout/live_page.py. This file only passes it along.
"""

from __future__ import annotations

import argparse
import ipaddress
import re
import threading
from datetime import date
from typing import Any, Callable

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field

from scout import live, live_page, live_report, watchlist
from scout.config import PROJECT_ROOT

HERE, WEB = PROJECT_ROOT / "local_app", PROJECT_ROOT / "web"
PORT = 8622
FILES = {  # address -> (file, type). Nothing else on disk can be asked for.
    "/": (HERE / "index.html", "text/html"), "/local.css": (HERE / "local.css", "text/css"),
    "/first.js": (HERE / "first.js", "text/javascript"), "/app.js": (HERE / "app.js", "text/javascript"),
    "/suggest.js": (WEB / "suggest.js", "text/javascript"), "/filters.js": (WEB / "filters.js", "text/javascript"), "/steady.js": (WEB / "steady.js", "text/javascript"),
    "/style.css": (WEB / "style.css", "text/css"), "/icon.svg": (WEB / "icon.svg", "image/svg+xml"),
    "/fonts/BigShoulders-Bold.ttf": (WEB / "fonts" / "BigShoulders-Bold.ttf", "font/ttf"),
}
HEADERS = {
    "Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff", "Cross-Origin-Resource-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin", "X-Robots-Tag": "noindex",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; "
                               "form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
}
OURS = "x-scoutagent"  # the page sends this with every save. Another website can't, without permission this server never gives.
LOCAL_HOST = re.compile(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::\d+)?", re.IGNORECASE)
PASSED_ALONG = ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-real-ip", "cf-connecting-ip", "via")  # what a tunnel or proxy adds
PLAYER_ID = r"^\d+-\d{4}-\d+$"
saving, refreshing = threading.Lock(), threading.Lock()


def refusal(request: Request) -> str | None:
    """Why this request can't be answered, or None if it came from a browser on this computer."""
    h = request.headers
    try:
        near = ipaddress.ip_address(request.client.host).is_loopback if request.client else False
    except ValueError:
        near = False
    if not near or any(k in h for k in PASSED_ALONG):
        return "This page only opens on the computer it runs on."
    if not LOCAL_HOST.fullmatch(h.get("host", "")):
        return "Open this page at http://localhost, not under another name."
    if request.url.path != "/" and h.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
        return "Another website can't use this page."
    if request.method not in ("GET", "HEAD"):
        if h.get("origin", f"{request.url.scheme}://{h['host']}") != f"{request.url.scheme}://{h['host']}" or OURS not in h:
            return "Only this page can save changes."
    return None


class Note(BaseModel):
    note: str = Field(max_length=5000)


def create_app(today: Callable[[], date] = date.today) -> FastAPI:
    app = FastAPI(title="ScoutAgent, real players", openapi_url=None, docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def only_this_computer(request: Request, call_next: Any) -> Response:
        problem = refusal(request)
        response = PlainTextResponse(problem, 403) if problem else await call_next(request)
        response.headers.update(HEADERS)
        return response

    @app.exception_handler(live_page.Problem)
    async def said_in_words(_: Request, e: live_page.Problem) -> JSONResponse:
        return JSONResponse({"problem": str(e)}, 409)

    @app.exception_handler(FileNotFoundError)
    async def swapping(_: Request, e: FileNotFoundError) -> JSONResponse:
        return JSONResponse({"problem": "The data is being replaced right now. Try again in a moment."}, 503)

    @app.exception_handler(RequestValidationError)
    async def odd_request(_: Request, e: RequestValidationError) -> JSONResponse:
        too_long = any(x["type"] == "string_too_long" for x in e.errors())
        return JSONResponse({"problem": "That's too long to save." if too_long else "The page asked for something that doesn't exist."}, 400)

    for path, (file, kind) in FILES.items():
        app.add_api_route(path, lambda file=file, kind=kind: FileResponse(file, media_type=kind), methods=["GET"], response_class=FileResponse)

    def board() -> live_page.Board:
        found = live_page.open_board(live.LIVE_DIR)
        if found is None or live.outdated(live.LIVE_DIR):
            raise live_page.Problem("The data on this Mac has changed. Reload the page.")
        return found

    @app.get("/api/start")
    def start() -> dict[str, Any]:
        return live_page.header(live.LIVE_DIR, today())

    @app.get("/api/search")
    def search(q: str = "", f: str = "", sort: str = "Best for this search", small: bool = False, recent: bool = False, first: int = 0, limit: int = 25) -> dict[str, Any]:
        if sort not in live_page.SORTS:
            raise live_page.Problem("There's no way to sort by that.")
        return live_page.search_page(board(), q[:500], sort, small, recent, max(first, 0), min(max(limit, 1), 6000), filters=f[:2000])

    @app.get("/api/latest")
    def latest(days: int = 1, everywhere: bool = False, first: int = 0, limit: int = 25) -> dict[str, Any]:
        return live_page.latest_page(board(), days if days in (1, 3, 7) else 1, everywhere, max(first, 0), min(max(limit, 1), 6000))

    @app.get("/api/watchlist")
    def saved() -> dict[str, Any]:
        return live_page.watchlist_page(board(), live.LIVE_DIR)

    @app.get("/api/player/{player_id}")
    def player(player_id: str) -> dict[str, Any]:
        return live_report.player_page(board(), live.LIVE_DIR, player_id)

    @app.get("/api/compare")
    def compare(ids: str) -> dict[str, Any]:
        return live_page.compare_page(board(), ids.split(","))

    def save(change: Callable[..., None], player_id: str, *more: Any) -> dict[str, Any]:
        """Change the watchlist file, one change at a time so two quick saves can't undo each other."""
        if not re.fullmatch(PLAYER_ID, player_id):
            raise live_page.Problem("That isn't a player.")
        with saving:
            live_page.saved_players(live.LIVE_DIR)  # raises in words if the file is damaged
            change(live.LIVE_DIR, player_id, *more)
            now = live_page.saved_players(live.LIVE_DIR)
        return {"saved": player_id in now, "note": now.get(player_id, {}).get("note", ""), "count": len(now)}

    @app.put("/api/watchlist/{player_id}")
    def add(player_id: str) -> dict[str, Any]:
        board().player(player_id)
        return save(watchlist.add, player_id)

    @app.delete("/api/watchlist/{player_id}")
    def remove(player_id: str) -> dict[str, Any]:
        return save(watchlist.remove, player_id)

    @app.put("/api/note/{player_id}")
    def note(player_id: str, body: Note) -> dict[str, Any]:
        board().player(player_id)
        return save(watchlist.set_note, player_id, body.note)

    @app.post("/api/refresh")
    def refresh(rebuild: bool = False) -> dict[str, Any]:
        """Check the source, at most once a day (scout/live.py keeps count), or rebuild from the files already here."""
        if not refreshing.acquire(blocking=False):
            raise live_page.Problem("Already checking. Give it a minute.")
        try:
            return {"ok": True, "said": live.refresh(live.build_board, live.LIVE_DIR, rebuild=rebuild)}
        except live.LiveBoardError as e:
            return {"ok": False, "said": f"That didn't work. {e}"}
        finally:
            refreshing.release()

    return app


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="The real-player page, on this computer only")
    parser.add_argument("--port", type=int, default=PORT)
    port = parser.parse_args().port
    print(f"Open http://localhost:{port}  (this computer only; Ctrl+C stops it)")
    # No access log: it would write every search, and searches can be names.
    uvicorn.run(create_app(), host="127.0.0.1", port=port, access_log=False, log_level="warning", proxy_headers=False, server_header=False)


if __name__ == "__main__":
    main()
