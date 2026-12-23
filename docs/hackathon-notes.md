# Hackathon notes

ScoutAgent began as a practice run for Cal Hacks. These are the notes for building it again from scratch at the event.

What took longest:

1. Scoring calibration, not code. Making Underrated mean "good and overlooked" instead of just "overlooked" took the decoys and the gate. Plant decoys from the start and leave real time for this.
2. False positives in the fact-check. Numbers like "90 days" and "3-and-D" flagged clean reports. Run the checker over every template output early and these show up in seconds.
3. Natural-language edge cases. "Translate to D1" isn't a D1 filter, and heights come as 6'3", 6-3, 6’3” and "or shorter". Write these as parametrized tests first.
4. Streamlit state. Callbacks, `session_state` and dataframe row selection take some getting used to.

Worth learning before Cal Hacks:

- Claude's structured outputs (`output_config.format` with a JSON schema). Current Sonnet and Opus models reject forced tool use, so don't plan on `tool_choice` to get JSON.
- Streamlit's `st.dataframe(on_select="rerun")`, `st.form`, button callbacks and `st.cache_data`.
- A FastAPI app factory with `TestClient`, so tests can inject a backend and a temp database.
- DuckDB's `register()` for running SQL over a pandas DataFrame, and its single-writer file lock. Keep file connections short.

What to cut first if time runs short:

1. The FastAPI layer. Streamlit can import `scout` directly, which saves about an hour of plumbing and one process to keep alive.
2. Skill-based re-ranking and the "include gated" option.
3. The Claude query parser. The keyword parser plus example buttons is enough for a demo.

Don't cut the template report fallback or the report cache. They're what keep a live demo from dying.
