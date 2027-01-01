"""On-device privacy, cross-midnight alerts and quiet-hour recovery. No OS notifications."""

import json
import os
import subprocess

from spoiler_lock.config import PROJECT_ROOT


def test_quiet_windows_use_local_dates_and_grace_period():
    script = r"""
    const a = require('node:assert/strict');
    require('./extension/shelf');
    const P = require('./extension/planner');
    const t = s=>+new Date(s);
    const defaults = P.noticePrefs();
    const p = {...defaults,quiet:true};
    const row = {key:"ss:42",title:"仅供测试",episodes:[],total:0};
    const then = t("2026-12-30T08:00");
    const plan = P.plan({time:"00:10",days:[5],notify:true,lead:30,start:"2027-01-01",end:"2027-01-01"},then);
    const check = (now,prefs=p)=>P.reminders([row],{[row.key]:plan},now,prefs);
    const event = t("2027-01-01T00:10");
    const regular = t("2026-12-31T23:40");
    const morning = t("2027-01-01T07:00");
    a.equal(check(then,defaults).next,regular);
    a.equal(check(then,p).next,morning);
    a.equal(check(morning-1).due.length,0);
    a.equal(check(morning).due[0].at,event);
    a.equal(check(morning).due[0].due,regular);
    a.equal(check(morning).due[0].delivery,morning);
    a.equal(check(morning+3600000).due.length,1);
    a.equal(check(morning+3600001).due.length,0);
    a.equal(check(morning,{...p,since:regular+1}).due.length,0);
    plan.sent = event;
    a.equal(check(morning).due.length,0);
    const lunch = {...p,start:"11:30",end:"13:00"};
    const resume = t("2027-01-01T13:00");
    a.equal(P.notifyAt(resume,lunch),resume);
    a.equal(P.notifyAt(resume-1,lunch),resume);
    a.equal(P.notifyAt(resume-90*60000,lunch),resume);
    a.equal(P.notifyAt(resume-90*60000-1,lunch),resume-90*60000-1);
    for (const bad of [{quiet:1},{hideTitles:"no"},{end:"23:00"},{start:"25:00"},
                       {start:"9:20"},{since:-1},{since:NaN}])
      a.throws(()=>P.noticePrefs({...p,...bad}));
    require('./extension/recovery');
    const raw=WatchRecovery.copy({watchNoticePrefs:p,watchUpdates:{"ss:42":{quietChangeAt:morning,confirmed:[1]}}});
    a.doesNotMatch(raw,/quietChangeAt|watchNoticePrefs/);
    a.deepEqual(JSON.parse(raw).state.watchUpdates["ss:42"].confirmed,[1]);
    if (process.env.TZ==="America/Los_Angeles") {
      a.equal(P.notifyAt(t("2026-03-08T01:59:00-08:00"),{...p,end:"02:30"}),t("2026-03-08T03:00:00-07:00"));
      a.equal(P.notifyAt(t("2026-11-01T01:15:00-08:00"),{...p,end:"01:30"}),t("2026-11-01T01:30:00-08:00"));
    }
    """
    for zone in ("Asia/Shanghai", "America/Los_Angeles", "Europe/London"):
        subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, env={**os.environ, "TZ": zone}, check=True)


