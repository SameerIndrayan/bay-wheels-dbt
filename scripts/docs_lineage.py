"""run dbt docs generate and capture the fct_trips lineage graph from the docs site with headless chrome
usage: python scripts/docs_lineage.py [--db warehouse/bay_wheels.duckdb] [--model fct_trips] [--out docs/img/dbt_docs_lineage_fct_trips.png]
needs `pip install playwright` and a local chrome (not in requirements, ci does not take screenshots)"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # so pipeline imports when run as a plain script

from playwright.sync_api import sync_playwright

from pipeline import docs

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("--db", default="warehouse/bay_wheels.duckdb")
ap.add_argument("--model", default="fct_trips")
ap.add_argument("--out", default="docs/img/dbt_docs_lineage_fct_trips.png")
args = ap.parse_args()

page_file = docs.generate(args.db)  # fresh docs from the warehouse, into warehouse/target_docs
manifest = docs.load(docs.DOCS_TARGET, "manifest.json")
expected = docs.graph_nodes(manifest, args.model)  # what +model+ should draw, worked out from the manifest

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)  # uses installed chrome, no browser download
    page = browser.new_page(viewport={"width": 1600, "height": 1000}, device_scale_factor=2)
    page.goto(docs.lineage_url(page_file, args.model, manifest))
    page.wait_for_selector(f"h1:has-text('{args.model}')", timeout=60000)  # model page has loaded
    page.locator('[title="View Lineage Graph"]').click()  # the round button bottom right, opens +model+ in a side panel
    page.wait_for_function("() => angular.element(document.body).injector().get('graph').graph.elements.length > 0", timeout=60000)
    page.locator('a[title="View Fullscreen"]:visible').first.click()
    page.mouse.move(5, 995)  # move off the button so its tooltip is not in the shot
    page.wait_for_timeout(3000)  # cytoscape animates the layout
    drawn = page.evaluate("""() => angular.element(document.body).injector().get('graph').graph.elements
        .filter(e => e.group === 'nodes').map(e => e.data.unique_id).sort()""")
    selector = page.locator("input").first.input_value()  # the --select box at the bottom of the graph
    page.screenshot(path=args.out)
    browser.close()

if sorted(drawn) != expected:  # the docs site and the manifest walk disagree, do not keep the image quietly
    print("drawn but not expected:", sorted(set(drawn) - set(expected)))
    print("expected but not drawn:", sorted(set(expected) - set(drawn)))
    sys.exit(1)
print(f"{args.out}: --select {selector}, {len(drawn)} nodes, same as the manifest walk")
