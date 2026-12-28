import json, time, os
from playwright.sync_api import sync_playwright
BASE="http://127.0.0.1:5000"; R={}
def serve_stub(route):
    name=route.request.url.split("/")[-1].split("?")[0]; path=os.path.join("/home/claude/testenv/static/testposters",name)
    route.fulfill(path=path, content_type="image/svg+xml") if os.path.exists(path) else route.fulfill(status=404,body="")
def login(b,w,h):
    ctx=b.new_context(viewport={"width":w,"height":h}); ctx.route("https://anilist-stub.invalid/**", serve_stub); pg=ctx.new_page()
    pg.goto(BASE+"/login",wait_until="domcontentloaded"); pg.fill("input[name=identifier]","tester"); pg.fill("input[name=password]","TestPass!2026")
    pg.locator("form:has(input[name=password]) button[type=submit]").first.click(); pg.wait_for_timeout(900)
    return ctx,pg
def open_panel(pg):
    if pg.evaluate("document.getElementById('subPanel').hidden"):
        pg.click("#subSettingsBtn"); pg.wait_for_timeout(300)
def frame(pg):
    return pg.frame_locator("#animeFrame")
def embed(pg):
    for attempt in range(2):
        for _ in range(120):
            fs=[f for f in pg.frames if "/embed/" in f.url]
            if fs: return fs[0]
            time.sleep(0.1)
        pg.reload(wait_until="domcontentloaded"); pg.wait_for_function("!document.getElementById('animeFrame').hidden",timeout=20000)
    raise RuntimeError("embed frame not found; frames=%s" % [f.url for f in pg.frames])
def sub_text(pg): return pg.evaluate("document.getElementById('subtitleTrack').textContent")
def wait_text(pg, expect, timeout=6, contains=False):
    t0=time.time()
    while time.time()-t0<timeout:
        t=sub_text(pg)
        if (expect in t) if contains else (t==expect): return round(time.time()-t0,2)
        time.sleep(0.1)
    return None
def style(pg,prop):
    return pg.evaluate("getComputedStyle(document.getElementById('subtitleTrack')).%s" % prop)
def embed_time(pg): return round(embed(pg).evaluate("document.getElementById('v').currentTime"),2)
def set_range(pg,cid,val):
    pg.evaluate("""([id,v])=>{const e=document.getElementById(id); e.value=String(v); e.dispatchEvent(new Event('input',{bubbles:true}));}""",[cid,val])
