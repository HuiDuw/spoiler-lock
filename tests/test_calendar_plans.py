"""Local premiere, bounded recurrence, one-off changes and backup compatibility."""

import json
import os
import subprocess

from spoiler_lock.config import PROJECT_ROOT


def run_js(script, zone="Asia/Shanghai"):
    setup = """
    const assert = require('node:assert/strict');
    const S = require('./extension/shelf');
    const P = require('./extension/planner');
    require('./extension/catalog');
    require('./extension/updates');
    const row = {key:'bgm:541410',title:'周更测试',total:12,episodes:[],latest:0,active:false,policy:''};
    const rows = [row], key = row.key;
    const now = new Date('2026-12-29T12:00');
    const base = {days:[2],time:'00:30',lead:10,notify:true};
    const plans = rule => ({[key]:rule});
    const byDay = e => P.dateKey(e.date)+' '+e.time;
    const at = local => +new Date(local);
    """
    subprocess.run(
        ["node", "-e", setup + script], cwd=PROJECT_ROOT, check=True,
        env={**os.environ, "TZ": zone},
    )


def test_first_airing_and_calendar_recurrence_are_bounded():
    run_js(r"""
    const item = AnimeCatalog.source({id:541410,title:'巨人大小姐',weekly:'2027-01-11T16:30Z'});
    const hint = AnimeCatalog.suggestion(item,P.dateKey(now));
    assert.equal(hint.time,'00:30');
    const rule = P.plan({...base,start:P.dateKey(hint.date),end:'2027-01-26'},+now);
    const table = plans(rule);
    const list = P.events(rows,table,now,35);
    assert.deepEqual(list.map(byDay),['2027-01-12 00:30','2027-01-19 00:30','2027-01-26 00:30']);
    assert.equal(P.upcoming(rows,table,now)[0].at,list[0].at);
    assert.equal(P.reminders(rows,table,+now).next,at('2027-01-12T00:20'));
    assert.equal(P.reminders(rows,table,list[2].due).due[0].at,list[2].at);
    assert.equal(P.reminders(rows,table,list[2].due).next,Infinity);
    assert.equal(P.upcoming(rows,table,list[2].at+1).length,0);
    assert.equal(P.events(rows,table,now,0).length,0);
    for (const status of ['hold','dropped']) {
      const states = {[key]:status};
      assert.deepEqual(P.upcoming(rows,table,now,states),[]);
      assert.deepEqual(P.calendar(rows,table,{},now,35,states),[]);
      assert.doesNotMatch(P.exportIcs(rows,table,states,now),/BEGIN:VEVENT/);
    }
    const future = P.plan({...base,start:'2032-06-01'},+now);
    assert.equal(byDay(P.upcoming(rows,plans(future),now)[0]),'2032-06-01 00:30');
    assert.equal(P.reminders(rows,plans(future),+now).next,at('2032-06-01T00:20'));
    """)


def test_date_only_hints_do_not_invent_an_air_time_or_advance_a_week():
    run_js(r"""
    const A = AnimeCatalog;
    const today = '2026-12-29';
    const item = A.source({id:1,title:'参考日期',start:'2027-01-11',weekly:'2027-01-11T24:00Z'});
    assert.equal(item.weekly,'');
    const hint = A.suggestion(item,today,'2027-01-11T17:30Z');
    assert.equal(P.dateKey(hint.date),'2027-01-12');
    assert.equal(hint.startOnly,true);
    assert.equal(hint.time,'');
    const checked = {...item,checked:today};
    assert.equal(P.dateKey(A.suggestion(checked,today,'2027-01-11T17:30Z').date),'2027-01-11');
    const early = A.suggestion({...item,weekly:'2027-01-02T16:30Z'},today);
    assert.equal(P.dateKey(early.date),'2027-01-17');
    const explicit = A.suggestion({...checked,dates:[{day:'2027-01-14',ep:2}]},today);
    assert.equal(explicit.next.ep,2);
    assert.equal(explicit.time,'');
    assert.equal(A.suggestion({dates:[null,{day:'2027-02-29'}]},today),null);
    assert.equal(A.suggestion({dates:true,weekly:'2027-01-11T24:00Z'},today),null);
    """)
    run_js(r"""
    const item = {start:'2027-01-11',weekly:'2027-01-11T02:00Z'};
    const suggestion = AnimeCatalog.suggestion(item,'2026-12-29','2027-01-11T02:00Z');
    assert.equal(P.dateKey(suggestion.date),'2027-01-10');
    assert.equal(suggestion.time,'18:00');
    """, "America/Los_Angeles")


