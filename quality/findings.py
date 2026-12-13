"""write docs/findings.md: one finding per analysis mart, every number from a named query that is printed in the file"""

import argparse
import sys
from pathlib import Path

import duckdb

from quality.findings_sql import QUERIES  # kept as findings.QUERIES so --query and the tests read the same dict


def run_query(con, name):
    cur = con.execute(QUERIES[name])
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def collect(db_path) -> dict:
    """every query result by name, rows as dicts"""
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        return {name: run_query(con, name) for name in QUERIES}
    finally:
        con.close()


def n(x) -> str:
    return f"{int(x):,}"  # counts and rounded trip means print with thousands commas


def less_or_more(pct) -> str:
    return f"{abs(pct)}% fewer" if pct < 0 else f"{pct}% more"  # a lift of -37.4 reads as 37.4% fewer


def pv(x) -> str:
    return "n/a" if x is None else f"{x}%"  # null when nothing falls in the group, eg a quartile with no station


def pct_of(part, whole) -> str:
    return f"{round(100 * part / whole, 1)}%" if whole else "n/a"  # share of a total, one decimal


def pct_cell(x) -> str:
    return "not yet" if x is None else f"{x}%"  # null means the month is past the data


def member_m3_cell(r: dict) -> str:
    if r["member_m3_pct"] is None and r["active_m3_pct"] is not None:
        return "no rides"  # the month is in the data but none of the cohort's stations had a ride
    return pct_cell(r["member_m3_pct"])


def md_row(*cells) -> str:
    return "| " + " | ".join(str(c) for c in cells) + " |"


def table(head: list, align: list[str], rows: list[list]) -> list[str]:
    return [md_row(*head), "|" + "|".join(align) + "|"] + [md_row(*r) for r in rows]  # align is ---: for right, --- for left


def sql_block(*names) -> list[str]:
    out = []
    for name in names:
        out += ["", f"`python -m quality.findings --query {name}`", "", "```sql", QUERIES[name].strip(), "```"]
    return out


def source_line(s: dict) -> str:
    kind = "the full monthly files in data/raw" if s["all_full_files"] else "files that are not all full monthly downloads"
    return (f"Built by `python -m quality.findings` from {s['trip_files']} trip files ({kind}), "
            f"months {s['first_month']} to {s['last_month']}, {n(s['raw_rows'])} raw rows.")


def demand(d) -> list[str]:
    top, sp, net = d["demand_top"], d["demand_spread"][0], d["demand_net"]
    lo, hi = net[0], net[-1]  # net is sorted by net_bikes_gained so the biggest loser comes first
    out = [
        "## 1. Station demand (`mart_station_demand`)",
        "",
        f"**The top quarter of stations holds {sp['top_quartile_pct']}% of station starts, the busiest one {top[0]['share_pct']}%.** "
        f"{n(sp['stations_with_starts'])} of the {n(sp['stations'])} stations in `dim_station` had at least one clean start, "
        f"{n(sp['station_starts'])} station starts in all. The busiest, {top[0]['station_name']}, holds only "
        f"{top[0]['share_pct']}% of them and the top five together {top[-1]['cumulative_pct']}%. "
        f"It takes {sp['stations_for_half']} stations to reach half of all starts, "
        f"and the top demand quartile ({sp['top_quartile_stations']} stations) holds {sp['top_quartile_pct']}% "
        f"and the bottom quartile {pv(sp['bottom_quartile_pct'])}.",
        "",
        f"Over the whole year the station that loses the most bikes (trips ended minus trips started) is "
        f"{lo['station_name']} ({lo['station_code']}, {n(lo['trips_started'])} out, {n(lo['trips_ended'])} in, "
        f"{n(lo['net_bikes_gained'])}), and the one that gains the most is {hi['station_name']} "
        f"({hi['station_code']}, {n(hi['trips_started'])} out, {n(hi['trips_ended'])} in, +{n(hi['net_bikes_gained'])}).",
        "",
    ]
    out += table(["Rank", "Station", "Trips started", "Share", "Running share"], ["---:", "---", "---:", "---:", "---:"],
                 [[r["demand_rank"], f"{r['station_name']} ({r['station_code']})", n(r["trips_started"]),
                   f"{r['share_pct']}%", f"{r['cumulative_pct']}%"] for r in top])
    return out + sql_block("demand_top", "demand_spread", "demand_net")


