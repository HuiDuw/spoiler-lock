"""Manual catch-up is an explicit local confirmation, never a fabricated player visit."""

import subprocess

from spoiler_lock.config import PROJECT_ROOT
from test_player_link import open_player


def test_prior_completions_are_sparse_reversible_and_never_backfill_seconds():
    subprocess.run(["node", "-e", r"""
    const A=require("node:assert/strict"), S=require("./extension/shelf");
    require("./extension/planner");
    require("./extension/updates");
    require("./extension/catalog");
    require("./extension/transfers");
    const U=WatchUpdates, key="pack:show", pack={pack_id:"show",title:"演示",total_episodes:6};
    const ep=(number,done=false)=>({number,done,at:50,peak:100,path:"/bangumi/play/ep"+number});
    const row={key,title:pack.title,total:6,latest:5,active:true,policy:"",episodes:[ep(2,true),ep(5)]};
    const source=AnimeCatalog.source({id:951,title:row.title,eps:6});
    const states={confirmed:[1,2,3,4,5,6],added:[3,4,6],skipped:[3]};
    const state={watchList:[row],watchUpdates:{[key]:states},watchSources:{[key]:source},
      watchActivity:{"2026-12-01":{[key]:21000}}};
    const original=JSON.stringify(state);
    const choices=S.priorChoices(row,states.skipped);
    A.deepEqual(choices.available,[1,4]);
    const fill={type:"edit",key,number:5,before:{},priorBefore:choices.signature,priorDone:[1,4]};
    for(const bad of [[2],[3],[5],[1,1],[4,1],[1,9],[0],['1'],null,'1-4']) {
      A.throws(()=>S.editPatch(state,{...fill,priorDone:bad},0));
    }
    A.throws(()=>S.editPatch(state,{...fill,priorBefore:"stale"},0));
    A.throws(()=>S.editPatch({...state,watchUpdates:{}},fill,0),/已变化/);
    const patch=S.editPatch(state,fill,0), saved=patch.watchList[0];
    A.deepEqual(Object.keys(patch),["watchList"]);
    A.equal(JSON.stringify(state),original);
    A.equal(saved.latest,5);
    A.deepEqual(saved.episodes,row.episodes);
    A.equal(S.episode(saved,1),undefined);
    A.deepEqual(S.stats(saved),{completed:3,highest:5,finished:false});
    A.deepEqual(S.dossierProgress(pack,{...state,...patch}),{episode:2,ms:null});
    A.deepEqual(S.playbackGap(saved,5,[3]),{number:3,reason:"skipped"});
    A.deepEqual(U.queue(saved,states),{unseen:[5,6],added:[6]});
    A.throws(()=>U.checkIn(saved,states,{confirmed:"1-6",skipped:"1"}),/已补记/);
    const newState={...state,...patch,watchUpdates:{}};
    const all={...fill,priorDone:[1,3,4],priorBefore:S.priorChoices(saved).signature};
    const full=S.editPatch(newState,all,0);
    A.deepEqual(S.dossierProgress(pack,full),{episode:5,ms:50000});
    A.equal(S.playbackGap(full.watchList[0],5),null);
    const back=S.editPatch(full,{...all,priorBefore:S.priorChoices(full.watchList[0]).signature,priorDone:[]},0);
    A.equal(S.dossierProgress(pack,back),null);
    A.deepEqual(back.watchList[0],row);
    A.throws(()=>S.editPatch(full,all,0),/已变化/);
    const tick={type:"track",key,at:25,number:1,path:"/bangumi/play/ep1"};
    const replay=S.update(full.watchList,tick)[0];
    A.deepEqual(replay.priorDone,[3,4]);
    A.equal(S.episode(replay,1).done,true);
    A.equal(S.stats(replay).completed,4);
    A.deepEqual(S.dossierProgress(pack,{watchList:[replay]}),{episode:1,ms:25000});
    const done={...saved,priorDone:[1,3,4],episodes:[ep(2,true),ep(5,true)],total:5};
    A.equal(S.stats(done).finished,true);
    A.equal(S.statusOf(done),"done");
    const time=new Date("2027-01-01T08:00:00");
    A.deepEqual(WatchPlanner.upcoming([done],{[key]:{time:"09:00",days:[5]}},time),[]);
    const transfer=ShelfTransfer.outgoing({...state,...full})[0];
    A.equal(transfer.item[2],5); A.equal(transfer.item.length,4);
    A.ok(!JSON.stringify(transfer).includes("priorDone"));
    """], cwd=PROJECT_ROOT, check=True)


