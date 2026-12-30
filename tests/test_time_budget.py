"""Only exact player lengths participate in the optional time filter."""

import json
import subprocess

from spoiler_lock.config import PROJECT_ROOT
from test_player_link import open_player


def test_duration_hints_are_bounded_ambiguous_safe_and_not_backed_up():
    subprocess.run(["node", "-e", r"""
    const a=require('node:assert/strict'), S=require('./extension/shelf');
    require('./extension/updates'); require('./extension/planner'); require('./extension/recovery');
    const U=WatchUpdates;
    const row={key:'ss:123',latest:20,title:'雨港',active:true,total:24,policy:'',
      episodes:Array.from({length:20},(_,i)=>({number:i+1,done:false,path:'/bangumi/play/ep'+(i+1),
        at:200,peak:210}))};
    const ep=S.episode(row);
    const hint={number:20,path:ep.path,duration:900};
    const state={};
    for(const duration of [0,-1,209,20,0.1,21601,Number.MAX_VALUE,Infinity,'1440',NaN])
      a.equal(U.rememberLength(row,state,{...hint,duration}),null);
    for (const path of ['//invalid','/bangumi/play/ss123','/video/BV123?x=2']) {
      const r={...row,episodes:[{...ep,path}]};
      a.equal(U.rememberLength(r,state,{...hint,path}),null);
    }
    const wrong={...row,episodes:[...row.episodes,{...ep,number:23}]};
    a.equal(U.rememberLength(wrong,state,hint),null);
    for(const e of row.episodes)
      state.lengths=U.rememberLength(row,state,{number:e.number,path:e.path,duration:800+e.number});
    a.equal(state.lengths.length,12);
    a.equal(U.remaining(row,ep,state),620);
    a.equal(U.remaining(wrong,ep,state),null);
    a.equal(U.remaining(row,{...ep,done:true},state),null);
    a.equal(U.remaining(row,{...ep,path:'/bangumi/play/ep9988'},state),null);
    a.equal(U.remaining(row,ep,{...state,skipped:[20]}),null);
    a.equal(U.remaining(row,ep,{lengths:[null,{},[]]}),null);
    a.equal(U.rememberLength(row,state,{...hint,duration:820}),null);
    const states={[row.key]:state};
    const board=U.dashboard([row],{},states,{},{});
    const fit=U.fitMinutes(board,states,10);
    a.deepEqual([fit.fits,fit.unknown,fit.available],[0,8,12]);
    a.equal(U.fitMinutes(board,states,15).entries[0].episodes.length,12);
    a.equal(U.fitMinutes(board,states,0).entries[0].episodes.length,20);
    a.equal(board.resume[0].episode.number,20);
    a.equal(board.missing,0);
    a.equal(WatchShelf.stats(row).completed,0);
    a.ok(!JSON.stringify(S.backupBundle({rows:[row],updates:states})).includes('lengths'));
    a.ok(!WatchRecovery.copy({watchList:[row],watchUpdates:states}).includes('lengths'));
    """], cwd=PROJECT_ROOT, check=True)


def load_local_media(player, at=840):
    # Use real local media metadata. Mocking a JS getter in the page would not
    # change the isolated extension's view of the player. No external network.
    return player.evaluate("""async at => {
      const v=document.querySelector('video'), rate=8000, samples=rate*1440+800;
      const bytes=new Uint8Array(44+samples), header=new DataView(bytes.buffer);
      const tag=(i,s)=>bytes.set(new TextEncoder().encode(s),i);
      const u32=(i,n)=>header.setUint32(i,n,true), u16=(i,n)=>header.setUint16(i,n,true);
      tag(0,'RIFF');u32(4,samples+36);tag(8,'WAVEfmt ');u32(16,16);u16(20,1);u16(22,1);
      u32(24,rate);u32(28,rate);u16(32,1);u16(34,8);tag(36,'data');u32(40,samples);
      bytes.fill(128,44);
      v.muted=true;
      const ready=new Promise((resolve,reject)=>{v.onloadedmetadata=resolve;v.onerror=reject;});
      v.src=URL.createObjectURL(new Blob([bytes],{type:'audio/wav'}));
      await ready;
      const seeked=new Promise(resolve=>v.onseeked=resolve);
      v.currentTime=at;
      await seeked;
      return v.duration;
    }""", at)


