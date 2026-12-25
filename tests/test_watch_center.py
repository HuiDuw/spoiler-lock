"""Local watch-center workflows exercised with an isolated MV3 profile."""

import os
import subprocess

from spoiler_lock.config import PROJECT_ROOT


def test_dashboard_counts_evidence_and_dates_separately():
    script = r"""
    const assert = require('node:assert/strict');
    const S = require('./extension/shelf'), P = require('./extension/planner');
    require('./extension/updates');
    const now = new Date(2026,11,14,23,59), today = P.dateKey(now), tomorrow = P.dateKey(P.day(now,1));
    const ep = (number,done=false) => ({number,done,at:12,peak:60,path:'/video/BV123?p='+number});
    const row = (key,latest,...episodes) => ({key,title:key,latest,episodes,active:!!latest,total:0,policy:''});
    const rows = [
      {...row('ss:1',2,ep(2,true)),total:0},
      row('ss:2',6,ep(4),ep(8),ep(6,true),ep(10)),
      {...row('ss:3',11,ep(11),ep(12)),active:false},
      row('bgm:4',0),row('ss:5',9,ep(9)),row('ss:6',3,ep(3)),
      { ...row('ss:7',1,{...ep(1,true),path:'/video/BV1'}),total:1 }
    ];
    S.validate(rows);
    const sources = Object.fromEntries(rows.map(r=>[r.key,{checked:today,dates:[
      {day:today,ep:13,sort:113},{day:today,ep:13,sort:113},{day:today,ep:14,sort:114},
      {day:tomorrow,ep:15,sort:115}]}]));
    const updates = {'ss:2':{confirmed:[2,3,4,5,6,7],skipped:[3,10]},'ss:5':{confirmed:[1,2]}};
    const statuses = {'ss:5':'hold','ss:6':'dropped'};
    const plans = {
      'ss:1':{days:[1],time:'19:15',lead:0},'ss:2':{days:[2],time:'00:01',lead:0}
    };
    const initial = structuredClone({rows,sources,updates,plans,statuses});
    const board = t => WatchUpdates.dashboard(rows,sources,updates,plans,statuses,t);
    const {report,resume,catchup,missing,agenda} = board(now);
    assert.deepEqual(resume.map(x=>x.episode.number),[8,11]); // latest completed, skipped and reordered backup
    assert.equal(S.link(resume[0].episode),'https://www.bilibili.com/video/BV123?p=8&t=12');
    assert.deepEqual(catchup.map(x=>x.numbers),[[2,5,7]]);
    assert.equal(missing,3);
    assert.equal(report.unseen,missing+resume.reduce((sum,x)=>sum+x.episodes.length,0));
    assert.deepEqual(agenda.map(x=>x.row.key),['ss:3','bgm:4','ss:1']);
    assert.equal(agenda[0].records.length,2);
    assert.equal(agenda[2].records.length,0);
    assert.equal(agenda[2].plan.time,'19:15');
    assert.equal(report.pending,1);
    assert.deepEqual(board(P.day(now,1)).agenda.map(x=>x.row.key),['ss:3','bgm:4','ss:2']);
    assert.deepEqual({rows,sources,updates,plans,statuses},initial);
    assert.equal(WatchUpdates.dashboard([],{}, {},{}, {},now).resume.length,0);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_local_season_ordering_is_explainable_and_non_destructive():
    script = r"""
    const assert = require("node:assert/strict");
    require("./extension/catalog");
    const S = require("./extension/seasons");
    const catalog = S.prepare(AnimeCatalog.index([
      [11,["海边日记 第一季","Seaside S1"],"2025-12-31"],
      [12,["海边日记 第二季","Seaside S2"],"2026-01-01",0,"2026-01-01T14:00Z"],
      [13,["另一座城"],"2026-03-31"],
      [14,["在片单里"],"2026-01-02"],
      [15,["未定档"],""], [16,["春季"],"2026-04-01"]
    ]));
    const state = {rows:[{key:"ss:7",title:"海边日记",episodes:[{}]}, {key:"bgm:14",title:"在片单里",episodes:[]}],
      sources:{"ss:7":{id:11}}, notes:{"ss:7":{score:9}}, plans:{"ss:7":{days:[new Date("2026-01-01T14:00Z").getDay()]}}};
    const before = structuredClone(state), now = new Date(2026,2,30), season = S.quarter(now);
    const list = opts => S.browse(catalog,state,{season,now,...opts});
    const {results,owned,unknown,interests} = list();
    assert.deepEqual(results.map(x=>x.item.id),[12,13]);
    assert.equal(results[0].reasons.length,2);
    assert.equal(owned,1); assert.equal(unknown,1); assert.equal(interests,1);
    assert.equal(list({query:"SEASIDE S02"}).results[0].item.id,12);
    assert.equal(list({day:-1,hide:false}).results.length,2);
    assert.equal(list({sort:"date"}).interests,0);
    assert.equal(list({season:season+1}).results[0].item.id,16);
    assert.deepEqual(before,state);
    state.statuses={"ss:7":"dropped"};
    assert.equal(list().results[0].item.id,13);
    assert.equal(list().interests,0);
    state.statuses={};
    state.notes["ss:7"].score=3;
    assert.equal(list().interests,0);
    // Source-date quarters must remain independent from weekly wall-clock conversion.
    const boundary = S.prepare(AnimeCatalog.index([
      [31,["凌晨放送"],"2026-01-01",0,"2025-12-31T16:30Z"]
    ]));
    const [one] = boundary.seasons.get(season);
    const when = new Date("2025-12-31T16:30Z");
    assert.equal(one.weekday,when.getDay());
    assert.equal(one.time,`${String(when.getHours()).padStart(2,"0")}:30`);
    """
    for zone in ("Asia/Shanghai", "America/Los_Angeles"):
        subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, env={**os.environ, "TZ": zone}, check=True)


def test_local_premiere_dates_sort_within_fixed_source_quarters():
    script = r"""
    const assert = require("node:assert/strict");
    require("./extension/catalog");
    const S = require("./extension/seasons");
    const east = process.env.TZ === "Asia/Shanghai";
    const rows = [
      [1,["月末首播"],"2026-03-31",0,"2026-04-04T14:00Z","","16:30"],
      [2,["旧版日期"],"2026-03-31",0,"2026-03-31T16:30Z",""],
      [3,["跨年"],"2026-01-01",0,"","","00:30"],
      [4,["无效时刻"],"2026-02-28",0,"","","24:01"],
      [5,["未定"],"",0,"2026-03-01T16:30Z","","16:30"],
      [6,["次月"],"2026-02-28",0,"","","16:00"],
      [7,["无周播"],"2026-03-01",0,"","","03:00"]
    ];
    const index = AnimeCatalog.index(rows), catalog = S.prepare(index);
    const now = new Date(2026,2,31,23,58), season = S.quarter(now);
    const browse = sort => S.browse(catalog,{rows:[]},{season,now,sort}).results;
    const list = browse("match");
    const entry = id => list.find(r=>r.item.id===id);
    assert.equal(list.length,6);
    assert.equal(entry(1).startDay,east ? "2026-04-01" : "2026-03-31");
    assert.equal(entry(1).weekday,6);
    assert.equal(entry(1).time,east ? "22:00" : "07:00");
    assert.equal(entry(1).distance,east ? 86400000 : 0);
    assert.equal(entry(2).startDay,"2026-03-31");
    assert.equal(entry(3).startDay,east ? "2026-01-01" : "2025-12-31");
    assert.equal(entry(4).startDay,"2026-02-28");
    assert.equal(entry(6).startDay,east ? "2026-03-01" : "2026-02-28");
    assert.equal(entry(7).startDay,east ? "2026-03-01" : "2026-02-28");
    assert.equal(entry(7).weekday,-1);
    assert.equal(list[0].item.id,east ? 2 : 1);
    assert.equal(browse("date").at(-1).item.id,east ? 1 : 2);
    for (const row of list) {
      assert.equal(S.sourceQuarter(row.item.start),season);
      assert.equal(row.item.start,rows[row.item.id-1][2]);
      assert.ok(!("premiere" in row.item) && !("startDay" in row.item));
    }
    """
    for zone in ("Asia/Shanghai", "America/Los_Angeles"):
        subprocess.run(["node", "-e", f"process.env.TZ='{zone}';\n" + script], cwd=PROJECT_ROOT, check=True)


def test_discovery_midnight_and_cross_year_marks_keep_original_quarter(center):
    expect, worker, open_page = center
    page = open_page("shelf.html#season")
    expect(page.locator("#seasonSelect")).to_be_enabled()
    page.select_option("#seasonSelect", str(2026 * 4 + 3))
    page.fill("#seasonQuery", "358769")
    card = page.locator('.seasonCard[data-subject="358769"]')
    expect(card.locator("strong")).to_have_text("10 / 16 开播")
    expect(card).to_contain_text("每周五 00:00")
    card.locator(".cta").click()
    expect(page.locator("#notice")).to_contain_text("加入待看")
    saved = worker.evaluate("chrome.storage.local.get(null)")
    source = saved["watchSources"]["bgm:358769"]
    assert source["start"] == "2026-10-15" and source["weekly"] == "2026-10-15T16:00Z"
    assert "premiere" not in source and "startDay" not in source
    assert not saved.get("watchPlans") and not saved["watchList"][0]["episodes"]
    page.select_option("#seasonSelect", str(2025 * 4 + 3))
    page.fill("#seasonQuery", "618795")
    card = page.locator('.seasonCard[data-subject="618795"]')
    expect(card.locator("strong")).to_have_text("2026-01-01 开播")
    card.locator('[data-vote="like"]').click()
    expect(page.locator("#undoSeasonVote")).to_be_visible()
    page.click("#nextSeason")
    page.click("#openSeasonPrefs")
    page.click("#prefVotes .locateSeason")
    expect(page.locator("#seasonLabel")).to_have_text("2025 年 秋季")
    expect(card.locator("strong")).to_have_text("2026-01-01 开播")


def test_season_view_filters_adds_once_and_never_fakes_progress(center):
    expect, worker, open_page = center
    page = open_page("shelf.html#season")
    expect(page.locator("#seasonSelect")).to_be_enabled()
    page.select_option("#seasonSelect", str(2026 * 4 + 3))
    expect(page.locator("#seasonLabel")).to_have_text("2026 年 秋季")
    expect(page.locator(".seasonCard")).to_have_count(18)
    page.click("#seasonMore")
    expect(page.locator(".seasonCard")).to_have_count(36)
    page.click("#seasonDays button:nth-child(2)")
    expect(page.locator("#seasonDays button:nth-child(2)")).to_have_attribute("aria-pressed", "true")
    page.click("#resetSeason")
    first = page.locator(".seasonCard").first
    subject = first.get_attribute("data-subject")
    title = first.locator("h2").inner_text()
    page.fill("#seasonQuery", subject)
    expect(page.locator(".seasonCard")).to_have_count(1)
    first.locator("button").first.click()
    expect(page.locator("#subjectTitle")).to_have_text(title)
    page.click("#exitCatalog")
    first.locator("button.cta").click()
    expect(page.locator("#notice")).to_contain_text("加入待看")
    expect(page.locator(".seasonCard")).to_have_count(0)
    page.uncheck("#seasonHide")
    expect(first.locator("button.cta")).to_be_disabled()
    data = worker.evaluate("chrome.storage.local.get(null)")
    assert data["watchList"] == [dict(key=f"bgm:{subject}", title=title, active=False, total=0,
                                      episodes=[], latest=0, policy="")]
    assert not data["watchSources"][f"bgm:{subject}"]["checked"]
    page.click("#prevSeason")
    expect(page.locator("#seasonLabel")).to_have_text("2026 年 夏季")
    page.click("#resetSeason")
    page.set_viewport_size({"width": 360, "height": 760})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.click('.views a[href="#library"]')
    expect(page.locator("#cards")).to_contain_text(title)
    for view in ("library", "calendar", "stats", "updates", "queue"):
        page.click(f'.views a[href="#{view}"]')
        expect(page.locator(f"#{view}View")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), view


def test_rejected_edit_is_atomic_and_tabs_preserve_unrelated_edits(center):
    expect, worker, open_page = center
    worker.evaluate("""() => chrome.storage.local.set({
      watchList:[{key:'ss:7',title:'星轨列车',total:12,policy:'',active:true,latest:2,
        episodes:[{number:2,path:'/bangumi/play/ep402',at:529,peak:550,done:false}]}],
      watchNotes:{'ss:7':{score:9,note:'等周末再看',updatedAt:1}},
      watchUpdates:{'ss:7':{confirmed:[1,2,3,4,5]}}
    })""")
    page, other = open_page(), open_page()
    before = worker.evaluate("chrome.storage.local.get(null)")
    page.click("#manage")
    page.fill("#total", "4")
    page.fill("#workNote", "不应保存的短评")
    page.select_option("#workStatus", "dropped")
    expect(page.locator("#active")).to_be_disabled()
    page.click("#save")
    expect(page.locator("#error")).to_contain_text("总集数不能小于")
    assert worker.evaluate("chrome.storage.local.get(null)") == before
    page.click("#close")

    page.click("#manage")
    other.click("#manage")
    page.fill("#workNote", "修改过的观后感")
    page.click("#save")
    expect(other.locator("#cards")).to_contain_text("修改过的观后感")
    other.fill("#workNote", "另一份短评")
    other.click("#save")
    expect(other.locator("#error")).to_contain_text("其他页面")
    other.fill("#workNote", "等周末再看")
    other.select_option("#workScore", "7")
    other.click("#save")
    expect(other.locator("#editor")).to_be_hidden()
    saved = worker.evaluate("chrome.storage.local.get(null)")
    assert saved["watchNotes"]["ss:7"]["note"] == "修改过的观后感"
    assert saved["watchNotes"]["ss:7"]["score"] == 7
    assert saved["watchList"] == before["watchList"]


def test_pending_editor_and_merge_respect_pause(center):
    expect, worker, open_page = center
    worker.evaluate("""() => chrome.storage.local.set({
      watchList:[
        {key:'bgm:28',title:'海岸来信',total:0,policy:'',active:false,latest:0,episodes:[]},
        {key:'ss:55',title:'播放记录',total:0,policy:'',active:true,latest:3,
          episodes:[{number:3,path:'/video/BV31',at:33,peak:66,done:false}]}
      ],
      watchSources:{'bgm:28':{id:28,title:'海岸来信',dates:[],checked:'',eps:12}},
      watchStatuses:{'bgm:28':'dropped'}
    })""")
    page = open_page()
    page.on("dialog", lambda d: d.accept())
    page.click('[data-filter="pending"]')
    expect(page.locator("article")).to_have_count(0)
    page.click('[data-filter="dropped"]')
    page.locator("article").get_by_role("button", name="管理", exact=True).click()
    expect(page.locator("#ep")).to_be_hidden()
    expect(page.locator("#active")).to_be_hidden()
    page.select_option("#workScore", "9")
    page.fill("#workNote", "暑假补完")
    page.select_option("#workStatus", "hold")
    page.click("#save")
    expect(page.locator("#editor")).to_be_hidden()
    page.click('[data-filter="hold"]')
    expect(page.locator("article")).to_contain_text("暑假补完")
    assert worker.evaluate("async () => (await chrome.storage.local.get('watchList')).watchList[0].episodes") == []
    page.get_by_role("button", name="关联进度").click()
    page.select_option("#attach", "ss:55")
    page.click("#applySubject")
    expect(page.locator("#catalog")).to_be_hidden()
    saved = worker.evaluate("chrome.storage.local.get(null)")
    assert len(saved["watchList"]) == 1
    assert saved["watchList"][0]["episodes"][0]["at"] == 33
    assert saved["watchList"][0]["active"] is False
    assert saved["watchStatuses"] == {"ss:55": "hold"}
    assert saved["watchNotes"]["ss:55"]["note"] == "暑假补完"
    assert "bgm:28" not in saved["watchNotes"]


def test_daily_resume_undo_and_stale_player_guard(center):
    expect, worker, open_page = center
    worker.evaluate("""() => {
      const ep = (number,at,done=false) => ({number,at,done,peak:at+5,path:'/bangumi/play/ep'+(70+number)});
      return chrome.storage.local.set({
        watchList:[
          {key:'ss:9',title:'一集完结',total:1,policy:'',active:true,latest:1,episodes:[ep(1,300,true)]},
          {key:'ss:10',title:'星轨列车',total:12,policy:'',active:true,latest:3,
           episodes:[ep(1,100),ep(2,529),ep(3,1402,true)]}
        ],
        watchUpdates:{'ss:10':{confirmed:[2,3,5,6],skipped:[6]}},
        watchPlans:{'ss:10':{days:[new Date().getDay()],time:'20:00',notify:false,lead:0}},
        watchSources:{'ss:10':{id:17,checked:WatchPlanner.dateKey(new Date()),
          dates:[{day:WatchPlanner.dateKey(new Date()),ep:9,sort:109}]}},
      });
    }""")
    initial = worker.evaluate("chrome.storage.local.get(null)")
    popup, page = open_page("popup.html"), open_page()
    resume_url = "https://www.bilibili.com/bangumi/play/ep72?t=529"
    expect(popup.locator("#lastShow")).to_have_attribute("href", resume_url)
    expect(popup.locator("#todayHint")).to_contain_text("待补 1 集")
    expect(page.locator("#continue")).to_have_attribute("href", resume_url)
    expect(page.locator("article", has_text="星轨列车").get_by_text("继续观看")).to_have_attribute("href", resume_url)
    page.click("#queueHint")
    expect(page.locator("#resumeList .queuePlay")).to_have_attribute("href", resume_url)
    expect(page.locator("#catchupList")).to_contain_text("第 5 集")
    expect(page.locator("#catchupList a")).to_have_attribute("href", "https://www.bilibili.com/bangumi/play/ss10")
    expect(page.locator("#agendaList")).to_contain_text("20:00")
    expect(page.locator("#agendaList")).not_to_contain_text("109")
    expect(page.locator("#agendaCount")).to_have_text("1 部")
    for width in [320, 360, 768, 1024]:
        page.set_viewport_size({"width": width, "height": 750})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.select_option("#resumeList select", "1")
    expect(page.locator("#resumeList .queuePlay")).to_have_attribute(
        "href", "https://www.bilibili.com/bangumi/play/ep71?t=100")
    page.locator("#resumeList").get_by_text("管理", exact=True).click()
    expect(page.locator("#ep")).to_have_value("1")
    page.click("#close")
    assert worker.evaluate("chrome.storage.local.get(null)") == initial
    mark = page.locator("#resumeList").get_by_text("标记看完", exact=True)
    mark.click()
    expect(page.locator("#queueMessage")).to_contain_text("第 1 集已标记看完")
    expect(page.locator("#resumeList select")).to_have_count(0)
    page.click("#queueMessage button")
    expect(page.locator("#queueMessage")).to_contain_text("已恢复为未看完")
    assert worker.evaluate("chrome.storage.local.get(null)") == initial
    mark.click()
    expect(page.locator("#queueMessage")).to_contain_text("第 2 集已标记看完")
    expect(popup.locator("#lastShow")).to_contain_text("第 1 集")
    worker.evaluate("""async () => {
      const {watchList} = await chrome.storage.local.get('watchList');
      watchList[1].episodes[1].at = 10;
      await chrome.storage.local.set({watchList});
    }""")
    page.click("#queueMessage button")
    expect(page.locator("#queueMessage")).to_contain_text("记录已变化")
    after = worker.evaluate("chrome.storage.local.get(null)")
    assert after["watchList"][1]["episodes"][1]["done"] is True
    assert after["watchList"][1]["episodes"][1]["at"] == 10
    assert after["watchList"][1]["latest"] == 3
    assert after["watchUpdates"] == initial["watchUpdates"]
    mark.click()
    expect(popup.locator("#lastShow")).to_be_hidden()
    page.click('a[href="#library"]')
    expect(page.locator("#continue")).to_have_attribute("href", "#queue/catchup")
    page.click("#continue")
    expect(page.locator("#queueMessage")).to_be_empty()
    expect(page.locator("#agendaGroup")).to_be_hidden()
    page.locator("#catchupList").get_by_text("核对正片").click()
    page.fill("#skipped", "5,6")
    page.click("#saveCheck")
    expect(page.locator("#queueEmpty")).to_contain_text("暂无已核对的待补正片")
    expect(popup.locator("#todayHint")).not_to_contain_text("待补")


def test_today_all_paused_then_no_records(center):
    expect, worker, open_page = center
    worker.evaluate("""() => chrome.storage.local.set({
      watchList:[{key:'ss:73',title:'暂停的作品',total:12,policy:'',active:false,latest:4,
        episodes:[{number:4,path:'/video/BV31',at:33,peak:66,done:false}]}],
      watchUpdates:{'ss:73':{confirmed:[1,2,3,4,5]}},
      watchStatuses:{'ss:73':'hold'}
    })""")
    page = open_page()
    expect(page.locator("#headline")).to_have_text("暂时没有在追的作品")
    expect(page.locator("#queueHint")).to_be_hidden()
    page.click('.views a[href="#queue"]')
    expect(page.locator("#queueEmpty")).to_contain_text("今天没有")
    expect(page.locator("#queueView")).not_to_contain_text("暂停的作品")
    worker.evaluate("chrome.storage.local.clear()")
    expect(page.locator("#queueEmpty")).to_contain_text("片单还是空的")
    page.click("#queueEmpty a")
    expect(page.locator("#empty")).to_be_visible()


def test_import_reference_roundtrip_and_five_statuses():
    script = r"""
    const assert = require('node:assert/strict');
    const S = require('./extension/shelf');
    require('./extension/catalog');
    const C = AnimeCatalog;
    const card = require('./extension/watch_card');
    const index = C.index([[100,['列车 第一季','列车'],'2020-10-10'],[200,['列车 第二季','列车'],'2022-10-10']]);
    const [ambiguous,exact] = C.parseBatchLines('列车 1/2\n列车 S02',index);
    assert.equal(ambiguous.matched,null);
    assert.equal(ambiguous.candidates.length,2);
    assert.equal(exact.matched.id,200);
    const [bad,good] = C.parseCsvWatchlist('标题,进度\n列车,12.5\n列车,第１２集',index).entries;
    assert.equal(bad.watchedEp,0);
    assert.equal(good.watchedEp,12);
    const row = {title:'列车',key:'bgm:100',total:12,latest:0,active:false,policy:'',episodes:[]};
    const reference = {status:'done',episode:12,total:12};
    const bundle = S.backupBundle({rows:[row],notes:{'bgm:100':{reference}}});
    assert.equal(bundle.format,'spoilerlock-watchlist-v3');
    const restored = S.parseBundle(JSON.stringify(bundle));
    assert.deepEqual(restored.notes[row.key].reference,reference);
    assert.deepEqual(restored.rows[0].episodes,[]);
    assert.equal(S.statusOf(restored.rows[0]),'pending');
    const text = C.exportWatchlistMarkdown(restored.rows,{},restored.notes);
    assert.ok(text.includes('## 待看（1 部）') && text.includes('导入参考 · 已看完 · 12/12 集'));
    for (const change of [{episode:-1},{episode:10000},{episode:1.5},{total:'12'},{url:'x'},{status:'other'}]) {
      const invalid = structuredClone(bundle);
      Object.assign(invalid.notes[row.key].reference,change);
      assert.throws(()=>S.parseBundle(JSON.stringify(invalid)));
      assert.throws(()=>S.backupBundle(invalid));
    }
    const played = (key,done) => ({...row,key,total:1,latest:1,episodes:[{number:1,done}]});
    const rows = [row,played('ss:1',true),played('ss:2',false),played('ss:3',true),played('ss:4',false)];
    const statuses = {'ss:3':'hold','ss:4':'dropped'};
    const s = card.buildSummary({rows,statuses});
    assert.deepEqual([s.pendingShows,s.finishedShows,s.activeShows,s.holdShows,s.droppedShows],[1,1,1,1,1]);
    assert.equal(s.completedEps,2);
    assert.deepEqual(rows.map(r=>S.statusOf(r,statuses)),['pending','done','watching','hold','dropped']);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_batch_season_choice_dedup_and_private_reference(center):
    expect, worker, open_page = center
    worker.evaluate("""() => chrome.storage.local.set({
      watchList:[{key:'ss:10',title:'已追作品',total:0,policy:'',active:true,latest:3,
        episodes:[{number:3,path:'/video/BV123',at:90,peak:100,done:false}]}],
      watchSources:{'ss:10':{id:10380,title:'命运石之门',checked:'',dates:[]}},
      watchNotes:{'ss:10':{note:'原短评',score:9,updatedAt:1}}
    })""")
    page = open_page()
    page.set_viewport_size({"width": 360, "height": 740})
    page.on("dialog", lambda d: d.accept())
    page.click("#batchImport")
    page.fill("#batchInput", "芙莉莲 8/28\n命运石之门\n孤独摇滚 3/12\n孤独摇滚！")
    page.click("#previewBatch")
    status = page.locator("#batchStatus")
    expect(status).to_contain_text("可新增 1 部，待选择 1 条")
    expect(page.locator("#batchMatches")).to_contain_text("本次重复")
    expect(page.locator("#batchMatches")).to_contain_text("已在片单")
    expect(page.locator(".batch-row").first.locator("select")).to_have_value("")
    page.locator(".batch-row").first.locator("select").select_option("400602")
    expect(status).to_contain_text("可新增 2 部")
    assert page.locator("#batchDialog").evaluate("d=>d.scrollWidth <= d.clientWidth")
    page.fill("#batchInput", "芙莉莲 8/28")
    expect(page.locator("#confirmBatch")).to_be_disabled()
    page.click("#previewBatch")
    page.select_option(".batch-row select", "400602")
    page.click("#confirmBatch")
    expect(page.locator("#notice")).to_contain_text("新增 1 部")
    records = worker.evaluate("chrome.storage.local.get(null)")
    assert [r["key"] for r in records["watchList"]] == ["ss:10", "bgm:400602"]
    assert records["watchNotes"]["bgm:400602"]["reference"] == {"episode": 8, "total": 28, "status": ""}
    assert records["watchList"][1]["episodes"] == []
    expect(page.locator("#cards")).to_contain_text("导入参考 · 8/28 集")
    page.get_by_text("关联进度", exact=True).click()
    page.select_option("#attach", "ss:10")
    page.click("#applySubject")
    expect(page.locator("#catalog")).to_be_hidden()
    expect(page.locator("article")).to_have_count(1)
    expect(page.locator("#cards")).to_contain_text("导入参考 · 8/28 集")
    page.click("#manage")
    page.select_option("#workScore", "7")
    page.click("#save")
    expect(page.locator("#editor")).to_be_hidden()
    stored = worker.evaluate("chrome.storage.local.get(null)")
    saved = stored["watchNotes"]["ss:10"]
    assert saved["reference"]["episode"] == 8 and saved["note"] == "原短评" and saved["score"] == 7
    assert stored["watchList"][0]["episodes"] == records["watchList"][0]["episodes"]
    assert "bgm:400602" not in stored["watchNotes"]
    page.click("#manage")
    page.check("#clearReference")
    page.click("#save")
    expect(page.locator("#cards")).not_to_contain_text("导入参考")
    assert "reference" not in worker.evaluate("chrome.storage.local.get('watchNotes')")["watchNotes"]["ss:10"]


