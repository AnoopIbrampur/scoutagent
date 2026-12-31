"""Pieces the Streamlit app draws with: the capsule row and the percentile chart."""

from __future__ import annotations

import html
from typing import Any

import altair as alt  # bundled with Streamlit
import pandas as pd
import streamlit as st

ACCENT, NEUTRAL = "#0A84FF", "#8E8E93"  # system blue / system gray (work in light and dark)


def chips(items: list[tuple[str, str]], label: str | None = None) -> None:
    """Row of status capsules. tone: accent | good | warn | bad | '' (neutral)."""
    parts = [f"<span class='sa-label'>{html.escape(label)}</span>"] if label else []
    for text, tone in items:
        dot = "<span class='dot'></span>" if tone in ("good", "warn", "bad") else ""
        parts.append(f"<span class='sa-chip {tone}'>{dot}{html.escape(text)}</span>")
    st.markdown(f"<div class='sa-chips'>{''.join(parts)}</div>", unsafe_allow_html=True)


def percentile_chart(points: list[dict[str, Any]]) -> alt.LayerChart:
    """Horizontal bars vs a dashed D1-average line. Lighter bars are context only."""
    df = pd.DataFrame(points)
    df["counts"] = df["weight"] > 0
    base = alt.Chart(df).encode(
        y=alt.Y("label:N", sort="-x", title=None,
                axis=alt.Axis(labelLimit=240, domain=False, ticks=False, labelPadding=8)),
        x=alt.X("percentile:Q", scale=alt.Scale(domain=[0, 100]), title=None,
                axis=alt.Axis(values=[0, 50, 100], grid=False, domain=False, ticks=False)),
        tooltip=[alt.Tooltip("label:N", title="Stat"), alt.Tooltip("percentile:Q", title="Percentile")],
    )
    bars = base.mark_bar(cornerRadiusEnd=4, height=14).encode(
        color=alt.condition("datum.counts", alt.value(ACCENT), alt.value(NEUTRAL)),
        opacity=alt.condition("datum.counts", alt.value(1.0), alt.value(0.45)),
    )
    avg = alt.Chart(pd.DataFrame({"x": [50]})).mark_rule(strokeDash=[3, 3], opacity=0.5).encode(x="x:Q")
    return ((bars + avg).properties(height=max(160, 26 * len(df)), background="transparent")
            .configure_view(stroke=None))
