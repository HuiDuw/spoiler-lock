"""Bundled anime names, isolated Bangumi lookups and explicit progress binding."""

import json
import subprocess

import pytest

from scripts.build_anime_index import build
from spoiler_lock.config import PROJECT_ROOT


def test_index_keeps_offset_aware_premieres_independent_of_weekly_slots():
    def work(sid, start, weekly=None):
        return {"type": "tv", "title": "Show", "sites": [{"site": "bangumi", "id": str(sid)}],
                "begin": start, "broadcast": weekly}

    raw = {"items": [
        work(1, "2026-04-01T00:30:00+08:00", "R/2026-04-04T23:00:00+09:00/P7D"),
        work(2, "2026-04-01", "R/2026-04-05/P7D"),
        work(3, "2026-04-01T01:30:00"),
        work(4, "2026-01-01T00:00:00.000Z"),
        work(5, None, "R/2026-04-02T03:00Z/P7D"),
    ]}
    by_id = {row[0]: row[2:] for row in build(json.dumps(raw).encode())["items"]}
    assert by_id == {
        1: ["2026-03-31", 0, "2026-04-04T14:00Z", "", "16:30"],
        2: ["2026-04-01", 0, "", ""],
        3: ["2026-04-01", 0, "", ""],
        4: ["2026-01-01", 0, "", "", "00:00"],
        5: ["", 0, "2026-04-02T03:00Z", ""],
    }


def test_anime_index_and_broadcast_dates():
    script = r"""
    const assert = require('node:assert/strict');
    const S = require('./extension/shelf');
    require('./extension/planner');
    require('./extension/catalog');
    const A = AnimeCatalog;
    const raw = require('./extension/assets/anime_index.json');
    assert.equal(raw.license,'CC BY 4.0');
    const list = A.index(raw.items);
    assert.ok(list.length > 6000);
    assert.equal(new Set(list.map(x=>x.item.id)).size,list.length);
    assert.equal(A.search(list,'Case Closed')[0].id,899);
    assert.equal(A.search(list,'400602')[0].media,21087073);
    assert.equal(A.search(list,'葬送的芙莉莲 S02')[0].id,515759);
    assert.equal(A.search(list,'葬送的芙莉莲')[0].id,400602);
    assert.ok(A.search(list,'芙莉莲').length>=2);
    const item = A.source({id:712000,title:"测试",weekly:"2026-12-13T03:00Z",
      summary:'secret',dates:[{day:'2099',ep:1},{day:'2099-01-01',ep:1},{day:'2026-02-30',ep:2},
        {day:'2026-12-13',ep:9,sort:113,name:'secret'}]});
    assert.equal(item.dates.length,1);
    assert.ok(!JSON.stringify(item).includes('secret'));
    assert.equal(A.suggestion(item,'2026-12-12').time,'');
    assert.equal(A.suggestion(item,'2026-12-12').next.sort,113);
    assert.equal(A.suggestion({...item,dates:[]},'2026-12-12').time,'11:00');
    assert.equal(A.suggestion({...item,dates:[]},'2028-12-12'),null);
    assert.equal(A.suggestion({...item,end:'2026-12-01'},'2026-12-12'),null);
    const pending = {key:'bgm:712000',title:item.title,active:false,policy:'',latest:0,total:26,episodes:[]};
    const backup = S.backup([pending]);
    assert.deepEqual(S.parse(JSON.stringify(backup)),[pending]);
    assert.equal(S.stats(pending).highest,0);
    for (const bad of [{latest:1},{active:true},{key:'bgm:0'},{key:'title:test'}])
      assert.throws(()=>S.validate([{...pending,...bad}]));
    """
    subprocess.run(["node", "-e", "process.env.TZ='Asia/Shanghai';\n" + script], cwd=PROJECT_ROOT, check=True)


