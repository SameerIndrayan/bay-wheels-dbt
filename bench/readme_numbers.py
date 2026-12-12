"""check that the readme quotes the benchmark json, every snippet below has to appear in README.md word for word
usage: python -m bench.readme_numbers, exits 1 and lists the snippets it did not find"""

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# readme label for each timed step, in table order
STEPS = [
    ("load_raw_all_months", "Load all 12 files into raw"),
    ("dbt_build_full_refresh", "`dbt build --full-refresh` (models + {tests} tests)"),
    ("load_raw_one_new_month", "Load one new month (December)"),
    ("dbt_build_incremental_one_new_month",
     "`dbt build` incremental, one new month ({trips:,} trips and {hours:,} new station hours inserted)"),
    ("dbt_build_no_new_data", "`dbt build` with no new file ({noop} rows inserted)"),
    ("int_trips_validated_full_refresh", "`int_trips_validated` alone, full refresh"),
    ("int_trips_validated_incremental_one_new_month", "`int_trips_validated` alone, one new month"),
]


def s2(x) -> str:
    # seconds with 2 decimals, the json keeps 3
    return f"{x:.2f}"


def pct_cell(p) -> str:
    # 0.0 in the json means under half a thousandth of a percent
    return "<0.001" if p == 0 else f"{p:.3f}"


def share(x) -> str:
    # cohort shares, 1.0 is written 100% and 0.0 is 0%
    if x in (0, 1):
        return f"{round(x * 100)}%"
    return f"{100 * x:.2f}%"


def timing_rows(full: dict) -> list[str]:
    t, each, inc = full["timings_seconds"], full["timings_seconds_each_round"], full["incremental"]
    names = {"tests": full["tests"]["tests_total"], "trips": inc["fct_rows_inserted_for_new_month"],
             "hours": inc["station_hour_rows_added_for_new_month"], "noop": inc["fct_rows_inserted_on_noop_run"]}
    return [f"| {label.format(**names)} | {s2(t[key])} | {s2(min(each[key]))} to {s2(max(each[key]))} |"
            for key, label in STEPS]


def node_rows(full: dict) -> list[str]:
    n = full["dbt_node_seconds"]
    runs = ("full_refresh", "incremental_one_new_month", "no_new_data")
    return [f"| All models | {' | '.join(s2(n[r]['models']) for r in runs)} |",
            f"| All {full['tests']['tests_total']} tests | {' | '.join(s2(n[r]['tests']) for r in runs)} |"]


