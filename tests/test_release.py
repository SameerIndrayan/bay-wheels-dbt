import json
import subprocess

import pipeline.release
from pipeline.release import (CHANGELOG, DBT_PROJECT, FULL, PYPROJECT, SAMPLE, check, dbt_version, newest_release,
                              pyproject_version, release_section, results_lines, tag_version)

# made up benchmark with round numbers so every line can be worked out by hand
FAKE_FULL = {
    "rounds": 3,
    "quality": {"raw_rows": 1000, "fct_rows": 980, "rejected_rows": 20, "unexplained_rows": 0, "rejected_pct": 2.0,
                "rejects_by_reason": {"under_60_seconds": {"rows": 15, "pct_of_raw": 1.5}},
                "dockless_start_rows_kept": 40},
    "tests": {"tests_total": 10, "tests_passed": 10},
    "docs": {"mart_columns": 8, "mart_columns_described": 8},
    "timings_seconds": {"dbt_build_full_refresh": 8.0, "dbt_build_incremental_one_new_month": 6.0,
                        "dbt_build_no_new_data": 5.0},
    "incremental": {"fct_rows_inserted_for_new_month": 100, "fct_rows_inserted_on_noop_run": 0,
                    "validated_rows_differing_from_full_refresh": 0},
    "top_stations": [{"name": "A St", "trips_started": 1234, "share_pct": 12.6}],
    "shortage": {"shortage_hours": 7, "stations_with_shortage": 2, "stations_with_capacity": 5},
    "cohorts": {"triangle": [{"cohort": "2024-01", "stations": 4, "active_m3": 0.75}]},
    "seasonality": {"within_month_and_day_type_rain_lift": -0.25, "raw_rain_lift": -0.4},
}
FAKE_SAMPLE = {"quality": {"raw_rows": 50, "fct_rows": 49, "rejected_rows": 1, "unexplained_rows": 0}}

# the same lines typed out by hand: 6 / 8 = 0.75 so 25% less, 0.75 is 75.00%, -0.25 is 25.0% fewer
HAND_LINES = """- Rows: 1,000 raw, 980 in `fct_trips`, 20 rejected (2.00%), 0 unexplained.
- Largest reject reason: under_60_seconds, 15 rows (1.500% of raw). Dockless starts kept, not rejected: 40.
- dbt tests: 10 of 10 pass on the full build. Mart columns described: 8 of 8.
- `dbt build` (median of 3 rounds): full refresh 8.00 s, one new month 6.00 s (25% less, 100 trips inserted), no new file 5.00 s (0 rows inserted).
- Incremental vs full refresh: 0 of 1,000 validated rows differ.
- Busiest start station: A St, 1,234 clean trips (12.6% of station starts).
- Rebalancing shortage: 7 station hours at 2 of 5 stations with a known capacity.
- Station cohorts: 4 stations in the 2024-01 cohort, 75.00% still active 3 months later.
- Rain: 25.0% fewer trips on rain days than dry days of the same month and weekday type, against 40.0% in a plain comparison.
- CI extract (1 in 50): 50 raw, 49 kept, 1 rejected, 0 unexplained."""

GOOD_CHANGELOG = f"""# Changelog

## [Unreleased]

## [1.0.0] - 2026-12-12

### Added

- a thing (#2)

{"### Measured results"}

{HAND_LINES}

[1.0.0]: https://example.com/v1.0.0
"""
PYPROJECT_1 = '[project]\nname = "x"\nversion = "1.0.0"\n'
DBT_1 = 'name: x\nversion: "1.0.0"\nconfig-version: 2\n'


def test_results_lines_by_hand():
    assert results_lines(FAKE_FULL, FAKE_SAMPLE) == HAND_LINES.splitlines()


def test_version_readers():
    assert pyproject_version(PYPROJECT_1) == "1.0.0"
    assert dbt_version(DBT_1) == "1.0.0"
    # unquoted yaml numbers come back as floats, still compared as text
    assert dbt_version("version: 1.0\n") == "1.0"
    assert dbt_version("name: x\n") is None