def test_prior_episodes_require_explicit_v4_backup_and_consistent_records():
    subprocess.run(["node", "-e", r"""
    const A=require("node:assert/strict"), S=require("./extension/shelf");
    const key="ss:42", e={number:5,path:"/bangumi/play/ep111",done:false,at:30,peak:50};
    const row={key,title:"演示",total:6,policy:"",active:true,latest:5,episodes:[e],priorDone:[1,3]};
    const state={rows:[row],updates:{[key]:{confirmed:[1,3,4],skipped:[4]}}};
    const bare=S.backup(state.rows);
    A.equal(bare.format,"spoilerlock-watchlist-v4");
    A.deepEqual(S.parse(JSON.stringify(bare)),[{...row,active:false}]);
    for (const source of [state,{rows:[row]}]) {
      const bundle=S.backupBundle(source);
      A.equal(bundle.format,"spoilerlock-watchlist-v4");
      A.deepEqual(S.parseBundle(JSON.stringify(bundle)).rows,[{...row,active:false}]);
      for (const version of ["v1","v2","v3"]) {
        A.throws(()=>S.parseBundle(JSON.stringify({...bundle,format:"spoilerlock-watchlist-"+version})));
      }
      for (const list of [[1,1],[1,5],[2,1],[6],[7],[-1],[true],[],null,{}]) {
        A.throws(()=>S.parseBundle(JSON.stringify({...bundle,rows:[{...row,priorDone:list}]})));
      }
    }
    const corrupt={...S.backupBundle(state),updates:{[key]:{confirmed:[1,3,4],skipped:[1]}}};
    A.throws(()=>S.parseBundle(JSON.stringify(corrupt)));
    A.throws(()=>S.validate([{...row,extra:1}]));
    A.throws(()=>S.validate([{...row,key:"bgm:5",episodes:[],latest:0,active:false}]));
    """], cwd=PROJECT_ROOT, check=True)


def test_phone_progress_must_be_confirmed_and_can_be_retracted_across_tabs(center):
    expect, worker, open_page = center
    home = open_page()
    player = open_player(home.context)
    player.once("dialog", lambda d: d.accept())
    player.click("#sl-follow")
    expect(player.locator("#sl-gap-actions")).to_be_visible()
    expect(home.locator("#priorShortcut")).to_be_visible()
    with home.context.expect_page() as new_editor:
        player.click("#sl-gap-edit")
    edit = new_editor.value
    expect(edit.locator("#priorEpisodes")).to_be_visible()
    assert edit.url.endswith("#library")
    assert "pack" not in edit.url
    edit.set_viewport_size({"width": 320, "height": 610})
    expect(edit.locator("#priorAvailable")).to_contain_text("1-4")
    expect(edit.locator("#priorEpisodes")).to_have_value("")
    edit.fill("#priorEpisodes", "1,3-4")
    expect(edit.locator("#priorPreview")).to_contain_text("已连续看完至第 1 集")
    edit.click("#priorAll")
    expect(edit.locator("#priorEpisodes")).to_have_value("1-4")
    expect(edit.locator("#priorPreview")).to_contain_text("已连续看完至第 4 集")
    assert edit.locator("#editor").evaluate("el=>el.scrollWidth<=el.clientWidth")
    edit.once("dialog", lambda d: d.dismiss())
    edit.click("#save")
    expect(edit.locator("#editor")).to_be_visible()
    expect(player.locator("#sl-episode")).to_have_value("0")
    prompts = []

    def accept(d):
        prompts.append(d.message)
        d.accept()

    edit.once("dialog", accept)
    edit.click("#save")
    assert "1-4" in prompts[0] and "剧情解锁" in prompts[0]
    expect(edit.locator("#editor")).not_to_be_visible()
    expect(home.locator("#cards")).to_contain_text("含手动补记 4 集")
    expect(player.locator("#sl-gap-actions")).to_be_hidden()
    expect(player.locator("#sl-episode")).to_have_value("4")
    data = worker.evaluate("chrome.storage.local.get(['watchList','watchActivity'])")
    assert data["watchList"][0]["priorDone"] == [1, 2, 3, 4]
    assert len(data["watchList"][0]["episodes"]) == 1 and not data.get("watchActivity")
    player.click("#sl-recap")
    expect(player.locator("#sl-answer")).to_contain_text("丘比")
    home.click("#manage")
    home.click("#priorBox summary")
    home.click("#priorReset")
    home.once("dialog", accept)
    home.click("#save")
    expect(player.locator("#sl-answer")).to_be_empty()
    expect(player.locator("#sl-gap-actions")).to_be_visible()
    expect(home.locator("#cards")).to_contain_text("已看完 0 / 12 集")
    assert "priorDone" not in worker.evaluate("chrome.storage.local.get('watchList')")["watchList"][0]


def test_stale_manual_range_does_not_overwrite_a_newly_started_episode_or_notes(center):
    expect, worker, open_page = center
    home = open_page()
    player = open_player(home.context)
    player.once("dialog", lambda d: d.accept())
    player.click("#sl-follow")
    home.click("#priorShortcut")
    home.click("#priorAll")
    home.fill("#workNote", "这一条不能被部分保存")
    player.evaluate("""() => {
      history.pushState({},'', '/bangumi/play/ep110');
      document.title='魔法少女小圆 第2话';
    }""")
    expect(player.locator("#sl-mode")).to_contain_text("第 2 集")
    player.click("#sl-follow")
    expect(player.locator("#sl-watch-note")).to_contain_text("已记录第 2 集")
    home.once("dialog", lambda d: d.accept())
    home.click("#save")
    expect(home.locator("#error")).to_contain_text("可补记的集号已变化")
    expect(home.locator("#editor")).to_be_visible()
    data = worker.evaluate("chrome.storage.local.get(['watchList','watchNotes'])")
    assert data["watchList"][0]["latest"] == 2 and "priorDone" not in data["watchList"][0]
    assert not data.get("watchNotes")
    home.click("#close")
    home.click("#priorShortcut")
    expect(home.locator("#priorAvailable")).to_contain_text("1, 3-4")
    home.fill("#priorEpisodes", "1-4")
    expect(home.locator("#priorPreview")).to_contain_text("第 2 集已有播放记录")
    home.click("#save")
    expect(home.locator("#error")).to_contain_text("第 2 集已有播放记录")