def test_batch_file_preview_limits_and_late_duplicate(center):
    expect, worker, open_page = center
    page = open_page()
    page.click("#batchImport")

    def upload(name, data):
        page.set_input_files("#externalFileInput", {"name": name, "mimeType": "text/plain", "buffer": data.encode()})

    upload("shows.txt", "孤独摇滚 第8集\n奇巧计程车")
    expect(page.locator("#batchStatus")).to_contain_text("可新增 2 部")
    upload("large.csv", "a" * 2_000_001)
    expect(page.locator("#batchStatus")).to_contain_text("文件过大")
    expect(page.locator("#confirmBatch")).to_be_disabled()
    upload("shows.csv", "标题,状态,进度,短评\n孤独摇滚,已看完,12/12,暂存评论\n奇巧计程车,在看,3/13,试试")
    expect(page.locator("#batchStatus")).to_contain_text("可新增 2 部")
    expect(page.locator("#batchMatches")).to_contain_text("已看完 · 12/12 集")
    # Binding in a different tab after preview must also be respected by the worker.
    worker.evaluate("""() => chrome.storage.local.set({
      watchList:[{key:'ss:15',title:'已关联',total:0,policy:'',active:true,latest:3,
        episodes:[{number:3,path:'/video/BV123',at:90,peak:100,done:false}]}],
      watchSources:{'ss:15':{id:325285,title:'奇巧计程车',checked:'',dates:[]}}
    })""")
    page.click("#confirmBatch")
    expect(page.locator("#notice")).to_contain_text("新增 1 部待看，跳过 1 部")
    data = worker.evaluate("chrome.storage.local.get(null)")
    assert [row["key"] for row in data["watchList"]] == ["ss:15", "bgm:328609"]
    assert data["watchNotes"]["bgm:328609"]["reference"]["status"] == "done"
    assert data["watchNotes"]["bgm:328609"]["note"] == "暂存评论"
    assert data["watchList"][1]["latest"] == 0 and not data["watchList"][1]["episodes"]
    assert "watchUpdates" not in data


