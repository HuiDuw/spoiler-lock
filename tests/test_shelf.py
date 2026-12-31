"""Opt-in playback records, independent from the spoiler unlock timeline."""

import json
import subprocess

import pytest

from spoiler_lock.config import PROJECT_ROOT


def test_shelf_records_and_import():
    script = """
    const assert = require('node:assert/strict');
    const S = require('./extension/shelf');
    const url = 'https://www.bilibili.com/video/BV123?p=3&from=ignore#private';
    const work = S.identify('示例 第三话：小标题_哔哩哔哩', null, 3, url);
    assert.deepEqual(work, {key:'title:示例', title:'示例', number:3, total:0, path:'/video/BV123?p=3'});
    assert.equal(S.identify('示例 EP.04',null,4,url).key,work.key);
    assert.notEqual(S.identify('示例 S02E04',null,4,url).key,work.key);
    assert.equal(S.identify('示例',null,0,url),null);
    assert.equal(S.identify('示例',null,1,'https://example.org/video/BV123'),null);
    const pack = {pack_id:'test',title:'作品',total_episodes:4};
    assert.equal(S.identify('别名 第三集',pack,3,url).key,'pack:test');
    assert.equal(S.identify('作品 第五集',pack,5,url),null);
    let rows = S.update([],{...work,type:'join',at:90});
    assert.equal(S.link(S.episode(rows[0])), 'https://www.bilibili.com/video/BV123?p=3&t=90');
    const tick = {...work,type:'track',at:12};
    rows = S.update(rows,{...tick,number:8,path:'/bangumi/play/ep888',ended:true});
    rows = S.update(rows,tick);
    assert.deepEqual(S.stats(rows[0]),{highest:8,completed:1,finished:false});
    assert.equal(S.episode(rows[0]).peak,90);
    assert.equal(S.episode(rows[0]).at,12);
    assert.equal(S.episode(rows[0],4),undefined);
    assert.equal(S.link(S.episode(rows[0],8),true),'https://www.bilibili.com/bangumi/play/ep888?t=0');
    const before = {...rows[0], ...S.episode(rows[0])};
    const action = {...before,type:'edit',policy:'balanced',before};
    rows = S.update(rows,{...tick,at:95});
    assert.throws(()=>S.update(rows,{...action,at:5}));
    rows = S.update(rows,action);
    assert.equal(rows[0].policy,'balanced');
    assert.equal(S.episode(rows[0]).at,95);
    const encode = rows => JSON.stringify({format:S.format,rows});
    const backup = encode(rows);
    assert.equal(S.update(rows,{type:'restore',text:backup}).length,1);
    const restored = S.parse(backup);
    assert.equal(restored[0].active,false);
    assert.equal(S.update(restored,tick),restored);
    for (const change of [{path:'//example.com'}, {path:'/video/BV123?tracking=1'},
        {at:-1}, {at:100}, {done:1}, {url:'https://example.com'}]) {
      const bad = JSON.parse(backup);
      Object.assign(bad.rows[0].episodes.at(-1),change);
      assert.throws(()=>S.parse(JSON.stringify(bad)));
    }
    assert.throws(()=>S.parse(encode([...rows,...rows])));
    assert.throws(()=>S.parse(encode([{...rows[0],notes:'secret'}])));
    assert.throws(()=>S.parse(encode([{...rows[0],latest:99}])));
    assert.deepEqual(S.update(S.update(rows,{type:'remove',key:work.key}),tick),[]);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_watch_list_player_cycle(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(6500)
        errors = []
        ctx.on("page", lambda p: p.on("pageerror", lambda error: errors.append(str(error))))
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        base = worker.url.rsplit("/", 1)[0]
        page = ctx.new_page()
        page.route("https://www.bilibili.com/video/**", lambda route: route.fulfill(
            body="<title>孤岛邮局 第3集</title><body><video></video></body>", content_type="text/html; charset=utf-8"))
        page.goto("https://www.bilibili.com/video/BV123?p=2&from=ignored")
        page.click("#sl-fab")

        def records():
            return worker.evaluate("async () => (await chrome.storage.local.get('watchList')).watchList")

        def play(sec, stop="pause"):
            page.evaluate("""([sec,stop]) => {
              const v = document.querySelector('video');
              v.currentTime = sec;
              v.dispatchEvent(new Event('playing'));
              v.dispatchEvent(new Event(stop));
            }""", [sec, stop])

        play(75)
        assert records() is None
        page.once("dialog", lambda dialog: dialog.dismiss())
        page.click("#sl-follow")
        assert records() is None
        page.on("dialog", lambda dialog: dialog.accept())
        page.click("#sl-follow")
        pw.expect(page.locator("#sl-resume")).to_have_text("跳到 1:15")
        assert records()[0]["key"] == "title:孤岛邮局"
        page.evaluate("""() => {
          const v = document.querySelector('video');
          v.currentTime = 0;
          v.dispatchEvent(new Event('playing'));
        }""")
        assert records()[0]["episodes"][0]["at"] == 75
        page.click("#sl-resume")
        assert page.evaluate("document.querySelector('video').currentTime") == 75
        page.evaluate("history.pushState({}, '', '/video/BV456');")
        pw.expect(page.locator("#sl-follow")).to_be_disabled()
        play(243)
        assert records()[0]["latest"] == 3
        page.evaluate("document.title='孤岛邮局 第8集'")
        pw.expect(page.locator("#sl-follow")).to_have_text("记录到这里")
        worker.evaluate("chrome.storage.local.set({enabled:false})")
        pw.expect(page.locator("#sl-mode")).to_contain_text("关闭")
        play(110, "ended")
        pw.expect(page.locator("#sl-resume")).to_have_text("跳到 1:50")
        with ctx.expect_page() as opened:
            page.click("#sl-shelf")
        center = opened.value
        center.on("dialog", lambda dialog: dialog.accept())
        pw.expect(center.locator("#headline")).to_have_text("孤岛邮局")
        pw.expect(center.locator("article")).to_contain_text("已看完 1 / ? 集")
        center.set_viewport_size({"width": 360, "height": 640})
        assert center.evaluate("document.documentElement.scrollWidth <= innerWidth")
        center.click("#manage")
        center.select_option("#ep", "3")
        assert center.locator("#resume").get_attribute("href") == "https://www.bilibili.com/video/BV123?p=2&t=75"
        center.fill("#at", "0:35")
        center.fill("#total", "12")
        center.select_option("#policy", "balanced")
        center.uncheck("#active")
        center.click("#save")
        pw.expect(center.locator("#editor")).to_be_hidden()
        pw.expect(page.locator("#sl-follow")).to_have_text("记录已暂停")
        worker.evaluate("chrome.storage.local.set({enabled:true})")
        pw.expect(page.locator("#sl-risk option").first).to_contain_text("作品设置 · 平衡")
        raw = bytes(page.evaluate("""() => Array.from(SpoilerLockCodec.buildTestSegReply([
          {id:1,content:'居然有人看',progressMs:5000}]))"""))
        page.route("**/seg.so*", lambda route: route.fulfill(body=raw, content_type="application/octet-stream"))
        assert page.evaluate("""async () => {
          const response = await fetch('/x/v2/dm/web/seg.so?segment_index=1');
          return SpoilerLockCodec.decodeSegReply(await response.arrayBuffer()).elems.length;
        }""") == 1
        play(200)
        pw.expect(center.locator("#detail")).to_contain_text("1:50")
        popup = ctx.new_page()
        popup.goto(base + "/popup.html")
        pw.expect(popup.locator("#lastShow")).to_contain_text("孤岛邮局")
        with center.expect_download() as downloaded:
            center.click("#export")
        data = json.loads(downloaded.value.path().read_bytes())
        assert data["format"] == "spoilerlock-watchlist-v1"
        assert "ignored" not in json.dumps(data)
        assert data["rows"] == records()
        center.click("article button")
        center.click("#remove")
        pw.expect(center.locator("#empty")).to_be_visible()
        pw.expect(popup.locator("#lastShow")).to_be_hidden()
        center.set_input_files("#file", downloaded.value.path())
        center.click("#restoreConfirm")
        pw.expect(center.locator("#notice")).to_contain_text("已导入 1 部")
        assert not records()[0]["active"]
        center.click("#manage")
        center.check("#active")
        center.click("#save")
        pw.expect(page.locator("#sl-follow")).to_have_text("记录到这里")
        page.bring_to_front()
        page.evaluate("history.pushState({}, '', '/video/BV123?p=2'); document.title='孤岛邮局 第3集'")
        pw.expect(page.locator("#sl-resume")).to_have_text("跳到 0:35")
        play(21)
        pw.expect(center.locator("#detail")).to_contain_text("上次 0:21")
        pw.expect(center.locator("#detail")).to_contain_text("最远 1:15")
        pw.expect(center.locator("article")).to_contain_text("已看完 1 / 12 集")
        assert not errors


def test_long_watch_numbering_is_separate_from_unlocks():
    script = r"""
    const assert = require('node:assert/strict');
    const S = require('./extension/shelf'), hub = require('./extension/hub_core');
    const watch = (s,labels=[]) => hub.playback(s,labels,true).episode;
    for (const n of [999,1000,1283,9999]) {
      assert.equal(watch('示例 第'+n+'话'),n);
      assert.equal(watch('示例 EP.'+n),n);
      assert.equal(watch('示例',['第 '+n+' 集']),n);
      if (n>999) assert.equal(hub.playback('示例 第'+n+'话').episode,0);
    }
    assert.equal(watch('示例 第1283话',['第123集']),0);
    for (const t of ['示例 第10000集','示例 第1283集 预告','示例 SP 第5话','示例 第1集~第3集',
                     '示例 第1000.5集','示例 第5话 预告片']) assert.equal(watch(t),0);
    const identify = (suffix,rows=[]) => S.identify('示例 第二季 第1283集',null,1283,
      'https://www.bilibili.com/bangumi/play/'+suffix,rows);
    const w = identify('ss123');
    assert.equal(w.key,'ss:123');
    assert.notEqual(w.key,identify('ss124').key);
    const join = {...w,type:'join',at:5};
    const rows = S.update([],join);
    const legacy = S.update([],{...join,key:'title:示例第二季'});
    assert.equal(identify('ss123',legacy).key,legacy[0].key);
    assert.equal(S.backup(rows).format,'spoilerlock-watchlist-v2');
    assert.equal(S.parse(JSON.stringify(S.backup(rows)))[0].latest,1283);
    assert.throws(()=>S.update([],{...join,number:10000}));
    assert.equal(identify('ep987').key,'title:示例第二季');
    const withEpisode=S.update(rows,{...join,type:'track',path:'/bangumi/play/ep987'});
    assert.equal(identify('ep987',withEpisode).key,w.key);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_full_v3_backup_unit_and_validation():
    script = r"""
    const assert = require('node:assert/strict');
    const S = require('./extension/shelf');
    require('./extension/planner');
    require('./extension/catalog');
    const P = WatchPlanner;
    const now = new Date('2026-12-16T12:00:00Z').getTime();
    const today = P.dateKey(new Date(now));
    const oldDay = P.dateKey(P.day(new Date(now), -45));
    const futureDay = P.dateKey(P.day(new Date(now), 2));
    const rowA = {
      key: 'ss:73', title: '午夜车站', total: 12, policy: 'balanced', active: true, latest: 4,
      episodes: [{number: 4, path: '/bangumi/play/ss73', at: 120, peak: 150, done: false}]
    };
    const rowPending = {key: 'bgm:712000', title: '海边电台', total: 24, policy: '', active: false, latest: 0, episodes: []};

    // Pure rows without extras still emit v1/v2 for compatibility.
    assert.equal(S.backupBundle({rows: [{...rowA, key: 'title:午夜车站', policy: ''}]}).format, 'spoilerlock-watchlist-v1');
    assert.equal(S.backupBundle({rows: [rowA]}).format, 'spoilerlock-watchlist-v2');

    // v1/v2 inputs remain accepted by parseBundle.
    const fromV1 = S.parseBundle(JSON.stringify(S.backup([{...rowA, key: 'title:午夜车站'}])), now);
    assert.equal(fromV1.format, 'spoilerlock-watchlist-v1');
    assert.deepEqual(fromV1.plans, {});
    assert.equal(fromV1.rows[0].active, false);

    // Full v3 bundle strips permissions/transient fields and extra source secrets.
    const v3 = S.backupBundle({
      rows: [rowA, rowPending],
      plans: {
        'ss:73': {days: [1, 4], time: '21:30', notify: true, lead: 10, since: 111, sent: 222},
        'orphan:1': {days: [1], time: '20:00', notify: true, lead: 0},
      },
      sources: {
        'ss:73': {id: 735, title: '午夜车站', summary: 'secret', dates: [{day: '2026-12-18', ep: 5, sort: 5, eid: 505, name: 'secret ep'}]},
      },
      updates: {
        'ss:73': {confirmed: [1, 2, 4], skipped: [2], added: [4], baseline: [{day: '2026-12-18', ep: 5, sort: 5, eid: 505}], auto: true, alerts: true, last: 999, error: 'err'},
      },
      activity: {
        [today]: {'ss:73': 65000, 'orphan:1': 999},
      },
      keywords: {
        global: ['剧透狗', '  剧透狗 '],
        works: {'ss:73': ['真凶是司机'], 'orphan:1': ['跳过']},
      },
    });
    assert.equal(v3.format, 'spoilerlock-watchlist-v3');
    assert.equal(v3.plans['ss:73'].notify, false);
    assert.equal(v3.plans['ss:73'].since, undefined);
    assert.ok(!('orphan:1' in v3.plans));
    assert.ok(!('auto' in v3.updates['ss:73']));
    assert.ok(!JSON.stringify(v3).includes('secret'));
    assert.deepEqual(v3.keywords.global, ['剧透狗']);
    assert.deepEqual(v3.keywords.works['ss:73'], ['真凶是司机']);
    assert.ok(!('orphan:1' in v3.keywords.works));

    const parsed = S.parseBundle(JSON.stringify(v3), now);
    assert.equal(parsed.format, 'spoilerlock-watchlist-v3');
    assert.equal(parsed.rows[0].active, false);
    assert.equal(parsed.plans['ss:73'].notify, false);
    assert.equal(parsed.plans['ss:73'].since, now);
    assert.equal(parsed.sources['ss:73'].id, 735);
    assert.deepEqual(parsed.updates['ss:73'].confirmed, [1, 2, 4]);
    assert.equal(parsed.activity[today]['ss:73'], 65000);

    // Out-of-range dates (>30d or future) are pruned on parseBundle.
    const withOldAndFuture = structuredClone(v3);
    withOldAndFuture.activity[oldDay] = {'ss:73': 5000};
    withOldAndFuture.activity[futureDay] = {'ss:73': 5000};
    const pruned = S.parseBundle(JSON.stringify(withOldAndFuture), now);
    assert.equal(pruned.activity[oldDay], undefined);
    assert.equal(pruned.activity[futureDay], undefined);

    // Strict validation failures.
    for (const mutate of [
      d => { d.extraTop = 1; },
      d => { d.plans['orphan:key'] = {days: [1], time: '20:00', notify: false, lead: 0}; },
      d => { d.plans['ss:73'].time = '25:99'; },
      d => { d.sources['bgm:712000'] = {id: 999, title: 'wrong'}; },
      d => { d.updates['ss:73'].confirmed = [13]; },
      d => { d.updates['ss:73'].skipped = [9]; },
      d => { d.updates['ss:73'].auto = true; },
      d => { d.updates['bgm:712000'] = {confirmed: [1]}; },
      d => { d.activity[today]['orphan:key'] = 1000; },
    ]) {
      const bad = structuredClone(v3);
      mutate(bad);
      assert.throws(() => S.parseBundle(JSON.stringify(bad), now));
    }
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_full_v3_backup_roundtrip_and_no_overwrite(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(7000)
        errors = []
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        base = worker.url.rsplit("/", 1)[0]
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: d.accept())
        page.goto(base + "/shelf.html")

        today = page.evaluate("WatchPlanner.dateKey(new Date())")
        seed = {
            "watchList": [
                {
                    "key": "ss:73", "title": "午夜车站", "total": 12, "policy": "balanced", "active": True, "latest": 4,
                    "episodes": [{"number": 4, "path": "/bangumi/play/ss73", "at": 120, "peak": 150, "done": False}],
                },
                {
                    "key": "title:现有番剧", "title": "现有番剧", "total": 10, "policy": "protect", "active": True, "latest": 2,
                    "episodes": [{"number": 2, "path": "/video/BV999", "at": 45, "peak": 80, "done": False}],
                },
            ],
            "watchPlans": {
                "ss:73": {"days": [1, 4], "time": "21:30", "notify": True, "lead": 10, "since": 1000, "sent": 2000},
                "title:现有番剧": {"days": [2], "time": "20:00", "notify": False, "lead": 0, "since": 1000, "sent": 0},
            },
            "watchSources": {
                "ss:73": {"id": 735, "title": "午夜车站", "original": "Midnight", "start": "2026-10-01", "media": 0,
                          "eps": 12, "weekly": "", "end": "", "checked": today, "undated": [],
                          "dates": [{"day": today, "ep": 5, "sort": 5, "eid": 505}]},
            },
            "watchUpdates": {
                "ss:73": {"confirmed": [1, 2, 4], "skipped": [2], "added": [4],
                          "baseline": [{"day": today, "ep": 5, "sort": 5, "eid": 505}],
                          "auto": True, "alerts": True, "last": 123456, "error": "err"},
            },
            "watchActivity": {
                today: {"ss:73": 180000, "title:现有番剧": 60000},
            },
        }
        worker.evaluate("d => chrome.storage.local.set(d)", seed)
        page.reload()
        pw.expect(page.locator("#headline")).to_have_text("午夜车站")

        with page.expect_download() as downloaded:
            page.click("#export")
        exported = json.loads(downloaded.value.path().read_bytes())
        assert exported["format"] == "spoilerlock-watchlist-v3"
        assert exported["plans"]["ss:73"]["notify"] is False
        assert "auto" not in exported["updates"]["ss:73"]
        assert exported["activity"][today]["ss:73"] == 180000

        # Delete ss:73 while mutating existing title:现有番剧 locally to confirm no-overwrite.
        worker.evaluate("""async ([today]) => {
            const d = await chrome.storage.local.get(null);
            await chrome.storage.local.set({
              watchList: d.watchList.filter(r => r.key !== 'ss:73'),
              watchPlans: {'title:现有番剧': {days: [5], time: '22:15', notify: false, lead: 30, since: 1000, sent: 0}},
              watchSources: {},
              watchUpdates: {},
              watchActivity: {[today]: {'title:现有番剧': 120000}},
            });
        }""", [today])
        pw.expect(page.locator("#headline")).to_have_text("现有番剧")

        page.set_input_files("#file", downloaded.value.path())
        pw.expect(page.locator("#restoreItems [data-mode=skip]")).to_have_count(1)
        page.click("#restoreConfirm")
        pw.expect(page.locator("#notice")).to_contain_text("已导入 1 部作品，跳过 1 部")

        after = worker.evaluate("chrome.storage.local.get(null)")
        restored_row = next(r for r in after["watchList"] if r["key"] == "ss:73")
        assert restored_row["active"] is False
        assert restored_row["episodes"][0]["at"] == 120
        assert after["watchPlans"]["ss:73"]["time"] == "21:30"
        assert after["watchPlans"]["ss:73"]["notify"] is False
        # Existing work must keep its newer local plan and activity.
        assert after["watchPlans"]["title:现有番剧"]["time"] == "22:15"
        assert after["watchSources"]["ss:73"]["id"] == 735
        assert after["watchUpdates"]["ss:73"]["confirmed"] == [1, 2, 4]
        assert after["watchUpdates"]["ss:73"]["skipped"] == [2]
        assert not after["watchUpdates"]["ss:73"].get("auto")
        assert not after["watchUpdates"]["ss:73"].get("alerts")
        assert after["watchActivity"][today]["ss:73"] == 180000
        assert after["watchActivity"][today]["title:现有番剧"] == 120000
        assert not errors


def test_five_state_statuses_backup_and_filter(tmp_path):
    script = r"""
    const assert = require('node:assert/strict');
    const S = require('./extension/shelf');
    const row = {
      key: 'title:状态番', title: '状态番', total: 12, policy: '', active: false, latest: 1,
      episodes: [{number: 1, path: '/video/BV77', at: 30, peak: 30, done: false}],
    };
    const v3 = S.backupBundle({rows: [row], statuses: {'title:状态番': 'hold', 'orphan:1': 'dropped'}});
    assert.equal(v3.format, 'spoilerlock-watchlist-v3');
    assert.deepEqual(v3.statuses, {'title:状态番': 'hold'});
    const parsed = S.parseBundle(JSON.stringify(v3));
    assert.deepEqual(parsed.statuses, {'title:状态番': 'hold'});

    const badState = structuredClone(v3);
    badState.statuses['title:状态番'] = 'invalid';
    assert.throws(() => S.parseBundle(JSON.stringify(badState)));
    const badOrphan = structuredClone(v3);
    badOrphan.statuses['orphan:2'] = 'dropped';
    assert.throws(() => S.parseBundle(JSON.stringify(badOrphan)));
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)

    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(7000)
        errors = []
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        base = worker.url.rsplit("/", 1)[0]
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: d.accept())
        page.goto(base + "/shelf.html")

        worker.evaluate("""() => chrome.storage.local.set({
          watchList: [{
            key: 'title:搁置作品', title: '搁置作品', total: 12, policy: '', active: true, latest: 1,
            episodes: [{number: 1, path: '/video/BV55', at: 20, peak: 20, done: false}],
          }],
        })""")
        pw.expect(page.locator("article")).to_contain_text("记录中")
        page.click("#manage")
        page.select_option("#workStatus", "hold")
        page.click("#save")
        pw.expect(page.locator("#editor")).to_be_hidden()
        pw.expect(page.locator("article")).to_contain_text("搁置")

        page.click('[data-filter="hold"]')
        pw.expect(page.locator("article")).to_have_count(1)
        page.click('[data-filter="dropped"]')
        pw.expect(page.locator("#cards")).to_contain_text("没有符合条件的作品")

        page.click('[data-filter="all"]')
        page.click("#manage")
        page.select_option("#workStatus", "dropped")
        page.click("#save")
        pw.expect(page.locator("article")).to_contain_text("弃番")
        page.click('[data-filter="dropped"]')
        pw.expect(page.locator("article")).to_have_count(1)
        assert not errors