def test_newest_release_and_its_section():
    assert newest_release(GOOD_CHANGELOG) == ("1.0.0", "2026-12-12")
    assert newest_release("# Changelog\n\n## [Unreleased]\n") is None
    sec = release_section(GOOD_CHANGELOG, "1.0.0")
    # the link refs at the bottom are not part of the section
    assert "- a thing (#2)" in sec and "example.com" not in sec


def test_a_consistent_release_has_no_problems():
    assert check(GOOD_CHANGELOG, PYPROJECT_1, DBT_1, FAKE_FULL, FAKE_SAMPLE) == []
    assert check(GOOD_CHANGELOG, PYPROJECT_1, DBT_1, FAKE_FULL, FAKE_SAMPLE, tagged="1.0.0") == []


def test_each_break_gives_one_message():
    def one(**kw):
        args = dict(changelog=GOOD_CHANGELOG, pyproject=PYPROJECT_1, dbt_project=DBT_1, full=FAKE_FULL,
                    sample=FAKE_SAMPLE, tagged=None) | kw
        return check(**args)

    assert one(pyproject=PYPROJECT_1.replace("1.0.0", "0.1.0")) == [
        "pyproject.toml is 0.1.0 but the newest changelog release is 1.0.0"]
    assert one(dbt_project=DBT_1.replace("1.0.0", "0.1.0")) == [
        "warehouse/dbt_project.yml is 0.1.0 but the newest changelog release is 1.0.0"]
    assert one(changelog=GOOD_CHANGELOG.replace("### Measured results", "### Results")) == [
        "the 1.0.0 entry has no ### Measured results subsection"]
    # one changed number in the changelog: 980 kept written as 981
    assert one(changelog=GOOD_CHANGELOG.replace("980 in", "981 in")) == [
        "the 1.0.0 results do not list: " + HAND_LINES.splitlines()[0]]
    # a tag cut before the version bump
    assert one(tagged="0.1.0") == ["tag v1.0.0 has pyproject version 0.1.0"]
    assert one(changelog="# Changelog\n\n## [Unreleased]\n") == ["no released version heading in the changelog"]


def test_results_found_only_under_their_heading():
    # the same lines above the results heading do not count
    moved = GOOD_CHANGELOG.replace("### Added", "### Added\n\n" + HAND_LINES).replace(HAND_LINES + "\n\n[1.0.0]", "[1.0.0]")
    assert len(check(moved, PYPROJECT_1, DBT_1, FAKE_FULL, FAKE_SAMPLE)) == 10


def test_the_repo_release_is_consistent():
    tagged = tag_version("v1.0.0")  # none on a clone without tags or when the tag is on another commit
    msgs = check(CHANGELOG.read_text(), PYPROJECT.read_text(), DBT_PROJECT.read_text(),
                 json.loads(FULL.read_text()), json.loads(SAMPLE.read_text()), tagged)
    assert msgs == []
    assert newest_release(CHANGELOG.read_text())[0] == "1.0.0"


def test_tag_only_checked_on_the_tagged_commit(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline.release, "REPO", tmp_path)  # a throwaway repo instead of this one
    def g(*a):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=tmp_path, check=True, capture_output=True)
    g("init", "-q")
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "0.1.0"\n')
    g("add", ".")
    g("commit", "-q", "-m", "old")
    assert tag_version("v1.0.0") is None  # no tag yet
    g("tag", "-a", "v1.0.0", "-m", "cut before the bump")
    assert tag_version("v1.0.0") == "0.1.0"  # tag on head holding the old version, check() flags it
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "1.0.0"\n')
    g("commit", "-q", "-am", "bump")
    assert tag_version("v1.0.0") is None  # head moved past the tag, a branch build does not judge it
    g("tag", "-f", "v1.0.0")
    assert tag_version("v1.0.0") == "1.0.0"  # light tag moved onto the bump
