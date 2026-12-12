from pathlib import Path

import duckdb
import pytest

from pipeline.run import run_pipeline

FIXTURE = Path(__file__).parent / "fixtures" / "mini"


class Warehouse:
    # small helper so tests read like sql
    def __init__(self, path):
        self.path = path

    def q(self, sql):
        con = duckdb.connect(str(self.path), read_only=True)
        try:
            return con.execute(sql).fetchall()
        finally:
            con.close()


@pytest.fixture(scope="session")
def mini(tmp_path_factory):
    # full elt over the hand written fixture, built once for every model test
    d = tmp_path_factory.mktemp("mini")
    db = d / "mini.duckdb"
    run_pipeline(FIXTURE, str(db), full_refresh=True, target_path=d / "target")
    return Warehouse(db)