def shortage_text(t: dict, top: list[dict], vs: dict) -> list[str]:
    first = top[0]  # the station with the most shortage hours
    return [
        f"**{n(t['shortage_hours'])} station hours ran dry, {pct_of(t['hours_15_to_19'], t['shortage_hours'])} of them "
        f"between 15:00 and 19:59, and {first['station_name']} has {pct_of(first['shortage_hours'], t['shortage_hours'])} on its own.** "
        f"An hour counts when a station has lost more bikes since midnight than it has docks, so even a full station would be empty "
        f"without a van. The {n(t['shortage_hours'])} hours ({n(t['hours_15_to_19'])} between 15:00 and 19:59, "
        f"{n(t['weekday_hours'])} on weekdays) fall at {t['stations_short']} of the {t['stations_with_capacity']} stations "
        f"with a known capacity, on {n(t['station_days'])} station days. "
        f"{first['station_name']} has {first['shortage_hours']} of them on {first['shortage_days']} days, "
        f"most often at {first['typical_shortage_hour']}:00, and its worst hour was {first['worst_hour'][:16]} "
        f"at {first['worst_running_net_flow']} against {first['capacity']} docks.",
        "",
        f"The same stations drain over the whole year: {vs['also_top10_net_loss']} of the {vs['top_shortage_stations']} "
        f"stations with the most shortage hours are among the 10 largest yearly net losers in `mart_station_demand`. "
        f"This is a lower bound, since a station rarely starts the day full, and it uses today's GBFS capacity.",
        "",
    ] + table(["Rank", "Station", "Docks", "Shortage hours", "Days", "Most common hour", "Worst hour (running net flow)"],
              ["---:", "---", "---:", "---:", "---:", "---:", "---"],
              [[r["shortage_rank"], f"{r['station_name']} ({r['station_code']})", r["capacity"], r["shortage_hours"],
                r["shortage_days"], r["typical_shortage_hour"], f"{r['worst_hour'][:16]} ({r['worst_running_net_flow']})"]
               for r in top])


def shortage(d) -> list[str]:
    t, top, vs = d["shortage_totals"][0], d["shortage_top"], d["shortage_vs_net"][0]
    out = ["", "## 2. Rebalancing shortages (`mart_rebalancing_shortage`, `mart_station_shortage`)", ""]
    if top:
        out += shortage_text(t, top, vs)
    else:
        out.append(f"**No station hour ran over capacity** at the {t['stations_with_capacity']} stations with a known capacity.")  # small runs like the cohort fixture
    return out + sql_block("shortage_totals", "shortage_top", "shortage_vs_net")


def cohorts(d) -> list[str]:
    tri, fl, later = d["cohort_triangle"], d["cohort_first_last"][0], d["cohort_later_mix"][0]
    if later["cohorts"]:
        head = (f"Stations that join after {fl['cohort']} start at {later['member_m0_pct']}% member rides and reach "
                f"{later['member_m3_pct']}% three months later; ")
        tail = (f"The {later['cohorts']} later cohorts that have three months of data ({later['stations']} stations) start at "
                f"{later['member_m0_pct']}% member rides and are at {later['member_m3_pct']}% three months later. ")
    else:
        head, tail = "", "No later cohort has three months of data yet. "  # short runs like the test fixtures
    out = [
        "",
        "## 3. Station cohorts (`mart_station_cohort_retention`)",
        "",
        f"**{head}{fl['active_pct']}% of the stations already open in {fl['cohort']} are still active in {fl['last_month']}.** "
        f"The files have no rider id, so stations stand in for riders: each station code joins the cohort of its first month "
        f"with a clean trip. The {fl['cohort']} cohort is every station already running, {n(fl['cohort_stations'])} codes, "
        f"and {n(fl['active_stations'])} of them ({fl['active_pct']}%) are still active in {fl['last_month']}; its member share "
        f"goes from {fl['member_first_pct']}% to {fl['member_last_pct']}%. "
        f"{tail}A cohort counts station codes, so a renamed dock shows up as one station leaving and a new one joining.",
        "",
    ]
    out += table(["Cohort", "Stations", "Active +1 month", "Active +3 months", "Member share, first month", "Member share, +3 months"],
                 ["---", "---:", "---:", "---:", "---:", "---:"],
                 [[r["cohort"], r["stations"], pct_cell(r["active_m1_pct"]), pct_cell(r["active_m3_pct"]),
                   pct_cell(r["member_m0_pct"]), member_m3_cell(r)] for r in tri])
    return out + sql_block("cohort_triangle", "cohort_first_last", "cohort_later_mix")


