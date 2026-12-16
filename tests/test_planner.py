"""Weekly local schedules, optional reminders and opt-in time metering."""

import subprocess

import pytest

from spoiler_lock.config import PROJECT_ROOT


def test_local_week_and_activity():
    script = r"""
    const assert = require('node:assert/strict');
    const S = require('./extension/shelf.js');
    require('./extension/planner.js');
    const P = WatchPlanner;
    const now = new Date(2026,11,27,23,40); // Sunday
    const monday = new Date(2026,11,28,0,10);
    const row = {key:'title:a',total:1,episodes:[{done:false}]};
    const setup = {days:[1,4],time:'00:10',lead:30,notify:true};
    const p = P.plan(setup,+now-1000);
    const plans = {[row.key]:p};
    const check = time => P.reminders([row],plans,+time);
    assert.equal(check(+now-1).next,+now);
    assert.equal(check(now).due[0].at,+monday);
    assert.equal(check(+now+3600001).due.length,0);
    p.sent = +monday;
    assert.equal(check(now).due.length,0);
    assert.equal(check(now).next,+new Date(2026,11,30,23,40));
    assert.equal(P.dateKey(P.day(now,5)),'2027-01-01');
    assert.equal(P.events([row],plans,now,7).length,2);
    row.episodes[0].done = true;
    assert.equal(check(now).next,Infinity);
    for (const invalid of [{days:[]},{days:[1,1]},{days:[7]},{days:[1.5]},
      {notify:'true'},{lead:60},{time:'24:00'},{time:'12:60'}]) {
      assert.throws(()=>P.plan({...setup,...invalid},0));
    }
    const activity = Object.fromEntries([0,-6,-7,-29,-30].map(n=>
      [P.dateKey(P.day(now,n)),{[row.key]:1000}]));
    const recent = P.recent(activity,now);
    assert.equal(Object.keys(recent).length,4);
    assert.deepEqual(P.recent(activity,now,row.key),{});
    assert.equal(P.summary([row],recent,now,7).total,2000);
    assert.equal(P.summary([row],recent,now,30).active,4);
    const tick = (at,now=1000,rate=2) => S.elapsed({now:0,at:50,rate:2},{at,now,rate});
    assert.equal(tick(52),1000);
    assert.equal(tick(51),500);
    for (const t of [tick(50),tick(1),tick(500),tick(70,10000),tick(52,1000,1)]) assert.equal(t,0);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_worker_reminders_without_system_notifications():
    script = r"""
    const assert = require('node:assert/strict');
    const vm = require('node:vm'), fs = require('node:fs');
    const now = new Date(2026,11,27,23,40).getTime();
    const event = () => ({addListener(cb){this.run = cb},hasListener(cb){return this.run === cb}});
    const posted = [], tabs = [];
    let alarm, permitted = true;
    const watchList = ['one','two'].map(title=>({title,key:'title:'+title,total:1,episodes:[{done:false}]}));
    const watchPlans = Object.fromEntries(watchList.map(r=>[r.key,
      {days:[1],time:'00:10',lead:30,notify:true,sent:0,since:now-60000}]));
    const state = {watchList,watchPlans};
    const chrome = {
      permissions:{contains:async()=>permitted,onRemoved:event(),onAdded:event()},
      runtime:{onStartup:event(),getURL:s=>s},tabs:{create:t=>tabs.push(t.url)},
      alarms:{get:()=>alarm,create:(name,{when})=>alarm={name,scheduledTime:when},
          clear:()=>alarm=null,onAlarm:event()},
      notifications:{onClicked:event(),create:(id,payload)=>posted.push({id,payload})},
      storage:{local:{get:defaults=>structuredClone({...defaults,...state}),set:patch=>Object.assign(state,patch)}}
    };
    let queue = Promise.resolve();
    const scope = vm.createContext({chrome,console,navigator:{locks:{request:(id,fn)=>queue=queue.then(fn)}}});
    vm.runInContext('Date.now = () => '+now,scope);
    const boot = async () => {
      for (const name of ['shelf','planner','watch_worker'])
        vm.runInContext('(function(){'+fs.readFileSync('extension/'+name+'.js','utf8')+'})()',scope);
      await queue;
    };
    (async()=>{
      await boot();
      assert.equal(posted.length,1);
      assert.match(posted[0].payload.message,/one.*two/);
      assert.equal(alarm.scheduledTime,+new Date(2026,11,28));
      chrome.notifications.onClicked.run(posted[0].id);
      assert.deepEqual(tabs,['shelf.html#calendar']);
      alarm = null;
      await boot();
      assert.ok(alarm);
      chrome.alarms.onAlarm.run(alarm);
      await queue;
      assert.equal(posted.length,1);
      permitted = false;
      chrome.permissions.onRemoved.run({permissions:['notifications']});
      await queue;
      assert.equal(state.watchPlans['title:one'].notify,false);
      assert.equal(alarm,null);
    })().catch(e=>{console.error(e);process.exitCode=1});
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_calendar_and_player_time(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    folder = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={folder}", f"--load-extension={folder}"],
    ) as ctx:
        ctx.set_default_timeout(7500)
        errors = []
        ctx.on("page", lambda p: p.on("pageerror", lambda error: errors.append(str(error))))
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        base = worker.url.rsplit("/", 1)[0]
        worker.evaluate("""chrome.storage.local.set({watchList:[{
          key:"title:孤岛邮局",title:"孤岛邮局",total:12,active:true,policy:"",latest:3,
          episodes:[{path:"/video/BV123",number:3,at:40,peak:80,done:false}]}]})""")
        center = ctx.new_page()
        center.on("dialog", lambda d: d.accept())
        center.set_viewport_size({"width": 360, "height": 720})
        center.goto(base + "/shelf.html#calendar")
        center.click("#addPlan")
        center.fill("#time", "19:25")
        center.check("#remind")
        center.select_option("#lead", "10")
        center.evaluate("chrome.permissions.request = async () => false")
        center.click("#savePlan")
        pw.expect(center.locator("#notice")).to_contain_text("未取得通知权限")
        pw.expect(center.locator(".slot")).to_contain_text("19:25")
        center.click("#next")
        center.click("#days .scheduled")
        pw.expect(center.locator("#agendaTitle")).to_contain_text("当日排期")
        center.click("#today")
        center.click(".slot button")
        center.fill("#time", "20:20")
        center.click("#savePlan")
        pw.expect(center.locator(".slot")).to_contain_text("20:20")
        assert center.evaluate("document.documentElement.scrollWidth <= innerWidth")
        popup = ctx.new_page()
        popup.goto(base + "/popup.html")
        pw.expect(popup.locator("#nextPlan")).to_contain_text("20:20")
        center.click('a[href="#stats"]')
        pw.expect(center.locator("#meter")).not_to_be_checked()
        center.check("#meter")
        pw.expect(center.locator("#notice")).to_contain_text("已开始记录")
        page = ctx.new_page()
        page.route("https://www.bilibili.com/video/**", lambda route: route.fulfill(
            body="<title>孤岛邮局 第3集</title><body><video></video></body>", content_type="text/html; charset=utf-8"))
        page.goto("https://www.bilibili.com/video/BV123")
        page.click("#sl-fab")
        pw.expect(page.locator("#sl-follow")).to_have_text("记录到这里")
        page.evaluate("""async () => {
          const v = document.querySelector("video");
          const canvas = document.createElement("canvas");
          const g = canvas.getContext("2d");
          const id = setInterval(()=>g.fillRect(0,0,50,50),50);
          v.muted = true;
          v.srcObject = canvas.captureStream(20);
          await v.play();
          await new Promise(resolve=>setTimeout(resolve,1350));
          v.pause();
          clearInterval(id);
          v.srcObject.getTracks().forEach(t=>t.stop());
        }""")
        pw.expect(center.locator("#rank strong")).to_have_text("孤岛邮局")
        assert center.evaluate("document.documentElement.scrollWidth <= innerWidth")
        center.click("#thirty")
        pw.expect(center.locator("#plot div")).to_have_count(30)
        data = worker.evaluate("chrome.storage.local.get(['watchActivity','watchMeter'])")
        assert 0 < next(iter(data["watchActivity"].values()))["title:孤岛邮局"] <= 5000
        center.click("#clearTime")
        pw.expect(center.locator("#clearTime")).to_be_disabled()
        assert worker.evaluate("chrome.storage.local.get('watchActivity')") == {"watchActivity": {}}
        assert worker.evaluate("chrome.storage.local.get('watchMeter')")["watchMeter"] != data["watchMeter"]
        stale = worker.evaluate("""token => saveWatchList(
            {tab:{},url:"https://www.bilibili.com/video/BV123"},
            {type:"view",key:"title:孤岛邮局",date:WatchPlanner.dateKey(new Date()),ms:750,token}
        )""", data["watchMeter"])
        assert not stale["ok"]
        assert worker.evaluate("chrome.storage.local.get('watchActivity')") == {"watchActivity": {}}
        center.uncheck("#meter")
        pw.expect(center.locator("#notice")).to_contain_text("已暂停时长")
        center.click('a[href="#library"]')
        center.click("#manage")
        center.click("#remove")
        pw.expect(popup.locator("#nextPlan")).to_be_hidden()
        assert worker.evaluate("chrome.storage.local.get('watchPlans')") == {"watchPlans": {}}
        assert not errors