def test_cross_week_changes_and_catchup_never_restore_a_skipped_reference():
    run_js(r"""
    const rule = P.plan({...base,start:'2026-12-29',end:'2027-01-26',lead:30,
      exceptions:{'2026-12-29':null,'2027-01-05':null,'2027-01-12':null,
        '2027-01-19':{day:'2027-01-18',time:'00:10'},
        '2027-01-26':{day:'2027-02-01',time:'23:55'}}},+now);
    const cal = (from,n) => P.calendar(rows,plans(rule),{[key]:{dates:[
        {day:'2027-01-05',ep:2},{day:'2027-01-19',ep:4}]}},new Date(from),n);
    assert.deepEqual(cal('2027-01-01T12:00',17),[]);
    assert.deepEqual(cal('2027-01-01T12:00',40).map(byDay),['2027-01-18 00:10','2027-02-01 23:55']);
    const [first] = cal('2027-01-18T12:00',1);
    assert.equal(first.originalDay,'2027-01-19');
    assert.equal(first.changed,true);
    assert.equal(first.plan,rule);
    assert.equal(first.due,at('2027-01-17T23:40'));
    assert.equal(P.upcoming(rows,plans(rule),now)[0].at,first.at);
    const check = t => P.reminders(rows,plans(rule),t);
    assert.equal(check(+now).next,first.due);
    assert.equal(check(first.due-1).due.length,0);
    assert.equal(check(first.due).due[0].at,first.at);
    assert.equal(check(first.due+3600000).due.length,1);
    assert.equal(check(first.due+3600001).due.length,0);
    assert.equal(check(first.due).next,at('2027-02-01T23:25'));
    rule.sent = first.at;
    assert.equal(check(first.due).due.length,0);
    rule.sent = 0;
    rule.since = first.due+1;
    assert.equal(check(first.due+1).due.length,0);
    const [finale] = cal('2027-02-01T12:00',1);
    assert.equal(finale.originalDay,'2027-01-26');
    assert.equal(check(finale.due).due.length,1);
    assert.equal(check(finale.due).next,Infinity);
    assert.deepEqual(cal('2027-02-02T12:00',90),[]);
    const advanced = P.plan({...base,start:'2027-01-05',exceptions:{
      '2027-01-05':{day:'2027-01-01',time:'19:00'}}},+now);
    assert.equal(P.events(rows,plans(advanced),now,7).map(byDay)[0],'2027-01-01 19:00');
    assert.equal(P.reminders(rows,plans(advanced),+now).next,at('2027-01-01T18:50'));
    """)


def test_dst_and_local_civil_weekdays():
    run_js(r"""
    const spring = new Date('2027-03-07T01:00');
    const plan = time => P.plan({...base,days:[0],time},+spring);
    const gap = plans(plan('02:30'));
    assert.deepEqual(P.events(rows,gap,spring,15).map(byDay),['2027-03-07 02:30','2027-03-21 02:30']);
    const from = at('2027-03-08T00:00');
    assert.equal(P.reminders(rows,gap,from).next,at('2027-03-21T02:20'));
    assert.equal(byDay(P.upcoming(rows,gap,from)[0]),'2027-03-21 02:30');
    const fall = new Date('2027-11-07T00:00');
    const twice = plans(plan('01:30'));
    const list = P.events(rows,twice,fall,1);
    assert.equal(list.length,1);
    assert.equal(list[0].at,Date.parse('2027-11-07T08:30Z'));
    assert.equal(P.reminders(rows,twice,Date.parse('2027-11-07T09:25Z')).due.length,0);
    const [next] = P.upcoming(rows,twice,Date.parse('2027-11-07T09:00Z'));
    assert.equal(byDay(next),'2027-11-14 01:30');
    const shifted = P.plan({...base,days:[0],time:'03:10',lead:30},+spring);
    const due = P.reminders(rows,plans(shifted),from).next;
    assert.equal(due,at('2027-03-14T01:40'));
    """, "America/Los_Angeles")


