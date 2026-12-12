"""lineage of each mart read from the dbt manifest, kept apart from streamlit so it can be tested"""

import json
import re
from pathlib import Path

LAYERS = ["raw", "seed", "staging", "intermediate", "marts"]  # left to right on the page
COLORS = {"raw": "#e8e8e8", "seed": "#f4e3c9", "staging": "#cce3fd", "intermediate": "#87bbf3", "marts": "#257de0"}


def load(path: Path) -> dict | None:
    # none when dbt has not been run, the page says so instead of guessing
    p = Path(path)
    return json.loads(p.read_text()) if p.exists() else None


def _all(manifest: dict) -> dict:
    # models, seeds, tests and sources in one lookup by unique id
    return {**manifest.get("nodes", {}), **manifest.get("sources", {})}


def layer(node: dict) -> str:
    if node["resource_type"] == "source":
        return "raw"  # sources are the raw tables the loader writes
    if node["resource_type"] == "seed":
        return "seed"
    fqn = node["fqn"]  # project, folder, subfolder..., model name
    return fqn[1] if len(fqn) > 2 and fqn[1] in LAYERS else "other"


def label(node: dict) -> str:
    # sources read as schema.table like in the sql, models by their name
    return f"{node['source_name']}.{node['name']}" if node["resource_type"] == "source" else node["name"]


def _order(node: dict) -> tuple:
    lay = layer(node)
    return (LAYERS.index(lay) if lay in LAYERS else len(LAYERS), label(node))


def marts(manifest: dict) -> list[str]:
    # every enabled model under models/marts, these are the choices on the page
    return sorted(n["name"] for n in manifest.get("nodes", {}).values() if n["resource_type"] == "model" and layer(n) == "marts")


def model_id(manifest: dict, name: str) -> str:
    for uid, n in manifest.get("nodes", {}).items():
        if n["resource_type"] == "model" and n["name"] == name:
            return uid
    raise KeyError(f"no model called {name} in the manifest")


def _parents(manifest: dict, uid: str) -> list[str]:
    # depends_on.nodes holds refs and sources, macros sit in a separate list
    node = _all(manifest)[uid]
    return [p for p in node.get("depends_on", {}).get("nodes", []) if p in _all(manifest)]


def upstream_ids(manifest: dict, name: str) -> list[str]:
    """the model and everything it reads from, parents always before children"""
    nodes = _all(manifest)
    seen, todo = set(), [model_id(manifest, name)]
    while todo:  # walk up the refs
        uid = todo.pop()
        if uid not in seen:
            seen.add(uid)
            todo += _parents(manifest, uid)
    need = {u: {p for p in _parents(manifest, u) if p in seen} for u in seen}
    out = []
    while need:  # kahn sort, ties go to the earlier layer then the name so the order is stable
        ready = sorted((u for u, ps in need.items() if not ps), key=lambda u: _order(nodes[u]))
        if not ready:
            raise ValueError("cycle in the manifest")  # dbt would refuse to build this, cannot happen on a real manifest
        uid = ready[0]
        out.append(uid)
        del need[uid]
        for ps in need.values():
            ps.discard(uid)
    return out


def upstream_chain(manifest: dict, name: str) -> list[str]:
    # same as upstream_ids but as the names a reader knows
    nodes = _all(manifest)
    return [label(nodes[u]) for u in upstream_ids(manifest, name)]


def by_layer(manifest: dict, name: str) -> dict[str, list[str]]:
    # raw to staging to intermediate to marts, empty layers left out
    nodes = _all(manifest)
    out = {}
    for u in upstream_ids(manifest, name):
        out.setdefault(layer(nodes[u]), []).append(label(nodes[u]))
    return {k: out[k] for k in sorted(out, key=lambda k: LAYERS.index(k) if k in LAYERS else len(LAYERS))}


def edges(manifest: dict, name: str) -> list[tuple[str, str]]:
    # parent to child pairs inside the upstream set
    nodes = _all(manifest)
    ids = upstream_ids(manifest, name)
    return [(label(nodes[p]), label(nodes[u])) for u in ids for p in sorted(_parents(manifest, u), key=lambda p: _order(nodes[p]))]


def _ref_name(text: str) -> str | None:
    m = re.search(r"ref\(\s*['\"](\w+)['\"]\s*\)", text or "")
    return m.group(1) if m else None


def _tests_on(manifest: dict, uid: str) -> list[dict]:
    # attached_node is set by dbt 1.5 and later, older manifests only have the ref in kwargs.model
    name = _all(manifest)[uid]["name"]
    out = []
    for n in manifest.get("nodes", {}).values():
        if n["resource_type"] != "test":
            continue
        kw = n.get("test_metadata", {}).get("kwargs", {})
        if n.get("attached_node") == uid or (not n.get("attached_node") and _ref_name(kw.get("model", "")) == name):
            out.append(n)
    return out


def joined_dimensions(manifest: dict, name: str) -> list[dict]:
    """dimensions the model points at through relationships tests, the star around a fact"""
    out = []
    for t in _tests_on(manifest, model_id(manifest, name)):
        meta = t.get("test_metadata", {})
        if meta.get("name") != "relationships":
            continue
        kw = meta.get("kwargs", {})
        out.append({"column": kw.get("column_name") or t.get("column_name"), "dimension": _ref_name(kw.get("to", "")), "key": kw.get("field")})
    return sorted(out, key=lambda d: (d["dimension"] or "", d["column"] or ""))


def node_table(manifest: dict, name: str) -> list[dict]:
    # one row per node in the chain for the table under the graph
    nodes = _all(manifest)
    rows = []
    for u in upstream_ids(manifest, name):
        n = nodes[u]
        rows.append({
            "layer": layer(n),
            "name": label(n),
            "materialized": "source table" if n["resource_type"] == "source" else n.get("config", {}).get("materialized", ""),
            "relation": f"{n.get('schema', '')}.{n.get('alias') or n.get('identifier') or n['name']}",
            "tests": len(_tests_on(manifest, u)) if n["resource_type"] != "source" else None,  # source tests hang off the source, not counted here
            "path": n.get("original_file_path", ""),
            "description": n.get("description", ""),
        })
    return rows


def dot(manifest: dict, name: str) -> str:
    """graphviz text for the page, layers left to right, the chosen mart outlined, its dimensions dashed"""
    nodes = _all(manifest)
    ids = upstream_ids(manifest, name)
    lines = ["digraph lineage {", "  rankdir=LR;", '  node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=11];']
    for u in ids:
        n = nodes[u]
        lay = layer(n)
        font = "white" if lay in ("marts", "intermediate") else "black"  # dark fills get white text
        pen = ', penwidth=3, color="#1a1a1a"' if n["resource_type"] == "model" and n["name"] == name else ', color="#888888"'
        lines.append(f'  "{label(n)}" [fillcolor="{COLORS.get(lay, "#ffffff")}", fontcolor="{font}", tooltip="{lay}"{pen}];')
    for p, c in edges(manifest, name):
        lines.append(f'  "{p}" -> "{c}";')
    inside = {label(nodes[u]) for u in ids}
    for d in joined_dimensions(manifest, name):
        dim = d["dimension"]
        if dim and dim not in inside:  # a dimension already upstream keeps its solid edge
            lines.append(f'  "{dim}" [fillcolor="white", style="rounded,dashed", color="#257de0"];')
        if dim:
            lines.append(f'  "{name}" -> "{dim}" [style=dashed, color="#257de0", label="{d["column"]}", fontsize=9, fontname="Helvetica"];')
    lines.append("}")
    return "\n".join(lines)