def rain_text(plain: dict, a: dict) -> tuple[str, list[str]]:
    """bold lead for the section and the rain paragraph, a is the all day types row of rain_matched"""
    if not a["cells"]:
        return "", ["", "No rain day has a dry day of the same month and weekday type to compare with."]
    season_part = round(a["matched_lift_pct"] - plain["plain_lift_pct"], 1)  # points of the plain gap that matching takes away
    head = (f"**Against dry days of the same month and weekday type, rain days have {less_or_more(a['matched_lift_pct'])} trips, "
            f"not the {less_or_more(plain['plain_lift_pct'])} a plain comparison gives.** ")
    return head, [
        "",
        f"A plain comparison says rain days (over 2 mm, {plain['rain_days']} days) have "
        f"{less_or_more(plain['plain_lift_pct'])} trips than dry days ({plain['dry_days']} days, "
        f"{n(plain['rain_avg'])} against {n(plain['dry_avg'])}). That mixes rain with season, since rain is more common in some months. "
        f"Setting each rain day only against dry days of the same month and weekday type, in {a['cells']} cells holding "
        f"{a['rain_days']} rain days, rain days have {less_or_more(a['matched_lift_pct'])} trips, "
        f"so about {season_part} points of the plain gap are season. The lift is negative in {a['cells_negative']} "
        f"of the {a['cells']} cells.",
    ]


def ma28_text(y: dict) -> str:
    if y["ma28_low"] is None:
        return "and the 28-day moving average has no full window yet."  # fewer than 28 days in the run
    return (f"and the 28-day moving average from {n(y['ma28_low'])} a day ({y['ma28_low_day']}) to {n(y['ma28_high'])} "
            f"({y['ma28_high_day']}).")


def seasonality(d) -> list[str]:
    ms, y, plain = d["season_months"], d["season_year"][0], d["rain_plain"][0]
    matched = {r["day_type"]: r for r in d["rain_matched"]}  # all, weekday, weekend
    a, wd, we = matched["all"], matched.get("weekday"), matched.get("weekend")
    lo, hi = min(ms, key=lambda m: m["month_index"]), max(ms, key=lambda m: m["month_index"])
    head, rain = rain_text(plain, a)
    out = [
        "",
        "## 4. Seasonality and rain (`mart_daily_trips`, `mart_rain_lift`)",
        "",
        f"{head}The year averages {y['avg_daily_trips']:,} clean trips a day ({n(y['trips'])} over {y['days']} days). "
        f"The month index runs from {lo['month_index']} in {lo['month']} to {hi['month_index']} in {hi['month']}, " + ma28_text(y),
    ] + rain
    if wd and we:
        out += ["", f"By day type: {less_or_more(wd['matched_lift_pct'])} trips on {wd['rain_days']} weekday rain days "
                    f"and {less_or_more(we['matched_lift_pct'])} on {we['rain_days']} weekend rain days."]
    out += [""] + table(["Month"] + [m["month"][5:] for m in ms], ["---"] + ["---:"] * len(ms),
                        [["Mean daily trips"] + [n(m["avg_daily_trips"]) for m in ms],
                         ["Month index"] + [m["month_index"] for m in ms]])
    return out + sql_block("season_months", "season_year", "rain_plain", "rain_matched")


def render(d: dict) -> str:
    out = [
        "# Findings from the 2024 run",
        "",
        source_line(d["source"][0]),
        "Each section below gives one finding and the queries behind every number in it. "
        "`python -m quality.findings --query <name>` prints one query's rows, and "
        "`python -m quality.findings --check` fails if this file no longer matches the warehouse.",
        "",
        "To rebuild the warehouse first: `python -m extract.download --first 202401 --last 202412 --out data/raw` "
        "then `python -m pipeline.run --src data/raw --full-refresh`.",
        "",
    ]
    out += demand(d) + shortage(d) + cohorts(d) + seasonality(d)
    return "\n".join(out) + "\n"


def print_query(db, name) -> None:
    con = duckdb.connect(str(db), read_only=True)
    try:
        for row in run_query(con, name):
            print(row)
    finally:
        con.close()


def check(out: Path, text: str, db) -> int:
    same = out.exists() and out.read_text() == text
    print(f"{out} {'matches' if same else 'does not match'} {db}")
    return 0 if same else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default="warehouse/bay_wheels.duckdb", help="a warehouse built by python -m pipeline.run")
    ap.add_argument("--out", default="docs/findings.md", type=Path)
    ap.add_argument("--query", choices=sorted(QUERIES), help="print one query's rows instead of writing the file")
    ap.add_argument("--check", action="store_true", help="exit 1 if --out differs from what the warehouse gives now")
    args = ap.parse_args(argv)
    if args.query:
        print_query(args.db, args.query)
        return 0
    text = render(collect(args.db))
    if args.check:
        return check(args.out, text, args.db)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text)
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