def test_schedule_validates_all_bounds_and_one_offs_together():
    run_js(r"""
    const def = {...base,start:'2027-01-05',end:'2027-02-02'};
    const move = {'2027-01-05':{day:'2027-01-06',time:'12:34'}};
    const make = patch => P.plan({...def,...patch},+now);
    const bad = [{start:'2027-02-29'},{start:null},{end:'2027-02-30'},{end:'2027-1-05'},
      {start:'2027-02-03'},{start:'2027-02-01',end:'2027-02-01'},{exceptions:[]},
      {exceptions:{'2026-12-29':null}},{exceptions:{'2027-01-06':null}},
      {exceptions:{'2027-01-05':{day:'2027-01-12',time:'00:31'}}},
      {exceptions:{'2027-01-05':{day:'2027-01-06',time:'24:00'}}},
      {exceptions:{'2027-01-05':{...move['2027-01-05'],extra:true}}},
      {exceptions:{...move,'2027-01-12':{day:'2027-01-06',time:'13:00'}}},
      {exceptions:{'2027-01-05':true}},{exceptions:JSON.parse('{"__proto__":null}')}];
    for (const invalid of bad) {
      assert.throws(()=>make(invalid));
      const broken = plans({...def,...invalid,sent:0,since:+now});
      assert.deepEqual(P.upcoming(rows,broken,now),[]);
      assert.deepEqual(P.events(rows,broken,now,50),[]);
      assert.deepEqual(P.reminders(rows,broken,+now),{due:[],next:Infinity});
      assert.doesNotMatch(P.exportIcs(rows,broken,{},now),/BEGIN:VEVENT/);
    }
    const many = Object.fromEntries(Array.from({length:101},(_,i)=>[P.dateKey(P.day(now,7*i)),null]));
    assert.throws(()=>P.schedule({...base,exceptions:many}));
    delete many['2026-12-29'];
    assert.equal(Object.keys(P.schedule({...base,exceptions:many}).exceptions).length,100);
    assert.equal(make({exceptions:{'2027-01-05':{day:'2027-01-05',time:base.time}}}).exceptions,undefined);
    const once = make({end:def.start,exceptions:{'2027-01-05':{day:'2027-01-05',time:'22:10'}}});
    assert.deepEqual(P.events(rows,plans(once),now,80).map(byDay),['2027-01-05 22:10']);
    """)


def test_calendar_export_only_includes_live_future_instances_and_matching_alarms():
    run_js(r"""
    const p = P.plan({...base,days:[2,4],start:'2027-01-05',end:'2027-01-26',lead:0,
      exceptions:{'2027-01-05':null,'2027-01-12':null,
      '2027-01-14':{day:'2027-01-14',time:'14:00'},
      '2027-01-26':{day:'2027-02-01',time:'23:55'}}},+now);
    const ics = time => P.exportIcs(rows,plans(p),{},time);
    const doc = ics(now);
    assert.equal(doc.match(/BEGIN:VEVENT/g).length,3);
    assert.equal(doc.match(/TRIGGER:PT0S/g).length,3);
    assert.equal(new Set(doc.match(/^UID:.+/gm)).size,3);
    assert.match(doc,/DTSTART:20270107T003000/);
    assert.match(doc,/RRULE:FREQ=WEEKLY;BYDAY=TU,TH;UNTIL=20270126T235959/);
    assert.doesNotMatch(doc,/X-WR-TIMEZONE|TZID=|^DTSTART:.*Z|^EXDATE:.*Z/m);
    assert.doesNotMatch(doc,/20270105/);
    for (const d of ['12','14','26']) assert.ok(doc.includes('EXDATE:202701'+d+'T003000'));
    assert.match(doc,/DTSTART:20270114T140000/);
    assert.match(doc,/DTSTART:20270201T235500\r\nDTEND:20270202T002500/);
    const end = ics(new Date('2027-01-29T20:00'));
    assert.equal(end.match(/BEGIN:VEVENT/g).length,1);
    assert.doesNotMatch(end,/RRULE|EXDATE/);
    assert.equal(end.match(/^UID:.+/m)[0],doc.match(/^UID:.+/gm).at(-1));
    assert.doesNotMatch(ics(new Date('2027-02-01T23:56')), /BEGIN:VEVENT/);
    """)