def test_export_ics_unit():
    script = r"""
    const assert = require('node:assert/strict');
    const P = require('./extension/planner.js');
    const now = new Date(2026, 11, 17, 10, 0); // Thursday
    const rows = [
      { key: 'k1', title: '作品,一;带符号', total: 12, episodes: [{ number: 1, done: false }] },
      { key: 'k2', title: '已完结番', total: 1, episodes: [{ number: 1, done: true }] },
      { key: 'k3', title: '搁置中', total: 12, episodes: [{ number: 1, done: false }] },
    ];
    const plans = {
      k1: { days: [5, 1], time: '23:45', notify: true, lead: 10 },
      k2: { days: [2], time: '20:00', notify: false, lead: 0 },
      k3: { days: [3], time: '21:00', notify: true, lead: 30 },
    };
    const statuses = { k3: 'hold' };
    const ics = P.exportIcs(rows, plans, statuses, now);
    assert.ok(ics.includes('\r\n'));
    assert.ok(ics.startsWith('BEGIN:VCALENDAR\r\n'));
    assert.ok(ics.trimEnd().endsWith('END:VCALENDAR'));
    assert.equal(ics.match(/BEGIN:VEVENT/g).length, 1);
    assert.ok(ics.includes('RRULE:FREQ=WEEKLY;BYDAY=MO,FR\r\n'));
    assert.ok(ics.includes('DTSTART:20261218T234500\r\n'));
    assert.ok(ics.includes('DTEND:20261219T001500\r\n'));
    assert.ok(ics.includes('SUMMARY:追番更新：《作品\\,一\\;带符号》\r\n'));
    assert.ok(ics.includes('TRIGGER:-PT10M\r\n'));
    assert.ok(!ics.includes('已完结番'));
    assert.ok(!ics.includes('搁置中'));
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)
