"""This season's real D1 players, from data/real/live/ on this Mac: search, player pages, latest games, watchlist.

app.py shows it only when has_board() and private() are both true: a board has been built here, and
the app only answers to this computer. A copy of the app anywhere else has neither.

Nothing downloads unless "Get the latest games" is pressed, and that checks the source at most once a day.
The same thing from a terminal:

    python -m scripts.refresh_live_board

Points and minutes lead everywhere. The ScoutAgent score is shown last, with how it did in the locked
test, and there are no Sign, Watch or Pass calls on real people.
"""

from __future__ import annotations

import html
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import streamlit as st

from scout import live, watchlist
from scout.config import SCORING_CONFIG
from scout.live_search import CONFERENCES, POWER, parse, search
from scout.query_parser import inches_to_str
from scout.sportsdataverse import MIN_MINUTES
from ui.parts import chips, percentile_chart

STALE_DAYS = 3
GROUP_NAME = {"G": "guards", "F": "forwards", "C": "centers"}
BASELINE_NAME = {"points_pg": "points per game"}  # what Phase 3 named
START = "smaller conference"  # what the list shows before anything is typed
EXAMPLES = {
    "6'5 wing, small conference, 38% from three": "6'5 wing from a smaller conference who shoots 38% from three",
    "Point guards with 5+ assists": "point guards with 5+ assists and under 3 turnovers",
    "Freshmen scoring 12+, mid-major": "mid-major freshmen scoring 12+",
    "Shot blockers, mid-major": "mid-major big who protects the rim",
    "Guards heating up lately": "mid-major guards heating up lately",
}
SORTS = {  # menu label -> column
    "Best for this search": None, "Points": "points_pg", "Minutes": "minutes_pg", "Rebounds": "rebounds_pg", "Assists": "assists_pg",
    "3P%": "three_pct", "True shooting": "ts_pct", "Last 5 games": "trend", "ScoutAgent score": "score",
}
# Every control's starting value. show() sets them on each run, because Streamlit forgets a control that
# leaves the screen while the browser remembers it: come back, and the button would say one thing and the
# page another. Ticked rows can't be set, so those lists get a new key on each visit instead.
DEFAULTS = {"lb_page": "Search", "lb_query": "", "lb_sort": "Best for this search", "lb_small": False, "lb_active": False,
            "lb_section": "Overview", "lb_span": "Last day", "lb_from": "Smaller conferences"}
COLUMNS = {  # column -> (heading, is a percentage, format, width, help)
    "points_pg": ("PPG", False, "%.1f", 58, "Points per game"), "minutes_pg": ("Min", False, "%.1f", 54, "Minutes per game"),
    "rebounds_pg": ("RPG", False, "%.1f", 58, "Rebounds per game"), "assists_pg": ("APG", False, "%.1f", 58, "Assists per game"),
    "blocks_pg": ("BPG", False, "%.1f", 58, "Blocks per game"), "steals_blocks": ("STL+BLK", False, "%.1f", 80, "Steals plus blocks per game"),
    "three_pct": ("3P%", True, "%.1f%%", 66, "Three-point percentage"), "ts_pct": ("TS%", True, "%.1f%%", 66, "True shooting: points per shot, counting threes and free throws"),
    "ast_to": ("AST/TO", False, "%.1f", 70, "Assists per turnover"), "skills": ("Match", False, "%.0f", 62, "Average percentile in the skills you asked for"),
    "trend": ("Last 5", False, "%+.1f", 64, "Points per game in his last 5 games, minus his earlier games"),
    "score": ("Score", False, "%.1f", 60, "ScoutAgent score, 0 to 100. It did not beat points per game in the locked test."),
}


# --------------------------------------------------------------------------- where the data is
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


@st.cache_data(show_spinner=False, max_entries=50)
def games(folder: str, built: float, player_id: str) -> pd.DataFrame:
    return live.game_log(Path(folder), player_id)


@st.cache_data(show_spinner=False, max_entries=4)
def nights(folder: str, built: float, days: int) -> pd.DataFrame:
    return live.latest_games(Path(folder), days)


def turn_page() -> None:
    """Start the lists fresh. Called whenever another view, or the demo, takes the screen."""
    st.session_state.lb_visit = visit() + 1


