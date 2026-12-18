"""Schedule vs confirmed release evidence, opt-in refresh and watch queue."""

import json
import subprocess

import pytest

from spoiler_lock.config import PROJECT_ROOT


def test_update_evidence_and_dates():
    script = r"""
    const assert = require('node:assert/strict');
    require('./extension/shelf');
    require('./extension/updates');
    const U = WatchUpdates, today = '2026-12-14';
    assert.deepEqual(U.parseRanges('1 - 3，6、9'),[1,2,3,6,9]);
    assert.equal(U.ranges([9,2,1,3,6,2]),'1-3, 6, 9');
    for (const input of ['0','1-10000','7-2','8.5','2,2','2-5, 4']) assert.throws(()=>U.parseRanges(input));
    const row = {key:'ss:7',episodes:[{number:1,done:true},{number:5,done:false}]};
    const file = {format:'spoilerlock-releases-v1',season_id:7,episodes:[]};
    const ep = {published:true,kind:'main',publishedAt:Date.now()-1000,id:444,number:3};
    file.episodes = [ep,ep,{...ep,kind:'preview'},{...ep,id:445,number:4,published:false},
      {...ep,number:6,delayed:true},{...ep,number:11,publishedAt:Date.now()+60000}];
    assert.deepEqual(U.releases(file,row,Date.now()),[3]);
    assert.throws(()=>U.releases({...file,season_id:8},row,Date.now()));
    assert.throws(()=>U.releases({...file,episodes:[ep,{...ep,number:4}]},row,Date.now()));
    const initial = U.checkIn(row,{}, {confirmed:'1, 3',skipped:''});
    assert.deepEqual(U.queue(row,initial),{unseen:[3,5],added:[]});
    const more = U.checkIn(row,initial,{confirmed:'1, 3, 6-7',skipped:'3'});
    assert.deepEqual(U.queue(row,more),{unseen:[5,6,7],added:[6,7]});
    assert.throws(()=>U.checkIn(row,more,{confirmed:'1',skipped:'9'}));
    const a = (ep,day)=>({day:'2026-12-'+day,ep,sort:ep+100,eid:ep+200});
    const old = [a(1,'15'),a(2,'21'),a(3,'28')];
    const item = {checked:today,dates:[a(1,'16'),a(2,'16'),a(4,'29')],undated:[a(3,'28')]};
    const report=U.summary([row],{[row.key]:item},{[row.key]:{baseline:old}},today);
    assert.deepEqual(report.items[0].changes.map(c=>c.kind),['延期','提前','新增排期','日期待定']);
    assert.deepEqual(report.items[0].batches,[['2026-12-16',2]]);
    assert.equal(report.unseen,1);
    assert.equal(report.added,0);
    assert.equal(U.schedule(item,{},today).changes.length,0);
    const gap = {checked:today,dates:[a(1,'01'),a(2,'08'),a(3,'15'),a(4,'30')]};
    assert.ok(U.schedule(gap,{},'2026-12-17').gap);
    assert.ok(!U.schedule({...gap,end:'2026-12-16'}, {},'2026-12-17').gap);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_worker_reschedules_and_discards_cancelled_results():
    script = r"""
    const assert = require('node:assert/strict'), vm = require('node:vm'),fs = require('node:fs');
    require('./extension/updates'); require('./extension/shelf');require('./extension/planner');
    const event = () => ({addListener(fn){this.fire = fn}});
    const key='title:a', id=412, title='demo';
    const row={key,title,total:2,episodes:[{number:1,done:false}]};
    const data={watchList:[row],watchSources:{[key]:{id,title,dates:[]}},watchUpdates:{}};
    let alarm, permitted=true, posted=0,calls=0, pending, start;
    const begun = new Promise(resolve=>start=resolve);
    const chrome={
      runtime:{onStartup:event(),getURL:x=>x}, permissions:{contains:()=>permitted,onRemoved:event()},
      alarms:{get:()=>alarm,create:(name,{when})=>alarm={name,scheduledTime:when},clear:()=>alarm=null,onAlarm:event()},
      storage:{local:{get:d=>structuredClone({...d,...data}),set:p=>Object.assign(data,structuredClone(p))}},
      notifications:{create:()=>{posted++}}
    };
    let queue=Promise.resolve();
    const watchLock = fn => {const next=queue.then(fn);queue=next.catch(()=>{});return next;};
    const mock={origin:'https://api.bgm.tv',details:async (item,today)=>{
      calls++;
      const day=WatchPlanner.dateKey(WatchPlanner.day(new Date(),calls===1?2:3));
      if (calls===4) {start(); await new Promise(resolve=>pending=resolve);}
      if (calls===5) throw Object.assign(Error(),{retryAt:Date.now()+3600000});
      return {...item,checked:today,dates:[{ep:1,sort:1,day}]};
    }};
    const scope=vm.createContext({console,chrome,watchLock,WatchPlanner,WatchShelf,WatchUpdates,AnimeCatalog:mock,
      canNotify:()=>true,AbortController,setTimeout,clearTimeout});
    const sync=vm.runInContext(fs.readFileSync('extension/updates_worker.js','utf8')+'\nWatchSync',scope);
    const act=(type,enabled)=>sync.action({key,id,type,enabled});
    const trigger=async()=>{
      data.watchUpdates[key].next=0;
      chrome.alarms.onAlarm.fire(alarm);
      await new Promise(resolve=>setTimeout(resolve,20));
      await queue;
    };
    (async()=>{
      await queue;
      assert.equal(calls,0);
      await act('auto',true);await act('alerts',true);
      assert.ok(alarm && alarm.scheduledTime>Date.now());
      await trigger();
      assert.equal(calls,1);assert.equal(posted,0);
      assert.ok(alarm.scheduledTime>Date.now()+5*3600000);
      await trigger();await trigger();
      assert.equal(calls,3);assert.equal(posted,1);
      const before=structuredClone(data.watchSources);
      const wait=act('refresh');
      await begun;
      await act('auto',false);
      pending();
      assert.equal((await wait).ok,false);
      assert.deepEqual(data.watchSources,before);
      assert.equal(alarm,null);
      await act('auto',true);
      await trigger();
      assert.ok(data.watchRetryAt>Date.now());
      assert.ok(alarm.scheduledTime>=data.watchRetryAt);
      assert.deepEqual(data.watchSources,before);
      permitted=false;
      chrome.permissions.onRemoved.fire({origins:[mock.origin+'/*']});
      await queue;
      assert.equal(data.watchUpdates[key].auto,false);
      assert.equal(alarm,null);
    })().catch(e=>{console.error(e);process.exitCode=1});
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_confirm_update_queue_and_popup(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    folder = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={folder}", f"--load-extension={folder}"],
    ) as ctx:
        ctx.set_default_timeout(7000)
        errors = []
        ctx.on("page", lambda p: p.on("pageerror", lambda error: errors.append(str(error))))
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        base = worker.url.rsplit("/", 1)[0]
        row = {"key": "ss:73", "latest": 4, "title": "午夜车站", "total": 12, "policy": "", "active": True,
               "episodes": [{"number": n, "at": 40, "peak": 41, "path": "/bangumi/play/ep"+str(n),
                             "done": n == 1} for n in [1, 4]]}
        worker.evaluate("""row => chrome.storage.local.set({watchList:[row],
          watchSources:{[row.key]:{id:735,title:row.title,checked:"",dates:[]}}})""", row)
        popup = ctx.new_page()
        popup.goto(base+"/popup.html")
        pw.expect(popup.locator("#updatesHint")).to_contain_text("未看完 1 集")
        page = ctx.new_page()
        page.set_viewport_size({"width": 360, "height": 720})
        page.goto(base+"/shelf.html#updates")
        pw.expect(page.locator(".updateCard")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.evaluate("chrome.permissions.request = async () => false")
        page.get_by_text("开启自动刷新", exact=True).click()
        pw.expect(page.locator("#notice")).to_contain_text("未获得")
        page.get_by_role("button", name="核对正片", exact=True).click()
        page.fill("#confirmed", "1-4")
        page.fill("#skipped", "2")
        page.click("#saveCheck")
        pw.expect(page.locator(".updateCard")).to_contain_text("第 3-4 集")
        page.get_by_role("button", name="核对正片", exact=True).click()
        data = {"format": "spoilerlock-releases-v1", "season_id": 73, "episodes": [
            {"number": i, "id": 100+i, "kind": "main", "published": True,
             "publishedAt": 1700000000000, "title": "不要存储的剧透"} for i in [5, 6]]}
        page.set_input_files("#releaseFile", {"name": "releases.json", "mimeType": "application/json",
                                            "buffer": json.dumps(data).encode()})
        pw.expect(page.locator("#fileHint")).to_contain_text("2 集")
        page.click("#saveCheck")
        pw.expect(popup.locator("#updatesHint")).to_contain_text("新增 2 集")
        pw.expect(popup.locator("#updatesHint")).to_contain_text("未看完 4 集")
        page.get_by_text("标为已读", exact=True).click()
        pw.expect(popup.locator("#updatesHint")).not_to_contain_text("新增")
        pw.expect(popup.locator("#updatesHint")).to_contain_text("未看完 4 集")
        stored = worker.evaluate("chrome.storage.local.get(null)")
        assert "不要存储的剧透" not in str(stored)
        assert stored["watchList"] == [row]
        page.on("dialog", lambda d: d.accept())
        page.click('a[href="#library"]')
        page.click("#manage")
        page.click("#remove")
        pw.expect(popup.locator("#updatesHint")).to_be_hidden()
        assert worker.evaluate("chrome.storage.local.get('watchUpdates')")["watchUpdates"] == {}
        assert not errors


def test_worker_skips_and_cancels_refresh_for_dropped_or_hold() -> None:
    script = r"""
    const assert = require('node:assert/strict'), vm = require('node:vm'), fs = require('node:fs');
    require('./extension/updates'); require('./extension/shelf'); require('./extension/planner');
    const event = () => ({addListener(fn){this.fire = fn;}});
    const key = 'title:dropped_demo', id = 918, title = '测试番';
    const row = {key, title, total: 12, episodes: [{number: 1, done: false}]};
    const data = {
      watchList: [row],
      watchSources: {[key]: {id, title, checked: '2026-12-10', dates: [{ep: 1, sort: 1, day: '2026-12-18'}]}},
      watchUpdates: {[key]: {auto: true, alerts: true, next: 0}},
      watchStatuses: {[key]: 'dropped'},
    };
    let alarm = null, posted = 0, calls = 0, resolveInflight;
    const chrome = {
      runtime: {onStartup: event(), getURL: x => x},
      permissions: {contains: () => true, onRemoved: event()},
      alarms: {get: () => alarm, create: (name, {when}) => alarm = {name, scheduledTime: when}, clear: () => alarm = null, onAlarm: event()},
      storage: {local: {get: d => structuredClone({...d, ...data}), set: p => Object.assign(data, structuredClone(p))}},
      notifications: {create: () => { posted++; }},
    };
    let queue = Promise.resolve();
    const watchLock = fn => { const next = queue.then(fn); queue = next.catch(() => {}); return next; };
    const mock = {
      origin: 'https://api.bgm.tv',
      details: async (item, today) => {
        calls++;
        await new Promise(r => { resolveInflight = r; });
        return {...item, checked: today, dates: [{ep: 1, sort: 1, day: '2026-12-25'}]};
      },
    };
    const scope = vm.createContext({console, chrome, watchLock, WatchPlanner, WatchShelf, WatchUpdates, AnimeCatalog: mock,
      canNotify: () => true, AbortController, setTimeout, clearTimeout});
    const sync = vm.runInContext(fs.readFileSync('extension/updates_worker.js', 'utf8') + '\nWatchSync', scope);

    (async () => {
      await queue;
      // 1. 已弃番作品触发 alarm 时不得调度也不得发网络请求
      chrome.alarms.onAlarm.fire({name: 'watch-subjects'});
      await new Promise(r => setTimeout(r, 20));
      await queue;
      assert.equal(calls, 0);

      // 2. 设为在追后自动刷新中途被标为搁置（hold）：返回时不得落盘也不得发通知
      delete data.watchStatuses[key];
      await sync.schedule();
      data.watchUpdates[key].next = 0;
      chrome.alarms.onAlarm.fire({name: 'watch-subjects'});
      await new Promise(r => setTimeout(r, 20));
      assert.equal(calls, 1);
      data.watchStatuses[key] = 'hold';
      resolveInflight();
      await new Promise(r => setTimeout(r, 20));
      await queue;
      assert.equal(posted, 0);
      assert.equal(data.watchSources[key].dates[0].day, '2026-12-18');
      console.log('UPDATES_STATUS_GUARD_OK');
    })().catch(e => { console.error(e); process.exitCode = 1; });
    """
    proc = subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, capture_output=True, text=True, encoding="utf-8", check=True)
    assert "UPDATES_STATUS_GUARD_OK" in proc.stdout


