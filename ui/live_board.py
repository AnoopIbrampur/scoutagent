"""The live board page: this season's real D1 players, from data/real/live/ on this Mac.

app.py shows it only when has_board() and private() are both true: a board has been built here, and
the app only answers to this computer. The hosted demo has neither, so it can't show this page. There
is no refresh button on purpose, so the page itself never downloads anything. To refresh:

    python -m scripts.refresh_live_board
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Callable

import pandas as pd
import streamlit as st

from scout import live
from scout.config import SCORING_CONFIG
from scout.sportsdataverse import MIN_MINUTES

STALE_DAYS = 3
COMMAND = "cd ~/scoutagent && .venv/bin/python -m scripts.refresh_live_board"
YEARS = ["Freshman", "Sophomore", "Junior", "Senior"]
BASELINE_COLUMN = {"points_pg": ("points per game", "points_pg")}  # what Phase 3 named, and where it is here


def has_board() -> bool:
    return live.current(live.LIVE_DIR) is not None


def private() -> bool:
    """True if the app only answers to this computer. Streamlit's default also answers to the whole Wi-Fi."""
    return st.get_option("server.address") in ("localhost", "127.0.0.1", "::1")


@st.cache_data(show_spinner=False, max_entries=1)
def load(folder: str, built: float) -> tuple[dict[str, Any], pd.DataFrame]:
    """The board and its players. `built` changes when a refresh swaps in a new one."""
    board = live.load_board(Path(folder))
    return board, pd.DataFrame(board.pop("players"))


def day(iso: str) -> str:
    d = date.fromisoformat(iso[:10])
    return f"{d:%B} {d.day}, {d.year}"


def height(inches: float | None) -> str:
    return "" if pd.isna(inches) else f"{int(inches) // 12}'{int(inches) % 12}\""


def set_view(everyone: bool, top_quarter: float) -> None:
    """Put every filter at the opening view, or wide open."""
    st.session_state.update(
        lb_team=(0, 100) if everyone else (0, 50), lb_score=0.0 if everyone else top_quarter, lb_small=everyone,
        lb_text="", lb_pos=[], lb_year=[], lb_height=60, lb_active=False)


def filtered(t: pd.DataFrame, latest: str, days: int) -> pd.DataFrame:
    """Apply whatever the filters say. Empty position or class means any."""
    s = st.session_state
    keep = t["team_pct"].between(*s.lb_team) & (t["score"] >= s.lb_score)
    if s.lb_text.strip():
        words = s.lb_text.strip()
        keep &= t["name"].str.contains(words, case=False, regex=False) | t["school"].str.contains(words, case=False, regex=False)
    if s.lb_pos:
        keep &= t["position"].isin(s.lb_pos)
    if s.lb_year:
        keep &= t["year"].isin(s.lb_year)
    if s.lb_height > 60:
        keep &= t["height_in"] >= s.lb_height
    if not s.lb_small:
        keep &= t["sample"] == "full"
    if s.lb_active:
        keep &= pd.to_datetime(t["last_game"]) > pd.Timestamp(latest) - pd.Timedelta(days=days)
    return t[keep]