with sync_playwright() as p:
    b=p.chromium.launch(args=["--no-sandbox"])
    ctx,pg=login(b,1440,900)
    pg.goto(BASE+"/anime/1/watch",wait_until="domcontentloaded")
    pg.wait_for_function("!document.getElementById('animeFrame').hidden",timeout=20000)
    embed(pg).wait_for_function("document.getElementById('v').readyState>=2",timeout=20000)
    R["embed_src"]=pg.evaluate("document.getElementById('animeFrame').src")
    open_panel(pg)
    for row in pg.evaluate("fetch('/api/anime/subtitles?anilist_id=1',{credentials:'same-origin'}).then(r=>r.json()).then(j=>j.data.tracks)"):
        pg.evaluate("sid=>fetch('/api/anime/subtitles/'+sid,{method:'DELETE',headers:{'X-CSRFToken':BOZ.csrf()}})", row["id"])
    pg.reload(wait_until="domcontentloaded"); time.sleep(0.8); open_panel(pg)
    # upload two tracks
    pg.set_input_files("#subFileInput","/home/claude/alpha.srt"); pg.wait_for_timeout(500)
    pg.set_input_files("#subFileInput","/home/claude/beta.srt"); pg.wait_for_timeout(500)
    R["track_options"]=pg.evaluate("[...document.querySelectorAll('#subTrackSel option')].map(o=>o.textContent)")
    # select the first uploaded track (Beta is the latest upload -> active)
    pg.select_option("#subTrackSel", index=1)   # Alpha
    # pause at 1.5s, deterministic clock
    embed(pg).evaluate("(()=>{const v=document.getElementById('v'); v.pause(); v.currentTime=1.5;})()")
    time.sleep(0.6)
    R["sync_badge_when_signal"]=pg.evaluate("document.getElementById('syncBadge').textContent")
    R["subtitle_at_1_5_alpha"]=wait_text(pg,"Alpha line one")
    # 1) font size applied immediately, no reload
    embed(pg).evaluate("window.__marker=42")
    t_before=embed_time(pg)
    fs0=style(pg,"fontSize")
    t0=time.time(); set_range(pg,"subSize",40); pg.wait_for_timeout(50)
    R["font_size_before"]=fs0; R["font_size_after"]=style(pg,"fontSize")
    R["font_size_apply_ms"]=round((time.time()-t0)*1000)
    R["embed_not_reloaded_marker"]=embed(pg).evaluate("window.__marker")
    R["embed_time_continuous"]= embed_time(pg)>=t_before
    R["src_unchanged"]=pg.evaluate("document.getElementById('animeFrame').src")==R["embed_src"]
    set_range(pg,"subSize",22)
    # 2) text color / background opacity / padding / opacity / weight
    pg.evaluate("""()=>{const e=document.getElementById('subColor'); e.value='#ffe600'; e.dispatchEvent(new Event('input',{bubbles:true}));}""")
    R["dbg_color_var"]=pg.evaluate("document.getElementById('subtitleOverlay').style.getPropertyValue('--sub-color')")
    R["dbg_subColor_input"]=pg.evaluate("document.getElementById('subColor').value")
    R["text_color_applied"]=style(pg,"color")
    set_range(pg,"subBgOpacity",100); R["bg_alpha_full"]=style(pg,"backgroundColor")
    set_range(pg,"subPad",12); R["padding_top_px"]=style(pg,"paddingTop")
    set_range(pg,"subOpacity",50); R["opacity"]=style(pg,"opacity")
    set_range(pg,"subWeight",800); R["weight"]=style(pg,"fontWeight")
    pg.evaluate("""()=>{const e=document.getElementById('subShadow'); e.checked=false; e.dispatchEvent(new Event('input',{bubbles:true}));}""")
    R["shadow_off_text_shadow"]=style(pg,"textShadow")
    pg.evaluate("""()=>{const e=document.getElementById('subShadow'); e.checked=true; e.dispatchEvent(new Event('input',{bubbles:true}));}""")
    R["shadow_on_has_shadow"]= "rgba(0, 0, 0, 0.75)" in style(pg,"textShadow") or "rgb(0, 0, 0)" in style(pg,"textShadow")
    set_range(pg,"subOutline",2); R["outline_2_text_shadow_len"]=len(style(pg,"textShadow"))
    open_panel(pg); pg.select_option("#subFont","mono"); R["font_family_mono"]=style(pg,"fontFamily")[:40]
    # restore for later checks
    pg.select_option("#subFont","system"); set_range(pg,"subOpacity",100); set_range(pg,"subPad",6); set_range(pg,"subWeight",600); set_range(pg,"subBgOpacity",55); set_range(pg,"subOutline",1)
    pg.evaluate("""()=>{const e=document.getElementById('subColor'); e.value='#ffffff'; e.dispatchEvent(new Event('input',{bubbles:true}));}""")
    # 3) delay: +1 hides cue at t=1.5, -1 shows it at t=1.5 (alpha track)
    set_range(pg,"subDelay",1); time.sleep(0.2); R["delay_plus1_text_at_1_5"]=sub_text(pg)
    set_range(pg,"subDelay",-1); R["delay_minus1_text_at_1_5"]=wait_text(pg,"Alpha line one")
    set_range(pg,"subDelay",0)
    # 4) track switch while paused: Alpha -> Beta, same position, no reload
    pg.select_option("#subTrackSel", index=2)   # Beta
    R["switch_to_beta_text"]=wait_text(pg,"Beta line one")
    R["embed_marker_after_switch"]=embed(pg).evaluate("window.__marker")
    # 5) seek sync: jump to 5.0 paused -> Beta line two
    embed(pg).evaluate("(()=>{const v=document.getElementById('v'); v.currentTime=5.0;})()")
    R["after_seek_5s_text"]=wait_text(pg,"Beta line two",timeout=6)
    # 6) playing: cue timing follows the clock
    embed(pg).evaluate("document.getElementById('v').currentTime=1.0; document.getElementById('v').play()")
    R["playing_at_1s_text"]=wait_text(pg,"Beta line one",timeout=5)
    embed(pg).evaluate("document.getElementById('v').pause()")
    # 7) placement top
    pg.select_option("#subPos","top"); time.sleep(0.2)
    stage=pg.evaluate("document.querySelector('.player-stage').getBoundingClientRect().top")
    sub=pg.evaluate("document.getElementById('subtitleTrack').getBoundingClientRect().top")
    R["top_placement_fraction"]=round((sub-stage)/pg.evaluate("document.querySelector('.player-stage').getBoundingClientRect().height"),2)
    pg.select_option("#subPos","bottom")
    # 8) presets
    open_panel(pg); pg.click(".sub-chip[data-preset=compact]"); R["compact_font_size"]=style(pg,"fontSize"); R["compact_active"]=pg.evaluate("document.querySelector('.sub-chip[data-preset=compact]').classList.contains('is-active')")
    pg.click(".sub-chip[data-preset=contrast]"); R["contrast_text_color"]=style(pg,"color")
    pg.click(".sub-chip[data-preset=large]"); R["large_font_size"]=style(pg,"fontSize")
    # 9) persistence across reload
    set_range(pg,"subSize",33)
    pg.reload(wait_until="domcontentloaded"); pg.wait_for_timeout(800); open_panel(pg)
    R["tracks_after_reload_count"]=pg.evaluate("document.querySelectorAll('#subTrackSel option').length")  # persisted server-side
    pg.wait_for_timeout(300)
    R["persist_size_input"]=pg.evaluate("document.getElementById('subSize').value")
    R["persist_font_size"]=style(pg,"fontSize")
    # 10) episode switch keeps tracks and settings, reloads embed for the new episode
    pg.click("#nextEp"); pg.wait_for_timeout(1500)
    R["after_next_src_changed"]=pg.evaluate("document.getElementById('animeFrame').src")!=R["embed_src"]
    open_panel(pg)
    R["tracks_kept_after_episode_switch"]=pg.evaluate("document.querySelectorAll('#subTrackSel option').length")
    R["persist_font_after_episode_switch"]=style(pg,"fontSize")
    # 11) reset
    open_panel(pg); pg.click("#subReset"); R["reset_font_size"]=style(pg,"fontSize"); R["reset_size_input"]=pg.evaluate("document.getElementById('subSize').value")
    # 12) screenshots: panel open + playing with subtitle, desktop
    pg.screenshot(path="/home/claude/shots/sub_panel_desk.png")
    pg.click("#subSettingsBtn"); pg.wait_for_timeout(200)  # close panel for the playing screenshot
    embed(pg).evaluate("(()=>{const v=document.getElementById('v'); v.currentTime=1.5;})()"); time.sleep(0.6)
    open_panel(pg); pg.select_option("#subTrackSel", index=1); pg.click("#subSettingsBtn"); time.sleep(0.6)
    pg.screenshot(path="/home/claude/shots/watch_desk_subtitle.png")
    # overflow + button states
    R["desk_overflow"]=pg.evaluate("document.documentElement.scrollWidth-innerWidth")
    R["fullscreen_btn_visible"]=pg.evaluate("!document.getElementById('subFsBtn').hidden")
    ctx.close()
    # mobile + tablet
    for w,h,tag in [(768,1024,"tab"),(390,844,"mob"),(360,740,"mob360")]:
        ctx,pg=login(b,w,h)
        pg.goto(BASE+"/anime/1/watch",wait_until="domcontentloaded")
        pg.wait_for_function("!document.getElementById('animeFrame').hidden",timeout=20000)
        pg.wait_for_timeout(1000)
        open_panel(pg); pg.wait_for_timeout(400)
        pg.screenshot(path=f"/home/claude/shots/sub_panel_{tag}.png")
        R[f"overflow_{tag}"]=pg.evaluate("document.documentElement.scrollWidth-innerWidth")
        R[f"dock_buttons_{tag}"]=pg.evaluate("[...document.querySelectorAll('.player-dock .chrome-btn')].every(b=>b.getBoundingClientRect().right<=innerWidth+1)")
        ctx.close()
    b.close()
json.dump(R,open("/home/claude/subtitle_results.json","w"),indent=1,ensure_ascii=False)
print(json.dumps(R,indent=1,ensure_ascii=False))