def visit() -> int:
    return st.session_state.get("lb_visit", 0)


def update(rebuild: bool = False) -> None:
    """The button: check the source (at most once a day) and keep what happened to show on the next run."""
    with st.spinner("Checking for new games…"):
        try:
            st.session_state.lb_update = live.refresh(live.build_board, live.LIVE_DIR, rebuild=rebuild)
        except live.LiveBoardError as e:
            st.session_state.lb_update = f"That didn't work. {e}"


# --------------------------------------------------------------------------- small helpers
def day(iso: str) -> str:
    d = date.fromisoformat(iso[:10])
    return f"{d:%B} {d.day}, {d.year}"


def height(inches: float | None) -> str:
    return "" if pd.isna(inches) else inches_to_str(int(inches))


def number(v: float | None, form: str = "{:.1f}") -> str:
    return "–" if pd.isna(v) else form.format(v)


def percent(v: float | None) -> str:
    return "–" if pd.isna(v) else f"{100 * v:.1f}%"


def ordinal(v: float) -> str:
    n = int(round(v))
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def plural(n: int, one: str) -> str:
    return f"{n:,} {one}{'' if n == 1 else 's'}"


def conference(key: str) -> str:
    return CONFERENCES.get(key, (key,))[0]


def result(g: pd.Series) -> str:
    return f"{'W' if g['won'] else 'L'} {g['team_score']:.0f}–{g['opponent_team_score']:.0f}"


def column_config(shown: list[str]) -> dict[str, Any]:
    text, num = st.column_config.TextColumn, st.column_config.NumberColumn
    return {COLUMNS[c][0]: num(format=COLUMNS[c][2], width=COLUMNS[c][3], help=COLUMNS[c][4]) for c in shown} | {
        "Name": text(width=150), "Pos": text(width=46, help="Listed as guard, forward or center. PG or SG, and SF or PF, is estimated from assists and rebounds."),
        "Ht": text(width=50), "Class": text(width=84), "School": text(width=150), "Conference": text(width=120)}


def player_table(rows: pd.DataFrame, extra: str | None = None) -> tuple[pd.DataFrame, dict[str, Any]]:
    """The list everyone sees. `extra` is the column it is ranked by, moved next to the name."""
    shown = list(dict.fromkeys([extra or "points_pg", "points_pg", "minutes_pg", "rebounds_pg", "assists_pg", "three_pct", "trend", "score"]))
    values = {COLUMNS[c][0]: rows[c].astype(float) * (100 if COLUMNS[c][1] else 1) for c in shown}
    lead = [COLUMNS[c][0] for c in shown[:3 if extra and extra != "points_pg" else 2]]
    about = {"Pos": rows["position"], "Ht": rows["height_in"].map(height), "Class": rows["year"], "School": rows["place"],
             "Conference": rows["conference"].map(conference)}
    table = pd.DataFrame({"Name": rows["name"], **{k: values[k] for k in lead}, **about, **{k: v for k, v in values.items() if k not in lead}})
    return table, column_config(shown)


