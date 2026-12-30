"""Offline genre provenance, deterministic ranking and local-only explicit preferences."""
import json
import subprocess

import pytest

from scripts.build_anime_genres import ALLOWED, ASSETS, DEST, GROUPS, REVIEWS, build, supplement
from spoiler_lock.catalog_coverage import genre_coverage
from spoiler_lock.config import PROJECT_ROOT


def test_genres_are_unambiguous_and_use_public_ids_only():
    def row(sid, work, genre):
        def ref(value):
            return {"type": "uri", "value": f"http://www.wikidata.org/entity/Q{value}"}
        return {"bangumi": {"type": "literal", "value": str(sid)}, "item": ref(work), "genre": ref(genre)}

    data = [row(1, 200, 15637301), row(1, 200, 15637301), row(1, 200, 15286013),
            row(2, 201, 15637301), row(2, 202, 123),  # one subject with two works
            row(3, 203, 15637301), row(99, 203, 15286013),  # two subjects, one not in this snapshot
            row(4, 204, 123), row("01", 205, 15637301)]
    raw = json.dumps({"results": {"bindings": data}}).encode()
    result = build(raw, {"items": [[n] for n in range(1, 5)], "sha256": "local"})
    assert result["items"] == [[1, 200, [15286013, 15637301]]]
    actual = json.loads(DEST.read_bytes())
    catalog = json.loads((ASSETS / "anime_index.json").read_bytes())
    assert actual["index_sha256"] == catalog["sha256"]
    assert actual["license"] == "CC0-1.0" and actual["source"] == "Wikidata P5732/P136"
    assert actual["groups"] == {k: list(v) for k, v in GROUPS.items()}
    assert len(actual["items"]) >= 1700
    sids, works, tags = zip(*actual["items"])
    assert len(set(sids)) == len(set(works)) == len(sids)
    assert set(sids) <= {entry[0] for entry in catalog["items"]}
    assert all(g and set(g) <= ALLOWED and g == sorted(set(g)) for g in tags)


def test_supplement_is_bound_to_the_exact_edition_and_never_overrides_wikidata():
    snapshot = json.loads(DEST.read_bytes())
    index = json.loads((ASSETS / "anime_index.json").read_bytes())
    reviews = json.loads(REVIEWS.read_bytes())
    generated = supplement(index, snapshot, reviews)
    assert snapshot["supplement"] == generated
    assert len(generated["items"]) >= 100
    assert all("https://" not in str(item) for item in generated["items"])
    assert not {s for s, _ in generated["items"]} & {row[0] for row in snapshot["items"]}
    local = {"items": [[1, ["海岸 第一季", "Coast S1"]], [2, ["海岸 第二季"]]]}
    row = {"id": 1, "title": "Coast S1", "genres": ["校园"], "basis": "社团活动",
           "source": "https://example.org/season1"}
    assert supplement(local, {"items": []}, [row])["items"] == [[1, ["校园"]]]
    assert supplement(local, {"items": [[1, 5, [100]]]}, [row])["items"] == []
    for change in ({"id": 2}, {"title": "Coast"}, {"genres": []}, {"genres": ["校园", "校园"]},
                   {"genres": ["不支持"]}, {"source": "file:///a"}, {"basis": ""}, {"extra": 2}):
        with pytest.raises(ValueError):
            supplement(local, {"items": []}, [dict(row, **change)])
    with pytest.raises(ValueError, match="重复"):
        supplement(local, {"items": []}, [row, row])


