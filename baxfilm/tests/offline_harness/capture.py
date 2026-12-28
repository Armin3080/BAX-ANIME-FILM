import sys, time
from playwright.sync_api import sync_playwright
PAGES=sys.argv[1].split(",") ; TAG=sys.argv[2]
BASE="http://127.0.0.1:5000"
import os
def serve_stub(route):
    name=route.request.url.split("/")[-1].split("?")[0]
    path=os.path.join("/home/claude/testenv/static/testposters",name)
    if os.path.exists(path):
        route.fulfill(path=path, content_type="image/svg+xml")
    else:
        route.fulfill(status=404, body="")
with sync_playwright() as p:
    b=p.chromium.launch(args=["--no-sandbox"])
    def session(w,h):
        ctx=b.new_context(viewport={"width":w,"height":h})
        ctx.route("https://anilist-stub.invalid/**", serve_stub)
        pg=ctx.new_page(); pg.goto(BASE+"/login",wait_until="domcontentloaded")
        pg.fill("input[name=identifier]","tester"); pg.fill("input[name=password]","TestPass!2026")
        pg.locator("form:has(input[name=password]) button[type=submit]").first.click(); pg.wait_for_timeout(900)
        return ctx
    for w,label in [(1440,"desk"),(390,"mob")]:
        ctx=session(w, 900 if w>500 else 844)
        for path in PAGES:
            pg=ctx.new_page(); pg.goto(BASE+path,wait_until="domcontentloaded"); pg.wait_for_timeout(2200)
            name=path.strip("/").replace("/","_").replace("?","_").replace("=","-") or "home"
            pg.screenshot(path=f"/home/claude/shots/{TAG}_{name}_{label}.png",full_page=False)
            ov=pg.evaluate("document.documentElement.scrollWidth-window.innerWidth")
            info=pg.evaluate("({cards:document.querySelectorAll('.anime-card').length, eps:document.querySelectorAll('.anime-ep-list li').length, err:(document.querySelector('.anime-error')||{}).textContent||''})")
            print(f"{label} {path:14} overflow={ov} {info}")
            pg.close()
        ctx.close()
    b.close()
