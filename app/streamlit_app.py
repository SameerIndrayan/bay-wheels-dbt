"""bay wheels warehouse page: reads the duckdb marts built by dbt and shows them with plotly"""

import os
import sys
from pathlib import Path

import plotly.express as px
import streamlit as st

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))  # streamlit runs this file as a script, make the repo importable

from app import metrics  # noqa: E402

DB = os.environ.get("BAY_WHEELS_DB", str(REPO / "warehouse" / "bay_wheels.duckdb"))
BLUE = "#257de0"  # one series per chart, one hue

st.set_page_config(page_title="Bay Wheels warehouse", layout="wide")
st.title("Bay Wheels warehouse")
st.caption("dbt project on DuckDB over public Bay Wheels trip data. Every number below is read from the built warehouse.")

if not Path(DB).exists():
    st.error(f"No warehouse at {DB}. Build it first: python -m pipeline.run --full-refresh")
    st.stop()

missing = metrics.download_problems(REPO / "data" / "raw" / "manifest.json", REPO / "data" / "sample" / "SAMPLE_MANIFEST.json")
if missing:
    # never fill in a gap, say what is missing
    st.warning("These files could not be fetched and are not in any number here: " + ", ".join(m["file"] for m in missing))


def explain(m: metrics.Metric, note: str):
    # shows the sql and lets the reader download the exact rows behind a chart
    with st.expander("How this number is made"):
        st.write(note)
        st.code(m.sql, language="sql")
        st.download_button("Download as CSV", m.frame.to_csv(index=False), f"{m.name}.csv", "text/csv", key=f"dl_{m.name}")


files = metrics.run(DB, "loaded_files")
recon = metrics.run(DB, "row_reconciliation").frame.iloc[0]
tests = metrics.dbt_test_results(REPO / "warehouse" / "target")
raw, fct, rej = int(recon.raw_rows), int(recon.fct_rows), int(recon.rejected_rows)

st.write(f"Input: {len(files.frame)} trip file(s), {metrics.source_kind(list(files.frame.source_file))}.")
c1, c2, c3, c4 = st.columns(4)
c1.metric("Raw rows loaded", f"{raw:,}")
c2.metric("Rides in fct_trips", f"{fct:,}")
# percent sits in the value, a delta arrow would read as change over time
c3.metric("Rows rejected", f"{rej:,} ({100 * rej / raw:.2f}%)" if raw else "0")
c4.metric("dbt tests passing", f"{tests['passed']} / {tests['total']}" if tests else "not run")
st.write(f"Unexplained rows (raw minus fact minus rejected): **{raw - fct - rej}**")

left, right = st.columns(2)
with left:
    st.subheader("Rejected rows by reason")
    m = metrics.run(DB, "rejects_by_reason")
    fig = px.bar(m.frame, x="rows", y="reject_reason", orientation="h", color_discrete_sequence=[BLUE],
                 hover_data={"pct_of_raw": ":.3f"}, labels={"rows": "rows rejected", "reject_reason": ""})
    fig.update_layout(yaxis={"categoryorder": "total ascending"}, margin={"l": 0, "r": 0, "t": 10, "b": 0}, height=320)
    st.plotly_chart(fig, width="stretch")
    explain(m, "Each raw row gets the first cleaning rule it fails, in the order listed in int_trips_validated, so a row is counted once.")

with right:
    st.subheader("Busiest start stations")
    m = metrics.run(DB, "station_demand_top")
    fig = px.bar(m.frame, x="trips_started", y="station_name", orientation="h", color_discrete_sequence=[BLUE],
                 hover_data={"demand_rank": True, "share_pct": ":.2f", "cumulative_pct": ":.2f"},
                 labels={"trips_started": "clean trips started", "station_name": ""})
    fig.update_layout(yaxis={"categoryorder": "total ascending"}, margin={"l": 0, "r": 0, "t": 10, "b": 0}, height=320)
    st.plotly_chart(fig, width="stretch")
    explain(m, "RANK() over trips started, share = station starts / all station starts, running share = SUM() OVER down the ranking. Dockless starts have no station and are left out.")

with st.expander("Loaded files"):
    st.dataframe(files.frame, hide_index=True)