def test_planner_export_ics_unique_uids_for_cjk_titles() -> None:
    script = r"""
    const assert = require('node:assert/strict');
    const S = require('./extension/shelf');
    globalThis.WatchShelf = S;
    const P = require('./extension/planner');

    const now = new Date(2026, 11, 17, 10, 0);
    const rows = [
      { key: 'title:孤独摇滚', title: '孤独摇滚', total: 12, episodes: [{ number: 1, done: false }] },
      { key: 'title:夏日重现', title: '夏日重现', total: 25, episodes: [{ number: 1, done: false }] },
      { key: 'pack:frieren_s1', title: '葬送的芙莉莲', total: 28, episodes: [{ number: 1, done: false }] },
    ];
    const plans = {
      'title:孤独摇滚': { days: [6], time: '23:00', notify: true, lead: 10 },
      'title:夏日重现': { days: [4], time: '22:30', notify: false, lead: 0 },
      'pack:frieren_s1': { days: [5], time: '23:00', notify: true, lead: 30 },
    };

    const ics1 = P.exportIcs(rows, plans, {}, now);
    const ics2 = P.exportIcs(rows, plans, {}, now);
    assert.equal(ics1, ics2, '同参数导出 .ics UID 必须幂等');

    const uids = [...ics1.matchAll(/^UID:(.+)$/gm)].map(m => m[1].trim());
    assert.equal(uids.length, 3);
    assert.equal(new Set(uids).size, 3, '同字数中文作品 UID 不得碰撞: ' + JSON.stringify(uids));
    for (const uid of uids) {
      assert.match(uid, /^[A-Za-z0-9_.@-]+$/);
    }
    console.log('PLANNER_ICS_UID_UNIQUE_OK');
    """
    proc = subprocess.run(
        ["node", "-e", script],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert "PLANNER_ICS_UID_UNIQUE_OK" in proc.stdout


def test_popup_excludes_hold_and_dropped_from_next_plan_and_resume(tmp_path) -> None:
    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "popup_status_profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(7000)
        errors = []
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        base = worker.url.rsplit("/", 1)[0]
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))

        # 预设两部追番：作品 A 已弃番（但今天/近期有排期和播放记录），作品 B 活跃在追（稍晚排期）
        worker.evaluate("""() => {
          const d = new Date();
          const todayDay = d.getDay();
          const nextDay = (todayDay + 1) % 7;
          return chrome.storage.local.set({
            watchList: [
              {
                key: 'title:弃番作品A', title: '弃番作品A', total: 12, policy: '', active: false, latest: 2,
                episodes: [{ number: 2, path: '/video/BV11', at: 45, peak: 45, done: false }],
              },
              {
                key: 'title:在追作品B', title: '在追作品B', total: 12, policy: '', active: true, latest: 3,
                episodes: [{ number: 3, path: '/video/BV22', at: 90, peak: 90, done: false }],
              },
            ],
            watchPlans: {
              'title:弃番作品A': { days: [todayDay], time: '23:59', notify: false, lead: 0, since: 0, sent: 0 },
              'title:在追作品B': { days: [nextDay], time: '21:00', notify: false, lead: 0, since: 0, sent: 0 },
            },
            watchStatuses: { 'title:弃番作品A': 'dropped' },
          });
        }""")

        page.goto(base + "/popup.html")
        pw.expect(page.locator("#lastShow")).to_be_visible()
        pw.expect(page.locator("#lastShow")).to_contain_text("在追作品B")
        pw.expect(page.locator("#nextPlan")).to_contain_text("在追作品B")
        assert "弃番作品A" not in page.locator("#lastShow").inner_text()
        assert "弃番作品A" not in page.locator("#nextPlan").inner_text()

        # 将作品 B 也标记为搁置（实时通过 onChanged 更新弹窗）
        worker.evaluate("""() => chrome.storage.local.set({
          watchStatuses: { 'title:弃番作品A': 'dropped', 'title:在追作品B': 'hold' },
        })""")
        pw.expect(page.locator("#lastShow")).to_be_hidden()
        pw.expect(page.locator("#nextPlan")).to_contain_text("设置追番日历和更新提醒")
        assert not errors


