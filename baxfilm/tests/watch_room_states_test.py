import json, time
from playwright.sync_api import sync_playwright
BASE="http://127.0.0.1:5000"; R={}
def login(b,args_user="tester",grant=False):
    ctx=b.new_context(viewport={"width":1440,"height":900})
    if grant: ctx.grant_permissions(["microphone"], origin=BASE)
    pg=ctx.new_page(); errs=[]; pg.on("pageerror", lambda e: errs.append(str(e)[:160]))
    pg.goto(BASE+"/login",wait_until="domcontentloaded"); pg.fill("input[name=identifier]",args_user); pg.fill("input[name=password]","TestPass!2026")
    pg.locator("form:has(input[name=password]) button[type=submit]").first.click(); pg.wait_for_timeout(900)
    pg.goto(BASE+"/room/SYNC01",wait_until="domcontentloaded"); pg.wait_for_function("document.getElementById('player').dataset.roomReady==='true'",timeout=30000)
    return ctx,pg,errs
def conn(pg): return pg.evaluate("document.getElementById('connState').getAttribute('data-state')")
def banner_visible(pg): return pg.evaluate("getComputedStyle(document.querySelector('.conn-banner')).display!=='none'")
def wait_state(pg,state,timeout=15):
    t0=time.time()
    while time.time()-t0<timeout:
        if conn(pg)==state: return round(time.time()-t0,2)
        time.sleep(0.1)
    return None
with sync_playwright() as p:
    b=p.chromium.launch(args=["--no-sandbox","--use-fake-ui-for-media-stream","--use-fake-device-for-media-stream"])
    ctx,pg,errs=login(b,grant=True)
    time.sleep(1)
    R["initial_state"]=conn(pg); R["initial_banner_visible"]=banner_visible(pg)
    # client-initiated close: final state, not auto-reconnecting
    pg.evaluate("window.BOZ.getSocket().disconnect()"); R["after_disconnect_state"]=wait_state(pg,"disconnected",5)
    R["disconnected_banner_visible"]=banner_visible(pg)
    R["disconnected_banner_text"]=pg.evaluate("[...document.querySelectorAll('.conn-banner-msg')].filter(e=>getComputedStyle(e).display!=='none').map(e=>e.textContent.trim())")
    R["retry_link_present"]=pg.evaluate("!!document.querySelector('.conn-banner-action')")
    pg.evaluate("window.BOZ.getSocket().connect()"); R["reconnect_after_manual_state"]=wait_state(pg,"connected",10)
    time.sleep(0.5); R["banner_hidden_after_reconnect"]=not banner_visible(pg)
    # transport drop: socket.io should reconnect automatically
    pg.evaluate("window.BOZ.getSocket().io.engine.close()")
    R["transport_drop_seen_state"]=wait_state(pg,"reconnecting",5)
    R["transport_drop_banner_visible"]=banner_visible(pg)
    R["auto_reconnect_state"]=wait_state(pg,"connected",15)
    # failed state: the reconnect-failed event is simulated (cannot exhaust real retries quickly)
    pg.evaluate("window.BOZ.getSocket().io.emit('reconnect_failed')"); time.sleep(0.3)
    R["failed_state_simulated"]=conn(pg); R["failed_banner_visible"]=banner_visible(pg)
    R["failed_banner_text"]=pg.evaluate("[...document.querySelectorAll('.conn-banner-msg')].filter(e=>getComputedStyle(e).display!=='none').map(e=>e.textContent.trim())")
    pg.evaluate("window.BOZ.getSocket().connect()"); wait_state(pg,"connected",10)
    # microphone + speaker controls with a fake device (permission granted)
    pg.click(".tab[data-tab=voice]"); time.sleep(0.4); pg.click("#btnVoiceJoin"); time.sleep(3)
    R["voice_state_after_join"]=pg.evaluate("document.getElementById('voiceState').getAttribute('data-state')")
    R["mic_visible"]=pg.evaluate("!document.getElementById('btnMic').hidden")
    R["mic_pressed_before"]=pg.evaluate("document.getElementById('btnMic').getAttribute('aria-pressed')")
    pg.click("#btnMic"); time.sleep(0.4); R["mic_pressed_after_click"]=pg.evaluate("document.getElementById('btnMic').getAttribute('aria-pressed')")
    pg.click("#btnMic"); time.sleep(0.4); R["mic_pressed_after_second_click"]=pg.evaluate("document.getElementById('btnMic').getAttribute('aria-pressed')")
    pg.click("#btnDeafen"); time.sleep(0.4); R["deafen_pressed_after_click"]=pg.evaluate("document.getElementById('btnDeafen').getAttribute('aria-pressed')")
    pg.click("#btnDeafen"); time.sleep(0.2)
    pg.click("#btnVoiceLeave"); time.sleep(1)
    R["errors_session1"]=errs[:3]
    ctx.close()
    # permission denied: no microphone grant
    b.close()
    b2=p.chromium.launch(args=["--no-sandbox","--use-fake-device-for-media-stream"])
    ctx2,pg2,errs2=login(b2,grant=False)
    time.sleep(1)
    pg2.click(".tab[data-tab=voice]"); time.sleep(0.4); pg2.click("#btnVoiceJoin"); time.sleep(3)
    R["denied_voice_state"]=pg2.evaluate("document.getElementById('voiceState').getAttribute('data-state')")
    R["denied_reason"]=pg2.evaluate("document.getElementById('voiceState').getAttribute('data-reason')")
    R["errors_session2"]=errs2[:3]
    ctx2.close(); b2.close()
json.dump(R,open("/home/claude/room_states_results.json","w"),indent=1,ensure_ascii=False)
print(json.dumps(R,indent=1,ensure_ascii=False))
