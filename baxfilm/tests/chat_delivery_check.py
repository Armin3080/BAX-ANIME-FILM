import time
from playwright.sync_api import sync_playwright
BASE="http://127.0.0.1:5000"
def login(b,u):
    ctx=b.new_context(viewport={"width":1280,"height":800}); pg=ctx.new_page()
    pg.goto(BASE+"/login",wait_until="domcontentloaded"); pg.fill("input[name=identifier]",u); pg.fill("input[name=password]","TestPass!2026")
    pg.locator("form:has(input[name=password]) button[type=submit]").first.click(); pg.wait_for_timeout(900); return ctx
with sync_playwright() as p:
    b=p.chromium.launch(args=["--no-sandbox"])
    h=login(b,"tester").new_page(); g=login(b,"guest").new_page()
    for pg in (h,g):
        pg.goto(BASE+"/room/SYNC01",wait_until="domcontentloaded"); pg.wait_for_function("document.getElementById('player').dataset.roomReady==='true'",timeout=30000)
    msg="chat-check-"+str(int(time.time()))
    box=h.locator(".chat-form textarea, .chat-form input[type=text], .chat-form input:not([type])").first
    box.fill(msg); box.press("Enter")
    ok=False
    for _ in range(40):
        if g.evaluate("document.querySelector('.chat-log').innerText.includes(%r)" % msg): ok=True; break
        time.sleep(0.1)
    print("chat delivered host->guest:", ok, "latency_ms~", (_+1)*100 if ok else None)
    print("host sees own message:", h.evaluate("document.querySelector('.chat-log').innerText.includes(%r)" % msg))
    b.close()