def test_shelf_hero_and_planner_skip_hold_and_dropped(tmp_path) -> None:
    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "shelf_status_profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(7000)
        errors = []
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        base = worker.url.rsplit("/", 1)[0]
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))

        # 预设两部追番：顺序靠前的为已弃番作品，顺序靠后的为正常在追作品
        worker.evaluate("""() => chrome.storage.local.set({
          watchList: [
            {
              key: 'title:弃番作品A', title: '弃番作品A', total: 12, policy: '', active: false, latest: 2,
              episodes: [{ number: 2, path: '/video/BV11', at: 45, peak: 45, done: false }],
            },
            {
              key: 'title:在追作品B', title: '在追作品B', total: 12, policy: '', active: true, latest: 4,
              episodes: [{ number: 4, path: '/video/BV22', at: 120, peak: 120, done: false }],
            },
          ],
          watchStatuses: { 'title:弃番作品A': 'dropped' },
        })""")

        page.goto(base + "/shelf.html")
        pw.expect(page.locator("#headline")).to_have_text("在追作品B")

        # 切换到日历页并打开排期弹窗，默认应选中未弃番的「在追作品B」且弃番条目带有暂停标注
        page.click('a[href="#calendar"]')
        page.click("#addPlan")
        pw.expect(page.locator("#schedule")).to_be_visible()
        assert page.locator("#work").input_value() == "title:在追作品B"
        dropped_option = page.locator('#work option[value="title:弃番作品A"]').inner_text()
        assert "已弃番，排期暂停" in dropped_option

        # 验证 popup.html 对非法 apiBase URL 的协议拦截保护
        popup = ctx.new_page()
        popup.on("pageerror", lambda e: errors.append(str(e)))
        popup.goto(base + "/popup.html")
        popup.click("#advanced summary")
        popup.select_option("#selRunMode", "local_backend")
        popup.fill("#inpApiBase", "javascript:alert(1)")
        popup.click("#btnSave")
        pw.expect(popup.locator("#saveStatus")).to_contain_text("http:// 或 https://")
        saved_base = worker.evaluate("async () => (await chrome.storage.local.get({ apiBase: '' })).apiBase")
        assert saved_base != "javascript:alert(1)"
        assert not errors