# --------------------------------------------------------------------------- one player
def player_page(p: pd.Series, board: dict[str, Any], log: pd.DataFrame, tag: str = "") -> None:
    """Everything about one player. Takes the player, not a selection, so any page can open anyone."""
    pid, group = p["player_id"], GROUP_NAME[p["group"]]
    about = [height(p["height_in"]), p["position"], p["year"], p["school"], conference(p["conference"])]
    st.markdown(f"<p class='sa-overline'>{html.escape(tag)}</p><h2 class='sa-title'>{html.escape(p['name'])}</h2>"
                f"<p class='sa-meta'>{html.escape(' · '.join(a for a in about if isinstance(a, str) and a))}</p>", unsafe_allow_html=True)
    small = p["sample"] == "small"
    chips(([(f"Small sample: {p['minutes']:.0f} minutes", "warn")] if small else [])
          + [(f"Started {p['starts']:.0f} of {p['games']:.0f}", ""), (f"Last played {day(p['last_game'])}", "")])

    m = st.columns(4)
    for box, column, label in zip(m, ("points_pg", "minutes_pg", "rebounds_pg", "assists_pg"), ("Points", "Minutes", "Rebounds", "Assists")):
        box.metric(label, number(p[column]))
    m = st.columns(4)
    m[0].metric("FG%", percent(p["fg_pct"]), help=f"Field goals. {number(p['fg_att_pg'])} tries a game.")
    m[1].metric("3P%", percent(p["three_pct"]), help=f"{number(p['three_att_pg'])} tries a game")
    m[2].metric("FT%", percent(p["ft_pct"]), help=f"{number(p['ft_att_pg'])} tries a game")
    m[3].metric("TS%", percent(p["ts_pct"]), help="True shooting: points per shot, counting threes and free throws")

    view = st.segmented_control("Section", ["Overview", "Last 5 games", "Game log"], key="lb_section",
                                label_visibility="collapsed") or "Overview"
    if view == "Overview":
        overview(p, board, group)
    elif view == "Last 5 games":
        lately(p)
    else:
        st.dataframe(log_table(log), hide_index=True, width="stretch", height=min(38 + 35 * len(log), 560))
        st.caption(f"{plural(len(log), 'game')} with minutes, newest first.")

    saved = watchlist.load(live.LIVE_DIR)
    st.markdown("<p class='sa-section' style='margin-top:18px'>Your notes</p>", unsafe_allow_html=True)
    st.session_state[f"lb-note-{pid}"] = saved.get(pid, {}).get("note", "")  # always what's in the file
    st.text_area("Notes", key=f"lb-note-{pid}", label_visibility="collapsed", height=90,
                 placeholder="What you saw on film. Saving a note also adds him to your watchlist.",
                 on_change=lambda: watchlist.set_note(live.LIVE_DIR, pid, st.session_state[f"lb-note-{pid}"]))
    if pid in saved:
        st.button("Remove from watchlist", key=f"lb-off-{pid}", on_click=watchlist.remove, args=(live.LIVE_DIR, pid),
                  help="This also deletes your note on him" if saved[pid]["note"] else None)
    else:
        st.button("Add to watchlist", key=f"lb-on-{pid}", on_click=watchlist.add, args=(live.LIVE_DIR, pid), type="primary")
    st.caption("Notes and the watchlist are saved only on this Mac.")


def overview(p: pd.Series, board: dict[str, Any], group: str) -> None:
    names = {"points_pg": "Points", "rebounds_pg": "Rebounds", "assists_pg": "Assists", "steals_pg": "Steals", "blocks_pg": "Blocks",
             "ts_pct": "True shooting", "three_pct": "3P%", "ft_pct": "FT%", "ast_to": "Assists per turnover"}
    points = [{"label": f"{names[s]}  {percent(p[s]) if s.endswith('_pct') else number(p[s])}", "percentile": round(p[f"pct_{s}"], 1), "weight": 1}
              for s in live.COMPARED if pd.notna(p[f"pct_{s}"])]
    st.markdown(f"<p class='sa-section' style='margin-top:6px'>Against D1 {group}</p>", unsafe_allow_html=True)
    if points:
        st.altair_chart(percentile_chart(points), width="stretch")
        left_out = [names[s] for s in ("three_pct", "ft_pct") if pd.isna(p[f"pct_{s}"])]
        st.caption(f"The share of D1 {group} with {MIN_MINUTES}+ minutes that he beats, per game. The dashed line is the middle."
                   + (f" Too few tries to compare: {', '.join(left_out)}." if left_out else ""))
    else:
        st.caption(f"The comparison starts at {MIN_MINUTES} minutes. He has {p['minutes']:.0f}.")
    st.caption(f"Also {number(p['turnovers_pg'])} turnovers a game. His team is stronger than {p['team_pct']:.0f}% of D1.")
    test = board["test"]
    st.caption(f"ScoutAgent score: {p['score']:.1f} of 100. In a locked test on {test['players']} real players who moved up, this score "
               + ("beat" if test["beat"] else "did not beat") + f" {BASELINE_NAME[test['baseline']]} at predicting who would earn minutes, "
               + "so treat it as one more number, not a verdict.")