def test_shelf_lookup_and_binding(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    folder = PROJECT_ROOT / "extension"
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert [url for url in manifest["optional_host_permissions"] if "bgm.tv" in url] == ["https://api.bgm.tv/*"]
    assert manifest["host_permissions"] == []
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={folder}", f"--load-extension={folder}"],
    ) as ctx:
        ctx.set_default_timeout(7000)
        errors = []
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: d.accept())
        page.set_viewport_size({"width": 360, "height": 760})
        page.goto(worker.url.rsplit("/", 1)[0] + "/shelf.html")
        page.evaluate("""() => {
          window.calls = [];
          window.allowed = false;
          chrome.permissions.request = async () => window.allowed;
          const original = window.fetch;
          window.fetch = async (url,opts) => {
            if (!url.startsWith("https://api.bgm.tv/")) return original(url,opts);
            window.calls.push({url,opts});
            if (window.fail) return new Response("",{status:429});
            const subject = {id:712000,type:2,name_cn:"海边电台 第五季",name:"海边电台 伍",
              eps:26,date:"2026-10-18",summary:"秘密剧情"};
            if (url.includes("/search/")) return Response.json({data:[subject,{...subject,id:20,type:1}]});
            if (url.includes("/subjects/")) return Response.json(subject);
            const day = WatchPlanner.dateKey(new Date());
            return Response.json({total:26,data:[
              {type:0,subject_id:712000,ep:9,sort:113,airdate:day,name:"秘密剧情"},
              {type:0,subject_id:712000,ep:10,sort:114,airdate:"2099"},
              {type:1,subject_id:712000,ep:1,sort:1,airdate:day}]});
          };
        }""")
        page.click("#discover")
        page.fill("#query", "芙莉莲")
        pw.expect(page.locator("#matches")).to_contain_text("#400602")
        page.click("#lookup")
        pw.expect(page.locator("#catalogStatus")).to_contain_text("未获联网权限")
        assert page.evaluate("window.calls.length") == 0
        page.evaluate("window.allowed = true")
        page.fill("#query", "海边电台")
        page.click("#lookup")
        pw.expect(page.locator("#matches button")).to_have_count(1)
        page.click("#matches button")
        page.click("#fetchSubject")
        pw.expect(page.locator("#suggested")).to_contain_text("季内第 9 集 / 累计第 113 集")
        calls = page.evaluate("window.calls")
        assert len(calls) == 3
        assert json.loads(calls[0]["opts"]["body"])["keyword"] == "海边电台"
        assert all(c["opts"]["credentials"] == "omit" and c["opts"]["redirect"] == "error" for c in calls)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.click("#applySubject")
        pw.expect(page.locator("#headline")).to_contain_text("1 部作品待看")
        data = worker.evaluate("chrome.storage.local.get(null)")
        assert "秘密剧情" not in str(data)
        assert data["watchList"][0]["total"] == 26
        assert not data["watchList"][0]["episodes"]
        assert len(data["watchSources"]["bgm:712000"]["dates"]) == 1
        with page.expect_download() as downloaded:
            page.click("#export")
        backup = json.loads(downloaded.value.path().read_bytes())
        assert backup["format"] == "spoilerlock-watchlist-v3"
        assert backup["rows"] == data["watchList"]
        assert backup["sources"]["bgm:712000"]["id"] == 712000
        assert "秘密剧情" not in json.dumps(backup, ensure_ascii=False)
        page.click('a[href="#calendar"]')
        pw.expect(page.locator(".slot")).to_contain_text("全天")
        page.click(".slot button")
        assert page.input_value("#time") == ""
        page.fill("#time", "18:15")
        page.click("#savePlan")
        pw.expect(page.locator(".slot")).to_contain_text("18:15")
        page.click('a[href="#library"]')
        worker.evaluate("""async () => {
            const {watchList}=await chrome.storage.local.get('watchList');
            await chrome.storage.local.set({watchList:[...watchList,{
              key:"ss:34",latest:113,title:"海边电台",active:true,total:0,policy:"balanced",
              episodes:[{number:113,at:42,peak:60,path:"/bangumi/play/ss34",done:false}]}]});
        }""")
        pw.expect(page.locator("article")).to_have_count(2)
        page.get_by_text("关联进度", exact=True).click()
        page.evaluate("window.fail = true")
        page.click("#fetchSubject")
        pw.expect(page.locator("#catalogStatus")).to_contain_text("过于频繁")
        page.select_option("#attach", "ss:34")
        pw.expect(page.locator("#fillBox")).to_be_hidden()
        page.click("#applySubject")
        pw.expect(page.locator("article")).to_have_count(1)
        data = worker.evaluate("chrome.storage.local.get(null)")
        assert list(data["watchSources"]) == ["ss:34"]
        assert data["watchPlans"]["ss:34"]["time"] == "18:15"
        assert data["watchList"][0]["total"] == 0
        assert data["watchList"][0]["episodes"][0]["at"] == 42
        page.get_by_text("资料", exact=True).click()
        page.click("#unbind")
        pw.expect(page.locator("#notice")).to_contain_text("已解除关联")
        assert worker.evaluate("chrome.storage.local.get('watchSources')")["watchSources"] == {}
        page.set_input_files("#file", downloaded.value.path())
        page.click("#restoreConfirm")
        pw.expect(page.locator("#notice")).to_contain_text("已导入 1 部作品")
        page.click('[data-filter="pending"]')
        pw.expect(page.locator("article")).to_have_count(1)
        page.get_by_text("关联进度", exact=True).click()
        pw.expect(page.locator("#subjectInfo")).to_contain_text("#712000")
        assert not errors


