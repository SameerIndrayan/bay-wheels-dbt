"""run the whole elt: load raw files into duckdb, then dbt build"""

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

from extract.load_raw import load_all

REPO = Path(__file__).resolve().parent.parent
DBT_DIR = REPO / "warehouse"


def dbt_executable() -> str:
    # the dbt script that sits next to this python, so the venv's dbt is used
    exe = Path(sys.executable).parent / "dbt"
    return str(exe) if exe.exists() else "dbt"


def run_dbt(args: list[str], db_path: str, target_path: str | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ, BAY_WHEELS_DB=str(Path(db_path).resolve()))
    cmd = [dbt_executable(), *args, "--project-dir", str(DBT_DIR), "--profiles-dir", str(DBT_DIR)]
    if target_path:
        # separate target folder lets tests run builds without clobbering each other
        cmd += ["--target-path", str(target_path)]
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True, cwd=REPO)
    if proc.returncode != 0:
        raise RuntimeError(f"dbt {' '.join(args)} failed\n{proc.stdout[-4000:]}\n{proc.stderr[-2000:]}")
    return proc


def run_pipeline(src: Path, db_path: str, full_refresh: bool = False, months=None, target_path=None) -> dict:
    """load then build, returns per step seconds and rows loaded"""
    t0 = time.perf_counter()
    loaded = load_all(src, db_path, replace=full_refresh, months=months)
    t1 = time.perf_counter()
    args = ["build"] + (["--full-refresh"] if full_refresh else [])
    run_dbt(args, db_path, target_path)
    t2 = time.perf_counter()
    return {"loaded": loaded, "load_seconds": t1 - t0, "dbt_seconds": t2 - t1}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src", default="data/sample", type=Path, help="data/sample (committed) or data/raw (full download)")
    ap.add_argument("--db", default="warehouse/bay_wheels.duckdb")
    ap.add_argument("--full-refresh", action="store_true", help="drop raw and rebuild every table")
    ap.add_argument("--months", nargs="*")
    args = ap.parse_args(argv)
    Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    out = run_pipeline(args.src, args.db, args.full_refresh, args.months)
    for name, n in out["loaded"].items():
        print(f"{n:>10,} {name}")
    print(f"load {out['load_seconds']:.2f}s, dbt build {out['dbt_seconds']:.2f}s")


if __name__ == "__main__":
    main()
