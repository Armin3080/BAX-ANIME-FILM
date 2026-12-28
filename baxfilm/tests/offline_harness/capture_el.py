import sys, os
from playwright.sync_api import sync_playwright
BASE="http://127.0.0.1:5000"
def serve_stub(route):
    name=route.request.url.split("/")[-1].split("?")[0]
    path=os.path.join("/home/claude/testenv/static/testposters",name)
    route.fulfill(path=path, content_type="image/svg+xml") if os.path.exists(path) else route.fulfill(status=404,body="")
tag=sys.argv[1]
with sync_playwright() as p:
    b=p.chromium.launch(args=["--no-sandbox"])
    for w,label in [(1440,"desk"),(390,"mob")]:
        ctx=b.new_context(viewport={"width":w,"height":900}); ctx.route("https://anilist-stub.invalid/**", serve_stub)
        pg=ctx.new_page(); pg.goto(BASE+"/login",wait_until="domcontentloaded")
        pg.fill("input[name=identifier]","tester"); pg.fill("input[name=password]","TestPass!2026")
        pg.locator("form:has(input[name=password]) button[type=submit]").first.click(); pg.wait_for_timeout(900)
        pg.goto(BASE+"/anime",wait_until="domcontentloaded"); pg.wait_for_timeout(2200)
        r=pg.locator(".anime-row").first
        r.scroll_into_view_if_needed(); pg.wait_for_timeout(700)
        r.screenshot(path=f"/home/claude/shots/{tag}_rail_{label}.png")
        pg.goto(BASE+"/anime/1",wait_until="domcontentloaded"); pg.wait_for_timeout(2200)
        pg.screenshot(path=f"/home/claude/shots/{tag}_detail_{label}.png",full_page=True)
        print(label,"rail ok; detail overflow",pg.evaluate("document.documentElement.scrollWidth-window.innerWidth"))
        ctx.close()
    b.close()