def lately(p: pd.Series) -> None:
    if pd.isna(p["trend"]):
        st.caption(f"This needs {2 * live.LAST} games: his last {live.LAST}, and at least {live.LAST} before them. He has played {p['games']:.0f}.")
        return
    rows = [(name, p[f"last_{k}"], p[f"earlier_{k}"]) for name, k in
            (("Points", "points"), ("Minutes", "minutes"), ("Rebounds", "rebounds"), ("Assists", "assists"))]
    st.dataframe(pd.DataFrame({"Per game": [r[0] for r in rows], f"Last {live.LAST}": [number(r[1]) for r in rows],
                               f"Earlier {p['earlier_games']:.0f}": [number(r[2]) for r in rows],
                               "Change": [number(r[1] - r[2], "{:+.1f}") for r in rows]}), hide_index=True, width="stretch")
    st.caption("Five games is a small sample, and the opponents differ. It shows what happened, not what comes next.")


def log_table(log: pd.DataFrame) -> pd.DataFrame:
    made = lambda a, b: [f"{x:.0f}-{y:.0f}" for x, y in zip(log[a], log[b])]  # noqa: E731
    return pd.DataFrame({
        "Date": pd.to_datetime(log["game_date"]).dt.strftime("%b %-d"), "Opponent": np.where(log["home_away"] == "away", "at ", "vs ") + log["opponent"].fillna("?"),
        "Result": [result(g) for _, g in log.iterrows()], "Min": log["minutes"].round().astype(int), "Pts": log["points"], "Reb": log["rebounds"],
        "Ast": log["assists"], "Stl": log["steals"], "Blk": log["blocks"], "TO": log["turnovers"], "FG": made("fgm", "fga"), "3P": made("tpm", "tpa"),
        "FT": made("ftm", "fta")})


def compare(rows: pd.DataFrame) -> None:
    """Two or three players side by side, with each number's percentile at his position group."""
    def cell(p: pd.Series, s: str) -> str:
        shown = percent(p[s]) if s.endswith("_pct") else number(p[s])
        rank = p.get(f"pct_{s}")
        return shown if rank is None or pd.isna(rank) else f"{shown}  ({ordinal(rank)})"
    stats = {"Points": "points_pg", "Rebounds": "rebounds_pg", "Assists": "assists_pg", "Steals": "steals_pg", "Blocks": "blocks_pg",
             "Turnovers": "turnovers_pg", "True shooting": "ts_pct", "3P%": "three_pct", "FT%": "ft_pct", "AST/TO": "ast_to"}
    out = {}
    for _, p in rows.iterrows():
        title = p["name"] if p["name"] not in out else f"{p['name']} ({p['place']})"
        out[title] = {"School": p["place"], "Conference": conference(p["conference"]), "Position": p["position"], "Height": height(p["height_in"]) or "–",
                      "Class": p["year"] or "–", "Games": f"{p['games']:.0f}", "Minutes": number(p["minutes_pg"])} | {
                          k: cell(p, s) for k, s in stats.items()} | {
                          "Last 5, points": number(p["trend"], "{:+.1f}"), "ScoutAgent score": number(p["score"])}
    st.markdown("<p class='sa-section'>Side by side</p>", unsafe_allow_html=True)
    table = pd.DataFrame(out)
    st.dataframe(table, width="stretch", height=38 + 35 * len(table))
    st.caption(f"In brackets: his percentile among D1 guards, forwards or centers with {MIN_MINUTES}+ minutes, whichever he is.")


def list_and_player(rows: pd.DataFrame, board: dict[str, Any], where: Path, built: float, key: str, extra: str | None = None) -> None:
    """The list on the left; on the right, the player you picked, or a comparison if you picked two or three."""
    left, right = st.columns([11, 13], gap="large")
    with left:
        table, config = player_table(rows, extra)
        event = st.dataframe(table, hide_index=True, width="stretch", height=min(38 + 35 * len(table), 640), placeholder="", on_select="rerun",
                             selection_mode="multi-row", key=key, column_config=config)
        st.caption("Tick one row to open that player, or two or three to compare them. Click a heading to sort.")
    picked = [i for i in event.selection.rows if i < len(rows)]
    with right, st.container(key="detail"):
        if len(picked) > 1:
            compare(rows.iloc[picked[:3]])
            if len(picked) > 3:
                st.caption("Showing the first three you ticked.")
        else:
            i = picked[0] if picked else 0
            p = rows.iloc[i]
            player_page(p, board, games(str(where), built, p["player_id"]), f"#{i + 1} on this list")


