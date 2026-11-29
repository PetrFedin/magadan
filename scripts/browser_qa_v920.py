"""Browser acceptance of the read-only, local V9.20 aggregate report."""
from pathlib import Path
import sys
from playwright.sync_api import sync_playwright

root=Path(sys.argv[1]).resolve()
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True)
    for width in (390,768,1440):
        page=browser.new_page(viewport={"width":width,"height":900})
        errors=[]
        page.on("pageerror",lambda e: errors.append(str(e)))
        page.goto((root/"index.html").as_uri())
        assert page.locator("[data-cohort]:visible").count()==5
        select=page.locator("#cohort-filter")
        for key in ("v917_common","v918_complete","v918_outer","v919_calibration","v919_outer"):
            select.select_option(key)
            assert page.locator("[data-cohort]:visible").count()==1
            assert page.locator(f"[data-cohort='{key}']").is_visible()
            assert page.locator("#filter-status").inner_text()=="One comparison cohort."
        page.locator("summary").first.click()
        assert page.locator("details").first.evaluate("(el)=>el.open")
        select.select_option("all")
        assert page.locator("[data-cohort]:visible").count()==5
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
        assert not errors,errors
        page.screenshot(path=str(root/f"lab-{width}.png"),full_page=True)
        page.close()
    browser.close()
print("V920_CHROMIUM_AGGREGATE_LAB_PASS: 390, 768, 1440 widths; all cohort filters")