def test_long_series_player_does_not_record_previews(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    folder = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={folder}", f"--load-extension={folder}"],
    ) as ctx:
        ctx.set_default_timeout(7500)
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        page = ctx.new_page()
        page.on("dialog", lambda d: d.accept())
        page.route("https://www.bilibili.com/bangumi/play/**", lambda route: route.fulfill(
            body="<title>风之桥 第1283话</title><body><video></video></body>", content_type="text/html; charset=utf-8"))
        page.goto("https://www.bilibili.com/bangumi/play/ss321")
        page.click("#sl-fab")
        page.click("#sl-follow")
        pw.expect(page.locator("#sl-follow")).to_have_text("记录到这里")
        page.evaluate("document.title = '风之桥 第1284话 预告'")
        pw.expect(page.locator("#sl-follow")).to_be_disabled()
        row = worker.evaluate("chrome.storage.local.get('watchList')")["watchList"][0]
        assert (row["key"], row["latest"]) == ("ss:321", 1283)
        page.evaluate("document.title = '风之桥 第1284话'")
        pw.expect(page.locator("#sl-follow")).to_be_enabled()
        page.click("#sl-follow")
        pw.expect(page.locator("#sl-watch-note")).to_contain_text("第 1284 集")
        page.evaluate("history.pushState({}, '', '/bangumi/play/ss322'); document.title = '风之桥 第1话'")
        pw.expect(page.locator("#sl-follow")).to_have_text("＋ 加入追番")
        assert len(worker.evaluate("chrome.storage.local.get('watchList')")["watchList"]) == 1


