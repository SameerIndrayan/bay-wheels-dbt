"""bay wheels warehouse page: reads the duckdb marts built by dbt and shows them with plotly"""

import os
import sys
from pathlib import Path

import numpy as np
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))  # streamlit runs this file as a script, make the repo importable

from app import lineage, metrics  # noqa: E402

DB = os.environ.get("BAY_WHEELS_DB", str(REPO / "warehouse" / "bay_wheels.duckdb"))
TARGET = Path(os.environ.get("BAY_WHEELS_TARGET", str(REPO / "warehouse" / "target")))  # where dbt wrote manifest.json and run_results.json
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
tests = metrics.dbt_test_results(TARGET)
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

st.subheader("Net bike flow by station and hour")
st.write("Bikes docked minus bikes taken per station and hour of day, averaged over every day in the data. "
         "Red hours lose bikes, blue hours gain them. Circles mark stations whose bikes ran out at least once, "
         "placed at the hour they most often did.")
k1, k2 = st.columns(2)
top_demand = k1.slider("Busiest stations by clean starts", 1, 30, 15, key="top_demand")
top_shortage = k2.slider("Stations with the most shortage hours", 0, 20, 10, key="top_shortage")
m = metrics.run(DB, "station_hour_net_flow", {"top_demand": top_demand, "top_shortage": top_shortage})
flow = m.frame
if flow.empty:
    st.info("No station hours in this warehouse.")
else:
    stations = flow.drop_duplicates("station_code").copy()
    short = stations.shortage_hours.fillna(0) > 0  # null capacity means unknown, not marked
    stations["label"] = stations.station_name + " (" + stations.station_code + ")"
    stations.loc[short, "label"] += ", " + stations.loc[short, "shortage_hours"].astype(int).astype(str) + " h short"
    flow = flow.merge(stations[["station_code", "label"]], on="station_code")
    grid = flow.pivot(index="label", columns="hour_of_day", values="avg_net_flow_per_day").reindex(stations.label)
    outs = flow.pivot(index="label", columns="hour_of_day", values="trips_out").reindex(stations.label)
    ins = flow.pivot(index="label", columns="hour_of_day", values="trips_in").reindex(stations.label)
    days = int(flow.days.iloc[0])
    fig = go.Figure(go.Heatmap(
        z=grid.values, x=list(grid.columns), y=list(grid.index), zmid=0,
        colorscale=[[0, "#a8262a"], [0.25, "#ec4647"], [0.5, "#efefef"], [0.75, "#338ced"], [1, "#0f4a96"]],  # red loses, blue gains, gray is 0
        customdata=np.dstack([outs.values, ins.values]),
        hovertemplate="%{y}<br>%{x}:00<br>%{z:.2f} bikes a day<br>%{customdata[0]} out, %{customdata[1]} in over "
                      + f"{days} days<extra></extra>",
        colorbar={"title": "bikes a day"}, xgap=1, ygap=1, name="net flow"))
    marks = stations[short & stations.typical_shortage_hour.notna()]
    fig.add_trace(go.Scatter(
        x=marks.typical_shortage_hour.astype(int), y=marks.label, mode="markers", name="most common shortage hour", showlegend=True,
        marker={"symbol": "circle-open", "size": 11, "color": "#1a1a1a", "line": {"width": 2}},
        hovertemplate="%{y}<br>most shortage hours at %{x}:00<extra></extra>"))
    fig.update_layout(yaxis={"autorange": "reversed", "title": ""}, xaxis={"title": "hour of day", "dtick": 2},
                      legend={"orientation": "h", "y": 1.02, "yanchor": "bottom", "x": 0},
                      margin={"l": 0, "r": 0, "t": 30, "b": 0}, height=120 + 24 * len(stations))
    st.plotly_chart(fig, width="stretch")
    explain(m, f"Net flow = trips in minus trips out from fct_station_hour, summed per station and hour of day over {days} days "
               "and divided by the days, so a quiet hour counts as 0. A station is short in an hour when its running net flow "
               "since midnight is below minus its GBFS docks (mart_rebalancing_shortage). The average can sit near 0 on hours "
               f"where single days drain hard. Chosen: top {top_demand} by starts plus top {top_shortage} by shortage hours.")

st.subheader("Station cohorts")
st.write("Each station joins the cohort of the first month it had a clean trip. Columns count months since that first month. "
         "The trip files have no rider id, so stations stand in for riders. A blank cell is a month after the last one in the data.")
view = st.radio("Show", ["Share of stations still active", "Member share of the cohort's rides"], horizontal=True, key="cohort_view")
m = metrics.run(DB, "cohort_triangle")
coh = m.frame
if coh.empty:
    st.info("No station cohorts in this warehouse.")