# --------------------------------------------------------------------------- the three views
def run_example() -> None:
    if st.session_state.lb_example:
        st.session_state.lb_query = EXAMPLES[st.session_state.lb_example]
        st.session_state.lb_example = None  # behave like a button, not a toggle


def active(rows: pd.DataFrame, board: dict[str, Any]) -> pd.Series:
    return pd.to_datetime(rows["last_game"]) > pd.Timestamp(board["latest_game"]) - pd.Timedelta(days=board["days"])


def ranked(rows: pd.DataFrame, column: str) -> pd.DataFrame:
    """Sort by a column from the menu. A percentage on too few tries goes last, so a 2-for-2 can't lead."""
    by = rows[column]
    if column in live.TRIES:
        tries, least = live.TRIES[column]
        by = by.where(rows[tries] >= least)
    return rows.assign(_by=by).sort_values(["_by", "minutes", "player_id"], ascending=[False, False, True], na_position="last").drop(columns="_by")


def search_view(t: pd.DataFrame, board: dict[str, Any], where: Path, built: float) -> None:
    with st.container(key="searchbar"):
        with st.form("lb_form", border=False):
            a, b = st.columns([7, 1], vertical_alignment="bottom")
            a.text_input("Describe the player you need", key="lb_query", label_visibility="collapsed",
                         placeholder="6'5 wing from a smaller conference who shoots 38% from three")
            b.form_submit_button("Search", type="primary", width="stretch")
        a, b = st.columns([7, 1], vertical_alignment="center", gap="small")
        a.pills("Try", list(EXAMPLES), key="lb_example", on_change=run_example, label_visibility="collapsed")
        with b.popover("Options", width="stretch"):
            st.selectbox("Sort by", list(SORTS), key="lb_sort")
            st.toggle(f"Include small samples (under {MIN_MINUTES} minutes)", key="lb_small")
            st.toggle(f"Played in the last {board['days']} days", key="lb_active")

    text = st.session_state.lb_query.strip()
    q = parse(text or START, t)
    if q.lower_divisions:
        st.warning(f"This data only covers D1, so nobody from {' or '.join(q.lower_divisions)} is here. These are D1 players who match the rest.")
    if text and not q.understood():
        with st.container(key="empty"):
            st.markdown("<p class='sa-section'>I couldn't use that search</p>", unsafe_allow_html=True)
            st.caption("Try a position, a height, a class, a school or conference, a number like “12+ points” or “38% from three”, or a player's name.")
        return
    rows, hidden = search(t, q, small=st.session_state.lb_small)
    if st.session_state.lb_active:
        rows = rows[active(rows, board)]
    column, ranking = q.order()
    if SORTS[st.session_state.lb_sort]:
        column, ranking = SORTS[st.session_state.lb_sort], st.session_state.lb_sort
        rows = ranked(rows, column)
    chips([(c, "accent") for c in q.chips()] + [(f"Sorted by {ranking}", "")] + ([(f"Not used: {', '.join(q.unused)}", "warn")] if q.unused else []),
          label="Searching for" if text else "Start here")
    said = plural(len(rows), "player")
    if hidden:
        said += f" · {hidden:,} more {'has' if hidden == 1 else 'have'} under {MIN_MINUTES} minutes (see Options)"
    st.caption(said)
    if rows.empty:
        with st.container(key="empty"):
            st.markdown("<p class='sa-section'>Nobody matches</p>", unsafe_allow_html=True)
            st.caption("Loosen one part of the search" + (", or include small samples in Options." if hidden else "."))
        return
    list_and_player(rows, board, where, built, f"lb-list-{hash((text, st.session_state.lb_sort, built))}-{visit()}", column)


