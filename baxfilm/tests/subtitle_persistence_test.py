import json, time, os
from playwright.sync_api import sync_playwright
BASE="http://127.0.0.1:5000"; R={}
def serve_stub(route):
    name=route.request.url.split("/")[-1].split("?")[0]; path=os.path.join("/home/claude/testenv/static/testposters",name)
    route.fulfill(path=path, content_type="image/svg+xml") if os.path.exists(path) else route.fulfill(status=404,body="")
def login(b,user,w=1440,h=900):
    ctx=b.new_context(viewport={"width":w,"height":h}); ctx.route("https://anilist-stub.invalid/**", serve_stub); pg=ctx.new_page()
    pg.goto(BASE+"/login",wait_until="domcontentloaded"); pg.fill("input[name=identifier]",user); pg.fill("input[name=password]","TestPass!2026")
    pg.locator("form:has(input[name=password]) button[type=submit]").first.click(); pg.wait_for_timeout(900)
    return ctx,pg
def open_watch(pg):
    pg.goto(BASE+"/anime/1/watch",wait_until="domcontentloaded")
    pg.wait_for_function("!document.getElementById('animeFrame').hidden",timeout=20000)
    for _ in range(200):
        if any("/embed/" in f.url for f in pg.frames): break
        time.sleep(0.1)
    time.sleep(0.8)
def open_panel(pg):
    if pg.evaluate("document.getElementById('subPanel').hidden"): pg.click("#subSettingsBtn"); time.sleep(0.3)
def options(pg): return pg.evaluate("[...document.querySelectorAll('#subTrackSel option')].map(o=>o.textContent)")
def api(pg,path,method="GET",body=None,form=None):
    return pg.evaluate("""async ([path,method])=>{const r=await fetch(path,{method,credentials:'same-origin'}); return {status:r.status, body: await r.json().catch(()=>null)};}""",[path,method])
def status_text(pg): return pg.evaluate("document.getElementById('subtitleStatus').textContent")
def sub_text(pg): return pg.evaluate("document.getElementById('subtitleTrack').textContent")
def wait_text(pg,expect,timeout=6):
    t0=time.time()
    while time.time()-t0<timeout:
        if sub_text(pg)==expect: return True
        time.sleep(0.1)
    return False