def test_coverage_detects_stale_or_ambiguous_genre_assets(tmp_path):
    (tmp_path / "anime_index.json").write_text(json.dumps({"sha256": "v1", "items": [[1], [2]]}))
    snapshot = {"index_sha256": "v1", "groups": {"音乐": [100]}, "items": [[1, 10, [100]]],
                "supplement": {"items": []}}
    path = tmp_path / "anime_genres.json"
    path.write_text(json.dumps(snapshot))
    assert genre_coverage(tmp_path) == {
        "subjects": 2, "tagged": 1, "wikidata": 1, "supplemented": 0, "groups": 1, "percent": 50.0,
    }
    path.write_text(json.dumps(dict(snapshot, supplement={"items": [[2, ["音乐"]]]})))
    assert genre_coverage(tmp_path)["percent"] == 100
    for bad in [[1, ["音乐"]], [2, ["其他"]], [3, ["音乐"]], [2, []]]:
        path.write_text(json.dumps(dict(snapshot, supplement={"items": [bad]})))
        with pytest.raises(ValueError, match="补录"):
            genre_coverage(tmp_path)
    path.write_text(json.dumps(dict(snapshot, index_sha256="v2")))
    with pytest.raises(ValueError, match="不匹配"):
        genre_coverage(tmp_path)
    for bad in [[2, 10, [100]], [1, 11, [100]], [2, 11, [999]], [3, 12, [100]]]:
        path.write_text(json.dumps(dict(snapshot, items=snapshot["items"] + [bad])))
        with pytest.raises(ValueError, match="编号"):
            genre_coverage(tmp_path)