def latest_view(t: pd.DataFrame, board: dict[str, Any], where: Path, built: float) -> None:
    a, b = st.columns([1, 1], vertical_alignment="bottom")
    span = a.segmented_control("Games from", ["Last day", "Last 3 days", "Last 7 days"], key="lb_span") or "Last day"
    who = b.segmented_control("Players from", ["Everywhere", "Smaller conferences"], key="lb_from") or "Smaller conferences"
    g = nights(str(where), built, {"Last day": 1, "Last 3 days": 3, "Last 7 days": 7}[span]).merge(
        t[["player_id", "name", "position", "place", "conference", "points_pg", "games"]], on="player_id")
    if who == "Smaller conferences":
        g = g[~g["conference"].isin(POWER)]
    g = g.reset_index(drop=True)
    if g.empty:
        st.caption("No games from these players in that stretch. Try a longer one.")
        return
    left, right = st.columns([11, 13], gap="large")
    with left:
        table = pd.DataFrame({
            "Name": g["name"], "Pts": g["points"], "Vs avg": (g["points"] - g["points_pg"]).astype(float), "Reb": g["rebounds"], "Ast": g["assists"],
            "Date": pd.to_datetime(g["game_date"]).dt.strftime("%b %-d"), "Opponent": np.where(g["home_away"] == "away", "at ", "vs ") + g["opponent"].fillna("?"),
            "Result": [result(x) for _, x in g.iterrows()], "School": g["place"], "Pos": g["position"], "Min": g["minutes"].round().astype(int),
            "FG": [f"{x:.0f}-{y:.0f}" for x, y in zip(g["fgm"], g["fga"])], "3P": [f"{x:.0f}-{y:.0f}" for x, y in zip(g["tpm"], g["tpa"])],
            "Stl": g["steals"], "Blk": g["blocks"]})
        event = st.dataframe(table, hide_index=True, width="stretch", height=min(38 + 35 * len(table), 640), on_select="rerun",
                             selection_mode="single-row", key=f"lb-nights-{span}-{who}-{built}-{visit()}", column_config={
                                 "Name": st.column_config.TextColumn(width=150),
                                 "Vs avg": st.column_config.NumberColumn(format="%+.1f", width=66, help="Points that night, minus his season average")})
        st.caption(f"{plural(len(g), 'performance')}, highest scoring first. Days without games don't count. Tick a row to open that player.")
    picked = event.selection.rows
    x = g.iloc[picked[0] if picked and picked[0] < len(g) else 0]
    p = t[t["player_id"] == x["player_id"]].iloc[0]
    with right, st.container(key="detail"):
        player_page(p, board, games(str(where), built, p["player_id"]),
                    f"{x['points']:.0f} points {'at' if x['home_away'] == 'away' else 'against'} {x['opponent']}")


def watchlist_view(t: pd.DataFrame, board: dict[str, Any], where: Path, built: float) -> None:
    saved = watchlist.load(live.LIVE_DIR)
    if not saved:
        with st.container(key="empty"):
            st.markdown("<p class='sa-section'>Nobody on your watchlist yet</p>", unsafe_allow_html=True)
            st.caption("Open a player and press “Add to watchlist”, or write a note on him.")
        return
    rows = t[t["player_id"].isin(saved)]
    missing = len(saved) - len(rows)
    if missing:
        st.caption(f"{plural(missing, 'saved player')} isn't on this season's board right now. Your notes are kept." if missing == 1 else
                   f"{plural(missing, 'saved player')} aren't on this season's board right now. Your notes are kept.")
    if rows.empty:
        return
    rows = ranked(rows, "points_pg")
    noted = [(p["name"], saved[p["player_id"]]["note"]) for _, p in rows.iterrows() if saved[p["player_id"]]["note"]]
    list_and_player(rows, board, where, built, f"lb-saved-{hash(tuple(rows['player_id']))}-{visit()}")
    if noted:
        st.markdown("<p class='sa-section'>Notes</p><div class='sa-list'>" + "".join(
            f"<div class='sa-row'><div class='icon'>·</div><div><div class='what'>{html.escape(n)}</div><div class='detail'>{html.escape(note)}</div></div></div>"
            for n, note in noted) + "</div>", unsafe_allow_html=True)


