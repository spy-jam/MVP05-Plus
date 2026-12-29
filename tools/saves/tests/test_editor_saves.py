"""Every Save Editor change at once, on copies of saves (the saves are left as they are): ratings, positions, info,
name, contract, pitching, details, a lineup, the closer, a trade, a free agent signed and a call-up, then the save's
signature, each change read back, the CSV export, and for a dynasty League News and the comparison with the original.
python tests/test_editor_saves.py <game folder (for its database)> <save folder> [<save folder> ...]
(the save folders hold a data.dat: dynasties and Xbox roster saves; the Royals and Yankees are used)"""
import sys
import shutil, tempfile, os, datetime, csv, struct, editor05 as E, news05 as N, saves05 as S, rosters05 as R
db = N.Database(sys.argv[1])
C,_=S._lib()
def club(n): return next(j for j,x in enumerate(db.franchises) if db.club(x)==n)
KC, NY = club("Royals"), club("Yankees")
def run(src):
    d=tempfile.mkdtemp(); f=os.path.join(d,"S"); shutil.copytree(src, f)
    ed=E.open_save(f); dyn = not ed.rosters
    pit=lambda x: ed.positions(x)[0] in E.PITCHER
    k=ed.find("Mike Sweeney")[0][0]; g=ed.find("Zack Greinke")[0][0]
    r=ed.ratings(k); r["contact_r"]=min(100,r["contact_r"]+5); ed.set_ratings(k,**r)
    ed.set_positions(k,4,13); i=ed.info(k); ed.set_info(k,5,i["bats"],i["throws"],i["height"],i["weight"]+5,i["born"])
    ed.set_name(k,"Michael","Sweeney"); ed.set_contract(k, 9_000_000, 3)
    ns=("AAA","Backup") if ed.status(k)["role"]!="Backup" else ("AAA","Everyday"); ed.set_status(k,*ns)
    np_=(ed.personality(k)+1)%4; ed.set_personality(k,np_); ed.set_deal_feelings(k,1,0,3)
    p=ed.pitches(g); ed.set_pitching(g, 90, p["fastball"]["control"], p["fastball"]["velocity"])
    ed.set_details(k, discipline=90, stance=12)
    L=ed.lineups(KC); o=L["lineups"][0]; o[0],o[1]=o[1],o[0]; ed.set_lineup(KC,0,o)
    rl=dict(L["roles"]); rl["CP"],rl["SU"]=rl["SU"][:1],rl["CP"]+rl["SU"][1:]; ed.set_roles(KC,rl)
    nx=(ed.next_starter(KC)+2)%len(rl["SP"]); ed.set_next_starter(KC,nx)
    b=[x for x in ed.roster(NY) if pit(x) and x!=g][:1]; a=[x for x in ed.roster(KC) if pit(x) and x not in rl["CP"]][:1]
    ed.trade(KC,a,NY,b,db.franchises)
    fa=[x for x in ed.free_agents() if not pit(x)][0]; rel=[x for x in ed.roster(KC) if not pit(x) and x!=k][-1]
    ed.sign(fa, KC, rel, 800_000 if dyn else None, 1 if dyn else None, db.franchises)
    fm=ed.farm(KC, db); up=[x for x in ed.roster(fm[0]) if x and x!=0xFFFFFFFF and not pit(x)][0]; down=[x for x in ed.roster(KC) if not pit(x) and x not in (k,fa)][-1]
    ed.call_up(KC, up, down, db)
    ft=None
    if dyn:  # (a prospect for a big-leaguer, the way Trade Finder makes them; and the finder itself)
        pr=[x for x in ed.roster(fm[0]) if x and x!=0xFFFFFFFF and not pit(x) and x!=down][0]
        bl=[x for x in ed.roster(NY) if not pit(x)][-1]
        ed.trade(KC,[pr],NY,[bl],db.franchises,db=db); ft=(pr,bl)
        mh=[x for x in ed.roster(KC) if x and not pit(x) and x not in (k,fa,up)][0]; mp=[x for x in ed.roster(NY) if x and pit(x) and x!=g][1]
        ed.trade(KC,[mh],NY,[mp],db.franchises,db=db); ft=ft+(mh,mp)
        found=ed.find_trades(KC,NY,want=[x for x in ed.roster(NY) if pit(x)][:1],db=db)
        # a pitcher sent for a hitter by a club with someone on its disabled list: its staff's lists get shorter, and
        # the disabled lists and trading blocks after them stay as they were (less the two traded)
        et=E.open_save(src); dl=N._placed(bytes(et.x))[1]; tb=N._trade_blocks(bytes(et.x)); tails=True
        for c in sorted({v[0] for v in dl.values() if v[0]<30})[:4]:
            o_=(c+3)%30; ps=[x for v in ("MR","LR") for x in et.lineups(c)["roles"][v]]; hs=[x for x in et.roster(o_) if x and et.positions(x)[0] not in E.PITCHER]
            et.trade(c,ps[:1],o_,hs[-1:],db.franchises)
            tb={q:[x for x in v if not (q==c and x==ps[0]) and not (q==o_ and x==hs[-1])] for q,v in tb.items()}
            tails=tails and N._placed(bytes(et.x))[1]==dl and N._trade_blocks(bytes(et.x))==tb
    if dyn:
        hurt=[x for x,row in ed._rows().items() if row<3250 and x and ed.injury(x)]
        if hurt: ed.set_injury_days(hurt[0], 3)
    out=ed.built(); open(os.path.join(f,"data.dat"),"wb").write(out)
    ok_sig = C.verify_xbox(out) if dyn else bool(R.read(out))
    e2=E.open_save(f)
    checks = dict(sig=ok_sig, rating=e2.ratings(k)["contact_r"]==r["contact_r"], pos=e2.positions(k)==(4,13),
        name=e2.name(k)=="Michael Sweeney", contract=e2.contract(k)==(9_000_000,3), status=(e2.status(k)["level"],e2.status(k)["role"])==ns, personality=e2.personality(k)==np_, deal=e2.deal_feelings(k)["points"]==9+0+3, stamina=e2.pitches(g)["stamina"]==90,
        details=e2.details(k)["discipline"]==90 and e2.details(k)["stance"]==12,
        lineup=e2.lineups(KC)["lineups"][0][0][1]==o[0][1] and (e2.lineups(KC)["lineups"][0][0][0]==o[0][0] or o[0][0] not in e2.roster(KC)), closer=e2.lineups(KC)["roles"]["CP"]==rl["CP"], next_starter=e2.next_starter(KC)==nx,
        trade=a[0] in e2.roster(NY) and b[0] in e2.roster(KC), signed=fa in e2.roster(KC) and rel in e2.free_agents(),
        callup=up in e2.roster(KC) and down in e2.roster(fm[0]))
    a_=e2.asking(k); pa_=e2.asking(g)
    checks["asking"]=bool(a_ and pa_) and a_["ask"]>=9_000_000 and a_["least"][0]<=a_["least"][1]<=a_["ask"] and 0<pa_["value"]<=1
    cv=e2.cpu_view(KC,[a[0]],[b[0]])
    checks["cpu_view"]=(set(cv)>={"ok","gain","loss","why","worth"} and all(0<w<2 for w in cv["worth"].values()))
    if ft:
        checks["mixed_trade_tails"]=tails
        okstaff=lambda c: all(e2.positions(x)[0] in E.PITCHER for v in e2.lineups(c)["roles"].values() for x in v) and all(x is None or e2.positions(x)[0] not in E.PITCHER for L in e2.lineups(c)["lineups"] for x,pp in L if pp!="P")
        checks["mixed_trade"]=ft[2] in e2.roster(NY) and ft[3] in e2.roster(KC) and okstaff(KC) and okstaff(NY) and sum(len(v) for v in e2.lineups(NY)["roles"].values())==sum(1 for x in e2.roster(NY) if x and e2.positions(x)[0] in E.PITCHER)
        checks["farm_trade"]=ft[0] in e2.roster(NY) and ft[1] in e2.roster(fm[0]) and bool(found) and all(e2.cpu_view(NY,t["give"],t["want"])["ok"] for t in found[:3])
    if dyn:  # a pitcher who comes for a hitter on the bench gets a role; one let go while on EA's bonus teams is free
        eb=E.open_save(src); L_=eb.lineups(NY); start={x for o_ in L_["lineups"] for x,_ in o_}
        bench=[x for x in eb.roster(NY) if x and not pit(x) and x not in start]; mine=[x for x in eb.roster(KC) if x and pit(x) and x not in eb.lineups(KC)["roles"]["SP"]]
        if bench and mine:
            try:
                eb.trade(KC,mine[:1],NY,bench[:1],db.franchises)
                checks["bench_trade"]=mine[0] in [x for v in eb.lineups(NY)["roles"].values() for x in v]
            except E.EditError: pass
        eb=E.open_save(src); bonus={x for c in N.BONUS_TEAMS for x in eb.roster(c)}
        on=[(c,x) for c in range(30) for x in eb.roster(c) if x in bonus]
        if on:
            c,x=on[0]; eb.sign([y for y in eb.free_agents() if pit(y)==pit(x)][0],c,x,500_000,1,db.franchises)
            eb.file=eb.built(); fb=tempfile.mkdtemp(); shutil.copytree(src,fb,dirs_exist_ok=True); open(os.path.join(fb,"data.dat"),"wb").write(eb.file)
            fa_=E.open_save(fb).free_agents(); checks["bonus_free"]=x in fa_ and not N.LEGENDS & set(fa_)
    if e2.owner:
        ob=e2.owner_books(); checks["owner_books"]=ob["bank"]>0 and ob["revenue"]["Media & Sponsorship"][1]>0
    p_=os.path.join(d,"r.csv"); e2.export_csv(p_); checks["csv"]=len(open(p_).readlines())>3000
    if dyn:
        s=N.read_save(out); s["ledger"]={}; news=N.build(s, db); checks["news"]=bool(news["stories"])
        res=E.compare(src, f, club=lambda i: db.club(db.franchises[i])); checks["compare"]=any(n=="Michael Sweeney" and any(c.startswith("status") for c in ch) for n,ch in res)
        checks["playing_time"]=e2.playing_time(g) is not None
    if not e2.rosters:  # a created player: a free agent with the name, position and level given, no history
        import datetime as _dt
        e3 = E.Editor(src)
        worst = e3.worst_free_agent(False)
        ck = e3.create_player("Test", "Creation", 7, 1, 0, _dt.date(e3._year() - 23, 4, 1), "Good", 9, db=db)
        out3 = e3.built()
        p3 = os.path.join(d, "c"); shutil.copytree(src, p3, dirs_exist_ok=True)
        open(os.path.join(p3, [n for n in os.listdir(p3) if n.lower().endswith(".dat")][0]), "wb").write(out3)
        e4 = E.Editor(p3)
        checks["create"] = (e4.name(ck) == "Test Creation" and e4.positions(ck)[0] == 7 and ck in e4.free_agents()
                            and e4.contract(ck) is None and e4.ratings(ck)["contact_r"] == 70
                            and not e4.save["history"].get(ck) and ck == worst)
    print(src.split("/")[-1], "all ok" if all(checks.values()) else {k_:v for k_,v in checks.items() if not v})
for src in sys.argv[2:]:
    run(src)
