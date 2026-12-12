"""checks a release: pyproject, dbt_project.yml and the newest changelog heading name the same version,
the release entry lists the measured results from bench/results_2024_full.json and a v tag, if there is one, matches
usage: python -m pipeline.release, exits 1 and lists every problem"""

import argparse
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import yaml

from pipeline.changelog import versions
from pipeline.run import REPO

PYPROJECT = REPO / "pyproject.toml"
DBT_PROJECT = REPO / "warehouse" / "dbt_project.yml"
CHANGELOG = REPO / "CHANGELOG.md"
FULL = REPO / "bench" / "results_2024_full.json"
SAMPLE = REPO / "bench" / "results_sample.json"
RESULTS = "### Measured results"  # subsection the release entry has to carry


def pyproject_version(text: str) -> str | None:
    return tomllib.loads(text).get("project", {}).get("version")


def dbt_version(text: str) -> str | None:
    v = (yaml.safe_load(text) or {}).get("version")
    return None if v is None else str(v)  # an unquoted 1.0 comes back as a float


def newest_release(changelog: str) -> tuple[str, str] | None:
    """(version, date) of the first heading that is not unreleased"""
    rel = [(v, d) for v, d in versions(changelog)[0] if v != "Unreleased"]
    return rel[0] if rel else None


def release_section(changelog: str, version: str) -> str:
    """text under ## [version] up to the next ## heading or the link refs at the bottom"""
    m = re.search(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## |^\[[^\]]+\]: |\Z)", changelog, flags=re.M | re.S)
    return m.group(1) if m else ""


def results_lines(full: dict, sample: dict) -> list[str]:
    """one bullet per result docs/DESIGN.md asked to measure, written from the benchmark json"""
    q, t, inc = full["quality"], full["timings_seconds"], full["incremental"]
    top, s, se = full["top_stations"][0], full["shortage"], full["seasonality"]
    jan = full["cohorts"]["triangle"][0]  # the january cohort, every station already running
    sq = sample["quality"]
    saved = round(100 * (1 - t["dbt_build_incremental_one_new_month"] / t["dbt_build_full_refresh"]))
    return [
        f"- Rows: {q['raw_rows']:,} raw, {q['fct_rows']:,} in `fct_trips`, {q['rejected_rows']:,} rejected "
        f"({q['rejected_pct']:.2f}%), {q['unexplained_rows']} unexplained.",
        f"- Largest reject reason: under_60_seconds, {q['rejects_by_reason']['under_60_seconds']['rows']:,} rows "
        f"({q['rejects_by_reason']['under_60_seconds']['pct_of_raw']:.3f}% of raw). "
        f"Dockless starts kept, not rejected: {q['dockless_start_rows_kept']:,}.",
        f"- dbt tests: {full['tests']['tests_passed']} of {full['tests']['tests_total']} pass on the full build. "
        f"Mart columns described: {full['docs']['mart_columns_described']} of {full['docs']['mart_columns']}.",
        f"- `dbt build` (median of {full['rounds']} rounds): full refresh {t['dbt_build_full_refresh']:.2f} s, "
        f"one new month {t['dbt_build_incremental_one_new_month']:.2f} s ({saved}% less, "
        f"{inc['fct_rows_inserted_for_new_month']:,} trips inserted), no new file {t['dbt_build_no_new_data']:.2f} s "
        f"({inc['fct_rows_inserted_on_noop_run']} rows inserted).",
        f"- Incremental vs full refresh: {inc['validated_rows_differing_from_full_refresh']} of {q['raw_rows']:,} "
        f"validated rows differ.",
        f"- Busiest start station: {top['name']}, {top['trips_started']:,} clean trips ({top['share_pct']}% of station starts).",
        f"- Rebalancing shortage: {s['shortage_hours']} station hours at {s['stations_with_shortage']} of "
        f"{s['stations_with_capacity']} stations with a known capacity.",
        f"- Station cohorts: {jan['stations']} stations in the {jan['cohort']} cohort, "
        f"{100 * jan['active_m3']:.2f}% still active 3 months later.",
        f"- Rain: {-100 * se['within_month_and_day_type_rain_lift']:.1f}% fewer trips on rain days than dry days of the "
        f"same month and weekday type, against {-100 * se['raw_rain_lift']:.1f}% in a plain comparison.",
        f"- CI extract (1 in 50): {sq['raw_rows']:,} raw, {sq['fct_rows']:,} kept, {sq['rejected_rows']:,} rejected, "
        f"{sq['unexplained_rows']} unexplained.",
    ]


def git(*args: str) -> str | None:
    r = subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None  # none when git fails, eg no such tag


def tag_commit(tag: str) -> str | None:
    return git("rev-parse", "--verify", "--quiet", f"{tag}^{{commit}}")  # the commit an annotated or light tag points at


def tag_version(tag: str) -> str | None:
    """pyproject version at a git tag, none when the tag does not exist or sits on another commit than head"""
    at = tag_commit(tag)
    if at is None or at != git("rev-parse", "HEAD"):  # a branch or pr build is not the tagged release so its tag is not ours to judge
        return None
    out = git("show", f"{tag}:pyproject.toml")
    return None if out is None else pyproject_version(out)


def check(changelog: str, pyproject: str, dbt_project: str, full: dict, sample: dict,
          tagged: str | None = None) -> list[str]:
    """every problem as one line, empty when the release is consistent"""
    rel = newest_release(changelog)
    if not rel:
        return ["no released version heading in the changelog"]
    version, _ = rel
    msgs = []
    py, dbt = pyproject_version(pyproject), dbt_version(dbt_project)
    if py != version:
        msgs.append(f"pyproject.toml is {py} but the newest changelog release is {version}")
    if dbt != version:
        msgs.append(f"warehouse/dbt_project.yml is {dbt} but the newest changelog release is {version}")
    section = release_section(changelog, version)
    if RESULTS not in section:
        msgs.append(f"the {version} entry has no {RESULTS} subsection")
    else:
        results = section.split(RESULTS, 1)[1]
        msgs += [f"the {version} results do not list: {line}" for line in results_lines(full, sample) if line not in results]
    if tagged is not None and tagged != version:
        msgs.append(f"tag v{version} has pyproject version {tagged}")
    return msgs


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--changelog", default=str(CHANGELOG))
    a = ap.parse_args()
    changelog = Path(a.changelog).read_text()
    rel = newest_release(changelog)
    tagged = tag_version(f"v{rel[0]}") if rel else None
    msgs = check(changelog, PYPROJECT.read_text(), DBT_PROJECT.read_text(),
                 json.loads(FULL.read_text()), json.loads(SAMPLE.read_text()), tagged)
    if rel:
        at = tag_commit(f"v{rel[0]}")
        where = "not found" if at is None else "on this commit" if tagged else f"on {at[:7]}, not this commit, not checked"
        print(f"release {rel[0]} dated {rel[1]}, tag v{rel[0]}: {where}")
    for m in msgs:
        print(f"problem: {m}")
    return 1 if msgs else 0


if __name__ == "__main__":
    sys.exit(main())