else:
    col = "share_active" if view.startswith("Share of stations") else "member_share"
    coh = coh.assign(label=coh.cohort + " (" + coh.cohort_stations.astype(str) + ")")  # cohort size next to the month
    rows = list(dict.fromkeys(coh.label))  # cohort order from the query
    grid = coh.pivot(index="label", columns="months_since_first", values=col).reindex(rows)
    piv = {c: coh.pivot(index="label", columns="months_since_first", values=c).reindex(rows)
           for c in ["activity_month", "active_stations", "cohort_stations", "rides", "member_rides"]}
    seen = piv["cohort_stations"].notna()  # the month is in the data, so nan there means no rides not not yet
    text = grid.map(lambda v: "" if np.isnan(v) else f"{100 * v:.0f}%").where(grid.notna() | ~seen, "no rides")
    fig = go.Figure(go.Heatmap(
        z=grid.values, x=list(grid.columns), y=rows, zmin=0, zmax=1,
        colorscale=[[0, "#cce3fd"], [0.5, "#519ced"], [1, "#0e3d7e"]],  # one hue, light is low
        text=text.values, texttemplate="%{text}", textfont={"size": 11},
        customdata=np.dstack([piv[c].values for c in piv]).astype(object),
        hovertemplate="cohort %{y}, month +%{x} (%{customdata[0]})<br>%{customdata[1]} of %{customdata[2]} stations active"
                      "<br>%{customdata[4]} member rides of %{customdata[3]}<extra></extra>",
        colorbar={"title": "share", "tickformat": ".0%"}, xgap=2, ygap=2, hoverongaps=False, name=col))
    fig.update_layout(yaxis={"autorange": "reversed", "title": "first month (stations)", "type": "category"},
                      xaxis={"title": "months since first month", "dtick": 1},
                      margin={"l": 0, "r": 0, "t": 10, "b": 0}, height=100 + 28 * len(rows))
    st.plotly_chart(fig, width="stretch", key="cohort_chart")
    explain(m, "From mart_station_cohort_retention. Cohort month = FIRST_VALUE of a station's active months. Share active = "
               "stations of the cohort with at least one clean trip that month over the cohort's stations; a month with none "
               "is 0, not missing. Member share = member rides over all rides at the cohort's stations, a ride between "
               "two stations of the same cohort counted once. The first cohort holds every station already open when the files start.")

st.subheader("Daily trips and rain")
st.write("Clean trips started each day, the 28-day moving average and the rain days (over 2 mm in San Francisco) marked on the daily line.")
m = metrics.run(DB, "daily_trips")
day = m.frame
if day.empty:
    st.info("No daily trips in this warehouse.")
else:
    rain = day[day.is_rain_day.fillna(False).astype(bool)]  # no weather row means unknown, not rain
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=day.date_day, y=day.trips, mode="lines", name="trips per day",
                             line={"color": "#9dc8f7", "width": 1.5},  # light step, the average is the main line
                             customdata=day[["day_type", "weather_type"]].fillna("no weather").values,
                             hovertemplate="%{x|%a %d %b %Y}<br>%{y:,} trips, %{customdata[0]}, %{customdata[1]}<extra></extra>"))
    fig.add_trace(go.Scatter(x=day.date_day, y=day.trips_ma28, mode="lines", name="28-day average",
                             line={"color": "#1757ac", "width": 2.5}, connectgaps=False,  # null for the first 27 days
                             hovertemplate="%{x|%d %b %Y}<br>28-day average %{y:,.0f}<extra></extra>"))
    fig.add_trace(go.Scatter(x=rain.date_day, y=rain.trips, mode="markers", name="rain day (over 2 mm)",
                             marker={"color": "#f47230", "size": 8, "line": {"color": "white", "width": 1.5}},
                             customdata=rain[["precipitation_mm"]].values,
                             hovertemplate="%{x|%a %d %b %Y}<br>%{y:,} trips, %{customdata[0]:.1f} mm rain<extra></extra>"))
    fig.update_layout(yaxis={"title": "clean trips started", "rangemode": "tozero"}, xaxis={"title": ""},
                      legend={"orientation": "h", "y": 1.02, "yanchor": "bottom", "x": 0},
                      margin={"l": 0, "r": 0, "t": 30, "b": 0}, height=380)
    st.plotly_chart(fig, width="stretch", key="daily_chart")
    full = day.trips_ma28.notna().sum()
    explain(m, "From mart_daily_trips. The series runs on a date spine from dim_date, so a day with no trip is 0 and the "
               "28-day average is AVG() OVER (ORDER BY day ROWS BETWEEN 27 PRECEDING AND CURRENT ROW) over 28 calendar days. "
               f"It stays empty until the window is full, {full} of {len(day)} days have one. Rain is one Open-Meteo point "
               "in San Francisco; mart_rain_lift compares rain days with dry days of the same month and weekday type.")

st.subheader("Lineage of a mart")
st.write("Where a table's rows come from, read from the manifest dbt writes on every build: raw tables the loader fills, "
         "staging views, intermediate models and the marts. Dashed boxes are the dimensions a fact joins to, taken from its "
         "relationships tests.")
man = lineage.load(TARGET / "manifest.json")
if man is None:
    st.info(f"No dbt manifest at {TARGET / 'manifest.json'}. Run python -m pipeline.run to build the warehouse and write it.")
else:
    names = lineage.marts(man)
    pick = st.selectbox("Mart", names, index=names.index("fct_trips") if "fct_trips" in names else 0, key="lineage_mart")
    layers = lineage.by_layer(man, pick)
    st.markdown(" → ".join(f"**{lay}**: {', '.join(n)}" for lay, n in layers.items()))
    st.graphviz_chart(lineage.dot(man, pick), width="stretch")
    st.dataframe(lineage.node_table(man, pick), hide_index=True,
                 column_config={"tests": st.column_config.NumberColumn("dbt tests", help="tests attached to the model in the manifest")})
    dims = lineage.joined_dimensions(man, pick)
    if dims:
        st.write("Joins checked by relationships tests: " + "; ".join(f"{d['column']} → {d['dimension']}.{d['key']}" for d in dims))
    st.caption(f"dbt {man['metadata'].get('dbt_version', '?')}, manifest written {man['metadata'].get('generated_at', '?')}. "
               "A model in the intermediate folder can sit after a mart in the chain when it reads one, like "
               "int_station_hourly_flows reading fct_trips.")

with st.expander("Loaded files"):
    st.dataframe(files.frame, hide_index=True)
