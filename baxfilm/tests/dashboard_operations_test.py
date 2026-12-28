import json, sqlite3, time
from playwright.sync_api import sync_playwright
BASE="http://127.0.0.1:5000"; DB="/home/claude/testenv/database/test.db"; R={}
def q(sql,args=()):
    c=sqlite3.connect(DB); r=c.execute(sql,args).fetchall(); c.commit(); c.close(); return r
def uid(n): return q("select id from users where username=?",(n,))[0][0]
def login(b,user,pw="TestPass!2026"):
    ctx=b.new_context(viewport={"width":1440,"height":900}); pg=ctx.new_page()
    pg.on("dialog", lambda d: d.accept())
    pg.goto(BASE+"/login",wait_until="domcontentloaded"); pg.fill("input[name=identifier]",user); pg.fill("input[name=password]",pw)
    pg.locator("form:has(input[name=password]) button[type=submit]").first.click(); pg.wait_for_timeout(900)
    return ctx,pg
with sync_playwright() as p:
    b=p.chromium.launch(args=["--no-sandbox"])
    ctx,pg=login(b,"tester"); me=uid("tester")
    # ---- profile editing ----
    pg.goto(BASE+"/profile",wait_until="domcontentloaded")
    pg.fill("input[name=display_name]","Tester Display")
    pg.fill("textarea[name=bio]","Dashboard functional test bio")
    pg.locator("form:has(input[name=display_name]) button[type=submit]").first.click(); pg.wait_for_load_state("domcontentloaded"); time.sleep(0.5)
    row=q("select display_name,bio from users where id=?",(me,))[0]
    R["profile_db"]=list(row); R["profile_flash_shown"]= "Tester Display" in pg.content()
    # ---- account settings: email + language, then revert ----
    pg.goto(BASE+"/settings",wait_until="domcontentloaded")
    pg.fill("input[name='acc-email']","tester.new@test.local")
    pg.select_option("select[name='acc-language']","en")
    pg.locator("form:has(input[name='acc-email']) button[type=submit]").first.click(); pg.wait_for_load_state("domcontentloaded"); time.sleep(0.5)
    row=q("select email,language from users where id=?",(me,))[0]
    R["settings_account_db"]=list(row)
    pg.goto(BASE+"/settings",wait_until="domcontentloaded")
    pg.fill("input[name='acc-email']","tester@test.local")
    pg.select_option("select[name='acc-language']","fa")
    pg.locator("form:has(input[name='acc-email']) button[type=submit]").first.click(); pg.wait_for_load_state("domcontentloaded"); time.sleep(0.4)
    R["settings_account_restored"]=list(q("select email,language from users where id=?",(me,))[0])
    # ---- password change: new password works, then restore ----
    before=q("select password_hash from users where id=?",(me,))[0][0]
    pg.goto(BASE+"/settings",wait_until="domcontentloaded")
    pg.fill("input[name='pwd-current_password']","TestPass!2026")
    pg.fill("input[name='pwd-new_password']","NewPass!2026x")
    pg.fill("input[name='pwd-confirm_password']","NewPass!2026x")
    pg.locator("form:has(input[name='pwd-current_password']) button[type=submit]").first.click(); pg.wait_for_load_state("domcontentloaded"); time.sleep(0.5)
    after=q("select password_hash from users where id=?",(me,))[0][0]
    R["password_hash_changed"]= before!=after
    ctx2,pg2=login(b,"tester","NewPass!2026x"); R["login_with_new_password"]= "/login" not in pg2.url; ctx2.close()
    pg.goto(BASE+"/settings",wait_until="domcontentloaded")
    pg.fill("input[name='pwd-current_password']","NewPass!2026x")
    pg.fill("input[name='pwd-new_password']","TestPass!2026")
    pg.fill("input[name='pwd-confirm_password']","TestPass!2026")
    pg.locator("form:has(input[name='pwd-current_password']) button[type=submit]").first.click(); pg.wait_for_load_state("domcontentloaded"); time.sleep(0.4)
    ctx3,pg3=login(b,"tester"); R["password_restored_login_ok"]= "/login" not in pg3.url; ctx3.close()
    # ---- notifications: create 2 unread, mark all read, then delete all ----
    c=sqlite3.connect(DB)
    c.execute("insert into notifications (user_id,title,body,kind,is_read,created_at) values (?,?,?,?,0,datetime('now'))",(me,"Functional test A","body a","info"))
    c.execute("insert into notifications (user_id,title,body,kind,is_read,created_at) values (?,?,?,?,0,datetime('now'))",(me,"Functional test B","body b","success"))
    c.commit(); c.close()
    pg.goto(BASE+"/notifications",wait_until="domcontentloaded"); time.sleep(0.3)
    R["unread_before_mark"]=q("select count(*) from notifications where user_id=? and is_read=0",(me,))[0][0]
    pg.locator(".dash-main form[action$='/notifications/read'] button").first.click(); pg.wait_for_load_state("domcontentloaded"); time.sleep(0.4)
    R["unread_after_mark"]=q("select count(*) from notifications where user_id=? and is_read=0",(me,))[0][0]
    pg.goto(BASE+"/notifications",wait_until="domcontentloaded"); time.sleep(0.3)
    pg.locator(".dash-main form[action$='/notifications/delete'] button").first.click(); pg.wait_for_load_state("domcontentloaded"); time.sleep(0.4)
    R["notifications_after_delete"]=q("select count(*) from notifications where user_id=?",(me,))[0][0]
    # ---- history: create 2 entries, clear all ----
    c=sqlite3.connect(DB)
    c.execute("insert into watch_history (user_id,title,room_code,watched_at) values (?,?,?,datetime('now'))",(me,"History test one",None))
    c.execute("insert into watch_history (user_id,title,room_code,watched_at) values (?,?,?,datetime('now'))",(me,"History test two",None))
    c.commit(); c.close()
    pg.goto(BASE+"/history",wait_until="domcontentloaded"); time.sleep(0.3)
    R["history_rows_before_clear"]=q("select count(*) from watch_history where user_id=?",(me,))[0][0]
    pg.locator(".dash-main form[action$='/history/clear'] button").first.click(); pg.wait_for_load_state("domcontentloaded"); time.sleep(0.4)
    R["history_rows_after_clear"]=q("select count(*) from watch_history where user_id=?",(me,))[0][0]
    # ---- rooms: edit SYNC01 name (owner), restore; toggle and delete a throwaway copy ----
    pg.goto(BASE+"/dashboard/rooms/SYNC01/edit",wait_until="domcontentloaded")
    pg.fill("input[name=name]","Sync test room (edited)")
    pg.locator("form:has(input[name=name]) button[type=submit]").first.click(); pg.wait_for_load_state("domcontentloaded"); time.sleep(0.5)
    R["room_name_after_edit"]=q("select name from watch_rooms where code='SYNC01'")[0][0]
    pg.goto(BASE+"/dashboard/rooms/SYNC01/edit",wait_until="domcontentloaded")
    pg.fill("input[name=name]","Sync test room")
    pg.locator("form:has(input[name=name]) button[type=submit]").first.click(); pg.wait_for_load_state("domcontentloaded"); time.sleep(0.4)
    R["room_name_restored"]=q("select name from watch_rooms where code='SYNC01'")[0][0]
    import secrets
    c=sqlite3.connect(DB)
    cols=[r[1] for r in c.execute("pragma table_info(watch_rooms)").fetchall() if r[1]!="id"]
    exprs=[];params=[]
    for col in cols:
        if col=="code": exprs.append("?"); params.append("DSH001")
        elif col=="owner_id": exprs.append("?"); params.append(me)
        elif col=="invite_token": exprs.append("?"); params.append(secrets.token_urlsafe(16))
        elif col=="name": exprs.append("?"); params.append("Dashboard throwaway")
        elif col=="status": exprs.append("?"); params.append("open")
        else: exprs.append(col)
    c.execute("insert into watch_rooms (%s) select %s from watch_rooms where code='SYNC01'"%(",".join(cols),",".join(exprs)),params); c.commit(); c.close()
    pg.goto(BASE+"/dashboard/rooms",wait_until="domcontentloaded"); time.sleep(0.3)
    pg.locator("form[action$='/dashboard/rooms/DSH001/toggle'] button").first.click(); pg.wait_for_load_state("domcontentloaded"); time.sleep(0.4)
    R["room_status_after_toggle"]=q("select status from watch_rooms where code='DSH001'")[0][0]
    pg.goto(BASE+"/dashboard/rooms",wait_until="domcontentloaded"); time.sleep(0.3)
    pg.locator("form[action$='/dashboard/rooms/DSH001/delete'] button").first.click(); pg.wait_for_load_state("domcontentloaded"); time.sleep(0.4)
    R["room_deleted"]=len(q("select id from watch_rooms where code='DSH001'"))==0
    # the owner-only edit route must refuse a room the user does not own
    ctx4,pg4=login(b,"guest"); r=pg4.goto(BASE+"/dashboard/rooms/SYNC01/edit",wait_until="domcontentloaded")
    R["non_owner_edit_status"]=r.status if r else None; R["non_owner_name_unchanged"]=q("select name from watch_rooms where code='SYNC01'")[0][0]=="Sync test room"; ctx4.close()
    ctx.close(); b.close()
json.dump(R,open("/home/claude/dashboard_ops_results.json","w"),indent=1,ensure_ascii=False)
print(json.dumps(R,indent=1,ensure_ascii=False))
