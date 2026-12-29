"""A reviewed special, a shifted premiere and a separately dated first weekly episode."""

import json
from copy import deepcopy

import pytest

from scripts import build_anime_index as builder
from scripts.build_anime_genres import ASSETS
from test_calendar_plans import fixed_page, run_js


def test_review_corrections_require_original_edition_both_clocks_and_evidence():
    reviews = json.loads(builder.REVIEWS.read_bytes())
    bundled = json.loads(builder.DEST.read_bytes())
    rows = {row[0]: row for row in bundled["items"]}
    source = {}
    for item in reviews:
        sid = item["id"]
        before, weekly = item["previous"]
        source[sid] = [sid, rows[sid][1], before[:10], rows[sid][3], weekly, rows[sid][5], before[11:16]]
    original = deepcopy(source)
    reviewed = builder.reviewed_schedules(source, reviews)
    assert source == original
    assert all(row == rows[sid] for sid, row in reviewed.items())
    for bad in (
        {"title": "不同季"}, {"id": True}, {"basis": ""}, {"source": "http://example.test"},
        {"source": "https://trusted.test@other.test/"}, {"source": "https://example.test/\n"},
        {"previous": ["2026-01-10T09:00Z", ""]}, {"weekly": "1999-01-01T00:00Z"},
        {"weekly": None}, {"premiere": "2027-02-29T12:00Z"}, {"premiere": "2026-10-01T12:00:00"},
    ):
        with pytest.raises(ValueError):
            builder.reviewed_schedules(original, [{**reviews[0], **bad}])
    with pytest.raises(ValueError):
        builder.reviewed_schedules(original, [reviews[0]] * 2)
    for col in (2, 4, 6):
        changed = deepcopy(original)
        changed[reviews[0]["id"]][col] = ""
        with pytest.raises(ValueError, match="来源已变化"):
            builder.reviewed_schedules(changed, reviews)


def test_snapshot_winter_and_autumn_are_fully_tagged_and_reviewed():
    items = json.loads(builder.DEST.read_bytes())["items"]
    genres = json.loads((ASSETS / "anime_genres.json").read_bytes())
    tags = {row[0] for row in genres["items"]} | {row[0] for row in genres["supplement"]["items"]}
    assert genres["groups"]["美食"] == [11080558]
    autumn = {i for i, _, start, *_ in items if "2026-10" <= start < "2027-01"}
    winter = {i for i, _, start, *_ in items if "2027-01" <= start < "2027-04"}
    assert len(autumn) >= 88 and len(winter) >= 63
    assert {598013, 619074, 705345} <= winter
    assert (autumn | winter) <= tags
    assert {"美食"} <= set(dict(genres["supplement"]["items"])[663533])


def test_local_date_of_first_airing_does_not_imply_a_recurring_weekday():
    run_js(r"""
    const index = AnimeCatalog.index(require('./extension/assets/anime_index.json').items);
    const entries = new Map(index.map(e=>[e.item.id,e]));
    const hint = (id,today=P.dateKey(now))=>{
      const {item,premiere,once}=entries.get(id);
      return AnimeCatalog.suggestion(item,today,premiere,once);
    };
    const special = hint(567936);
    assert.equal(special.once,true);
    assert.equal(P.dateKey(special.date),'2026-12-31');
    assert.equal(special.time,'20:00');
    const opening = hint(607929);
    assert.deepEqual(opening.opening,{day:'2027-01-07',time:'00:25'});
    assert.equal(opening.time,'00:15');
    assert.equal(P.dateKey(opening.date),'2027-01-14');
    assert.equal(hint(607929,'2027-01-08').opening,undefined);
    const later = hint(718694);
    assert.equal(P.dateKey(later.date),'2027-01-08');
    assert.equal(later.time,'22:30');
    assert.equal(later.opening,undefined);
    assert.equal(P.dateKey(hint(619074).date),'2027-01-09');
    assert.equal(hint(619074).time,'00:23');
    const entered = P.plan({...base,days:[4],start:'2026-12-31',end:'2026-12-31'},+now);
    const table = plans(entered);
    assert.equal(P.isOnce(entered),true);
    assert.equal(P.events(rows,table,now,150).length,1);
    assert.doesNotMatch(P.exportIcs(rows,table,{},now),/RRULE/);
    assert.equal(P.reminders(rows,table,at('2026-12-31T00:20')).next,Infinity);
    const status = {[key]:'hold'};
    assert.deepEqual(P.upcoming(rows,table,now,status),[]);
    """)


