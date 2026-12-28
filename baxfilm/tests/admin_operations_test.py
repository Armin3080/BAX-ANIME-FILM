import json, sqlite3, time
from playwright.sync_api import sync_playwright
BASE="http://127.0.0.1:5000"; DB="/home/claude/testenv/database/test.db"; R={}
def q(sql,args=()):
    c=sqlite3.connect(DB); r=c.execute(sql,args).fetchall(); c.close(); return r
def uid(name): return q("select id from users where username=?",(name,))[0][0]
def login(b,user,pw="TestPass!2026"):
    ctx=b.new_context(viewport={"width":1440,"height":900}); pg=ctx.new_page()
    pg.on("dialog", lambda d: d.accept())   # data-confirm uses window.confirm: accept every admin confirmation
    pg.goto(BASE+"/login",wait_until="domcontentloaded"); pg.fill("input[name=identifier]",user); pg.fill("input[name=password]",pw)
    pg.locator("form:has(input[name=password]) button[type=submit]").first.click(); pg.wait_for_timeout(900)
    return ctx,pg
with sync_playwright() as p:
    b=p.chromium.launch(args=["--no-sandbox"])
    ctx,adm=login(b,"tadmin")
    g=uid("guest")
    R["guest_initial_banned"]=bool(q("select is_banned from users where id=?",(g,))[0][0])
    adm.goto(BASE+"/admin/users",wait_until="domcontentloaded"); time.sleep(0.5)
    adm.locator(f"form[action$='/admin/users/{g}/ban'] button").first.click(); adm.wait_for_load_state("domcontentloaded"); time.sleep(0.5)
    R["ban_db_after_click"]=bool(q("select is_banned from users where id=?",(g,))[0][0])
    gctx,gpg=login(b,"guest")
    R["banned_guest_login_blocked"]= "/login" in gpg.url or gpg.evaluate("!!document.querySelector('.flash-error, .flash.error, .alert-error')") or "اشتباه" in gpg.content()
    gctx.close()
    adm.goto(BASE+"/admin/users",wait_until="domcontentloaded"); time.sleep(0.3)
    adm.locator(f"form[action$='/admin/users/{g}/ban'] button").first.click(); adm.wait_for_load_state("domcontentloaded"); time.sleep(0.5)
    R["unban_db_after_click"]=bool(q("select is_banned from users where id=?",(g,))[0][0])
    gctx,gpg=login(b,"guest"); R["unbanned_guest_can_login"]= "/login" not in gpg.url; gctx.close()
    # role change
    R["guest_role_before"]=q("select role from users where id=?",(g,))[0][0]
    adm.goto(BASE+"/admin/users",wait_until="domcontentloaded"); time.sleep(0.3)
    adm.locator(f"form[action$='/admin/users/{g}/role'] button").first.click(); adm.wait_for_load_state("domcontentloaded"); time.sleep(0.5)
    R["guest_role_after_promote"]=q("select role from users where id=?",(g,))[0][0]
    adm.goto(BASE+"/admin/users",wait_until="domcontentloaded"); time.sleep(0.3)
    adm.locator(f"form[action$='/admin/users/{g}/role'] button").first.click(); adm.wait_for_load_state("domcontentloaded"); time.sleep(0.5)
    R["guest_role_after_demote"]=q("select role from users where id=?",(g,))[0][0]
    # self-modification is refused
    me=uid("tadmin")
    R["admin_self_role_before"]=q("select role from users where id=?",(me,))[0][0]
    adm.goto(BASE+"/admin/users",wait_until="domcontentloaded"); time.sleep(0.3)
    forms=adm.locator(f"form[action$='/admin/users/{me}/role']")
    if forms.count(): forms.first.locator("button").first.click(); adm.wait_for_load_state("domcontentloaded"); time.sleep(0.4)
    R["admin_self_role_after"]=q("select role from users where id=?",(me,))[0][0]
    R["self_ban_form_present"]=adm.locator(f"form[action$='/admin/users/{me}/ban']").count()>0
    # non-admin cannot reach admin pages
    tctx,tpg=login(b,"tester")
    r=tpg.goto(BASE+"/admin/users",wait_until="domcontentloaded")
    R["non_admin_admin_page_status"]=r.status if r else None; R["non_admin_landed_on"]=tpg.url.replace(BASE,"")[:40]
    tctx.close()
    # room management: create a throwaway room, close it, then delete it
    import secrets
    c=sqlite3.connect(DB)
    cols=[r[1] for r in c.execute("pragma table_info(watch_rooms)").fetchall() if r[1]!="id"]
    sel=[("?" if col=="code" else "?" if col=="owner_id" else "?" if col=="invite_token" else "?" if col=="name" else "'open'" if col=="status" else col) for col in cols]
    vals=["OPS001", me, secrets.token_urlsafe(16), "Ops test room"]
    params=[]
    exprs=[]
    for col in cols:
        if col=="code": exprs.append("?"); params.append("OPS001")
        elif col=="owner_id": exprs.append("?"); params.append(me)
        elif col=="invite_token": exprs.append("?"); params.append(secrets.token_urlsafe(16))
        elif col=="name": exprs.append("?"); params.append("Ops test room")
        elif col=="status": exprs.append("?"); params.append("open")
        else: exprs.append(col)
    c.execute("insert into watch_rooms (%s) select %s from watch_rooms where code='SYNC01'" % (",".join(cols), ",".join(exprs)), params)
    c.commit(); rid=c.execute("select id from watch_rooms where code='OPS001'").fetchone()[0]; c.close()
    adm.goto(BASE+"/admin/rooms",wait_until="domcontentloaded"); time.sleep(0.3)
    R["room_row_present"]=adm.locator(f"form[action$='/admin/rooms/{rid}/close']").count()>0
    adm.locator(f"form[action$='/admin/rooms/{rid}/close']").first.locator("button").first.click(); adm.wait_for_load_state("domcontentloaded"); time.sleep(0.5)
    R["room_status_after_close"]=q("select status from watch_rooms where id=?",(rid,))[0][0]
    adm.goto(BASE+"/admin/rooms",wait_until="domcontentloaded"); time.sleep(0.3)
    adm.locator(f"form[action$='/admin/rooms/{rid}/delete']").first.locator("button").first.click(); adm.wait_for_load_state("domcontentloaded"); time.sleep(0.5)
    R["room_deleted_in_db"]= len(q("select id from watch_rooms where id=?",(rid,)))==0
    ctx.close(); b.close()
json.dump(R,open("/home/claude/admin_ops_results.json","w"),indent=1,ensure_ascii=False)
print(json.dumps(R,indent=1,ensure_ascii=False))
