"""take the readme screenshot of the running page with playwright and the local chrome
usage: start the app on port 8599 first, then python scripts/screenshot.py
needs `pip install playwright` (not in requirements, ci does not take screenshots)"""

import sys

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8599"
OUT = sys.argv[2] if len(sys.argv) > 2 else "docs/img/app_overview.png"
HEAT = sys.argv[3] if len(sys.argv) > 3 else "docs/img/net_flow_heatmap.png"

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)  # uses installed chrome, no browser download
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    page.goto(URL)
    # wait until streamlit has drawn the last section and plotly has rendered
    page.wait_for_selector("text=Net bike flow by station and hour", timeout=60000)
    page.wait_for_selector(".js-plotly-plot", timeout=60000)
    page.wait_for_timeout(3000)
    page.screenshot(path=OUT, full_page=True)
    heat = page.locator(".js-plotly-plot").nth(2)  # third chart on the page is the heatmap
    heat.scroll_into_view_if_needed()
    page.wait_for_timeout(1500)
    heat.screenshot(path=HEAT)
    browser.close()
print(OUT, HEAT)