with sync_playwright() as p:
    b=p.chromium.launch(args=["--no-sandbox"])
    ctx,pg=login(b,"tester")
    pg.on("dialog", lambda d: d.accept())
    open_watch(pg); open_panel(pg)
    # start clean: remove any tracks left by a previous run
    for row in api(pg,"/api/anime/subtitles?anilist_id=1")["body"]["data"]["tracks"]:
        pg.evaluate("sid=>fetch('/api/anime/subtitles/'+sid,{method:'DELETE',headers:{'X-CSRFToken':BOZ.csrf()}})", row["id"])
    pg.reload(wait_until="domcontentloaded"); time.sleep(0.8); open_panel(pg)
    # 1) upload persists server-side
    pg.set_input_files("#subFileInput","/home/claude/alpha.srt"); time.sleep(1.2)
    R["upload_option_present"]="alpha" in options(pg)
    rows=api(pg,"/api/anime/subtitles?anilist_id=1")["body"]["data"]["tracks"]
    R["server_rows_after_upload"]=len(rows)
    sid=rows[-1]["id"]
    # 2) reload: track still listed (not session memory)
    open_watch(pg); open_panel(pg); time.sleep(0.5)
    R["listed_after_reload"]="alpha" in options(pg)
    # 3) select server track and check cue timing with the clock
    embed=[f for f in pg.frames if "/embed/" in f.url][0]
    embed.evaluate("(()=>{const v=document.getElementById('v'); v.pause(); v.currentTime=1.5;})()"); time.sleep(0.6)
    pg.select_option("#subTrackSel", label="alpha"); R["alpha_text_at_1_5"]=wait_text(pg,"Alpha line one")
    # 4) replace keeps the same row id and changes label + content
    pg.set_input_files("#subReplaceInput","/home/claude/beta.srt"); time.sleep(1.2)
    rows2=api(pg,"/api/anime/subtitles?anilist_id=1")["body"]["data"]["tracks"]
    R["replace_same_id"]= any(r["id"]==sid for r in rows2); R["replace_label"]=[r["label"] for r in rows2]
    R["beta_text_after_replace"]=wait_text(pg,"Beta line one")
    # 5) invalid content rejected, count unchanged
    open(  "/home/claude/bad.srt","w").write("hello world, this is not a subtitle file at all")
    before=len(rows2)
    pg.set_input_files("#subFileInput","/home/claude/bad.srt"); time.sleep(1.0)
    R["invalid_rejected_count_unchanged"]= len(api(pg,"/api/anime/subtitles?anilist_id=1")["body"]["data"]["tracks"])==before
    R["invalid_status"]=status_text(pg)
    # 6) too large is rejected client-side
    pg.set_input_files("#subFileInput","/home/claude/big.srt"); time.sleep(0.8)
    R["too_large_status"]=status_text(pg)
    # 7) unsafe filename is sanitized to a basename label; stored under a generated name
    pg.set_input_files("#subFileInput",files=[{"name":"../../escape.srt","mimeType":"text/plain","buffer":open("/home/claude/alpha.srt","rb").read()}]); time.sleep(1.2)
    rows3=api(pg,"/api/anime/subtitles?anilist_id=1")["body"]["data"]["tracks"]
    R["unsafe_name_label"]=[r["label"] for r in rows3][-1] if rows3 else None
    R["unsafe_name_no_traversal_label"]= all(".." not in r["label"] and "/" not in r["label"] for r in rows3)
    # 8) ownership: guest cannot read or delete tester's track
    gctx,gpg=login(b,"guest")
    gpg.goto(BASE+"/login",wait_until="domcontentloaded")
    last_sid=rows3[-1]["id"]
    R["guest_content_status"]=gpg.evaluate("sid=>fetch('/api/anime/subtitles/'+sid+'/content',{credentials:'same-origin'}).then(r=>r.status)", last_sid)
    R["guest_delete_status"]=gpg.evaluate("sid=>fetch('/api/anime/subtitles/'+sid,{method:'DELETE',credentials:'same-origin',headers:{'X-CSRFToken':BOZ.csrf()}}).then(r=>r.status)", last_sid)
    R["owner_still_has_track"]= any(r["id"]==last_sid for r in api(pg,"/api/anime/subtitles?anilist_id=1")["body"]["data"]["tracks"])
    gctx.close()
    # 9) preferences: change size, then a brand-new session (empty localStorage) must see it
    open_panel(pg); pg.evaluate("""()=>{const e=document.getElementById('subSize'); e.value='33'; e.dispatchEvent(new Event('input',{bubbles:true}));}""")
    time.sleep(1.2)
    R["server_prefs_size"]=api(pg,"/api/anime/subtitle-prefs")["body"]["data"].get("size")
    ctx2,pg2=login(b,"tester")
    open_watch(pg2); open_panel(pg2); time.sleep(0.8)
    R["new_session_size_input"]=pg2.evaluate("document.getElementById('subSize').value")
    R["new_session_font"]=pg2.evaluate("getComputedStyle(document.getElementById('subtitleTrack')).fontSize")
    # 10) preference survives episode switch
    pg2.click("#nextEp"); time.sleep(1.5); open_panel(pg2)
    R["after_episode_switch_size_input"]=pg2.evaluate("document.getElementById('subSize').value")
    ctx2.close()
    # 11) delete the selected track, then it is gone after reload
    open_panel(pg)
    pg.select_option("#subTrackSel", label="beta") if "beta" in options(pg) else None
    before_del=len(api(pg,"/api/anime/subtitles?anilist_id=1")["body"]["data"]["tracks"])
    pg.click("#subDeleteBtn"); time.sleep(1.0)
    R["deleted_count_drop"]= before_del - len(api(pg,"/api/anime/subtitles?anilist_id=1")["body"]["data"]["tracks"])
    open_watch(pg); open_panel(pg); time.sleep(0.5)
    R["track_list_after_delete_reload"]=options(pg)
    # restore size default so later suites are unaffected
    pg.evaluate("fetch('/api/anime/subtitle-prefs',{method:'POST',headers:{'Content-Type':'application/json','X-CSRFToken':BOZ.csrf()},body:JSON.stringify({size:22})})")
    ctx.close(); b.close()
json.dump(R,open("/home/claude/persistence_results.json","w"),indent=1,ensure_ascii=False)
print(json.dumps(R,indent=1,ensure_ascii=False))