def test_queue_clears_undo_feedback_when_work_is_muted(center):
    expect, worker, open_page = center
    worker.evaluate("""() => {
      const ep = (number,at,done=false) => ({number,at,done,peak:at+5,path:'/bangumi/play/ep'+(90+number)});
      return chrome.storage.local.set({
        watchList:[{key:'ss:41',title:'晚风电车',total:12,policy:'',active:true,latest:2,
          episodes:[ep(1,60),ep(2,120)]}],
      });
    }""")
    page = open_page("shelf.html#queue")
    page.locator("#resumeList").get_by_text("标记看完", exact=True).click()
    expect(page.locator("#queueMessage")).to_contain_text("第 2 集已标记看完")
    expect(page.locator("#queueMessage button")).to_be_visible()
    # 另一标签页将该作品改为搁置（静音）后，撤销提示应自动清除。
    worker.evaluate("() => chrome.storage.local.set({watchStatuses:{'ss:41':'hold'}})")
    expect(page.locator("#queueMessage")).to_be_empty()
    expect(page.locator("#queueEmpty")).to_contain_text("今天没有")


def test_batch_control_lines_xml_bom_and_confirm_debounce(center):
    expect, worker, open_page = center
    worker.evaluate("""() => chrome.storage.local.set({
      watchList:[{key:'ss:88',title:'已追第一季',total:0,policy:'',active:true,latest:1,
        episodes:[{number:1,path:'/video/BV1',at:10,peak:20,done:false}]}],
      watchSources:{'ss:88':{id:400602,title:'葬送的芙莉莲',checked:'',dates:[]}}
    })""")
    page = open_page()
    page.click("#batchImport")
    # 仅含零宽字符的空行不应触发“仅预览前 50 条”提示，且候选下拉应标示“已在片单”。
    zw_lines = "\n".join(["\u200b\u200c"] * 55 + ["芙莉莲"])
    page.fill("#batchInput", zw_lines)
    page.click("#previewBatch")
    expect(page.locator("#batchStatus")).not_to_contain_text("仅预览前 50 条")
    expect(page.locator(".batch-row select option", has_text="400602")).to_contain_text("已在片单")

    # 带 UTF-8 BOM 的非 .xml 扩展名文件仍应识别为 MAL XML。
    bom_xml = "\ufeff<myanimelist><anime><series_title>孤独摇滚</series_title><my_watched_episodes>3</my_watched_episodes><series_episodes>12</series_episodes></anime></myanimelist>"
    page.set_input_files("#externalFileInput", {"name": "export.dat", "mimeType": "text/plain", "buffer": bom_xml.encode("utf-8")})
    expect(page.locator("#batchStatus")).to_contain_text("MAL XML")
    expect(page.locator("#batchStatus")).to_contain_text("可新增 1 部")

    # 验证 .csv 扩展名即使首个单元格以 '<' 开头也按 CSV 解析而不是误判为 XML。
    weird_csv = "<标题>,进度\n奇巧计程车,2/13"
    page.set_input_files("#externalFileInput", {"name": "weird.csv", "mimeType": "text/csv", "buffer": weird_csv.encode("utf-8")})
    expect(page.locator("#batchStatus")).to_contain_text("CSV/TSV")
    expect(page.locator("#batchStatus")).to_contain_text("可新增 1 部")

    # 验证确认加入期间重入点击不会重复发送 batchAdd。
    page.evaluate("""() => {
      window.__batchCalls = 0;
      const orig = commit;
      window.commit = async payload => {
        if (payload.type === 'batchAdd') {
          window.__batchCalls++;
          await new Promise(r => setTimeout(r, 80));
        }
        return orig(payload);
      };
    }""")
    page.evaluate("""() => {
      const btn = document.getElementById('confirmBatch');
      btn.click();
      btn.click();
    }""")
    expect(page.locator("#batchDialog")).to_be_hidden()
    assert page.evaluate("window.__batchCalls") == 1