def test_recommendation_evidence_diversity_and_stale_changes():
    script = r"""
    const assert = require('node:assert/strict');
    require('./extension/catalog');
    const S = require('./extension/seasons'), raw = require('./extension/assets/anime_genres.json');
    assert.deepEqual(S.genres,Object.keys(raw.groups));
    const added = new Set(), genres = S.genreIndex(raw,added);
    assert.equal(genres.size,raw.items.length+raw.supplement.items.length);
    assert.equal(added.size,raw.supplement.items.length);
    const bundled = S.prepare(AnimeCatalog.index(require('./extension/assets/anime_index.json').items),genres);
    const autumn = S.browse(bundled,{rows:[],preferences:{genres:["运动"]}},{season:2026*4+3});
    assert.equal(autumn.tagged,autumn.available);
    assert.ok(autumn.available>=82);
    assert.ok(autumn.results[0].reasons.includes("偏好题材 · 运动"));
    assert.ok(added.has(555605) && genres.get(555605).includes("运动"));
    assert.equal(autumn.genreCounts["运动"],autumn.results.filter(r=>r.genres.includes("运动")).length);
    assert.deepEqual(autumn.genreCounts,S.browse(bundled,{rows:[]},{season:2026*4+3,day:1,query:"555605"}).genreCounts);
    const collision = {groups:{"悬疑":[1]},items:[[1,100,[1]]],
      supplement:{items:[[1,["运动"]],[2,["其他"]],[3,["日常"]],null]}};
    assert.deepEqual(S.genreIndex(collision),new Map([[1,["悬疑"]],[3,["日常"]]]));
    assert.deepEqual(S.genreIndex({groups:{"悬疑":[1]},items:[null,[],[1,100,[1]],[2,101,"1"]]}),
      new Map([[1,["悬疑"]]]));
    const now = new Date(2026,0,2), season = S.quarter(now);
    const make = (id,title,day,week="") => [id,[title],day,0,week];
    const rows = [
      make(1,"月亮屋 第一季","2024-04-01"), make(2,"猫头鹰","2024-07-01"),
      make(3,"月亮屋 第二季","2026-01-01"), make(4,"月亮屋 第三季","2026-01-02"),
      make(5,"雨天咖啡店","2026-03-05","2026-03-05T12:30Z"), make(6,"别的故事","2026-02-02"),
      ...Array.from({length:22},(_,i)=>make(i+7,"普通作品"+i,"2026-01-05"))
    ];
    const tags = new Map([[1,["日常"]],[2,["日常"]],[5,["日常","校园"]],[6,["奇幻"]]]);
    const catalog = S.prepare(AnimeCatalog.index(rows),tags), base = {rows:[]};
    const list = (state,opts={}) => S.browse(catalog,state,{season,now,...opts});
    const ids = (state,opts) => list(state,opts).results.map(v=>v.item.id);
    const is = (state,id) => list(state).results.find(v=>v.item.id===id);
    const weekday = new Date(rows[4][4]).getDay();
    const cold = {rows:[],preferences:{days:[weekday],genres:["校园"]}};
    assert.equal(ids(cold)[0],5);
    assert.deepEqual(is(cold,5).reasons,["偏好题材 · 校园","符合常看星期"]);
    assert.equal(list(cold).tagged,2);
    assert.equal(is(cold,6).score,0);
    const pref = {days:[],genres:[],votes:{1:"like",2:"like",6:"avoid"}};
    const state = {rows:[],preferences:pref}, original = structuredClone(state);
    assert.equal(is(state,6),undefined);
    assert.equal(list(state).dismissed,1);
    assert.equal(list(state,{day:weekday}).dismissed,0);
    assert.equal(is(state,5).score,2);
    assert.equal(ids(state).slice(0,18).filter(id=>[3,4].includes(id)).length,1);
    assert.deepEqual(new Set(ids(state)),new Set(ids(base).filter(id=>id!==6)));
    assert.equal(ids(state).length,25);
    assert.deepEqual(ids(state,{query:"别的"}),[6]);
    assert.deepEqual(ids(state,{query:"月亮屋"}),[4,3]);
    for (const sort of ["name","date"]) {
      assert.deepEqual(ids(state,{sort}),ids(base,{sort}));
      assert.ok(list(state,{sort}).results.every(r=>!r.reasons.length));
    }
    assert.deepEqual(state,original);
    const pinned = {rows:[],preferences:{votes:{3:"like",4:"like"}}};
    assert.deepEqual(ids(pinned).slice(0,2),[4,3]);
    assert.equal(is(pinned,3).reasons.some(s=>s.includes("第二季")),false);
    const watched = {rows:[1,2].map(id=>({key:"bgm:"+id,title:rows[id-1][1][0],episodes:[]})),
      notes:{"bgm:1":{score:9},"bgm:2":{score:8}}, preferences:pref};
    assert.ok(is(watched,5).score>0);
    for (const status of ["hold","dropped"]) {
      watched.statuses={"bgm:1":status};
      assert.equal(is(watched,5).score,0);
      assert.equal(is(watched,3).score,0);
    }
    watched.statuses={}; watched.notes["bgm:1"].score=5;
    assert.equal(is(watched,5).score,0);
    assert.equal(is(watched,3).score,0);
    const sanitized = S.preferences({votes:{"__proto__":"like",1:"other","02":"like",3:"avoid"},
      days:[true,"2",9,2,2,1],genres:["剧透","奇幻","奇幻"],name:"private"});
    assert.deepEqual(sanitized,{days:[1,2],genres:["奇幻"],votes:{3:"avoid"}});
    const next = S.change(sanitized,{field:"votes",id:3,before:"avoid",value:"like"});
    assert.throws(()=>S.change(next,{field:"votes",id:3,before:"avoid",value:null}),/另一页/);
    assert.throws(()=>S.change(next,{field:"clear",before:sanitized}),/另一页/);
    assert.throws(()=>S.change(next,{field:"genres",id:"其他",before:false,value:true}));
    assert.equal(S.count(S.change(next,{field:"clear",before:next})),0);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_preferences_across_tabs_undo_locate_and_clear(center):
    expect, worker, open_page = center
    page = open_page("shelf.html#season")
    other = open_page("shelf.html#season")
    for tab in (page, other):
        expect(tab.locator("#openSeasonPrefs")).to_be_enabled()
        tab.select_option("#seasonSelect", str(2026 * 4 + 3))
    before = worker.evaluate("chrome.storage.local.get(null)")
    page.click("#openSeasonPrefs")
    other.click("#openSeasonPrefs")
    day = '#prefDays button[data-option="6"]'
    topic = '#prefGenres button[data-option="奇幻"]'
    page.click(day)
    other.click(topic)
    for tab in (page, other):
        expect(tab.locator(day)).to_have_attribute("aria-pressed", "true")
        expect(tab.locator(topic)).to_have_attribute("aria-pressed", "true")
        expect(tab.locator("#prefCoverage")).to_contain_text("作品资料补录")
        expect(tab.locator('#prefGenres [data-option="运动"] span')).to_have_text("3")
        tab.click("#closeSeasonPrefs")
    card = page.locator(".seasonCard").nth(3)
    subject = card.get_attribute("data-subject")
    title = card.locator("h2").inner_text()
    selector = f'.seasonCard[data-subject="{subject}"]'
    card.locator('[data-vote="like"]').click()
    expect(other.locator(".seasonCard").first).to_have_attribute("data-subject", subject)
    expect(page.locator("#seasonFeedback")).to_contain_text(title)
    page.locator(selector + ' [data-vote="avoid"]').click()
    expect(other.locator(selector)).to_have_count(0)
    page.click("#undoSeasonVote")
    expect(other.locator(selector + ' [data-vote="like"]')).to_have_attribute("aria-pressed", "true")
    other.locator(selector + ' [data-vote="avoid"]').click()
    expect(page.locator(selector)).to_have_count(0)
    page.fill("#seasonQuery", subject)
    expect(page.locator(selector + ' [data-vote="avoid"]')).to_have_attribute("aria-pressed", "true")
    page.click("#prevSeason")
    page.click("#openSeasonPrefs")
    page.click("#prefVotes .locateSeason")
    expect(page.locator("#seasonLabel")).to_have_text("2026 年 秋季")
    expect(page.locator("#seasonList h2")).to_have_text(title)
    page.click("#resetSeason")
    expect(page.locator(selector)).to_have_count(0)
    stored = worker.evaluate("chrome.storage.local.get(null)")
    assert stored.pop("seasonPreferences") == {"days": [6], "genres": ["奇幻"], "votes": {subject: "avoid"}}
    assert stored == before
    assert not worker.evaluate("chrome.storage.sync.get(null)")
    page.reload()
    page.click("#openSeasonPrefs")
    expect(page.locator("#prefVotes")).to_contain_text(title)
    page.click("#clearSeasonPrefs")
    page.click("#cancelClearPrefs")
    expect(page.locator("#prefVotes")).to_contain_text(title)
    page.click("#clearSeasonPrefs")
    other.click("#openSeasonPrefs")
    other.click(day)
    expect(page.locator("#clearSeasonPrefs")).to_have_text("清空偏好")
    expect(page.locator("#prefStatus")).to_contain_text("重新核对")
    page.click("#prefVotes button:last-child")
    expect(other.locator("#prefTitles")).to_contain_text("0")
    page.click("#clearSeasonPrefs")
    page.click("#clearSeasonPrefs")
    expect(other.locator(topic)).to_have_attribute("aria-pressed", "false")
    assert worker.evaluate("chrome.storage.local.get(null)") == before


def test_many_marks_page_search_remove_and_locate(center):
    expect, worker, open_page = center
    data = json.loads((ASSETS / "anime_index.json").read_bytes())
    rows = sorted(entry for entry in data["items"] if entry[2])[:41]
    sid = rows[-1][0]
    votes = {str(entry[0]): "avoid" for entry in rows}
    worker.evaluate("votes => chrome.storage.local.set({seasonPreferences:{votes}})", votes)
    page = open_page("shelf.html#season")
    page.set_viewport_size({"width": 320, "height": 640})
    page.click("#openSeasonPrefs")
    expect(page.locator("#prefVotes .row")).to_have_count(20)
    expect(page.locator("#prefRange")).to_have_text("1–20 / 41")
    assert page.locator("#seasonPrefs").evaluate("d => d.scrollWidth <= d.clientWidth")
    page.click("#prefNext")
    expect(page.locator("#prefRange")).to_have_text("21–40 / 41")
    page.click("#prefNext")
    expect(page.locator("#prefVotes .row")).to_have_count(1)
    expect(page.locator("#prefNext")).to_be_disabled()
    page.click("#prefPrevious")
    page.fill("#prefQuery", "不存在的示例标题")
    expect(page.locator("#prefVotes")).to_contain_text("没有符合条件")
    page.fill("#prefQuery", str(sid))
    line = page.locator(f'#prefVotes [data-subject="{sid}"]')
    expect(line.locator(".locateSeason")).to_have_text(rows[-1][1][0])
    page.click("#clearSeasonPrefs")
    page.fill("#prefQuery", "")
    expect(page.locator("#clearSeasonPrefs")).to_have_text("清空偏好")
    page.click("#prefNext")
    page.click("#prefNext")
    line.locator("button:last-child").click()
    expect(page.locator("#prefRange")).to_have_text("21–40 / 40")
    expect(page.locator("#prefVotes button:focus")).to_have_count(1)
    page.fill("#prefQuery", rows[0][1][0])
    page.locator(f'#prefVotes [data-subject="{rows[0][0]}"] .locateSeason').click()
    expect(page.locator(f'.seasonCard[data-subject="{rows[0][0]}"] button:focus')).to_have_count(1)
    saved = worker.evaluate("chrome.storage.local.get(null)")
    votes.pop(str(sid))
    assert saved["seasonPreferences"]["votes"] == votes and "watchList" not in saved


def test_unavailable_genre_snapshot_preserves_shelf_and_other_signals(center, tmp_path):
    expect, worker, open_page = center
    page = open_page("shelf.html#season")
    page.route("**/assets/anime_genres.json", lambda route: route.fulfill(
        json={"index_sha256": "different", "groups": {"奇幻": [1]}, "items": [[568525, 12, [1]]]}))
    page.reload()
    expect(page.locator("#openSeasonPrefs")).to_be_enabled()
    page.select_option("#seasonSelect", str(2026 * 4 + 3))
    page.click("#openSeasonPrefs")
    expect(page.locator("#prefCoverage")).to_contain_text("有 0 部收录题材")
    expect(page.locator('#prefGenres [data-option="运动"] span')).to_have_text("0")
    page.click('#prefDays [data-option="1"]')
    expect(page.locator('#prefDays [data-option="1"]')).to_have_attribute("aria-pressed", "true")
    page.click("#closeSeasonPrefs")
    expect(page.locator(".seasonCard").first).to_contain_text("符合常看星期")
    page.locator(".seasonCard .cta").first.click()
    expect(page.locator("#notice")).to_contain_text("加入待看")
    page.click('a[href="#library"]')
    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_download() as result:
        page.click("#export")
    target = tmp_path / "backup.json"
    result.value.save_as(target)
    assert "seasonPreferences" not in json.loads(target.read_bytes())
    assert worker.evaluate('chrome.storage.local.get("seasonPreferences")')["seasonPreferences"]["days"] == [1]
    assert not worker.evaluate("chrome.storage.sync.get(null)")


def test_date_parsing_sorting_weight_and_count_boundaries():
    script = r"""
    const assert = require('node:assert/strict');
    require('./extension/catalog');
    const S = require('./extension/seasons');

    // 非法日期与缺失日期不得生成错误季度或 NaN。
    for (const bad of ["", null, undefined, "invalid", "2026-00-01", "2026-13-01", "2026-02-29", "2026-02-30"]) {
      assert.equal(S.sourceQuarter(bad), null, String(bad));
    }
    assert.equal(S.sourceQuarter("2024-02-29"), 2024 * 4 + 0);
    assert.equal(S.sourceQuarter("2026-10-15"), 2026 * 4 + 3);
    assert.equal(S.quarter(new Date("bad")), null);
    assert.equal(S.quarter(new Date(2026, 3, 1)), 2026 * 4 + 1);

    // 非法首播时刻/周播时刻不产出 NaN-NaN-NaN 或 weekday=NaN，并正确计入 unknown。
    const synthetic = [
      {item: {id: 1, title: "非法首播条目", start: "2026-02-30", weekly: ""}, names: ["非法首播条目"], premiere: ""},
      {item: {id: 2, title: "正常回退条目", start: "2026-04-01", weekly: "not-a-date"}, names: ["正常回退条目"], premiere: "2026-02-30T12:00Z"},
      {item: {id: 3, title: "正常周播条目", start: "2026-04-02", weekly: "2026-04-02T12:30Z"}, names: ["正常周播条目"], premiere: "2026-04-02T12:30Z"},
      {item: {id: 4, title: "无日期条目", start: "", weekly: ""}, names: ["无日期条目"], premiere: ""},
    ];
    const catalog = S.prepare(synthetic, new Map());
    assert.deepEqual(catalog.ids, [2026 * 4 + 1]);
    const springRows = catalog.seasons.get(2026 * 4 + 1);
    assert.equal(springRows.length, 2);
    const fallback = springRows.find(r => r.item.id === 2);
    assert.equal(fallback.startDay, "2026-04-01");
    assert.equal(fallback.weekday, -1);
    assert.equal(fallback.time, "");

    const res = S.browse(catalog, {rows: []}, {season: 2026 * 4 + 1, now: new Date("bad")});
    assert.equal(res.available, 2);
    assert.equal(res.unknown, 1);
    assert.equal(res.counts.reduce((a, b) => a + b, 0) + res.unknown, res.available);
    assert.equal(Object.keys(res.counts).length, 7);

    // 注入非法 startDay 到已准备的季度中，验证排序保持确定且合法日期优先。
    springRows.push({item: {id: 99, title: "损坏日期", start: "2026-04-03", weekly: ""},
      startDay: "2026-13-45", names: ["损坏日期"], genres: [], weekday: -1, time: ""});
    const sortedDate = S.browse(catalog, {rows: []}, {season: 2026 * 4 + 1, sort: "date"}).results.map(r => r.item.id);
    assert.equal(sortedDate.at(-1), 99);
    const sortedMatch = S.browse(catalog, {rows: []}, {season: 2026 * 4 + 1, sort: "match", now: new Date(2026, 3, 2)}).results.map(r => r.item.id);
    assert.equal(sortedMatch.at(-1), 99);

    // 已追高分作品同时被标为感兴趣时，应取更高权重 6 与对应文案；缺失 episodes / 非法排期星期不应崩溃。
    const baseItems = [
      {item: {id: 10, title: "星海航线 第一季", start: "2025-04-01", weekly: ""}, names: ["星海航线第一季"], premiere: ""},
      {item: {id: 11, title: "星海航线 第二季", start: "2026-04-01", weekly: ""}, names: ["星海航线第二季"], premiere: ""},
      {item: {id: 12, title: "星海航线 外传", start: "2026-04-02", weekly: ""}, names: ["星海航线外传"], premiere: ""},
    ];
    const c2 = S.prepare(baseItems, new Map());
    const state = {
      rows: [{key: "bgm:10", title: "星海航线 第一季"}],
      notes: {"bgm:10": {score: 9}},
      plans: {"bgm:10": {days: [-1, 9, "1", 3]}},
      preferences: {votes: {10: "like", 12: "avoid"}},
    };
    const b2 = S.browse(c2, state, {season: 2026 * 4 + 1, day: -1, now: new Date(2026, 3, 1)});
    assert.equal(b2.dismissed, 1);
    assert.equal(b2.results.length, 1);
    assert.equal(b2.results[0].score, 6);
    assert.ok(b2.results[0].reasons[0].startsWith("感兴趣的相似番名"));

    // 非法 action 参数抛出明确格式错误而非 TypeError。
    assert.throws(() => S.change({}, null), /格式有误/);
    assert.throws(() => S.change({}, "bad"), /格式有误/);

    // 同一部作品多个别名命中相同权重的不同系列时，按 id 确定性选择。
    const tieItems = [
      {item: {id: 200, title: "青空物语", start: "2025-04-01", weekly: ""}, names: ["青空物语"], premiere: ""},
      {item: {id: 100, title: "白昼物语", start: "2025-04-01", weekly: ""}, names: ["白昼物语"], premiere: ""},
      {item: {id: 300, title: "混合番", start: "2026-04-01", weekly: ""}, names: ["青空物语", "白昼物语"], premiere: ""},
    ];
    const c3 = S.prepare(tieItems, new Map());
    const tieRes = S.browse(c3, {rows: [], preferences: {votes: {200: "like", 100: "like"}}}, {season: 2026 * 4 + 1});
    assert.equal(tieRes.results[0].reasons[0], "感兴趣的相似番名 · 白昼物语");
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_season_undo_focus_zero_count_and_narrow_viewport(center):
    expect, worker, open_page = center
    page = open_page("shelf.html#season")
    expect(page.locator("#openSeasonPrefs")).to_be_enabled()
    page.select_option("#seasonSelect", str(2026 * 4 + 3))

    # 320px 窄屏（含展开「推荐依据」）不得产生横向溢出。
    page.set_viewport_size({"width": 320, "height": 640})
    page.locator(".seasonSummary summary").click()
    assert page.evaluate("() => document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    page.locator(".seasonSummary summary").click()

    # 星期按钮应具备带数量的无障碍标签，与徽标文本一致。
    first_day = page.locator("#seasonDays button").first
    badge = first_day.locator("b").inner_text()
    expect(first_day).to_have_attribute("aria-label", f"全部，{badge} 部")

    # 0 条匹配结果时不应显示「按开播日距今天的远近排列」。
    page.fill("#seasonQuery", "绝不存在的测试作品名称XYZ")
    expect(page.locator("#seasonCount")).to_have_text("0 部")
    page.fill("#seasonQuery", "")

    # 键盘标记「不感兴趣」后通过「撤销」恢复，焦点应回到被恢复卡片的投票按钮。
    card = page.locator(".seasonCard").first
    subject = card.get_attribute("data-subject")
    selector = f'.seasonCard[data-subject="{subject}"]'
    card.locator('[data-vote="avoid"]').focus()
    page.keyboard.press("Enter")
    expect(page.locator(selector)).to_have_count(0)
    expect(page.locator("#undoSeasonVote")).to_be_visible()
    page.locator("#undoSeasonVote").focus()
    page.keyboard.press("Enter")
    expect(page.locator(selector)).to_have_count(1)
    expect(page.locator(f'{selector} [data-vote="avoid"]:focus')).to_have_count(1)

    # 键盘关闭反馈提示后焦点应回到搜索框而非掉落到 body。
    card.locator('[data-vote="like"]').click()
    close_btn = page.locator('#seasonFeedback button[aria-label="关闭偏好提示"]')
    expect(close_btn).to_be_visible()
    close_btn.focus()
    page.keyboard.press("Enter")
    expect(page.locator("#seasonQuery:focus")).to_have_count(1)

    # 隐藏已追开启时，键盘加入待看移除卡片后焦点不应掉落到 body。
    second = page.locator(".seasonCard").first
    second_id = second.get_attribute("data-subject")
    page.evaluate("""() => {
      const send = chrome.runtime.sendMessage.bind(chrome.runtime);
      chrome.runtime.sendMessage = msg => msg.payload?.type === "batchAdd"
        ? new Promise(resolve => { window.releaseAdd = () => resolve(send(msg)); })
        : send(msg);
    }""")
    second.locator(".cta").focus()
    page.keyboard.press("Enter")
    expect(second.locator(".cta")).to_have_attribute("aria-disabled", "true")
    expect(second.locator(".cta")).to_be_focused()
    page.evaluate("window.releaseAdd()")
    expect(page.locator(f'.seasonCard[data-subject="{second_id}"]')).to_have_count(0)
    expect(page.locator(".seasonCard .cta").first).to_be_focused()

    # 不隐藏已追时，已加入按钮不可用，焦点落在同张卡片的资料按钮。
    page.uncheck("#seasonHide")
    add = page.locator(".seasonCard .cta:enabled").first
    kept_id = add.evaluate("b => b.closest('.seasonCard').dataset.subject")
    kept = page.locator(f'.seasonCard[data-subject="{kept_id}"]')
    add.press("Enter")
    expect(kept.locator(".cta")).to_have_attribute("aria-disabled", "true")
    page.evaluate("window.releaseAdd()")
    expect(kept.locator(".cta")).to_have_text("已在片单")
    expect(kept.locator(".seasonActions button").first).to_be_focused()
    page.evaluate("drawSeason()")
    expect(kept.locator(".seasonActions button").first).to_be_focused()
    page.locator("#seasonDays button").nth(2).focus()
    page.evaluate("drawSeason()")
    expect(page.locator("#seasonDays button").nth(2)).to_be_focused()

    # 用户在保存期间主动移走焦点时，后台更新不应抢回。
    add.press("Enter")
    expect(add).to_have_attribute("aria-disabled", "true")
    page.locator("#seasonQuery").focus()
    page.evaluate("window.releaseAdd()")
    expect(page.locator(".seasonCard .cta:disabled")).to_have_count(3)
    expect(page.locator("#seasonQuery")).to_be_focused()

    # 切到最早收录季度导致 #prevSeason 禁用时，焦点应移到 #seasonSelect 而非掉落到 body。
    oldest = page.locator("#seasonSelect option").last.get_attribute("value")
    page.select_option("#seasonSelect", oldest)
    page.locator("#nextSeason").click()
    page.locator("#prevSeason").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#prevSeason")).to_be_disabled()
    expect(page.locator("#seasonSelect:focus")).to_have_count(1)
