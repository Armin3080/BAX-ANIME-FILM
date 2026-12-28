import json, time, statistics, sys
from playwright.sync_api import sync_playwright
BASE="http://127.0.0.1:5000"; PWD="TestPass!2026"; ROOM="SYNC01"
results={}
def login(b,user):
    ctx=b.new_context(viewport={"width":1280,"height":800})
    pg=ctx.new_page()
    pg.goto(BASE+"/login",wait_until="domcontentloaded")
    pg.fill("input[name=identifier]",user); pg.fill("input[name=password]",PWD)
    pg.locator("form:has(input[name=password]) button[type=submit]").first.click()
    pg.wait_for_timeout(900)
    return ctx
def open_room(ctx):
    pg=ctx.new_page(); pg.goto(BASE+"/room/"+ROOM,wait_until="domcontentloaded")
    pg.wait_for_function("document.getElementById('player') && document.getElementById('player').dataset.roomReady==='true'",timeout=30000)
    pg.wait_for_function("document.getElementById('bozVideo').readyState>=2",timeout=60000)
    return pg
V="(()=>{const v=document.getElementById('bozVideo');return {t:v.currentTime,paused:v.paused,rate:v.playbackRate,rs:v.readyState}})()"
def st(pg): return pg.evaluate(V)
def wait_until(pg,js,timeout=8.0):
    t0=time.perf_counter()
    while time.perf_counter()-t0<timeout:
        if pg.evaluate(js): return (time.perf_counter()-t0)*1000
        time.sleep(0.02)
    return None
def drift_sample(h,g,seconds,step=0.5):
    out=[]; t_end=time.time()+seconds
    while time.time()<t_end:
        a=st(h); b=st(g)
        if not a["paused"] and not b["paused"]: out.append(round((a["t"]-b["t"])*1000))
        time.sleep(step)
    return out
with sync_playwright() as p:
    b=p.chromium.launch(args=["--no-sandbox"])
    host_ctx=login(b,"tester"); guest_ctx=login(b,"guest")
    host=open_room(host_ctx); guest=open_room(guest_ctx)
    results["roles"]={"host_controller":host.get_attribute("#player","data-controller") if False else host.evaluate("document.getElementById('player').dataset.controller"),
                      "guest_controller":guest.evaluate("document.getElementById('player').dataset.controller")}
    # ---- start from a known paused state (the room may still be playing from a previous run)
    if not st(host)["paused"]:
        host.click("#btnPlay"); wait_until(guest,"document.getElementById('bozVideo').paused",8)
        time.sleep(0.5)
    # ---- play
    host.evaluate("document.getElementById('bozVideo').currentTime=2")
    time.sleep(1.0)
    t0=time.perf_counter(); host.click("#btnPlay")
    lat=wait_until(guest,"!document.getElementById('bozVideo').paused",10)
    results["play_latency_ms"]=round(lat) if lat else None
    time.sleep(0.5)
    results["play_drift_ms_steady"]=drift_sample(host,guest,6.0)
    # ---- pause
    host.click("#btnPlay"); lat=wait_until(guest,"document.getElementById('bozVideo').paused",8)
    results["pause_latency_ms"]=round(lat) if lat else None
    time.sleep(0.4)
    results["pause_position_host_vs_guest_ms"]=round((st(host)["t"]-st(guest)["t"])*1000)
    # ---- seek forward then backward (host seek bar)
    def host_seek(sec):
        host.evaluate("""(s)=>{const el=document.getElementById('seek');el.value=String(s);
          el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));}""",sec)
    for label,target in [("seek_forward_to_60",60),("seek_back_to_20",20)]:
        host_seek(target)
        lat=wait_until(guest,f"Math.abs(document.getElementById('bozVideo').currentTime-{target})<0.5",8)
        results[label+"_latency_ms"]=round(lat) if lat else None
    time.sleep(0.5)
    # ---- resume and measure drift while playing from 20s
    host.click("#btnPlay"); wait_until(guest,"!document.getElementById('bozVideo').paused",8)
    time.sleep(1.0)
    results["playing_drift_ms"]=drift_sample(host,guest,8.0)
    # ---- playback rate change
    host.evaluate("""()=>{const el=document.getElementById('rate');el.value='1.5';el.dispatchEvent(new Event('change',{bubbles:true}));}""")
    lat=wait_until(guest,"Math.abs(document.getElementById('bozVideo').playbackRate-1.5)<0.01",8)
    results["rate_change_latency_ms"]=round(lat) if lat else None
    time.sleep(2.0)
    results["rate_drift_ms_at_1_5x"]=drift_sample(host,guest,5.0)
    host.evaluate("""()=>{const el=document.getElementById('rate');el.value='1';el.dispatchEvent(new Event('change',{bubbles:true}));}""")
    wait_until(guest,"Math.abs(document.getElementById('bozVideo').playbackRate-1)<0.01",8)
    # ---- reconnect: force the guest socket to drop and come back
    t_drop=time.perf_counter()
    guest.evaluate("window.BOZ.getSocket().disconnect()")
    time.sleep(0.6)
    guest.evaluate("window.BOZ.getSocket().connect()")
    rec=wait_until(guest,"window.BOZ.getSocket().connected",15)
    results["reconnect_socket_ms"]=round(rec) if rec else None
    time.sleep(2.5)
    a=st(host); bb=st(guest)
    results["reconnect_drift_after_2_5s_ms"]=round((a["t"]-bb["t"])*1000)
    # ---- late join while playing, with delayed media delivery (buffering)
    late_ctx=b.new_context(viewport={"width":1280,"height":800})
    late_ctx.route("**/media/videos/**", lambda route: (time.sleep(3.0), route.continue_()))
    lp=late_ctx.new_page(); late_ctx.add_cookies(guest_ctx.cookies())
    lp.goto(BASE+"/room/"+ROOM,wait_until="domcontentloaded")
    t_join=time.perf_counter()
    lp.wait_for_function("document.getElementById('player').dataset.roomReady==='true'",timeout=30000)
    started_early=lp.evaluate("!document.getElementById('bozVideo').paused")
    results["late_join_started_before_ready"]=bool(started_early)
    lp.wait_for_function("document.getElementById('bozVideo').readyState>=2",timeout=60000)
    ready_ms=round((time.perf_counter()-t_join)*1000)
    time.sleep(2.5)
    results["late_join_ready_after_ms"]=ready_ms
    results["late_join_drift_ms_after_ready_2_5s"]=round((st(host)["t"]-st(lp)["t"])*1000)
    results["late_join_paused_before_ready"]=bool(started_early)==False
    # ---- measurement counters from the client
    stats={}
    for name,pg in [("host",host),("guest",guest),("late",lp)]:
        s=pg.evaluate("JSON.parse(JSON.stringify(window.BOZ_SYNC))")
        def summ(a):
            if not a: return None
            return {"n":len(a),"median":round(statistics.median(a),1),"p95_abs":round(sorted(abs(x) for x in a)[int(len(a)*0.95)-1 if len(a)>1 else 0],1),"max_abs":round(max(abs(x) for x in a),1)}
        stats[name]={k:v for k,v in s.items() if k not in("driftMs","eventLagMs")}
        stats[name]["drift_ms"]=summ(s["driftMs"]); stats[name]["event_lag_ms"]=summ(s["eventLagMs"])
    results["client_stats"]=stats
    # stale / duplicate checks counted by the client
    b.close()
print(json.dumps(results,indent=1,ensure_ascii=False))
json.dump(results,open("/home/claude/sync_results.json","w"),ensure_ascii=False,indent=1)