def show(chips: Callable[..., None], today: date | None = None) -> None:
    """Draw the page. `chips` is app.py's capsule row."""
    where = live.current(live.LIVE_DIR)
    board, t = load(str(live.LIVE_DIR), (where / "board.json").stat().st_mtime)
    checked, test = live.status(live.LIVE_DIR), board["test"]
    age = ((today or date.today()) - date.fromisoformat(board["latest_game"])).days
    baseline, baseline_column = BASELINE_COLUMN[test["baseline"]]
    sort = "score" if test["beat"] else baseline_column

    st.markdown("<p class='sa-overline'>ScoutAgent live board</p><h1 class='sa-display'>This season's D1 players.</h1>"
                "<p class='sa-lede'>Real players, scored from this season's box scores. This page and its data stay on this Mac.</p>",
                unsafe_allow_html=True)
    st.space("small")
    chips([("Real players", "accent"), (f"Games through {day(board['latest_game'])}", "warn" if age > STALE_DAYS else "good"),
           (f"{len(t):,} players, {board['teams']} teams", "")])
    if age > STALE_DAYS:
        st.warning(f"This data is {age} days old. The latest game here is from {day(board['latest_game'])}. If a refresh finds "
                   "nothing newer, either the source is behind or nobody has played since.")
        st.code(COMMAND, language="bash")
    if checked.get("problem"):
        st.warning(f"The refresh on {day(checked['failed_at'])} failed, so this is the last good board. "
                   f"What went wrong: {checked['problem']}")

    span = f"{test['edge']:+.3f}, 95% interval {test['low']:+.3f} to {test['high']:+.3f}"
    st.markdown(
        (f"**The score did not beat {baseline}.** " if not test["beat"] else f"**The score beat {baseline}.** ")
        + f"That was the locked test on {test['players']} real players who moved up ({span}), so the list starts sorted by "
        + (f"{baseline}. " if not test["beat"] else "score. ")
        + "This page doesn't know who is in the transfer portal, and it makes no sign, watch or pass call.")

    if "lb_team" not in st.session_state:
        set_view(False, board["top_quarter"])
    a, b, c = st.columns([2.2, 1.6, 1.2], gap="medium", vertical_alignment="bottom")
    a.text_input("Player or school", key="lb_text", placeholder="Name or school")
    a.pills("Position", ["PG", "SG", "SF", "PF", "C"], key="lb_pos", selection_mode="multi")
    b.slider("Team strength", 0, 100, key="lb_team", help="Percentile of the team's rating among this season's D1 teams. 50 is the middle.")
    b.slider("Score at least", 0.0, 100.0, key="lb_score", step=0.1, format="%.1f",
             help=f"The top quarter of players with {MIN_MINUTES}+ minutes starts at {board['top_quarter']:.1f}.")
    with c.popover("More filters", width="stretch"):
        st.pills("Class", YEARS, key="lb_year", selection_mode="multi")
        st.slider("Height at least (inches)", 60, 90, key="lb_height")
        st.toggle(f"Include small samples (under {MIN_MINUTES} minutes)", key="lb_small")
        st.toggle(f"Played in the last {board['days']} days", key="lb_active")
    c.button("High scores, weaker teams", on_click=set_view, args=(False, board["top_quarter"]), width="stretch",
             help="The opening view: top-quarter scores in the weaker half of D1.")
    c.button("Everyone", on_click=set_view, args=(True, board["top_quarter"]), width="stretch")

    rows = filtered(t, board["latest_game"], board["days"]).sort_values([sort, "player_id"], ascending=[False, True])
    small = int((rows["sample"] == "small").sum())
    st.markdown(f"<p class='sa-section'>{len(rows):,} <span class='sa-label'>of {len(t):,} players"
                + (f" · {small:,} with a small sample" if small else "") + "</span></p>", unsafe_allow_html=True)
    if rows.empty:
        st.caption("Nobody matches. Loosen a filter, or press Everyone.")
    else:
        table = pd.DataFrame({
            "Name": rows["name"], "PPG": rows["points_pg"], "Score": rows["score"], "Change": rows["change"],
            "Team": rows["team_pct"], "Pos": rows["position"], "Ht": rows["height_in"].map(height), "Class": rows["year"],
            "School": rows["school"], "Min": rows["minutes"], "Sample": rows["sample"].map({"full": "", "small": "Small"}),
            "Last game": pd.to_datetime(rows["last_game"])})
        number = st.column_config.NumberColumn
        st.dataframe(table, hide_index=True, width="stretch", height=min(38 + 35 * len(table), 640), placeholder="", column_config={
            "Name": st.column_config.TextColumn(width=170),
            "PPG": number(format="%.1f", width=62, help="Points per game this season"),
            "Score": number(format="%.1f", width=64, help="The refitted ScoutAgent score, 0 to 100, frozen before the locked test"),
            "Change": number(f"{board['days']} days", format="%+.1f", width=74,
                             help=f"How his score moved in {board['days']} days against the same players, usually over 2 or 3 games. "
                                  "It leaves out the rise that comes only from playing more minutes. Blank if he was under "
                                  f"{MIN_MINUTES} minutes back then or hasn't played since."),
            "Team": number("Team strength", format="%.0f", width=104, help="Percentile among D1 teams this season"),
            "Pos": st.column_config.TextColumn(width=48), "Ht": st.column_config.TextColumn(width=54),
            "Class": st.column_config.TextColumn(width=88), "School": st.column_config.TextColumn(width=190),
            "Min": number(format="%.0f", width=56, help="Minutes this season"),
            "Sample": st.column_config.TextColumn(width=66, help=f"Small means under {MIN_MINUTES} minutes: don't read much into it"),
            "Last game": st.column_config.DateColumn(format="MMM D", width=82)})
        st.caption("Click a column to sort by it.")

    st.markdown("<p class='sa-section'>How to read this</p>", unsafe_allow_html=True)
    start, full = SCORING_CONFIG["reliability_prior"], SCORING_CONFIG["full_trust_minutes"]
    st.markdown(
        f"- **It's a partial season.** The locked test used full seasons. {board['still_pulled']:.0%} of players here are still under "
        f"{full} minutes, and until then a score is pulled toward {start:.0f}.\n"
        f"- **Players are compared with this season's D1 players at the same position who have {MIN_MINUTES}+ minutes.** Anyone "
        "under that is marked as a small sample.\n"
        f"- **Not on the board:** {board['left_out']} D1 players with no position listed, and anyone who hasn't played a minute.\n"
        "- **Class year and height** come from the source's rosters and bios. Class year isn't used in the score.")
    st.caption(f"Source last checked {day(checked['checked_at'])}. " if checked.get("checked_at") else "")
    st.caption("Data: [SportsDataverse](https://github.com/sportsdataverse/sportsdataverse-data/releases) (sportsdataverse.org), "
               "CC BY 4.0. The underlying data comes from ESPN and the NCAA, whose own terms still apply.")
