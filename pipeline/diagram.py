"""checks the two mermaid diagrams in the readme against the dbt manifest, the warehouse and the page code"""

import argparse
import json
import re
import sys
from pathlib import Path

import duckdb

from pipeline.run import REPO

README = REPO / "README.md"
APP = REPO / "app" / "streamlit_app.py"

EDGE = re.compile(r"^(\w+)\s*(?:-->|-\.->|==>)\s*(\w+)$")  # one plain edge per line, no labels
NODE = re.compile(r"^(\w+)\s*[\[\(\{]")  # id followed by its shape and label
SUBGRAPH = re.compile(r"^subgraph\s+(\w+)")
REL = re.compile(r'^(\w+)\s+(\|\||\|o|\}o|\}\|)--(o\{|\|\{|\|\||o\|)\s+(\w+)\s*:\s*"?([^"]+?)"?$')  # erDiagram relationship
ATTR = re.compile(r"^(\w[\w\[\]]*)\s+(\w+)(?:\s+(PK|FK))?")  # type name and key marker inside an entity
TABLE = re.compile(r"\b(raw|marts)\.(\w+)")  # tables named in the page sql


def mermaid_blocks(text: str) -> list[str]:
    # every ```mermaid fenced block in order
    return re.findall(r"```mermaid\n(.*?)```", text, flags=re.S)


def block(text: str, kind: str) -> str:
    # first block whose first line is the diagram kind, flowchart or erDiagram
    for b in mermaid_blocks(text):
        if b.strip().split()[0] == kind:
            return b
    raise ValueError(f"no mermaid {kind} block in the readme")


def parse_flowchart(src: str) -> dict:
    """node ids with the subgraph they sit in, and the edges as id pairs"""
    nodes, edges, stack = {}, set(), []
    for raw in src.splitlines()[1:]:  # first line is flowchart LR
        line = raw.split("%%")[0].strip()  # %% starts a mermaid comment
        if not line or line.startswith(("classDef", "class ", "style ", "direction")):
            continue
        if m := SUBGRAPH.match(line):
            stack.append(m.group(1))
        elif line == "end":
            stack.pop()
        elif m := EDGE.match(line):
            edges.add((m.group(1), m.group(2)))
        elif m := NODE.match(line):
            nodes[m.group(1)] = stack[-1] if stack else None
        else:
            raise ValueError(f"cannot read flowchart line: {line}")  # keeps the syntax small enough to parse
    return {"nodes": nodes, "edges": edges}


def parse_er(src: str) -> dict:
    """entities with their attributes, and the relationships as (parent, child, label)"""
    ents, rels, cur = {}, set(), None
    for raw in src.splitlines()[1:]:  # first line is erDiagram
        line = raw.split("%%")[0].strip()
        if not line:
            continue
        if cur is None and line.endswith("{"):
            cur = line[:-1].strip()
            ents[cur] = {}
        elif cur is not None and line == "}":
            cur = None
        elif cur is not None:
            m = ATTR.match(line)
            if not m:
                raise ValueError(f"cannot read attribute line in {cur}: {line}")
            ents[cur][m.group(2)] = {"type": m.group(1), "key": m.group(3)}
        elif m := REL.match(line):
            rels.add((m.group(1), m.group(4), m.group(5).strip(), m.group(2)))  # last is the mark on the dimension side
        else:
            raise ValueError(f"cannot read erDiagram line: {line}")
    return {"entities": ents, "relationships": rels}


def node_id(node: dict) -> str:
    # sources get the schema in front so raw.trips does not clash with a model, mermaid ids cannot hold a dot
    return f"{node['source_name']}_{node['name']}" if node["resource_type"] == "source" else node["name"]


def manifest_graph(manifest: dict) -> dict:
    """models, seeds and sources and the refs between them, tests left out"""
    known = {u: n for u, n in {**manifest.get("nodes", {}), **manifest.get("sources", {})}.items()
             if n["resource_type"] in ("model", "seed", "source")}
    edges = {(node_id(known[p]), node_id(n)) for n in known.values()
             for p in n.get("depends_on", {}).get("nodes", []) if p in known}
    return {"nodes": {node_id(n) for n in known.values()}, "edges": edges}


def relationships(manifest: dict) -> set[tuple[str, str, str, str]]:
    """(dimension, fact, fact column, dimension key) for every relationships test"""
    names = {u: n["name"] for u, n in manifest.get("nodes", {}).items()}
    out = set()
    for n in manifest.get("nodes", {}).values():
        meta = n.get("test_metadata") or {}
        if n["resource_type"] != "test" or meta.get("name") != "relationships":
            continue
        kw = meta["kwargs"]
        dim = re.search(r"ref\(\s*['\"](\w+)['\"]", kw["to"]).group(1)
        out.add((dim, names[n["attached_node"]], kw["column_name"], kw["field"]))
    return out


def not_null(manifest: dict) -> set[tuple[str, str]]:
    """(model, column) pairs with a not_null test"""
    names = {u: n["name"] for u, n in manifest.get("nodes", {}).items()}
    return {(names[n["attached_node"]], n["column_name"]) for n in manifest.get("nodes", {}).values()
            if n["resource_type"] == "test" and (n.get("test_metadata") or {}).get("name") == "not_null"}