# --------------------------------------------------------------------------- the page
def show(today: date | None = None) -> None:
    where = live.current(live.LIVE_DIR)
    if live.outdated(live.LIVE_DIR):
        st.warning("The app has changed since this board was built. Rebuild it from the files already on this Mac. It takes a few seconds.")
        st.button("Rebuild", on_click=update, args=(True,), type="primary")
        if st.session_state.get("lb_update"):
            st.caption(st.session_state.lb_update)
        return
    built = (where / "board.json").stat().st_mtime
    board, t = load(str(live.LIVE_DIR), built)
    checked = live.status(live.LIVE_DIR)
    age = ((today or date.today()) - date.fromisoformat(board["latest_game"])).days
    for k, v in DEFAULTS.items():
        st.session_state[k] = st.session_state.get(k) or v

    a, b = st.columns([5, 1.4], vertical_alignment="bottom")
    a.markdown("<p class='sa-overline'>ScoutAgent</p><h1 class='sa-display'>Find real D1 players.</h1>"
               "<p class='sa-lede'>Everyone who has played this season, searched in plain English. This page and its data stay on this Mac.</p>",
               unsafe_allow_html=True)
    b.button("Get the latest games", on_click=update, icon=":material/refresh:", width="stretch",
             help="Checks the source once a day at most. Finished games usually show up the next day.")
    chips([(f"Games through {day(board['latest_game'])}", "warn" if age > STALE_DAYS else "good"),
           (f"{len(t):,} players, {board['teams']} teams", "")])
    if st.session_state.get("lb_update"):
        st.caption(st.session_state.pop("lb_update"))
    if age > STALE_DAYS:
        st.warning(f"This data is {age} days old. The latest game here is from {day(board['latest_game'])}. If “Get the latest games” finds "
                   "nothing newer, either the source is behind or nobody has played since.")
    if checked.get("problem"):
        st.warning(f"The refresh on {day(checked['failed_at'])} failed, so this is the last good board. "
                   f"What went wrong: {checked['problem']}")

    saved = len(watchlist.load(live.LIVE_DIR))
    views = {"Search": search_view, "Latest games": latest_view, "Watchlist": watchlist_view}
    view = st.segmented_control("Page", list(views), key="lb_page", label_visibility="collapsed", on_change=turn_page,
                                format_func=lambda v: f"Watchlist ({saved})" if v == "Watchlist" and saved else v) or "Search"
    views[view](t, board, where, built)
    how_to_read(board, checked)


def how_to_read(board: dict[str, Any], checked: dict[str, Any]) -> None:
    test, start, full = board["test"], SCORING_CONFIG["reliability_prior"], SCORING_CONFIG["full_trust_minutes"]
    baseline = BASELINE_NAME[test["baseline"]]
    span = f"{test['edge']:+.3f}, 95% interval {test['low']:+.3f} to {test['high']:+.3f}"
    with st.expander("How to read this"):
        st.markdown(
            f"- **Points and minutes come first.** The ScoutAgent score {'beat' if test['beat'] else 'did not beat'} {baseline} in the locked test "
            f"on {test['players']} real players who moved up ({span}), so it never decides who shows up in a search.\n"
            "- **No calls and no portal.** This page makes no sign, watch or pass call, and it doesn't know who is in the transfer portal.\n"
            f"- **It's a partial season.** The test used full seasons. {board['still_pulled']:.0%} of players here are under {full} minutes, "
            f"and until then a score is pulled toward {start:.0f}.\n"
            "- **Positions are partly estimated.** The source says guard, forward or center. Guards with more assists count as PG and the rest as SG, "
            "and forwards with more rebounds count as PF and the rest as SF.\n"
            "- **Smaller conferences** means everyone outside the ACC, Big 12, Big East, Big Ten, Pac-12 and SEC, whose teams rate well above the rest this season.\n"
            f"- **Not here:** {board['left_out']} D1 players with no position listed, and anyone who hasn't played a minute. A height search leaves out anyone "
            "with no height listed.")
        st.caption((f"Source last checked {day(checked['checked_at'])}. " if checked.get("checked_at") else "")
                   + "Data: [SportsDataverse](https://github.com/sportsdataverse/sportsdataverse-data/releases) (sportsdataverse.org), "
                   "CC BY 4.0. The underlying data comes from ESPN and the NCAA, whose own terms still apply.")