def test_updates_debounce_during_permission_prompt_and_muted_filter_hint(center):
    expect, worker, open_page = center
    worker.evaluate("""() => chrome.storage.local.set({
      watchList:[
        {key:'ss:501',title:'活跃更新番',total:12,policy:'',active:true,latest:1,
          episodes:[{number:1,path:'/bangumi/play/ep501',at:10,peak:20,done:false}]},
        {key:'ss:502',title:'已搁置有变动',total:12,policy:'',active:false,latest:1,
          episodes:[{number:1,path:'/bangumi/play/ep502',at:10,peak:20,done:false}]}
      ],
      watchSources:{'ss:501':{id:501,title:'活跃更新番',checked:'2026-12-10',dates:[]}},
      watchStatuses:{'ss:502':'hold'},
      watchUpdates:{
        'ss:501':{confirmed:[1,2],skipped:[],added:[2]},
        'ss:502':{confirmed:[1,2,3],skipped:[],added:[2,3]}
      }
    })""")
    page = open_page("shelf.html#updates")
    # 权限弹窗挂起期间双击“立即刷新”只应触发一次授权请求，且“标为已读”应同步禁用。
    page.evaluate("""() => {
      window.__permCalls = 0;
      chrome.permissions.request = () => {
        window.__permCalls++;
        return new Promise(resolve => { window.__resolvePerm = resolve; });
      };
    }""")
    active_card = page.locator(".updateCard", has_text="活跃更新番")
    active_card.get_by_role("button", name="立即刷新").evaluate("btn => { btn.click(); }")
    expect(active_card.get_by_role("button", name="处理中…")).to_be_disabled()
    expect(active_card.get_by_role("button", name="标为已读")).to_be_disabled()
    page.evaluate("() => window.__resolvePerm(false)")
    expect(page.locator("#notice")).to_contain_text("未获得")
    assert page.evaluate("window.__permCalls") == 1

    # 仅有静音作品存在未读变动时，“只看变动”应明确提示静音原因。
    worker.evaluate("""() => chrome.storage.local.set({
      watchUpdates:{
        'ss:501':{confirmed:[1],skipped:[],added:[]},
        'ss:502':{confirmed:[1,2,3],skipped:[],added:[2,3]}
      }
    })""")
    page.click("#onlyChanges")
    expect(page.locator("#updateCards")).to_contain_text("已搁置或弃番作品已静音")