def test_v4_schedules_restore_muted_without_changing_older_backups():
    run_js(r"""
    const changes = {'2027-01-05':null,'2027-01-12':{day:'2027-01-13',time:'22:40'}};
    const p = P.plan({...base,start:'2027-01-05',end:'2027-01-26',exceptions:changes},+now);
    const backup = rule => S.backupBundle({rows,plans:plans(rule)});
    const parse = x => S.parseBundle(JSON.stringify(x),+now);
    const full = backup(p);
    assert.equal(full.format,'spoilerlock-watchlist-v4');
    assert.deepEqual(full.plans[key],{...P.schedule(p),notify:false,lead:10});
    assert.deepEqual(parse(full).plans[key],{...p,notify:false});
    assert.deepEqual(parse({...full,plans:plans({...p,since:1,sent:2})}).plans[key],{...p,notify:false});
    assert.throws(()=>parse({...full,format:S.bundleFormat}));
    assert.throws(()=>parse({...full,plans:plans({...p,extra:1})}));
    assert.throws(()=>parse({...full,plans:plans({...p,end:'2027-01-05'})}));
    assert.equal(backup({...p,end:'2027-01-05'}).plans,undefined);
    const v3 = backup(base);
    assert.equal(v3.format,'spoilerlock-watchlist-v3');
    assert.equal(parse(v3).plans[key].notify,false);
    assert.deepEqual(parse(S.backup(rows)).plans,{});
    """)


def test_bangumi_proposals_require_unambiguous_fresh_dates_and_a_free_slot():
    run_js(r"""
    const today = P.dateKey(now);
    const before = {ep:3,sort:15,eid:101,day:'2027-01-05'};
    const after = {...before,day:'2027-01-06'};
    const source = {id:1,checked:today,dates:[after]};
    const state = {baseline:[before]};
    const plan = P.plan({...base,start:before.day},+now);
    const candidate = (s=source,t=state,p=plan,date=today) => {
      const [change] = WatchUpdates.schedule(s,t,date).changes;
      return WatchUpdates.proposal(s,t,p,change,date);
    };
    assert.deepEqual(candidate(),{id:1,ep:3,sort:15,eid:101,from:before.day,day:after.day});
    const earlier = {...after,day:'2027-01-04'};
    assert.equal(candidate({...source,dates:[earlier]}).day,earlier.day);
    const next = {...after,eid:102,ep:4,sort:16};
    for (const data of [
      {dates:[after,next]}, {dates:[after,{...next,day:before.day}]},
      {dates:[after,{...after,day:'2027-02-01'}]}, {dates:[{...after,eid:100}]},
      {dates:[],undated:[after]}, {undated:[after]}, {checked:''},
    ]) assert.equal(candidate({...source,...data}),null);
    assert.equal(candidate(source,{baseline:[before,{...next,day:before.day}]}),null);
    assert.equal(candidate(source,{baseline:[after]}),null);
    assert.equal(candidate(source,state,{...plan,days:[3]}),null);
    assert.equal(candidate(source,state,{...plan,days:[2,3]}),null);
    assert.equal(candidate(source,state,{...plan,exceptions:{[before.day]:null}}),null);
    assert.equal(candidate(source,state,plan,'2027-01-07'),null);
    assert.equal(candidate(source,state,null),null);
    """)


def fixed_page(open_page, url, instant="2026-12-29T04:00:00Z"):
    page = open_page(url)
    page.clock.set_fixed_time(instant)
    page.reload()
    return page


