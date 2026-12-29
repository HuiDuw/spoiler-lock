"""The same next action, schedule and keyboard target across extension tabs."""

from test_calendar_plans import fixed_page


def seed_home(worker):
    worker.evaluate("""async () => {
        const ep=(number,at,done=false)=>({number,at,peak:at,done,path:'/bangumi/play/ep'+number});
        const key='pack:madoka_magica';
        const one={key,title:'魔法少女小圆',episodes:[ep(1,1300,true),ep(2,70)],total:12,latest:2,active:true,policy:''};
        const two={key:'ss:999',title:'漫长的夜晚',episodes:[ep(7,50),ep(9,100)],total:12,latest:9,active:true,policy:''};
        const plan=WatchPlanner.plan({days:[3],start:'2026-12-30',time:'21:00',lead:0,notify:false,
          exceptions:{'2026-12-30':{day:'2027-01-01',time:'00:15'}}},Date.now());
        await chrome.storage.local.set({watchList:[one,two],watchPlans:{[key]:plan}});
    }""")


def test_same_upcoming_across_year_and_one_click_recap(center):
    expect, worker, open_page = center
    seed_home(worker)
    home = fixed_page(open_page, "shelf.html")
    pop = fixed_page(open_page, "popup.html")
    expect(home.locator("#libraryNext")).to_contain_text("本次改期")
    expect(home.locator("#nextClock")).to_have_text("2027-01-01 周五 00:15")
    expect(pop.locator("#nextPlan")).to_contain_text("改期 2027-01-01 周五 00:15")
    expect(home.locator("#libraryNext")).to_have_attribute("href", "#calendar/2027-01-01")
    expect(home.locator("#recapShortcut")).to_have_text("前情回顾")
    home.click("#recapShortcut")
    expect(home.locator("#assistantWork")).to_have_value("pack:madoka_magica")
    expect(home.locator("#recapView")).to_be_visible()
    home.click('.views a[href="#library"]')
    home.click("#libraryNext")
    expect(home.locator("#agenda")).to_contain_text("00:15")
    home.click('.views a[href="#library"]')
    home.click("#openLibraryTools")
    expect(home.locator("#libraryTools")).to_be_focused()
    home.keyboard.press("Tab")
    expect(home.locator('#libraryTools a[href="#sync"]')).to_be_focused()
    worker.evaluate("chrome.storage.local.set({watchStatuses:{'pack:madoka_magica':'hold'}})")
    expect(home.locator("#libraryNext")).to_be_hidden()
    expect(home.locator("#headline")).to_have_text("漫长的夜晚")
    expect(pop.locator("#nextPlan")).not_to_contain_text("魔法少女小圆")


def test_live_playback_preserves_selected_episode_and_keyboard_focus(center):
    expect, worker, open_page = center
    seed_home(worker)
    home = open_page()
    queue = open_page("shelf.html#queue/resume")
    picker = queue.locator("#resumeList select")
    picker.select_option("7")
    picker.focus()
    expect(picker).to_be_focused()
    # A meter tick has no impact on the queue. The select must not be rebuilt.
    queue.evaluate("window.selectedElement=document.activeElement")
    worker.evaluate("chrome.storage.local.set({watchActivity:{'2026-12-29':{'ss:999':45000}}})")
    queue.wait_for_function("activity['2026-12-29']?.['ss:999']===45000")
    assert queue.evaluate("window.selectedElement===document.activeElement")
    home.bring_to_front()
    manage = home.locator('#cards article[data-work="ss:999"]').get_by_role("button", name="管理", exact=True)
    manage.focus()
    worker.evaluate("""async () => {
        const {watchList}=await chrome.storage.local.get('watchList');
        const r=watchList[0];
        await chrome.storage.local.set({watchList:WatchShelf.update(watchList,{type:'track',key:r.key,
          number:2,at:80,path:'/bangumi/play/ep2'})});
    }""")
    expect(home.locator("#detail")).to_contain_text("1:20")
    expect(manage).to_be_focused()
    queue.bring_to_front()
    expect(picker).to_have_value("7")
    expect(picker).to_be_focused()
    expect(queue.locator('#resumeList [data-work="ss:999"] .queuePlay')).to_have_attribute(
        "href", "https://www.bilibili.com/bangumi/play/ep7?t=50")
    expect(queue.locator('#resumeList [data-work="pack:madoka_magica"] .queuePlay')).to_have_attribute(
        "href", "https://www.bilibili.com/bangumi/play/ep2?t=80")