def expected_snippets(full: dict, sample: dict) -> list[str]:
    q, inc, sh = full["quality"], full["incremental"], full["station_hour"]
    out = [
        f"--repeat {full['rounds']}",
        f"Machine: {full['machine'].replace('python', 'Python').replace('duckdb', 'DuckDB')}",
        f"| Raw rows loaded | {q['raw_rows']:,} |",
        f"| Rows in `fct_trips` | {q['fct_rows']:,} |",
        f"| Rows rejected | {q['rejected_rows']:,} ({q['rejected_pct']:.2f}%) |",
        f"| Unexplained rows (raw - fact - rejected) | {q['unexplained_rows']} |",
        f"| dbt tests passing on the full build | {full['tests']['tests_passed']} of {full['tests']['tests_total']} |",
        f"| Mart columns with a description | {full['docs']['mart_columns_described']} of {full['docs']['mart_columns']} |",
        f"| Dockless starts kept (no station id, flagged not rejected) | {q['dockless_start_rows_kept']:,} |",
    ]
    out += [f"| {r} | {v['rows']:,} | {pct_cell(v['pct_of_raw'])} |" for r, v in q["rejects_by_reason"].items()]
    out += timing_rows(full) + node_rows(full)
    out.append(f"0 of {q['raw_rows']:,} rows differ" if inc["validated_rows_differing_from_full_refresh"] == 0
               else f"{inc['validated_rows_differing_from_full_refresh']:,} of {q['raw_rows']:,} rows differ")
    t = full["timings_seconds"]
    saved = round(100 * (1 - t["dbt_build_incremental_one_new_month"] / t["dbt_build_full_refresh"]))
    out.append(f"{saved}% less than a full refresh")

    top = full["top_stations"]
    out.append(f"{top[0]['name']} ({top[0]['trips_started']:,} clean trips started, {top[0]['share_pct']}% of all station starts)")
    out += [f"{s['name']} ({s['trips_started']:,})" for s in top[1:3]]

    out.append(f"{sh['rows']:,} station-hour rows")
    out.append(f"{sh['trips_out']:,} station starts and {sh['trips_in']:,} station ends")
    out.append(f"{sh['rows_from_two_source_months']} station hours get trips from two monthly files")
    out.append(f"rebuilt {inc['station_hour_rows_rebuilt_for_new_month']:,} station hours but added only "
               f"{inc['station_hour_rows_added_for_new_month']:,} new ones")

    s = full["shortage"]
    out.append(f"{s['shortage_hours']} station hours at {s['stations_with_shortage']} of the {s['stations_with_capacity']} "
               f"stations with a known capacity meet it, on {s['station_days_with_shortage']} station days")
    for r in s["top_stations"]:
        out.append(f"| {r['rank']} | {r['name']} ({r['code']}) | {r['capacity']} | {r['shortage_hours']} | {r['shortage_days']} "
                   f"| {r['typical_shortage_hour']} | {r['worst_hour'][:16]} ({r['worst_running_net_flow']}) |")

    c = full["cohorts"]
    for r in c["triangle"]:
        act = ["not yet" if r[k] is None else share(r[k]) for k in ("active_m1", "active_m2", "active_m3")]
        m0 = share(r["member_share_m0"])
        # null at month 3 is either past the data or a month the cohort had no rides
        m3 = share(r["member_share_m3"]) if r["member_share_m3"] is not None else ("not yet" if r["active_m3"] is None else "no rides")
        out.append(f"| {r['cohort']} | {r['stations']} | {' | '.join(act)} | {m0} | {m3} |")
    out.append(f"{c['station_months_after_a_gap']} of the {c['station_months']:,} station months")

    se = full["seasonality"]
    out.append("| Mean daily trips | " + " | ".join(f"{round(m['avg_daily_trips']):,}" for m in se["months"]) + " |")
    out.append("| Month index | " + " | ".join(f"{m['month_index']:.3f}" for m in se["months"]) + " |")
    out.append(f"Open-Meteo has {se['rain_days']} rain days (over 2 mm) in 2024, {se['light_days']} days with lighter rain "
               f"and {se['dry_days']} dry days")
    out.append(f"Rain days (over 2 mm) average {round(se['rain_avg_trips']):,} trips and dry days (0 mm) {round(se['dry_avg_trips']):,}")
    out.append(f"rain costs {-100 * se['raw_rain_lift']:.1f}% of the day's rides")
    out.append(f"rain days have {-100 * se['within_month_and_day_type_rain_lift']:.1f}% fewer trips than dry days")
    out.append(f"in {se['cells_with_lift']} month and day type cells, and the lift is negative in all {se['cells_with_negative_lift']}")
    wd, we = se["within_month_rain_lift_by_day_type"]["weekday"], se["within_month_rain_lift_by_day_type"]["weekend"]
    out.append(f"{100 * we['lift']:.1f}% on the {we['rain_days']} weekend rain days against {100 * wd['lift']:.1f}% "
               f"on the {wd['rain_days']} weekday rain days")
    lo_day, lo = se["ma28_low"].split()
    hi_day, hi = se["ma28_high"].split()
    out.append(f"({round(float(lo)):,} a day, its first full window) and highest on")
    out.append(f"({round(float(hi)):,})")

    sq = sample["quality"]
    out.append(f"{sq['raw_rows']:,} raw rows, {sq['fct_rows']:,} kept, {sq['rejected_rows']:,} rejected, {sq['unexplained_rows']} unexplained")
    return out


def missing(readme: str, full: dict, sample: dict) -> list[str]:
    return [s for s in expected_snippets(full, sample) if s not in readme]


def main() -> int:
    readme = (REPO / "README.md").read_text()
    full = json.loads((REPO / "bench/results_2024_full.json").read_text())
    sample = json.loads((REPO / "bench/results_sample.json").read_text())
    gone = missing(readme, full, sample)
    for s in gone:
        print("not in README:", s)
    print(f"{len(expected_snippets(full, sample)) - len(gone)} of {len(expected_snippets(full, sample))} snippets found")
    return 1 if gone else 0


if __name__ == "__main__":
    sys.exit(main())
