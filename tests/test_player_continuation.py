"""Switching seasons, individual episode pages and optional packs must not split a series."""

import subprocess

from spoiler_lock.config import PROJECT_ROOT
from test_player_link import open_player


def test_existing_title_suggestions_require_one_consistent_tv_edition():
    script = r"""
    const assert = require("node:assert/strict");
    const S = require("./extension/shelf"), W = require("./extension/watch_link");
    const catalog = W.editions([[42,["雨港电台","雨のラジオ"]],[43,["雨港电台 第二季"]]]);
    const action = {key:"title:雨港电台",title:"雨港电台",detected:"雨港电台",
      path:"/bangumi/play/ep827",total:0,number:2,at:9};
    const ep = {number:1,path:"/bangumi/play/ss23",at:31,peak:45,done:false};
    const row = {key:"ss:23",title:"雨港电台",policy:"protect",active:true,latest:1,total:12,episodes:[ep]};
    const state = {watchList:[row],watchSources:{"ss:23":{id:42,eps:12}}};
    const pick = (a={},s={}) => W.continuation(catalog,{...action,...a},{...state,...s});
    assert.equal(pick().from,row.key);
    assert.equal(pick({detected:"雨のラジオ",key:"pack:rain"}).kind,"continue");
    const same = {...action,number:1};
    const upgraded = W.connect([row],same,pick(same));
    assert.deepEqual(upgraded[0].episodes,[{...ep,path:action.path}]);
    assert.equal(ep.path,"/bangumi/play/ss23");
    assert.equal(W.connect([row],action,pick())[0].episodes[1].done,false);
    for (const patch of [{title:"雨港电台 第二季"},{detected:"雨港电台 第二季"},
         {key:"ss:24"},{total:13},{number:13},{number:0},{path:"/video/BV99"},
         {path:"/bangumi/play/ss23"},{path:"/bangumi/play/ep827?t=40"}])
      assert.equal(pick(patch),null,JSON.stringify(patch));
    for (const patch of [{watchList:[row,{...row,key:"ss:24"}]},
        {watchSources:{"ss:23":{id:43}}},{watchSources:{"ss:23":{id:42,eps:24}}},
        {watchStatuses:{"ss:23":"hold"}},{watchUpdates:{"ss:23":{skipped:[2]}}},
        {watchList:[{...row,active:false}]},{watchList:[{...row,episodes:[{...ep,path:"/video/BV11"}]}]},
        {watchList:[{...row,episodes:[{...ep,path:action.path}]}]}])
      assert.equal(pick({},patch),null,JSON.stringify(patch));
    const other = {...row,key:"pack:different"};
    assert.equal(pick({key:"pack:rain"},{watchList:[other]}),null);
    assert.throws(()=>W.connect([{...row,episodes:[{...ep,at:41}]}],action,pick()),/变化/);
    const recorded = {...row,episodes:[{...ep,path:action.path}]};
    const url = "https://www.bilibili.com"+action.path;
    assert.equal(S.identify(action.title,null,2,url,[recorded]),null);
    assert.equal(S.identify(action.title,null,1,url,[recorded]).key,row.key);
    const first = {...row,episodes:[{...ep,path:"/bangumi/play/ep123"}]};
    const stateWithLink = {nextLink:{from:first.episodes[0].path,path:action.path,number:2,seen:Date.now()}};
    const links = new Map([[row.key,stateWithLink]]);
    const jump = S.episodeRoutes([first],links);
    assert.equal(S.identify(action.title,null,2,url,[first],jump).key,row.key);
    assert.equal(S.identify(action.title+" 第二季",null,2,url,[first],jump),null);
    assert.equal(S.identify(action.title,null,2,url,[row,{...row,key:action.key}],jump),null);
    const expired = S.episodeRoutes([first],links,Date.now()+31*86400000);
    assert.equal(expired.has(action.path),false);
    assert.equal(S.episodeRoutes([{...first,active:false}],links).has(action.path),false);
    const conflict = {...first,key:"ss:24",episodes:[{...ep,path:"/bangumi/play/ep999"}]};
    links.set(conflict.key,{nextLink:{...stateWithLink.nextLink,from:conflict.episodes[0].path}});
    assert.equal(S.episodeRoutes([first,conflict],links).get(action.path),null);
    assert.equal(S.episodeRoutes([first,recorded],links).get(action.path).number,1);
    assert.equal(S.identify(action.title,{title:action.title,total_episodes:12,pack_id:"other"},1,url,
      [{...recorded,key:"pack:original"}]),null);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


SEED = """async () => {
  const key="ss:900";
  await chrome.storage.local.set({watchList:[
    {key,title:"雨港电台",policy:"balanced",active:true,total:12,latest:1,
     episodes:[{number:1,path:"/bangumi/play/ss900",at:520,peak:555,done:false}]}],
    watchMoments:{[key]:[{number:1,at:36,text:"不会出现在网页里的私人便签"}]},
    watchNotes:{[key]:{score:8,note:"家里等我",updatedAt:100}},
    watchPlans:{[key]:{time:"19:30",days:[2],lead:0,notify:false}}
  });
  return await chrome.storage.local.get(null);
}"""


def test_attach_ep_to_original_ss_and_continue_by_observed_link(center):
    expect, worker, open_page = center
    original = worker.evaluate(SEED)
    home = open_page()
    extra = """<div class="ep-list">
       <a class="ep-item" href="/bangumi/play/ep457">第2话</a>
       <a class="ep-item" href="/bangumi/play/ep632?from=nope">第3话</a>
    </div>"""
    player = open_player(home.context, "/bangumi/play/ep457", "雨港电台 第2话", extra)
    player.set_viewport_size({"width": 320, "height": 740})
    link = player.locator("#sl-link-pending")
    expect(link).to_have_text("接到已有追番")
    expect(player.locator("#sl-follow")).to_have_text("单独加入")
    assert "私人便签" not in player.locator("body").text_content()
    player.once("dialog", lambda d: d.dismiss())
    link.click()
    assert worker.evaluate("chrome.storage.local.get('watchList')")["watchList"] == original["watchList"]
    player.once("dialog", lambda d: d.accept())
    link.click()
    expect(player.locator("#sl-follow")).to_have_text("记录到这里")
    expect(player.locator("#sl-progress-note")).to_contain_text("第 1 集")
    expect(home.locator("#headline")).to_have_text("雨港电台")
    expect(home.locator("#cards article")).to_have_count(1)
    after = worker.evaluate("chrome.storage.local.get(null)")
    row, = after["watchList"]
    assert (row["key"], row["latest"], row["policy"]) == ("ss:900", 2, "balanced")
    assert row["episodes"][0] == original["watchList"][0]["episodes"][0]
    assert row["episodes"][1]["path"] == "/bangumi/play/ep457"
    assert after["watchUpdates"]["ss:900"]["nextLink"]["path"] == "/bangumi/play/ep632"
    assert "nope" not in str(after)
    for field in ("watchMoments", "watchNotes", "watchPlans"):
        assert after[field] == original[field]
    # A fresh page must resolve the real adjacent URL without a name-only merge.
    following = open_player(home.context, "/bangumi/play/ep632", "雨港电台 第3话")
    expect(following.locator("#sl-follow")).to_have_text("记录到这里")
    expect(following.locator("#sl-link-pending")).to_be_hidden()
    assert worker.evaluate("chrome.storage.local.get('watchList')")["watchList"] == [row]
    following.click("#sl-follow")
    expect(following.locator("#sl-watch-note")).to_contain_text("已记录第 3 集")
    saved, = worker.evaluate("chrome.storage.local.get('watchList')")["watchList"]
    assert saved["key"] == "ss:900" and saved["latest"] == 3
    assert [ep["done"] for ep in saved["episodes"]] == [False, False, False]


def test_replace_only_season_path_and_ignore_stale_confirmations(center):
    expect, worker, open_page = center
    original = worker.evaluate(SEED)
    page = open_page()
    assert worker.evaluate("""async () => {
      const action={type:"pendingMatch",title:"雨港电台",detected:"雨港电台",key:"title:雨港电台",
        path:"/bangumi/play/ep101",number:1,total:0,at:20};
      const sender={url:"https://www.bilibili.com"+action.path,frameId:0,tab:{}};
      const {candidate} = await saveWatchList(sender,action);
      if (candidate?.kind !== "continue") return false;
      const {watchList} = await chrome.storage.local.get("watchList");
      watchList[0].episodes[0].at=540;
      await chrome.storage.local.set({watchList});
      try { await saveWatchList(sender,{...action,type:"joinPending",before:candidate}); }
      catch(error){ return error.message.includes("进度已变化"); }
      return false;
    }""")
    player = open_player(page.context, "/bangumi/play/ep101", "雨港电台 第1话")
    messages = []

    def accept(dialog):
        messages.append(dialog.message)
        dialog.accept()

    player.once("dialog", accept)
    player.click("#sl-link-pending")
    assert "9:00" in messages[0] and "只更新" in messages[0]
    expect(player.locator("#sl-resume")).to_have_text("跳到 9:00")
    expect(player.locator("#sl-link-pending")).to_be_hidden()
    old = original["watchList"][0]["episodes"][0]
    row, = worker.evaluate("chrome.storage.local.get('watchList')")["watchList"]
    assert row["episodes"] == [{**old, "at": 540, "path": "/bangumi/play/ep101"}]
    other = open_player(page.context, "/bangumi/play/ep309", "雨港电台 第二季 第1话")
    expect(other.locator("#sl-follow")).to_have_text("＋ 加入追番")
    expect(other.locator("#sl-link-pending")).to_be_hidden()


def test_known_episode_route_disagreement_blocks_recording_and_automatic_unlock(center):
    expect, worker, open_page = center
    before = worker.evaluate("""async () => {
      const watchList=[{key:"pack:madoka_magica",title:"魔法少女小圆",active:true,policy:"",
        latest:1,total:12,episodes:[{number:1,path:"/bangumi/play/ep4321",at:24,peak:24,done:false}]}];
      await chrome.storage.local.set({watchList});
      return watchList;
    }""")
    player = open_player(open_page().context)
    expect(player.locator("#sl-progress-note")).to_contain_text("分集地址与本机记录冲突")
    expect(player.locator("#sl-episode")).to_have_value("0")
    expect(player.locator("#sl-follow")).to_be_disabled()
    expect(player.locator("#sl-qa")).to_be_hidden()
    player.evaluate("document.querySelector('video').dispatchEvent(new Event('playing'))")
    player.evaluate("document.title='魔法少女小圆 第1话'")
    expect(player.locator("#sl-resume")).to_have_text("跳到 0:24")
    expect(player.locator("#sl-follow")).to_be_enabled()
    assert worker.evaluate("chrome.storage.local.get('watchList')")["watchList"] == before
