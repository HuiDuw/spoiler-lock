"""Confirm an exact pending edition directly on a first-party Bilibili episode page."""

import subprocess

from spoiler_lock.config import PROJECT_ROOT


def test_only_one_exact_edition_and_a_consistent_episode_number_can_link():
    script = r"""
    const assert = require("node:assert/strict");
    const S = require("./extension/shelf");
    require("./extension/catalog");
    const L = require("./extension/watch_link");
    const index = L.editions([[1,["雨港电台","共用别名","Radio S1"]],
      [2,["雨港电台 第二季","共用别名","Radio S2"]]]);
    const from = 'bgm:1', key = 'ss:42';
    const pending = {key:from,title:'雨港电台',total:12,episodes:[],active:false,latest:0,policy:''};
    const source = AnimeCatalog.source({id:1,title:pending.title,eps:12});
    const action = {title:pending.title,detected:'Ｒａｄｉｏ Ｓ１',key,number:5,total:0,path:'/bangumi/play/ss42',at:25};
    const state = {watchList:[pending],watchSources:{[from]:source},watchActivity:{'2026-12-29':{[from]:10}}};
    const candidate = L.match(index,action,state);
    assert.deepEqual(candidate,{from,id:1,label:pending.title,edition:pending.title,total:12});
    for (const input of [{detected:'雨港电台2'},{detected:'雨港电台 第二季'},{detected:'共用别名'},
          {title:'Radio S2'},{title:'雨港电台 第一季'},{number:13},{number:0},{number:'1'},
          {total:13},{path:'/video/BV123'},{path:'/bangumi/play/ss43'},{path:'/bangumi/play/ss42?x'},
          {key:'bgm:1'},{key:'__proto__'}]) {
      assert.equal(L.match(index,{...action,...input},state),null,JSON.stringify(input));
    }
    const existing = S.update([],{...action,type:'join'})[0];
    for (const extra of [{watchList:[]},{watchList:[pending,existing]},
         {watchList:[pending,{...existing,key:'ss:12'}]}, {watchSources:{[from]:{...source,id:2}}},
         {watchStatuses:{[from]:'hold'}},{watchStatuses:{[from]:'dropped'}},
         {watchUpdates:{[from]:{confirmed:[13]}}},{watchUpdates:{[from]:{skipped:[5]}}}]) {
      assert.equal(L.match(index,action,{...state,...extra}),null);
    }
    const full = {...state,watchList:[pending,...Array.from({length:99},(_,i)=>({...pending,key:'bgm:'+(i+2)}))]};
    const patch = L.promote(full,action,candidate);
    assert.equal(patch.watchList.length,100);
    assert.equal(patch.watchList[0].total,12);
    assert.deepEqual(patch.watchList[0].episodes,[{number:5,path:action.path,at:25,peak:25,done:false}]);
    assert.deepEqual(patch.watchActivity,{'2026-12-29':{[key]:10}});
    assert.deepEqual(state.watchActivity,{'2026-12-29':{[from]:10}});
    assert.throws(()=>L.promote({...state,watchNotes:{[key]:{note:'stale'}}},action,candidate));
    assert.throws(()=>L.promote(state,{...action,at:-1},candidate));
    assert.equal(state.watchList[0].key,from);
    const filters = {global:['保留'],works:{[from]:['AB','甲'],[key]:['ab','乙'],'ss:3':['丙']}};
    assert.deepEqual(S.moveKeywords(filters,from,key),{global:['保留'],works:{[key]:['ab','乙','甲'],'ss:3':['丙']}});
    assert.deepEqual(filters.works[from],['AB','甲']);
    assert.deepEqual(S.moveKeywords(filters,from),{global:['保留'],works:{[key]:['ab','乙'],'ss:3':['丙']}});
    assert.equal(S.moveKeywords(filters,'ss:7',key),null);
    assert.throws(()=>S.moveKeywords({works:{[from]:['A'],[key]:Array.from({length:80},(_,i)=>String(i))}},from,key),/80/);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def seed_pending(worker):
    return worker.evaluate("""async () => {
      const key='bgm:9717', id=9717, title='魔法少女小圆';
      const state={
        watchList:[{key,title,active:false,episodes:[],policy:'',latest:0,total:12}],
        watchSources:{[key]:AnimeCatalog.source({id,title,eps:12})},
        watchNotes:{[key]:{score:9,note:'周日再看',updatedAt:Date.now()}},
        watchPlans:{[key]:WatchPlanner.plan({days:[2],time:'20:30',notify:false,lead:10,
            exceptions:{'2027-01-05':{day:'2027-01-06',time:'21:00'}}},Date.now())},
        watchUpdates:{[key]:{baseline:[{day:'2027-01-01',ep:1,sort:1,eid:1024}]}},
        customKeywords:{global:['全局词'],works:{[key]:['本剧词'],'pack:madoka_magica':['别重复']}}
      };
      await chrome.storage.local.set(state);
      return state;
    }""")


def open_player(ctx, path="/bangumi/play/ep4321", title="魔法少女小圆 第5话", extra=""):
    player = ctx.new_page()
    player.route("https://www.bilibili.com/**", lambda r: r.fulfill(
        body=f"<!doctype html><meta charset=utf-8><title>{title}</title><body><video></video>{extra}",
        content_type="text/html; charset=utf-8"))
    player.goto("https://www.bilibili.com" + path + "?from=ignored")
    player.evaluate("document.querySelector('video').currentTime=75")
    player.click("#sl-fab")
    return player


def test_player_can_promote_pending_without_pretending_prior_episodes_were_watched(center):
    expect, worker, open_page = center
    initial = seed_pending(worker)
    page = open_page()
    expect(page.locator("#cards article")).to_have_count(1)
    player = open_player(page.context)
    player.set_viewport_size({"width": 360, "height": 720})
    button = player.locator("#sl-link-pending")
    expect(button).to_be_visible()
    assert "周日再看" not in player.locator("#sl-drawer").inner_text()
    player.once("dialog", lambda dialog: dialog.dismiss())
    button.click()
    assert worker.evaluate("chrome.storage.local.get('watchList')")["watchList"] == initial["watchList"]
    assert not worker.evaluate("chrome.storage.local.get('watchStatuses')")
    messages = []

    def accept(dialog):
        messages.append(dialog.message)
        dialog.accept()

    player.once("dialog", accept)
    button.click()
    expect(player.locator("#sl-watch-note")).to_contain_text("已关联待看")
    assert len(messages) == 1 and "#9717" in messages[0] and "第 5 集" in messages[0]
    expect(button).to_be_hidden()
    expect(player.locator("#sl-follow")).to_have_text("记录到这里")
    expect(page.locator("#cards article")).to_have_count(1)
    expect(page.locator("#cards")).to_contain_text("周日再看")
    expect(page.locator("#cards")).to_contain_text("记录中")
    data = worker.evaluate("chrome.storage.local.get(null)")
    key = "pack:madoka_magica"
    [row] = data["watchList"]
    assert row["key"] == key and row["total"] == 12 and row["latest"] == 5
    assert row["episodes"] == [{"number": 5, "at": 75, "peak": 75, "done": False, "path": "/bangumi/play/ep4321"}]
    for field in ("watchSources", "watchNotes", "watchPlans", "watchUpdates"):
        assert data[field] == {key: initial[field]["bgm:9717"]}
    assert data["customKeywords"] == {"global": ["全局词"], "works": {key: ["别重复", "本剧词"]}}
    assert worker.evaluate("""async () => WatchShelf.dossierProgress(
      {pack_id:'madoka_magica',total_episodes:12}, await chrome.storage.local.get(null))""") is None
    assert "from=ignored" not in str(data)
    assert player.locator("#sl-drawer").evaluate("e => e.scrollWidth <= e.clientWidth")


def test_player_rechecks_the_selected_edition_and_does_not_write_on_conflicts(center):
    expect, worker, open_page = center
    initial = seed_pending(worker)
    page = open_page()
    player = open_player(page.context)
    expect(player.locator("#sl-link-pending")).to_be_visible()
    worker.evaluate("chrome.storage.local.set({watchStatuses:{'bgm:9717':'hold'}})")
    expect(player.locator("#sl-link-pending")).to_be_hidden()
    worker.evaluate("chrome.storage.local.set({watchStatuses:{}})")
    expect(player.locator("#sl-link-pending")).to_be_visible()
    player.evaluate("""() => {
      history.pushState({},'','/bangumi/play/ep4567');
      document.title='魔法少女小圆 第二季 第1话';
    }""")
    expect(player.locator("#sl-link-pending")).to_be_hidden()
    ordinary = open_player(page.context, "/video/BV1122")
    expect(ordinary.locator("#sl-follow")).to_be_enabled()
    expect(ordinary.locator("#sl-link-pending")).to_be_hidden()
    assert worker.evaluate("""async () => {
      const action={title:"魔法少女小圆",detected:"魔法少女小圆",key:"pack:madoka_magica",total:12,
        number:5,path:"/bangumi/play/ep4321",at:72,type:"pendingMatch"};
      const sender={url:"https://www.bilibili.com"+action.path,tab:{},frameId:0};
      const {candidate}=await saveWatchList(sender,action);
      if (!candidate || (await saveWatchList({...sender,frameId:1},action)).ok ||
          (await saveWatchList({...sender,url:sender.url+'9'},action)).ok) return false;
      const {watchList}=await chrome.storage.local.get('watchList');
      watchList[0].title="本机改名";
      await chrome.storage.local.set({watchList});
      try { await saveWatchList(sender,{...action,type:"joinPending",before:candidate}); }
      catch(err) { return err.message.includes("待看记录已变化"); }
      return false;
    }""")
    after = worker.evaluate("chrome.storage.local.get(null)")
    assert after["watchList"][0]["key"] == "bgm:9717"
    for field in ("watchSources", "watchNotes", "watchPlans", "watchUpdates", "customKeywords"):
        assert after[field] == initial[field]