def test_real_player_metadata_and_budget_filters_do_not_change_progress(center):
    expect, worker, open_page = center
    home, queue, popup = open_page(), open_page("shelf.html#queue"), open_page("popup.html")
    player = open_player(home.context)
    length = load_local_media(player)
    assert 1440 < length < 1441
    player.once("dialog", lambda d: d.accept())
    player.click("#sl-follow")
    expect(player.locator("#sl-watch-note")).to_contain_text("已加入追番")
    expect(home.locator("#detail")).to_contain_text("还剩 10:01")
    expect(popup.locator("#lastShow")).to_contain_text("剩 10:01")
    expect(queue.locator("#resumeList .leftTime")).to_contain_text("还剩 10:01")
    expect(queue.locator("#timeBudget")).to_be_visible()
    worker.evaluate("""async () => {
      const {watchList,watchUpdates}=await chrome.storage.local.get(['watchList','watchUpdates']);
      const eps=[{number:1,path:'/bangumi/play/ep99',at:600,peak:720,done:false},
                 {number:2,path:'/bangumi/play/ep98',at:720,peak:720,done:false}];
      watchList.push({title:'本机演示',key:'ss:42',episodes:eps,total:12,latest:2,active:true,policy:''});
      watchUpdates['ss:42']={lengths:[{number:1,path:eps[0].path,seconds:1200}],confirmed:[1,2,3]};
      await chrome.storage.local.set({watchList,watchUpdates});
    }""")
    expect(queue.locator("#resumeCount")).to_have_text("2 部")
    expect(queue.locator("#catchupCount")).to_have_text("1 集")
    before = worker.evaluate("chrome.storage.local.get(['watchList','watchUpdates'])")
    queue.bring_to_front()
    target = queue.locator('#timeBudget [data-minutes="10"]')
    target.click()
    expect(target).to_have_attribute("aria-pressed", "true")
    expect(queue.locator("#budgetSummary")).to_contain_text("另有 1 集未取得片长")
    expect(queue.locator("#resumeList .queueLine")).to_have_count(1)
    expect(queue.locator("#resumeList")).to_contain_text("第 1 集")
    expect(queue.locator("#resumeList .queuePlay")).to_have_attribute("href", "https://www.bilibili.com/bangumi/play/ep99?t=600")
    expect(queue.locator("#catchupGroup")).to_be_visible()
    queue.click('#timeBudget [data-minutes="15"]')
    expect(queue.locator("#resumeList .queueLine")).to_have_count(2)
    assert worker.evaluate("chrome.storage.local.get(['watchList','watchUpdates'])") == before
    for width in [320, 375, 600, 768, 870, 1440]:
        queue.set_viewport_size({"width": width, "height": 830})
        assert queue.evaluate("document.documentElement.scrollWidth<=innerWidth")
    queue.click('#timeBudget [data-minutes="0"]')
    expect(queue.locator("#resumeList select")).to_have_value("2")
    with home.expect_download() as saved:
        home.once("dialog", lambda d: d.accept())
        home.click("#export")
    assert "lengths" not in json.dumps(json.loads(saved.value.path().read_bytes()))
    # After a completion the active filter must not recommend that episode again.
    target.click()
    queue.get_by_role("button", name="标记看完", exact=True).click()
    expect(queue.locator("#budgetSummary")).to_contain_text("没有符合时间的分集")
    expect(queue.locator("#resumeList")).to_be_hidden()
    queue.click("#queueMessage button")
    expect(queue.locator("#resumeList .queueLine")).to_have_count(1)
    expect(queue.locator("#resumeList")).to_contain_text("还剩 10:00")