def test_set_move_skip_restore_across_calendar_queue_popup_assistant_and_backup(center, tmp_path):
    expect, worker, open_page = center
    page = fixed_page(open_page, "shelf.html#season")
    page.set_viewport_size({"width": 320, "height": 680})
    expect(page.locator("#seasonSelect")).to_be_enabled()
    page.select_option("#seasonSelect", str(2027 * 4))
    page.fill("#seasonQuery", "541410")
    page.click('.seasonCard[data-subject="541410"] .cta')
    expect(page.locator("#notice")).to_contain_text("加入待看")
    initial = worker.evaluate("chrome.storage.local.get(null)")
    assert not initial.get("watchPlans")
    assert initial["watchList"][0]["episodes"] == []
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.locator("#notice").get_by_role("button", name="设置排期").click()
    expect(page.locator("#time")).to_have_value("00:30")
    expect(page.locator("#planStart")).to_have_value("2027-01-12")
    expect(page.locator("#remind")).not_to_be_checked()
    page.fill("#planEnd", "2027-01-26")
    page.evaluate("chrome.permissions.request = async () => false")
    page.check("#remind")
    page.select_option("#lead", "10")
    expect(page.locator("#planPreview")).to_contain_text("预计提醒 · 2027-01-12 周二 00:20")
    assert page.locator("#schedule").evaluate("d=>d.scrollWidth<=d.clientWidth")
    page.click("#savePlan")
    expect(page.locator("#notice")).to_contain_text("未取得通知权限")
    page.click('a[href="#calendar"]')
    expect(page.locator("#agenda .slot")).to_have_count(0)
    expect(page.locator("#nextSlot")).to_contain_text("2027-01-12 周二 00:30")
    page.click("#nextSlot")
    expect(page.locator("#jumpDate")).to_have_value("2027-01-12")
    expect(page.locator("#agenda")).to_contain_text("00:30")
    page.locator("#agenda").get_by_text("调整本次").focus()
    page.evaluate("drawWeek()")
    expect(page.locator("#agenda button:focus")).to_have_text("调整本次")
    page.locator("#agenda").get_by_text("调整本次").click()
    page.fill("#moveDate", "2027-01-19")
    expect(page.locator("#occurrencePreview")).to_contain_text("已有排期")
    page.click("#saveOccurrence")
    expect(page.locator("#occurrenceError")).to_contain_text("已有排期")
    page.fill("#moveDate", "2027-01-13")
    page.fill("#moveTime", "22:30")
    expect(page.locator("#occurrencePreview")).to_contain_text("2027-01-13 周三 22:30")
    assert page.locator("#occurrence").evaluate("d=>d.scrollWidth<=d.clientWidth")
    page.click("#saveOccurrence")
    expect(page.locator("#changedSlots")).to_contain_text("2027-01-12 → 2027-01-13 22:30")
    expect(page.locator("#agenda .slot")).to_have_count(0)
    page.click("#notice button")
    expect(page.locator("#agenda .slot")).to_contain_text("原定 2027-01-12 00:30")
    expect(page.locator("#agenda .slot b")).to_have_text("22:30")
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    popup = fixed_page(open_page, "popup.html")
    expect(popup.locator("#nextPlan")).to_contain_text("改期 2027-01-13 周三 22:30")
    assert popup.locator("#nextPlan").get_attribute("href").endswith("#calendar/2027-01-13")
    today = fixed_page(open_page, "shelf.html#queue/agenda", "2027-01-13T05:00:00Z")
    expect(today.locator("#agendaList")).to_contain_text("22:30")
    expect(today.locator("#agendaList")).to_contain_text("原定 2027-01-12")
    today.click('a[href="#assistant"]')
    expect(today.locator("#assistantPicks")).to_contain_text("预计 22:30 · 本次改期")
    # Playwright's clock is shared by all tabs in this isolated browser context.
    page.clock.set_fixed_time("2026-12-29T04:00:00Z")
    assert page.evaluate("WatchPlanner.dateKey(new Date())") == "2026-12-29"
    page.fill("#jumpDate", "2027-01-19")
    page.locator("#agenda").get_by_text("调整本次").click()
    page.fill("#moveDate", "2027-01-23")
    expect(page.locator("#occurrencePreview")).to_contain_text("本次 · 2027-01-23 周六 00:30")
    expect(page.locator("#occurrencePreview")).to_contain_text("下次排期 · 2027-01-13 周三 22:30")
    page.check("#skipOnce")
    page.click("#saveOccurrence")
    expect(page.locator("#changedSlots")).to_contain_text("本次停播")
    expect(page.locator("#agenda .slot")).to_have_count(0)
    page.click("#changedSlots button")
    page.click("#restoreOccurrence")
    expect(page.locator("#agenda .slot")).to_contain_text("00:30")
    expect(page.locator("#weekChanges")).to_be_hidden()
    page.click("#planSummary")
    page.locator("#planRows").get_by_text("编辑每周").click()
    page.click("#planExceptions summary")
    page.click("#planChanges button")
    expect(page.locator("#planPreview")).to_contain_text("2027-01-12")
    page.click("#planChanges button")
    expect(page.locator("#planPreview")).to_contain_text("2027-01-13")
    page.click("#cancelPlan")
    page.click('a[href="#library"]')
    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_download() as export:
        page.click("#export")
    backup = tmp_path / "calendar.json"
    export.value.save_as(backup)
    data = json.loads(backup.read_bytes())
    assert data["format"] == "spoilerlock-watchlist-v4"
    rule = data["plans"]["bgm:541410"]
    assert rule["start"] == "2027-01-12" and rule["end"] == "2027-01-26"
    assert rule["exceptions"] == {"2027-01-12": {"day": "2027-01-13", "time": "22:30"}}
    assert not rule["notify"] and "sent" not in rule and "since" not in rule
    assert worker.evaluate("chrome.storage.local.get('watchList')")["watchList"] == initial["watchList"]
    worker.evaluate("chrome.storage.local.clear()")
    expect(page.locator("#export")).to_be_disabled()
    page.once("dialog", lambda dialog: dialog.accept())
    page.set_input_files("#file", backup)
    page.click("#restoreConfirm")
    expect(page.locator("#notice")).to_contain_text("已导入 1 部作品")
    page.click('a[href="#calendar"]')
    expect(page.locator("#nextSlot")).to_contain_text("改期 · 2027-01-13 周三 22:30")
    saved = worker.evaluate("chrome.storage.local.get('watchPlans')")["watchPlans"]["bgm:541410"]
    assert saved["exceptions"] == rule["exceptions"] and saved["notify"] is False


