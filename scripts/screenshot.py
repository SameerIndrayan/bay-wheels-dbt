"""take the readme screenshot of the running page with playwright and the local chrome
usage: start the app on port 8599 first, then python scripts/screenshot.py
needs `pip install playwright` (not in requirements, ci does not take screenshots)"""

import sys

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8599"
OUT = sys.argv[2] if len(sys.argv) > 2 else "docs/img/app_overview.png"
HEAT = sys.argv[3] if len(sys.argv) > 3 else "docs/img/net_flow_heatmap.png"
COHORT = sys.argv[4] if len(sys.argv) > 4 else "docs/img/cohort_triangle.png"
DAILY = sys.argv[5] if len(sys.argv) > 5 else "docs/img/daily_trips.png"
LINEAGE = sys.argv[6] if len(sys.argv) > 6 else "docs/img/lineage_fct_trips.png"
EXPLAIN = sys.argv[7] if len(sys.argv) > 7 else "docs/img/explain_panel.png"
QUALITY = sys.argv[8] if len(sys.argv) > 8 else "docs/img/rejects_by_reason_month.png"

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)  # uses installed chrome, no browser download
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    page.goto(URL)
    # wait until streamlit has drawn the last section and plotly has rendered
    page.wait_for_selector("text=Lineage of a mart", timeout=60000)
    page.wait_for_selector(".js-plotly-plot", timeout=60000)
    page.wait_for_timeout(3000)
    page.screenshot(path=OUT, full_page=True)
    for i, out in [(1, HEAT), (2, COHORT), (3, DAILY)]:  # heatmap, cohort triangle and daily trips are charts 2 to 4 of the analyses tab
        chart = page.locator(".js-plotly-plot >> visible=true").nth(i)  # the quality tab charts are in the dom but hidden
        chart.scroll_into_view_if_needed()
        page.wait_for_timeout(1500)
        chart.screenshot(path=out)
    graph = page.locator('[data-testid="stGraphVizChart"]').first  # lineage graph of fct_trips, the default pick
    graph.scroll_into_view_if_needed()
    page.wait_for_selector('[data-testid="stGraphVizChart"] svg', timeout=60000)  # drawn in the browser, wait for the svg
    page.wait_for_timeout(1500)
    graph.screenshot(path=LINEAGE)
    page.get_by_text("Explain this number").click()  # open the panel under the tiles, raw rows is the default pick
    panel = page.locator('[data-testid="stExpander"]').first
    panel.scroll_into_view_if_needed()
    page.wait_for_timeout(2000)
    panel.screenshot(path=EXPLAIN)
    page.get_by_role("tab", name="Data quality").click()
    page.wait_for_selector("text=Every rule each rejected row breaks", timeout=60000)
    grid = page.locator(".js-plotly-plot >> visible=true").nth(1)  # reasons bar is 0, the reason by month grid is 1
    grid.scroll_into_view_if_needed()
    page.wait_for_timeout(2000)
    grid.screenshot(path=QUALITY)
    browser.close()
print(OUT, HEAT, COHORT, DAILY, LINEAGE, EXPLAIN, QUALITY)