def test_keywords_dialog_presets_dedup_and_export(tmp_path) -> None:
    """验证集中屏蔽词弹窗支持一键导入预设、重复导入不增殖且支持 JSON 导出。"""
    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "kw_presets_profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(7000)
        errors = []
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        base = worker.url.rsplit("/", 1)[0]
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(base + "/shelf.html")

        page.click("#manageKeywords")
        pw.expect(page.locator("#keywordsDialog")).to_be_visible()

        page.click('.kw-preset-btn[data-preset="knife"]')
        pw.expect(page.locator("#kwDialogStatus")).to_contain_text("新增 6 条")
        pw.expect(page.locator("#kwGlobalList .kw-chip")).to_have_count(6)

        page.click('.kw-preset-btn[data-preset="knife"]')
        pw.expect(page.locator("#kwDialogStatus")).to_contain_text("已全部在列")
        pw.expect(page.locator("#kwGlobalList .kw-chip")).to_have_count(6)

        with page.expect_download() as dl:
            page.click("#kwExportBtn")
        assert dl.value.suggested_filename == "spoilerlock-keywords.json"
        exported = json.loads((dl.value.path()).read_text(encoding="utf-8"))
        assert exported["format"] == "spoilerlock-keywords-v1"
        assert len(exported["global"]) == 6
        assert not errors