def test_update_prompt_needs_confirmation_and_rechecks_both_data_sources(center):
    expect, worker, open_page = center
    setup = worker.evaluate("""async () => {
      const key='bgm:88811', id=88811;
      const row={key,title:'核对改期',active:false,policy:'',episodes:[],total:12,latest:0};
      const from=WatchPlanner.dateKey(WatchPlanner.day(new Date(),14));
      const next=WatchPlanner.dateKey(WatchPlanner.day(new Date(),15));
      const ep={ep:3,sort:15,eid:503};
      const plan=WatchPlanner.plan({days:[new Date(from).getUTCDay()],time:'18:30',notify:false,lead:0},Date.now());
      const source=AnimeCatalog.source({id,title:row.title,checked:WatchPlanner.dateKey(new Date()),
        dates:[{...ep,day:next}]});
      const state={baseline:[{...ep,day:from}]};
      const data={watchList:[row],watchPlans:{[key]:plan},watchSources:{[key]:source},watchUpdates:{[key]:state}};
      await chrome.storage.local.set(data);
      return {from,next,key,data};
    }""")
    page = open_page("shelf.html#updates")
    page.set_viewport_size({"width": 320, "height": 720})
    button = page.locator(".scheduleChange button")
    expect(button).to_have_text("核对改期")
    button.click()
    expect(page.locator("#occurrenceOrigin")).to_contain_text("Bangumi 仅提供放送日期")
    expect(page.locator("#moveDate")).to_have_value(setup["next"])
    expect(page.locator("#moveTime")).to_have_value("18:30")
    page.click("#closeOccurrence")
    assert worker.evaluate("chrome.storage.local.get('watchPlans')")["watchPlans"] == setup["data"]["watchPlans"]
    button.click()
    second = open_page("shelf.html#updates")
    second.get_by_text("标为已读", exact=True).click()
    expect(button).to_have_count(0)
    page.click("#saveOccurrence")
    expect(page.locator("#occurrenceError")).to_contain_text("放送资料或追番状态已变化")
    page.click("#closeOccurrence")
    worker.evaluate("data => chrome.storage.local.set(data)", setup["data"])
    button.click()
    second.evaluate("location.hash='#calendar'")
    second.click("#nextSlot")
    second.locator("#agenda").get_by_text("编辑每周").click()
    second.fill("#time", "19:15")
    second.click("#savePlan")
    expect(second.locator("#schedule")).to_be_hidden()
    page.click("#saveOccurrence")
    expect(page.locator("#occurrenceError")).to_contain_text("排期已变化")
    page.click("#closeOccurrence")
    button.click()
    expect(page.locator("#moveTime")).to_have_value("19:15")
    page.click("#saveOccurrence")
    expect(page.locator("#occurrence")).to_be_hidden()
    expect(button).to_have_count(0)
    expect(page.locator(".scheduleChange a")).to_have_text("查看日历")
    after = worker.evaluate("chrome.storage.local.get(null)")
    for field in ("watchList", "watchSources", "watchUpdates"):
        assert after[field] == setup["data"][field]
    assert after["watchPlans"][setup["key"]]["exceptions"] == {
        setup["from"]: {"day": setup["next"], "time": "19:15"}
    }
    page.click(".scheduleChange a")
    expect(page.locator("#agenda")).to_contain_text("19:15")
    expect(page.locator("#agenda")).to_contain_text("本次改期")