def test_early_morning_delivery_combines_changes_and_omits_titles():
    script = r"""
    const a = require("node:assert/strict"), vm = require("node:vm"), fs = require("node:fs");
    require("./extension/shelf"); require("./extension/planner"); require("./extension/updates");
    const start=+new Date("2026-12-31T23:30"), morning=+new Date("2027-01-01T07:00");
    let now = start, notify = true, full = false, systemBlocked = false;
    const times = new Map(), posts = [], tabs = [], errors = [];
    const event = () => {
      const listeners = [];
      return {addListener(fn){listeners.push(fn)},hasListener(fn){return listeners.includes(fn)},
        fire(arg){for (const f of listeners) f(arg)}};
    };
    const work = n => ({key:"ss:"+n,title:"私密作品"+n,total:12,latest:1,active:true,policy:"",
      episodes:[{path:"/bangumi/play/ep"+n,number:1,at:11,peak:11,done:false}]});
    const rows = [8,9,10,11].map(work);
    const plans = Object.fromEntries(rows.slice(0,2).map((r,i)=>[r.key,
      WatchPlanner.plan({time:i ? "02:20" : "00:10",days:[5],lead:30,notify:true},start)]));
    const dates = day=>[{ep:2,sort:2,eid:1,day}];
    const sources = Object.fromEntries(rows.map((r,i)=>[r.key,
      {id:71000+i,title:r.title,checked:"2026-12-29",dates:dates("2027-01-03")}]));
    const prefs = {...WatchPlanner.noticePrefs(),quiet:true,hideTitles:true};
    const data = {watchList:rows,watchPlans:plans,watchSources:sources,watchNoticePrefs:prefs,
      watchUpdates:Object.fromEntries(rows.map(r=>[r.key,{auto:true,alerts:true,next:now}]))};
    const chrome = {
      runtime:{onStartup:event(),getURL:s=>s},tabs:{create:t=>tabs.push(t.url)},
      permissions:{contains:async args=>args.permissions ? notify : true,onAdded:event(),onRemoved:event()},
      alarms:{onAlarm:event(),get:k=>times.get(k),clear:k=>times.delete(k),
        create:(name,{when})=>times.set(name,{name,scheduledTime:when})},
      notifications:{onClicked:event(),create:(id,p)=>{
        if (systemBlocked) throw Error("system blocked");
        posts.push({id,...p});
      }},
      storage:{local:{
        get:d=>structuredClone({...d,...data}),
        set:p=>{ if(full) throw Error("storage full"); Object.assign(data,structuredClone(p)); }
      }}
    };
    let chain = Promise.resolve();
    const scope = vm.createContext({chrome,WatchPlanner,WatchShelf,WatchUpdates,AbortController,
      setTimeout,clearTimeout,console:{warn:(...args)=>errors.push(args.join(" "))},
      navigator:{locks:{request:(id,f)=>{const p=chain.then(f);chain=p.catch(()=>{});return p}}},
      Date:class extends Date { constructor(...args){super(...(args.length ? args : [now]))} static now(){return now} },
      AnimeCatalog:{origin:"https://api.bgm.tv",details:async(s,today)=>({...s,checked:today,dates:dates("2027-01-04")})}
    });
    const read = file=>fs.readFileSync("extension/"+file+".js","utf8");
    vm.runInContext(read("watch_worker"),scope);
    const worker = vm.runInContext(read("updates_worker")+"\nWatchSync",scope);
    const reconcile = async()=>{await chain;await scope.repairWatch();await chain};
    (async()=>{
      await reconcile();
      for (const r of rows) {
        chrome.alarms.onAlarm.fire({name:worker.alarmName});
        await new Promise(resolve=>setImmediate(resolve));
        await chain;
      }
      a.deepEqual(errors,[]);
      a.equal(posts.length,0);
      for (const r of rows) a.equal(data.watchUpdates[r.key].quietChangeAt,start);
      const first = data.watchUpdates[rows[0].key];
      await worker.action({type:"acknowledge",key:rows[0].key,id:71000,last:first.last});
      a.equal(data.watchUpdates[rows[0].key].quietChangeAt,undefined);
      data.watchStatuses = {"ss:11":"hold"};
      now = morning-1;
      await reconcile();
      a.equal(times.get("watch-calendar").scheduledTime,morning);
      a.equal(posts.length,0);
      now++;
      full = true;
      await reconcile();
      a.equal(posts.length,0);
      a.equal(times.get("watch-calendar").scheduledTime,now+300000);
      a.match(errors.pop(),/storage full/);
      a.equal(data.watchPlans["ss:9"].sent,0);
      full = false;
      now += 300000;
      await reconcile();
      a.equal(posts.length,2);
      a.ok(posts.some(p=>p.title.includes("2 部作品排期变动")));
      a.ok(posts.some(p=>p.title.includes("2 场预计更新") && p.message.includes("00:10")));
      // A timestamp can contain a subject number (e.g. 1798787100000 in UTC).
      // Allow only a time/date identifier and check the visible text separately.
      a.deepEqual(posts.map(p=>p.id).sort(),[
        "watch-changes-quiet-"+now,
        "watch-update-"+(+new Date("2026-12-31T23:40"))+"/2027-01-01"
      ]);
      for (const {title,message} of posts) a.doesNotMatch(title+message,/私密作品|7100/);
      for (const p of posts) chrome.notifications.onClicked.fire(p.id);
      a.deepEqual(tabs.sort(),["shelf.html#calendar/2027-01-01","shelf.html#updates"]);
      for (const r of rows) a.equal(data.watchUpdates[r.key].quietChangeAt,undefined);
      await reconcile();
      a.equal(posts.length,2);
      data.watchPlans["ss:9"].sent=0;
      systemBlocked=true;
      await reconcile();
      a.equal(data.watchNoticeFailed,true);
      a.ok(data.watchPlans["ss:9"].sent > 0);
      systemBlocked=false;
      await reconcile();
      a.equal(posts.length,2);
      data.watchUpdates["ss:9"].quietChangeAt = start;
      notify = false;
      await reconcile();
      a.equal(data.watchUpdates["ss:9"].quietChangeAt,undefined);
      a.equal(data.watchPlans["ss:9"].notify,false);
      a.equal(posts.length,2);
      // A regular, daytime change should also hide both the name and subject ID.
      notify=true;
      now = +new Date("2027-01-01T14:00");
      data.watchSources["ss:8"].dates=dates("2027-01-02");
      data.watchUpdates["ss:8"].next=0;
      chrome.alarms.onAlarm.fire({name:worker.alarmName});
      await new Promise(resolve=>setImmediate(resolve));
      await chain;
      a.equal(posts.length,3);
      a.equal(posts[2].id,"watch-changes-private-"+now);
      a.doesNotMatch(posts[2].title+posts[2].message,/私密作品|7100/);
      a.match(posts[2].message,/延期/);
      a.deepEqual(errors,[]);
    })().catch(err=>{console.error(err);process.exitCode=1});
    """
    for zone in ("UTC", "Asia/Shanghai", "America/Los_Angeles", "Europe/London"):
        subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, env={**os.environ, "TZ": zone}, check=True)