def test_catalog_online_search_clears_selection_and_save_race_guard(center):
    expect, worker, open_page = center
    worker.evaluate("""() => chrome.storage.local.set({
      watchList:[{key:'bgm:328609',title:'孤独摇滚',total:12,policy:'',active:false,latest:0,episodes:[]}],
      watchSources:{'bgm:328609':{id:328609,title:'孤独摇滚',checked:'',dates:[],eps:12}}
    })""")
    page = open_page()
    page.click("#discover")
    expect(page.locator("#catalog")).to_be_visible()
    page.fill("#query", "孤独摇滚")
    page.locator("#matches button").first.click()
    expect(page.locator("#selectedItem")).to_be_visible()

    # 模拟联网搜索成功返回并隐藏 #selectedItem 后，selectedItem 应清空，防止误点补全或崩溃。
    page.evaluate("""() => {
      chrome.permissions.request = async () => true;
      AnimeCatalog.online = async () => [{id:999,title:'新结果',original:'New',start:'2026-01-01',media:0,eps:12,weekly:'',end:'',checked:'',undated:[],dates:[]}];
    }""")
    page.click("#lookup")
    expect(page.locator("#matches")).to_contain_text("新结果")
    expect(page.locator("#selectedItem")).to_be_hidden()
    page.evaluate("() => network(true)")
    expect(page.locator("#catalogStatus")).to_contain_text("请先选择一部作品")
    assert page.evaluate("(() => { updateBinding(); return chosenKey(); })()") == ""

    # 模拟保存关联挂起时关闭并重开弹窗，旧的保存返回不得关闭新打开的弹窗。
    page.locator("#matches button").first.click()
    page.evaluate("""() => {
      const orig = commit;
      window.commit = payload => {
        if (payload.type === 'bind') {
          return new Promise(resolve => { window.__resolveBind = () => resolve({ok:true}); });
        }
        return orig(payload);
      };
    }""")
    page.click("#applySubject")
    expect(page.locator("#applySubject")).to_be_disabled()
    page.evaluate("() => { document.getElementById('catalog').close(); openCatalog(); }")
    expect(page.locator("#catalog")).to_be_visible()
    page.evaluate("() => window.__resolveBind()")
    page.wait_for_timeout(50)
    expect(page.locator("#catalog")).to_be_visible()
