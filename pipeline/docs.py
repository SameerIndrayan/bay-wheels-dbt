"""dbt docs generate into its own target folder, plus the checks the lineage screenshot relies on"""

import argparse
import json
from pathlib import Path

from pipeline.run import REPO, run_dbt

DOCS_TARGET = REPO / "warehouse" / "target_docs"  # not warehouse/target, docs generate would overwrite the run_results.json the page reads


def generate(db_path: str, target_path: Path = DOCS_TARGET) -> Path:
    """writes manifest.json, catalog.json, index.html and static_index.html, returns the static page"""
    run_dbt(["docs", "generate", "--static"], db_path, target_path)  # --static inlines manifest and catalog so file:// works without a server
    return Path(target_path) / "static_index.html"


def load(target_path: Path, name: str) -> dict:
    return json.loads((Path(target_path) / name).read_text())


def model_id(manifest: dict, name: str) -> str:
    for uid, n in manifest["nodes"].items():
        if n["resource_type"] == "model" and n["name"] == name:
            return uid
    raise KeyError(f"no model called {name} in the manifest")


def _parents(manifest: dict, uid: str) -> list[str]:
    known = {**manifest["nodes"], **manifest.get("sources", {})}
    node = known[uid]
    return [p for p in node.get("depends_on", {}).get("nodes", []) if p in known]


def _shown(node: dict) -> bool:
    # the docs graph leaves out generic tests (unique, not_null, relationships), singular tests stay
    return not (node["resource_type"] == "test" and node.get("test_metadata"))


def graph_nodes(manifest: dict, name: str) -> list[str]:
    """unique ids the docs site draws for --select +name+ (every ancestor, the model, every descendant)"""
    start = model_id(manifest, name)
    known = {**manifest["nodes"], **manifest.get("sources", {})}
    children = {}
    for uid in known:
        for p in _parents(manifest, uid):
            children.setdefault(p, []).append(uid)
    up, todo = set(), [start]
    while todo:  # walk the refs up
        uid = todo.pop()
        if uid not in up:
            up.add(uid)
            todo += _parents(manifest, uid)
    down, todo = set(), [start]
    while todo:  # and down, a descendant's other parents are not pulled in, same as dbt's selector
        uid = todo.pop()
        if uid not in down:
            down.add(uid)
            todo += children.get(uid, [])
    return sorted(u for u in up | down if _shown(known[u]))


def column_gaps(manifest: dict, catalog: dict) -> dict:
    """per model, columns in the yml that the warehouse does not have and warehouse columns with no description"""
    out = {}
    for uid, n in manifest["nodes"].items():
        if n["resource_type"] != "model":
            continue
        built = {c.lower() for c in catalog["nodes"].get(uid, {}).get("columns", {})}  # what duckdb actually has
        described = {c.lower() for c, col in n["columns"].items() if col.get("description")}
        stale = sorted({c.lower() for c in n["columns"]} - built)  # documented but gone from the table
        missing = sorted(built - described)  # in the table but nobody wrote what it is
        if stale or missing or not built:
            out[n["name"]] = {"not_built": not built, "stale": stale, "undescribed": missing}
    return out


def summary(target_path: Path) -> dict:
    m, c = load(target_path, "manifest.json"), load(target_path, "catalog.json")
    models = [n for n in m["nodes"].values() if n["resource_type"] == "model"]
    return {
        "models": len(models),
        "models_with_description": sum(1 for n in models if n.get("description")),
        "catalog_columns": sum(len(c["nodes"][u]["columns"]) for u, n in m["nodes"].items() if n["resource_type"] == "model" and u in c["nodes"]),
        "column_gaps": column_gaps(m, c),
    }


def lineage_url(static_index: Path, name: str, manifest: dict) -> str:
    # the docs site routes with a hash, this lands on the model page
    return Path(static_index).resolve().as_uri() + "#!/model/" + model_id(manifest, name)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default="warehouse/bay_wheels.duckdb")
    ap.add_argument("--target", default=DOCS_TARGET, type=Path)
    ap.add_argument("--check", action="store_true", help="exit 1 when a column is stale or undescribed")
    args = ap.parse_args(argv)
    page = generate(args.db, args.target)
    s = summary(args.target)
    print(f"{page}")
    print(f"{s['models_with_description']} of {s['models']} models described, {s['catalog_columns']} columns in the catalog")
    for name, gap in s["column_gaps"].items():
        print(f"  {name}: {gap}")
    if not s["column_gaps"]:
        print("every built column is described and every described column is built")
    elif args.check:
        raise SystemExit(1)  # ci fails instead of publishing docs with holes


if __name__ == "__main__":
    main()