def test_catalog_xml_comments_csv_quotes_and_fetch_guards():
    """回归验证 XML 注释剥离、CSV 引号嗅探/未闭合恢复以及非 JSON/limit 校验。"""
    script = r"""
    const assert = require('node:assert/strict');
    require('./extension/planner');
    require('./extension/catalog');
    const A = AnimeCatalog;
    const index = A.index([
      [100, ['星光列车', 'Star Train'], '2024-01-01'],
      [200, ['海边电台', 'Beach Radio'], '2025-04-01'],
    ]);

    // 1. parseMalXml：剥离注释中的伪 <anime> 与标签内注释，保留 CDATA 内的 <!-- 字面量。
    const xml = `<?xml version="1.0"?>
    <myanimelist>
      <!--
      <anime><series_title>被注释掉的星光列车</series_title><my_watched_episodes>9</my_watched_episodes></anime>
      -->
      <anime id="1">
        <series_title>  <![CDATA[海边电台]]>  </series_title>
        <my_watched_episodes>5<!-- 注释数字99 --></my_watched_episodes>
        <series_episodes>12</series_episodes>
        <my_comments><![CDATA[保留 <!-- 字面量 &amp; 不二次解码]]></my_comments>
      </anime>
      <anime/><anime>
        <series_title>星光列车</series_title>
        <my_watched_episodes>12</my_watched_episodes>
        <my_status>Completed</my_status>
      </anime>
    </myanimelist>`;
    const parsedXml = A.parseMalXml(xml, index, 10);
    assert.equal(parsedXml.totalParsed, 2);
    assert.equal(parsedXml.entries.length, 2);
    assert.equal(parsedXml.entries[0].matched.id, 200);
    assert.equal(parsedXml.entries[0].watchedEp, 5);
    assert.equal(parsedXml.entries[0].note, '保留 <!-- 字面量 &amp; 不二次解码');
    assert.equal(parsedXml.entries[1].matched.id, 100);
    assert.equal(parsedXml.entries[1].status, 'done');

    // 2. parseCsvWatchlist：表头引号内含 \t 时仍按逗号分隔。
    const csvWithQuotedTab = '"标题\t\t\t备注",进度,评分\n海边电台,4/12,8\n星光列车,12,9';
    const parsedTab = A.parseCsvWatchlist(csvWithQuotedTab, index);
    assert.equal(parsedTab.entries.length, 2);
    assert.equal(parsedTab.entries[0].matched.id, 200);
    assert.equal(parsedTab.entries[0].watchedEp, 4);
    assert.equal(parsedTab.entries[0].totalHint, 12);
    assert.equal(parsedTab.entries[0].score, 8);
    assert.equal(parsedTab.entries[1].matched.id, 100);

    // 3. parseCsvWatchlist：未闭合引号不吞并后续行，且合法多行引号单元格仍完整解析。
    const csvUnclosed = '标题,进度,短评\n"海边电台,4\n星光列车,12,好片\n"海边电台",6,"正常,短评"';
    const parsedUnclosed = A.parseCsvWatchlist(csvUnclosed, index);
    assert.equal(parsedUnclosed.entries.length, 3);
    assert.equal(parsedUnclosed.entries[1].matched.id, 100);
    assert.equal(parsedUnclosed.entries[1].watchedEp, 12);
    assert.equal(parsedUnclosed.entries[2].matched.id, 200);
    assert.equal(parsedUnclosed.entries[2].note, '正常,短评');

    const csvMultiline = '标题,进度,短评\n海边电台,4,"第一行\n第二行"\n星光列车,12,完成';
    const parsedMultiline = A.parseCsvWatchlist(csvMultiline, index);
    assert.equal(parsedMultiline.entries.length, 2);
    assert.equal(parsedMultiline.entries[0].note, '第一行 第二行');
    assert.equal(parsedMultiline.entries[1].matched.id, 100);

    // 4. exportWatchlistMarkdown：忽略 null 条目与原型属性，有效统计总追番数。
    const md = A.exportWatchlistMarkdown([null, {key:'bgm:100', title:'星光列车', total:12, latest:0, episodes:[], active:false, policy:''}], {}, {});
    assert.ok(md.includes('**总追番**：1 部'));

    // 5. collections() / fetchJSON()：校验 Content-Type、畸形 JSON 200 与 json.limit。
    (async () => {
      const origFetch = globalThis.fetch;
      try {
        globalThis.fetch = async () => new Response('<html>portal</html>', {status: 200, headers: {'content-type': 'text/html'}});
        await assert.rejects(() => A.collections('demo_user', 0, 0, () => null), /非 JSON/);

        globalThis.fetch = async () => new Response('{broken', {status: 200, headers: {'content-type': 'application/json; charset=utf-8'}});
        await assert.rejects(() => A.collections('demo_user', 0, 0, () => null), /格式异常/);

        globalThis.fetch = async () => Response.json({data: [], total: 0, offset: 0, limit: 20});
        await assert.rejects(() => A.collections('demo_user', 0, 0, () => null), /分页格式变化/);

        globalThis.fetch = async () => Response.json({data: [], total: 0, offset: 0, limit: 50});
        const ok = await A.collections('demo_user', 0, 0, () => null);
        assert.deepEqual(ok, {items: [], skipped: 0, total: 0, offset: 0, end: 0, next: null});
      } finally {
        globalThis.fetch = origFetch;
      }
    })().catch(err => { console.error(err); process.exit(1); });
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)