def test_local_notification_preferences_preview_cancel_conflicts_and_exports(center):
    expect, worker, open_page = center
    original = {"watchList": [{"title": "私密测试作品", "key": "bgm:312", "total": 12, "active": False,
                                "latest": 0, "policy": "", "episodes": []}]}
    worker.evaluate("s=>chrome.storage.local.set(s)", original)
    before = worker.evaluate("chrome.permissions.getAll()")
    calendar = open_page("shelf.html#calendar")
    second = open_page("shelf.html#updates")
    for page in (calendar, second):
        page.clock.set_fixed_time("2027-01-02T06:00:00Z")
        page.evaluate("""() => {
            window.asked = false;
            chrome.permissions.request = async () => { window.asked = true; return false; };
        }""")
        page.set_viewport_size({"width": 320, "height": 610})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    second.click("#updateReminders")
    second.check("#hideNoticeTitles")
    second.keyboard.press("Escape")
    assert worker.evaluate("chrome.storage.local.get('watchNoticePrefs')") == {}
    second.click("#updateReminders")
    calendar.click("#calendarReminders")
    calendar.check("#quietEnabled")
    calendar.check("#hideNoticeTitles")
    calendar.fill("#quietEnd", "23:00")
    calendar.click("#saveNoticePrefs")
    expect(calendar.locator("#noticeError")).to_contain_text("要不同")
    calendar.fill("#quietEnd", "07:45")
    expect(calendar.locator("#noticeSample")).to_contain_text("次日 07:45")
    expect(calendar.locator("#noticeSample")).not_to_contain_text("私密测试作品")
    for width in (320, 355, 390, 450, 680, 960, 1280):
        calendar.set_viewport_size({"width": width, "height": 600})
        assert calendar.locator("#noticeSettings").evaluate("d=>d.scrollWidth<=d.clientWidth")
    calendar.click("#saveNoticePrefs")
    expect(calendar.locator("#noticePolicy")).to_contain_text("桌面通知隐藏作品名")
    expect(calendar.locator("#noticePolicy")).to_contain_text("次日 07:45")
    second.click("#saveNoticePrefs")
    expect(second.locator("#noticeError")).to_contain_text("另一页")
    second.click("#cancelNoticePrefs")
    second.click("#updateReminders")
    expect(second.locator("#hideNoticeTitles")).to_be_checked()
    expect(second.locator("#quietEnabled")).to_be_checked()
    second.click("#cancelNoticePrefs")
    assert worker.evaluate("chrome.permissions.getAll()") == before
    stored = worker.evaluate("chrome.storage.local.get(null)")
    prefs = stored["watchNoticePrefs"]
    assert prefs["hideTitles"] and prefs["quiet"] and prefs["since"] > 0
    assert "watchPlans" not in stored and stored["watchList"] == original["watchList"]
    calendar.click("#addPlan")
    calendar.fill("#time", "03:00")
    calendar.check("#remind")
    expect(calendar.locator("#planPreview")).to_contain_text("免打扰结束后提醒")
    expect(calendar.locator("#planPreview")).to_contain_text("07:45")
    second.click("#updateReminders")
    second.uncheck("#quietEnabled")
    second.click("#saveNoticePrefs")
    expect(calendar.locator("#planPreview")).to_contain_text("预计提醒")
    expect(calendar.locator("#planPreview")).to_contain_text("03:00")
    calendar.click("#cancelPlan")
    calendar.click('.views a[href="#library"]')
    calendar.once("dialog", lambda d: d.accept())
    with calendar.expect_download() as backup:
        calendar.click("#export")
    payload = json.loads(backup.value.path().read_bytes())
    assert payload["rows"] == original["watchList"]
    assert set(payload) == {"format", "rows"}
    assert not calendar.evaluate("window.asked") and not second.evaluate("window.asked")
    assert worker.evaluate("chrome.permissions.getAll()") == before
