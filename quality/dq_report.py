"""write docs/dq_report.md: rejected trip rows by reason and by source month, with the raw = fact + rejected check"""

import argparse
from pathlib import Path

import duckdb

RAW_TOTAL = "select coalesce(sum(row_count), 0) from raw.load_log where kind = 'trips'"

BY_REASON = """
    select reject_reason, count(*) as n
    from marts.trip_rejects
    group by reject_reason
    order by n desc, reject_reason"""

# one row per loaded trip file, raw count from the load log, fact and reject counts joined on the file name
BY_MONTH = """
    with f as (select source_file, count(*) as n from marts.fct_trips group by 1),
         r as (select source_file, count(*) as n from marts.trip_rejects group by 1)
    select left(l.source_file, 4) || '-' || substr(l.source_file, 5, 2) as month,
           l.source_file,
           l.row_count,
           coalesce(f.n, 0) as fct_rows,
           coalesce(r.n, 0) as rejected_rows
    from raw.load_log l
    left join f using (source_file)
    left join r using (source_file)
    where l.kind = 'trips'
    order by l.source_file"""

REASON_BY_MONTH = """
    select source_file, reject_reason, count(*) as n
    from marts.trip_rejects
    group by 1, 2"""

# one real row per reason so a reader can go look it up in the raw file
EXAMPLES = """
    select reject_reason, ride_id, source_file, started_at::varchar, ended_at::varchar, duration_seconds
    from (
        select *, row_number() over (partition by reject_reason order by source_file, started_at nulls last, ride_id nulls first) as k
        from marts.trip_rejects
    )
    where k = 1"""


def collect(db_path) -> dict:
    """every number the report prints, as plain python so tests can check it"""
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        raw = con.execute(RAW_TOTAL).fetchone()[0]
        fct = con.execute("select count(*) from marts.fct_trips").fetchone()[0]
        rej = con.execute("select count(*) from marts.trip_rejects").fetchone()[0]
        reasons = con.execute(BY_REASON).fetchall()
        months = con.execute(BY_MONTH).fetchall()
        cells = con.execute(REASON_BY_MONTH).fetchall()
        examples = con.execute(EXAMPLES).fetchall()
    finally:
        con.close()
    return {
        "raw_rows": raw,
        "fct_rows": fct,
        "rejected_rows": rej,
        "unexplained_rows": raw - fct - rej,  # should always be 0, dbt test assert_raw_reconciles checks the same per file
        "by_reason": {r: n for r, n in reasons},  # keeps the most-rejected-first order
        "by_month": [
            {"month": m, "source_file": f, "raw_rows": n, "fct_rows": k, "rejected_rows": j}
            for m, f, n, k, j in months
        ],
        "reason_by_file": {(f, r): n for f, r, n in cells},
        "examples": {e[0]: dict(zip(["ride_id", "source_file", "started_at", "ended_at", "duration_seconds"], e[1:]))
                     for e in examples},
    }


def pct(part: int, whole: int) -> str:
    if not whole:
        return "n/a"  # empty load log, nothing to divide by
    p = 100 * part / whole
    if 0 < p < 0.001:
        return "<0.001"  # a handful of rows in millions would print as 0.000 otherwise
    return f"{p:.3f}"


def source_label(files: list[str]) -> str:
    # same naming rule as the app, gz is the committed 1 in 50 extract and zip is a full monthly download
    if files and all(f.endswith(".gz") for f in files):
        return "the committed 1-in-50 sample (data/sample)"
    if files and all(f.endswith(".zip") for f in files):
        return "the full monthly files (data/raw)"
    if files and all(f.endswith(".csv") for f in files):
        return "plain csv files (the hand written test fixture or an unzipped download)"
    return "a mix of file kinds"


def render(d: dict) -> str:
    raw, files = d["raw_rows"], [m["source_file"] for m in d["by_month"]]
    reasons = list(d["by_reason"])
    out = [
        "# Data-quality report",
        "",
        f"Built by `python -m quality.dq_report` from {len(files)} trip file(s), {source_label(files)}, "
        f"months {d['by_month'][0]['month']} to {d['by_month'][-1]['month']}." if files else "No trip files loaded.",
        "Every raw trip line ends up either in `marts.fct_trips` or in `marts.trip_rejects` with one reason, "
        "the first cleaning rule it fails (order and thresholds in [HOW_IT_WORKS.md](HOW_IT_WORKS.md#the-cleaning-rules-in-order)).",
        "",
        "## Reconciliation",
        "",
        f"raw rows {raw:,} = fct_trips {d['fct_rows']:,} + rejected {d['rejected_rows']:,} "
        f"+ unexplained {d['unexplained_rows']:,} ({pct(d['rejected_rows'], raw)}% of raw rejected)",
        "",
        "## Rejected rows by reason",
        "",
        "| Reason | Rows | % of raw | % of rejected |",
        "|---|---:|---:|---:|",
    ]
    for r, n in d["by_reason"].items():
        out.append(f"| {r} | {n:,} | {pct(n, raw)} | {pct(n, d['rejected_rows'])} |")
    out.append(f"| **total** | **{d['rejected_rows']:,}** | **{pct(d['rejected_rows'], raw)}** | {pct(d['rejected_rows'], d['rejected_rows'])} |")

    out += [
        "",
        "## Rejected rows by source month",
        "",
        "Month is the file a row came from, not the day the ride started. "
        "A ride that crosses midnight at month end can be published in both files, the later copy is rejected as duplicate_ride_id.",
        "",
        "| Month | Raw rows | In fct_trips | Rejected | % of raw | Unexplained |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for m in d["by_month"]:
        gap = m["raw_rows"] - m["fct_rows"] - m["rejected_rows"]  # per file version of the reconciliation
        out.append(f"| {m['month']} | {m['raw_rows']:,} | {m['fct_rows']:,} | {m['rejected_rows']:,} "
                   f"| {pct(m['rejected_rows'], m['raw_rows'])} | {gap:,} |")

    out += ["", "## Rows by reason and month", "", "| Month | " + " | ".join(reasons) + " |",
            "|---|" + "---:|" * len(reasons)]
    for m in d["by_month"]:
        cells = [d["reason_by_file"].get((m["source_file"], r), 0) for r in reasons]  # 0 when a reason never hit that month
        out.append(f"| {m['month']} | " + " | ".join(f"{c:,}" for c in cells) + " |")

    out += ["", "## One example row per reason", "",
            "The first row per reason by file and start time, so it can be found in the raw file.", "",
            "| Reason | ride_id | File | started_at | ended_at | Seconds |", "|---|---|---|---|---|---:|"]
    for r in reasons:
        e = d["examples"][r]
        secs = "" if e["duration_seconds"] is None else f"{e['duration_seconds']:,.0f}"  # null when a timestamp is missing
        out.append(f"| {r} | {e['ride_id'] or '(blank)'} | {e['source_file']} | {e['started_at'] or ''} "
                   f"| {e['ended_at'] or ''} | {secs} |")
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default="warehouse/bay_wheels.duckdb", help="a warehouse built by python -m pipeline.run")
    ap.add_argument("--out", default="docs/dq_report.md", type=Path)
    args = ap.parse_args(argv)
    d = collect(args.db)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render(d))
    print(f"{d['rejected_rows']:,} of {d['raw_rows']:,} rows rejected, {d['unexplained_rows']:,} unexplained, wrote {args.out}")


if __name__ == "__main__":
    main()