def test_add_special_and_delayed_premiere_then_edit_recurrence(center):
    expect, worker, open_page = center
    page = fixed_page(open_page, "shelf.html#season")
    page.set_viewport_size({"width": 320, "height": 680})
    expect(page.locator("#seasonSelect")).to_be_enabled()
    page.select_option("#seasonSelect", str(2026 * 4 + 3))
    page.fill("#seasonQuery", "567936")
    card = page.locator('.seasonCard[data-subject="567936"]')
    expect(card).to_contain_text("单次 20:00")
    card.locator(".cta").click()
    page.locator("#notice").get_by_text("设置排期").click()
    expect(page.locator("#onceMode")).to_be_checked()
    expect(page.locator("#planStart")).to_have_value("2026-12-31")
    expect(page.locator("#planEnd")).to_be_disabled()
    expect(page.locator("#time")).to_have_value("20:00")
    expect(page.locator("#weekdayBox")).to_be_hidden()
    page.click("#savePlan")
    expect(page.locator("#schedule")).to_be_hidden()
    page.select_option("#seasonSelect", str(2027 * 4))
    page.fill("#seasonQuery", "607929")
    card = page.locator('.seasonCard[data-subject="607929"]')
    expect(card).to_contain_text("首播 00:25")
    expect(card).to_contain_text("每周四 00:15")
    card.locator(".cta").click()
    page.locator("#notice").get_by_text("设置排期").click()
    expect(page.locator("#firstSlot")).to_be_checked()
    expect(page.locator("#planPreview")).to_contain_text("2027-01-07 周四 00:25")
    page.check("#onceMode")
    expect(page.locator("#time")).to_have_value("00:25")
    page.check("#weeklyMode")
    expect(page.locator("#time")).to_have_value("00:15")
    page.uncheck("#firstSlot")
    expect(page.locator("#planPreview")).to_contain_text("周四 00:15")
    page.check("#firstSlot")
    assert page.locator("#schedule").evaluate("d=>d.scrollWidth<=d.clientWidth")
    page.click("#savePlan")
    expect(page.locator("#schedule")).to_be_hidden()
    page.click('a[href="#calendar"]')
    expect(page.locator("#agenda .slot")).to_have_count(1)
    expect(page.locator("#agenda .slot")).to_contain_text("20:00")
    page.click("#next")
    expect(page.locator("#agenda .slot")).to_have_count(1)
    expect(page.locator("#agenda .slot")).to_contain_text("00:25")
    page.click("#next")
    expect(page.locator("#agenda .slot")).to_have_count(1)
    expect(page.locator("#agenda .slot")).to_contain_text("00:15")
    rules = worker.evaluate("chrome.storage.local.get('watchPlans')")["watchPlans"]
    assert rules["bgm:567936"]["start"] == rules["bgm:567936"]["end"] == "2026-12-31"
    assert rules["bgm:607929"]["exceptions"] == {"2027-01-07": {"day": "2027-01-07", "time": "00:25"}}
    page.click("#today")
    page.locator("#agenda").get_by_text("编辑排期").click()
    expect(page.locator("#onceMode")).to_be_checked()
    page.fill("#planStart", "2026-12-30")
    page.click("#savePlan")
    expect(page.locator("#agenda .slot")).to_contain_text("周三 · 12/30")
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