def app_reads(app_src: str, queries: dict, tiles: dict) -> dict[str, set[str]]:
    """diagram ids each part of the page reads, from the metrics.run calls in that part"""
    head, rest = app_src.split("analyses, quality = st.tabs", 1)  # tiles and the explain panel sit above the tabs
    quality, analyses = rest.split("with quality:", 1)[1].split("with analyses:", 1)
    out = {}
    for part, code in {"page_top": head, "tab_quality": quality, "tab_analyses": analyses}.items():
        names = set(re.findall(r'metrics\.run\(DB, "(\w+)"', code))
        if "metrics.TILES" in code:
            names |= {q for q, _ in tiles.values()}  # the explain panel runs the tile queries by name
        ids = {f"raw_{t}" if s == "raw" else t for q in names for s, t in TABLE.findall(queries[q])}
        if "lineage.load(" in code:
            ids.add("manifest_json")  # lineage panel reads the dbt manifest
        if "download_problems" in code:
            ids.add("download_manifest")  # warning for files the download could not fetch
        if "dbt_test_results" in code:
            ids.add("run_results_json")  # tests passing tile
        out[part] = ids
    return out


def check_flowchart(flow: dict, graph: dict, reads: dict) -> list[str]:
    errs = []
    dbt_boxes = {n for n, sg in flow["nodes"].items() if sg and sg.startswith("dbt_")}  # dbt layers are subgraphs called dbt_*
    for n in sorted(graph["nodes"] - dbt_boxes):
        errs.append(f"flowchart: {n} is in the manifest but not in a dbt_ subgraph")
    for n in sorted(dbt_boxes - graph["nodes"]):
        errs.append(f"flowchart: {n} is drawn as a dbt node but is not in the manifest")
    drawn = {e for e in flow["edges"] if e[0] in graph["nodes"] and e[1] in graph["nodes"]}
    for p, c in sorted(graph["edges"] - drawn):
        errs.append(f"flowchart: manifest edge {p} --> {c} is missing")
    for p, c in sorted(drawn - graph["edges"]):
        errs.append(f"flowchart: edge {p} --> {c} is not a ref in the manifest")
    for part, ids in reads.items():
        if part not in flow["nodes"]:
            errs.append(f"flowchart: no node {part} for that part of the page")
            continue
        into = {p for p, c in flow["edges"] if c == part}
        for t in sorted(ids - into):
            errs.append(f"flowchart: {part} reads {t} but no edge {t} --> {part}")
        for t in sorted(into - ids):
            errs.append(f"flowchart: edge {t} --> {part} but the page code there does not read it")
    return errs


def check_star(er: dict, rels: set, required: set, columns: dict | None) -> list[str]:
    errs = []
    drawn = {(d, f, label) for d, f, label, _ in er["relationships"]}
    want = {(d, f, f"{col} = {key}") for d, f, col, key in rels}  # label reads fact column = dimension key
    for d, f, label in sorted(want - drawn):
        errs.append(f"star: relationships test {f}.{label} -> {d} is not drawn")
    for d, f, label in sorted(drawn - want):
        errs.append(f"star: {f} -> {d} on {label} has no relationships test")
    marks = {(d, f, label): mark for d, f, label, mark in er["relationships"]}
    for d, f, col, key in sorted(rels):
        mark = marks.get((d, f, f"{col} = {key}"))
        want_mark = "||" if (f, col) in required else "|o"  # a fact key without not_null can be empty, zero or one dimension row
        if mark is not None and mark != want_mark:
            errs.append(f"star: {f}.{col} -> {d} drawn {mark}, should be {want_mark}")
        if er["entities"].get(d, {}).get(key, {}).get("key") != "PK":
            errs.append(f"star: {d}.{key} should be listed as PK")
        if er["entities"].get(f, {}).get(col, {}).get("key") != "FK":
            errs.append(f"star: {f}.{col} should be listed as FK")
    if columns is not None:
        for ent, attrs in sorted(er["entities"].items()):
            for col, a in sorted(attrs.items()):
                real = columns.get(ent, {}).get(col)
                if real is None:
                    errs.append(f"star: {ent}.{col} is not a column in marts.{ent}")
                elif real != a["type"]:
                    errs.append(f"star: {ent}.{col} is {real} in the warehouse, drawn as {a['type']}")
    return errs


def warehouse_columns(db_path: str) -> dict[str, dict[str, str]]:
    # lowercase type names as mermaid shows them
    con = duckdb.connect(db_path, read_only=True)
    try:
        rows = con.execute("select table_name, column_name, lower(data_type) from information_schema.columns "
                           "where table_schema = 'marts'").fetchall()
    finally:
        con.close()
    out = {}
    for t, c, ty in rows:
        out.setdefault(t, {})[c] = ty
    return out


def check(readme_text: str, manifest: dict, app_src: str, columns: dict | None = None) -> list[str]:
    from app import metrics  # the page queries, imported here so the parsing above needs no app
    flow = parse_flowchart(block(readme_text, "flowchart"))
    er = parse_er(block(readme_text, "erDiagram"))
    reads = app_reads(app_src, metrics.QUERIES, metrics.TILES)
    return check_flowchart(flow, manifest_graph(manifest), reads) + check_star(er, relationships(manifest), not_null(manifest), columns)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--manifest", default=str(REPO / "warehouse" / "target" / "manifest.json"))
    ap.add_argument("--db", default=str(REPO / "warehouse" / "bay_wheels.duckdb"), help="column types for the star diagram")
    ap.add_argument("--readme", default=str(README))
    a = ap.parse_args(argv)
    manifest = json.loads(Path(a.manifest).read_text())
    cols = warehouse_columns(a.db) if Path(a.db).exists() else None
    text = Path(a.readme).read_text()
    errs = check(text, manifest, APP.read_text(), cols)
    g = manifest_graph(manifest)
    print(f"manifest: {len(g['nodes'])} nodes, {len(g['edges'])} refs, {len(relationships(manifest))} relationships tests")
    print(f"column types {'checked against ' + a.db if cols is not None else 'not checked, no warehouse file'}")
    for e in errs:
        print(e)
    print("diagrams match" if not errs else f"{len(errs)} problem(s)")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
