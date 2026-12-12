import json
from pathlib import Path

from bench.readme_numbers import REPO, missing, node_rows, pct_cell, share, timing_rows

FULL = json.loads((REPO / "bench/results_2024_full.json").read_text())
SAMPLE = json.loads((REPO / "bench/results_sample.json").read_text())
README = (REPO / "README.md").read_text()


def test_readme_quotes_the_full_2024_benchmark():
    # every benchmark number in the readme is the one in the committed json
    assert missing(README, FULL, SAMPLE) == []


def test_a_changed_number_is_caught():
    # 3,353,269 raw rows written as 3,353,270 must show up as missing
    bad = README.replace("| Raw rows loaded | 3,353,269 |", "| Raw rows loaded | 3,353,270 |")
    assert missing(bad, FULL, SAMPLE) == ["| Raw rows loaded | 3,353,269 |"]


def test_cell_formats_by_hand():
    assert pct_cell(0.0) == "<0.001" and pct_cell(1.316) == "1.316" and pct_cell(0.001) == "0.001"
    # 0.6667 is 66.67%, whole and empty cohorts lose the decimals
    assert share(0.6667) == "66.67%" and share(1.0) == "100%" and share(0.0) == "0%" and share(0.875) == "87.50%"


def test_timing_and_node_rows_on_made_up_rounds():
    t = {"load_raw_all_months": 5.0, "dbt_build_full_refresh": 8.0, "load_raw_one_new_month": 0.5,
         "dbt_build_incremental_one_new_month": 4.0, "dbt_build_no_new_data": 3.5,
         "int_trips_validated_full_refresh": 0.6, "int_trips_validated_incremental_one_new_month": 0.4}
    each = {k: [v - 0.25, v, v + 0.125] for k, v in t.items()}
    fake = {"timings_seconds": t, "timings_seconds_each_round": each, "tests": {"tests_total": 9},
            "incremental": {"fct_rows_inserted_for_new_month": 1234, "station_hour_rows_added_for_new_month": 56,
                            "fct_rows_inserted_on_noop_run": 0},
            "dbt_node_seconds": {r: {"models": 1.0, "tests": 2.005} for r in ("full_refresh", "incremental_one_new_month", "no_new_data")}}
    rows = timing_rows(fake)
    # 8.0 - 0.25 = 7.75 and 8.0 + 0.125 = 8.125 printed as 8.12 (half to even on an exact binary value)
    assert rows[1] == "| `dbt build --full-refresh` (models + 9 tests) | 8.00 | 7.75 to 8.12 |"
    assert rows[3] == "| `dbt build` incremental, one new month (1,234 trips and 56 new station hours inserted) | 4.00 | 3.75 to 4.12 |"
    assert rows[4] == "| `dbt build` with no new file (0 rows inserted) | 3.50 | 3.25 to 3.62 |"
    assert len(rows) == 7
    assert node_rows(fake)[0] == "| All models | 1.00 | 1.00 | 1.00 |"
    assert node_rows(fake)[1].startswith("| All 9 tests | ")