def test_shelf_preferences_trial_hardening():
    """回归验证 shelf.js / preferences.js / trial.js 的边界容错、防污染与一致导出。"""
    script = r"""
    const assert = require('node:assert/strict');
    const fs = require('node:fs');
    const vm = require('node:vm');
    const S = require('./extension/shelf');
    const T = require('./extension/trial');
    require('./extension/planner');
    require('./extension/catalog');

    // 1. shelf.identify 对畸形 URL 与非字符串标题返回 null 而非抛 TypeError。
    assert.equal(S.identify('测试', null, 1, 'not-a-url'), null);
    assert.equal(S.identify('测试', null, 1, ''), null);
    assert.equal(S.identify(null, null, 1, 'https://www.bilibili.com/video/BV123'), null);
    assert.equal(S.identify('测试', null, 1, 'https://www.bilibili.com/bangumi/play/ss12', null).key, 'ss:12');

    // 2. shelf.cleanNote 不把 null 转为字面量 "null"；拒绝非法类型。
    assert.equal(S.cleanNote({score: 0, note: null}), null);
    assert.deepEqual(S.cleanNote({score: 8, note: null, updatedAt: 5}), {score: 8, note: '', updatedAt: 5});
    assert.throws(() => S.cleanNote({score: 8, note: 123}));

    // 3. shelf.backupBundle 自动清洗损坏的 updates/sources/非对象字段，确保产出一定能通过 parseBundle。
    const row = {
      key: 'ss:73', title: '午夜车站', total: 12, policy: 'balanced', active: true, latest: 4,
      episodes: [{number: 4, path: '/bangumi/play/ss73', at: 120, peak: 150, done: false}],
    };
    const pendingRow = {
      key: 'bgm:712000', title: '海边电台', total: 24, policy: '', active: false, latest: 0, episodes: [],
    };
    const bundle = S.backupBundle({
      rows: [row, pendingRow],
      plans: null,
      sources: {
        'bgm:712000': {id: 999999, title: '错配编号应被跳过'},
        'ss:73': {id: 735, title: '午夜车站'},
      },
      updates: {
        'ss:73': {
          confirmed: [4, 2, 2, 99, 10000, -1],
          skipped: [2, 8],
          added: [4, 3],
          baseline: [
            {day: '2026-12-18', ep: 5, sort: 5, eid: 505},
            {day: '2099-01-01', ep: 6, sort: 6, eid: 606},
            {day: '2026-12-19', ep: 10000, sort: 1, eid: 707},
          ],
        },
        'bgm:712000': {confirmed: [1], skipped: [1], added: [1]},
      },
      activity: [],
      statuses: {'orphan:1': 'hold', 'ss:73': 'hold'},
    });
    assert.equal(bundle.format, 'spoilerlock-watchlist-v3');
    assert.equal(bundle.sources['bgm:712000'], undefined);
    assert.deepEqual(bundle.updates['ss:73'], {
      confirmed: [2, 4],
      skipped: [2],
      added: [4],
      baseline: [{day: '2026-12-18', ep: 5, sort: 5, eid: 505}],
    });
    assert.equal(bundle.updates['bgm:712000'], undefined);
    // 兼容前导 UTF-8 BOM 并严格通过 parseBundle。
    const reparsed = S.parseBundle('\uFEFF' + JSON.stringify(bundle));
    assert.equal(reparsed.rows.length, 2);
    assert.equal(reparsed.rows[0].active, false);
    assert.deepEqual(reparsed.statuses, {'ss:73': 'hold'});

    // 4. shelf.parse / parseBundle 拒绝畸形 JSON、数组伪装及超界 baseline 集号。
    assert.throws(() => S.parse('{bad json'), /损坏/);
    assert.throws(() => S.parseBundle('[]'), /追番中心/);
    assert.throws(() => S.parseBundle('{bad json'), /损坏/);
    const badBase = structuredClone(bundle);
    badBase.updates['ss:73'].baseline[0].ep = 10000;
    assert.throws(() => S.parseBundle(JSON.stringify(badBase)));

    // 5. shelf.editPatch 容忍键顺序不同的导入参考校验并忽略原型属性。
    const patched = S.editPatch({
      watchList: [pendingRow],
      watchUpdates: null,
      watchStatuses: null,
      watchNotes: {'bgm:712000': {score: 0, note: '', updatedAt: 1, reference: {status: 'done', episode: 12, total: 24}}},
    }, {
      type: 'edit',
      key: 'bgm:712000',
      number: 0,
      title: '海边电台',
      total: 24,
      clearReference: true,
      before: {title: '海边电台', total: 24, reference: {total: 24, episode: 12, status: 'done'}},
    }, 99);
    assert.equal(patched.watchNotes['bgm:712000'], undefined);

    // 6. shelf.stats 支持 9999 集边界且无堆栈溢出。
    const bigRow = {
      key: 'ss:999', title: '超长番', total: 9999, policy: '', active: false, latest: 9999,
      episodes: Array.from({length: 9999}, (_, i) => ({number: i + 1, path: '/bangumi/play/ss999', at: 0, peak: 0, done: true})),
    };
    assert.deepEqual(S.stats(bigRow), {highest: 9999, completed: 9999, finished: true});
    assert.equal(S.validate([bigRow]).length, 1);

    // 7. shelf.clock 防御负数/NaN；statusOf 忽略原型键。
    assert.equal(S.clock(-5), '0:00');
    assert.equal(S.clock(NaN), '0:00');
    assert.equal(S.statusOf({key: 'toString', total: 0, episodes: []}, {}), 'watching');

    // 8. trial.js 防御 null action、损坏日记录、数组 watch 与溢出。
    assert.equal(T.update(null, null), null);
    const started = T.update(null, {type: 'start'}, 100);
    assert.equal(T.active(started, NaN), false);
    const corrupted = {enabled: true, start: 100, days: {0: {segments: 'bad', total: NaN, hidden: -1, pending: 999, watch: ['x']}}};
    const recovered = T.update(corrupted, {type: 'segment', total: 10, hidden: 2, pending: 1}, 100);
    assert.deepEqual(recovered.days[0], {segments: 1, total: 10, hidden: 2, pending: 1, rating: null});
    const rep = T.report({enabled: true, start: 100, days: {0: {segments: 1e15, total: 1e15, hidden: 1, pending: 1, rating: 'good'}}});
    assert.equal(rep.days[0].segments, 1e15);
    assert.equal(rep.days[0].rating, 'good');

    // 9. preferences.js 拒绝未知键编辑、避免重复注册监听器且未知 riskMode 不输出 undefined。
    let listenerCount = 0;
    const elements = new Map();
    const el = id => {
      if (!elements.has(id)) elements.set(id, {hidden: false, disabled: false, textContent: '', onclick: null});
      return elements.get(id);
    };
    const ctx = {
      document: {getElementById: el},
      navigator: {locks: {request: async (_name, fn) => fn()}},
      chrome: {
        storage: {
          local: {get: async d => ({...d})},
          onChanged: {addListener: () => { listenerCount++; }},
        },
        runtime: {sendMessage: async () => ({ok: true})},
      },
    };
    vm.runInNewContext(
      fs.readFileSync('extension/preferences.js', 'utf8') +
      '\nthis.__p = { PREFERENCE_DEFAULTS, PreferenceDraft, bindPreferenceActions };',
      ctx,
    );
    const {PREFERENCE_DEFAULTS, PreferenceDraft, bindPreferenceActions} = ctx.__p;
    (async () => {
      let refresh = () => {};
      const draft = new PreferenceDraft(PREFERENCE_DEFAULTS, () => refresh());
      refresh = bindPreferenceActions(draft, el('saveBtn'));
      await draft.load();
      await draft.load();
      assert.equal(listenerCount, 1);
      draft.edit('unknownKey', 123);
      assert.equal(draft.pending.size, 0);
      draft.saved.riskMode = 'corrupted';
      draft.pending.set('riskMode', {base: 'protect', value: 'balanced'});
      refresh();
      assert.ok(!el('prefMessage').textContent.includes('undefined'));
      assert.ok(el('prefMessage').textContent.includes('全局策略'));
    })().catch(err => { console.error(err); process.exit(1); });
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)