def test_updates_summary_mutes_hold_and_dropped_statuses() -> None:
    """验证 WatchUpdates.summary 会对搁置（hold）和弃番（dropped）静音更新与待看汇总，同时保留默认兼容。"""
    script = r"""
    const assert = require('node:assert/strict');
    require('./extension/shelf');
    require('./extension/updates');
    const today = '2026-12-17';
    const rows = [
      {
        key: 'ss:101', title: '活跃番剧', total: 12, policy: '', active: true, latest: 2,
        episodes: [{ number: 1, path: '/bangumi/play/ep1', at: 10, peak: 20, done: false }],
      },
      {
        key: 'ss:202', title: '已搁置番剧', total: 12, policy: '', active: true, latest: 1,
        episodes: [{ number: 1, path: '/bangumi/play/ep2', at: 10, peak: 20, done: false }],
      },
      { key: 'bgm:303', title: '已弃番待看', total: 12, policy: '', active: false, latest: 0, episodes: [] },
    ];
    const sources = {
      'ss:101': { checked: today, dates: [{ ep: 2, sort: 2, day: today }] },
      'ss:202': { checked: today, dates: [{ ep: 2, sort: 2, day: today }] },
    };
    const states = {
      'ss:101': { confirmed: [1, 2], added: [2], baseline: [{ ep: 2, sort: 2, day: '2026-12-16' }] },
      'ss:202': { confirmed: [1, 2, 3], added: [2, 3], baseline: [{ ep: 2, sort: 2, day: '2026-12-16' }] },
    };

    const withStatuses = WatchUpdates.summary(rows, sources, states, today, { 'ss:202': 'hold', 'bgm:303': 'dropped' });
    assert.equal(withStatuses.changes, 1);
    assert.equal(withStatuses.added, 1);
    assert.equal(withStatuses.unseen, 2);
    assert.equal(withStatuses.due, 1);
    assert.equal(withStatuses.pending, 0);
    assert.equal(withStatuses.items.find(i => i.row.key === 'ss:202').paused, true);

    const legacyDefault = WatchUpdates.summary(rows, sources, states, today);
    assert.equal(legacyDefault.changes, 2);
    assert.equal(legacyDefault.added, 3);
    assert.equal(legacyDefault.unseen, 5);
    assert.equal(legacyDefault.due, 2);
    assert.equal(legacyDefault.pending, 1);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_updates_page_shows_paused_badge_and_hides_in_only_changes(tmp_path) -> None:
    """验证更新中心对搁置/弃番作品渲染静音暂停徽章并在“仅看有变动”过滤下自动隐藏。"""
    pw = pytest.importorskip("playwright.sync_api")
    folder = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "paused_updates"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={folder}", f"--load-extension={folder}"],
    ) as ctx:
        ctx.set_default_timeout(7000)
        errors = []
        ctx.on("page", lambda p: p.on("pageerror", lambda err: errors.append(str(err))))
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        base = worker.url.rsplit("/", 1)[0]

        worker.evaluate("""() => chrome.storage.local.set({
          watchList: [
            {
              key: 'ss:301', title: '在追热番', total: 12, policy: '', active: true, latest: 1,
              episodes: [{ number: 1, path: '/bangumi/play/ep301', at: 10, peak: 20, done: false }],
            },
            {
              key: 'ss:302', title: '搁置中番剧', total: 12, policy: '', active: false, latest: 1,
              episodes: [{ number: 1, path: '/bangumi/play/ep302', at: 10, peak: 20, done: false }],
            },
            {
              key: 'ss:303', title: '已弃番旧作', total: 12, policy: '', active: false, latest: 1,
              episodes: [{ number: 1, path: '/bangumi/play/ep303', at: 10, peak: 20, done: false }],
            },
          ],
          watchStatuses: { 'ss:302': 'hold', 'ss:303': 'dropped' },
          watchUpdates: {
            'ss:301': { confirmed: [1, 2], skipped: [], added: [2] },
            'ss:302': { confirmed: [1, 2, 3], skipped: [], added: [2, 3] },
          },
        })""")

        page = ctx.new_page()
        page.goto(base + "/shelf.html#updates")
        pw.expect(page.locator(".updateCard")).to_have_count(3)
        paused_cards = page.locator('.updateCard[data-paused="true"]')
        pw.expect(paused_cards).to_have_count(2)
        pw.expect(page.locator("#updateCards")).to_contain_text("已搁置 · 已静音")
        pw.expect(page.locator("#updateCards")).to_contain_text("已弃番 · 已静音")

        page.click("#onlyChanges")
        pw.expect(page.locator(".updateCard")).to_have_count(1)
        pw.expect(page.locator("#updateCards")).to_contain_text("在追热番")
        assert not errors


