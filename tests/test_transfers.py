"""Explicit, minimal watch-list transfers. No external service or account required."""

import json
import subprocess

from spoiler_lock.config import PROJECT_ROOT


def test_transfer_format_bounds_ambiguity_and_atomic_preview():
    script = r"""
    const assert = require("node:assert/strict");
    const S = require("./extension/shelf");
    require("./extension/catalog");
    const T = require("./extension/transfers");
    const row = i => ({key:"ss:"+i,title:"personal "+i,total:9999,policy:"",active:true,
      latest:9999,episodes:[{number:9999,at:37,peak:58,path:"/video/BVabc",done:false}]});
    const state = {watchList:Array.from({length:100},(_,i)=>row(i+1)),watchNotes:{},
      watchSources:Object.fromEntries(Array.from({length:100},(_,i)=>["ss:"+(i+1),{id:999999999-i}]))};
    const selected = T.outgoing(state);
    const snapshot = T.snapshotFor(state,selected,23);
    assert.equal(snapshot.items.length,100);
    assert.ok(Buffer.byteLength(JSON.stringify(snapshot))+T.key.length<3000);
    assert.deepEqual(snapshot.items[0],[999999999,3,9999,9999]);
    for (const bad of [{...snapshot,v:2},{...snapshot,extra:true},{...snapshot,items:[]},
      {...snapshot,items:[[1,3,-1,0]]},{...snapshot,items:[[1,7,1,1]]},
      {...snapshot,items:[[1,1,0,0],[1,2,4,4]]},{...snapshot,items:[[1,2,0,0,"private"]]}])
      assert.throws(()=>T.validate(bad));
    const incoming = T.fromSnapshot(snapshot,()=>null);
    const local = {watchList:[],watchSources:{}};
    const diff = T.preview(local,incoming);
    const {patch} = T.apply(local,diff,100);
    assert.ok(patch.watchList.every(r => S.pending(r) && !r.active && !r.episodes.length));
    assert.equal(S.dossierProgress({pack_id:"x",total_episodes:9999},patch),null);
    assert.ok(T.preview(patch,incoming).every(v=>v.kind==="same"));
    assert.deepEqual(local,{watchList:[],watchSources:{}});
    const newRow = {item:[1,3,2,20],source:{id:1,title:"a"}};
    assert.throws(()=>T.apply(state,T.preview(state,[newRow]),200),/100/);
    assert.throws(()=>T.apply(state,[diff[0]],200),/变化/);
    state.watchSources["ss:2"].id = state.watchSources["ss:1"].id;
    assert.equal(T.outgoing(state).length,98);
    assert.equal(T.preview(state,incoming)[0].kind,"ambiguous");
    assert.throws(()=>T.snapshotFor(state,selected,200),/变化/);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_browser_sync_snapshot_roundtrip_stale_actions_and_clear(center):
    expect, worker, open_page = center
    worker.evaluate("""chrome.storage.local.set({
      watchList:[{key:"ss:1",title:"私人名字",latest:4,total:12,active:true,policy:"protect",episodes:[
        {number:4,path:"/video/BV123",at:22,peak:47,done:false}]}],
      watchSources:{"ss:1":AnimeCatalog.source({id:622288,title:"源名称"})},
      watchNotes:{"ss:1":{note:"隐私评价",score:10,updatedAt:1}}
    })""")
    page = open_page("shelf.html#sync")
    page.on("dialog", lambda d: d.accept())
    page.set_viewport_size({"width": 360, "height": 760})
    assert not worker.evaluate("chrome.storage.sync.get(null)")
    page.click("#previewSave")
    expect(page.locator("#transferItems")).to_contain_text("私人名字")
    expect(page.locator("#applyTransfer")).to_be_disabled()
    page.check("#transferAll")
    page.click("#applyTransfer")
    expect(page.locator("#transferStatus")).to_contain_text("已写入 1 部")
    stored = worker.evaluate("chrome.storage.sync.get(null)")
    snapshot = stored["watchShelfTransfer"]
    assert stored == {"watchShelfTransfer": {"at": snapshot["at"], "items": [[622288, 3, 4, 12]], "v": 1}}
    worker.evaluate("chrome.storage.local.set({watchList:[],watchSources:{},watchNotes:{}})")
    page.click("#previewRead")
    expect(page.locator(".transferLine[data-kind=new]")).to_have_count(1)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.check("#transferAll")
    worker.evaluate("chrome.storage.sync.set({watchShelfTransfer:{v:1,at:12,items:[[622288,2,12,12]]}})")
    page.click("#applyTransfer")
    expect(page.locator("#transferStatus")).to_contain_text("快照已变化")
    assert worker.evaluate("(async()=> (await chrome.storage.local.get('watchList')).watchList)()") == []
    page.click("#previewRead")
    page.check("#transferAll")
    page.click("#applyTransfer")
    expect(page.locator("#transferStatus")).to_contain_text("已新增 1 部")
    data = worker.evaluate("chrome.storage.local.get(null)")
    row = data["watchList"][0]
    assert row["key"] == "bgm:622288" and not row["episodes"] and not row["active"]
    assert data["watchNotes"][row["key"]]["reference"] == {"episode": 12, "status": "done", "total": 12}
    page.click("#previewRead")
    expect(page.locator(".transferLine[data-kind=same] input")).to_be_disabled()
    worker.evaluate("chrome.storage.sync.set({other: 1})")
    page.click("#removeSnapshot")
    expect(page.locator("#transferStatus")).to_contain_text("已清除")
    assert worker.evaluate("chrome.storage.sync.get(null)") == {"other": 1}
    assert worker.evaluate("chrome.storage.local.get('watchList')") == {"watchList": [row]}
    # Unknown versions cannot be imported, but the user can still remove their snapshot.
    worker.evaluate("chrome.storage.sync.set({watchShelfTransfer:{v:99}})")
    page.click("#previewRead")
    expect(page.locator("#transferStatus")).to_contain_text("版本不支持")
    page.click("#removeSnapshot")
    expect(page.locator("#transferStatus")).to_contain_text("已清除")


def test_lite_transfer_file_uses_no_account_and_excludes_private_fields(center, tmp_path):
    expect, worker, open_page = center
    worker.evaluate("""chrome.storage.local.set({
      watchList:[{key:"bgm:622288",title:"私人别名",episodes:[],total:12,latest:0,active:false,policy:""}],
      watchStatuses:{"bgm:622288":"hold"},
      watchNotes:{"bgm:622288":{note:"私密笔记",score:8,updatedAt:1,
        reference:{status:"done",episode:12,total:12}}}
    })""")
    page = open_page("shelf.html#sync")
    page.click(".syncFiles summary")
    page.click("#exportLite")
    page.check("#transferAll")
    with page.expect_download() as download:
        page.click("#applyTransfer")
    path = tmp_path / "lite.json"
    download.value.save_as(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data == {"at": data["at"], "v": 1, "items": [[622288, 4, 0, 12]]}
    worker.evaluate("chrome.storage.local.set({watchList:[],watchStatuses:{},watchNotes:{}})")
    page.set_input_files("#liteFile", str(path))
    page.check("#transferAll")
    page.click("#applyTransfer")
    expect(page.locator("#transferStatus")).to_contain_text("已新增 1 部")
    result = worker.evaluate("chrome.storage.local.get(null)")
    assert result["watchStatuses"] == {"bgm:622288": "hold"}
    assert result["watchList"][0]["episodes"] == []
    assert result["watchNotes"]["bgm:622288"]["score"] == 0
    assert not worker.evaluate("chrome.storage.sync.get(null)")
    path.write_text('{"format":"spoilerlock-watchlist-v3"}', encoding="utf-8")
    page.set_input_files("#liteFile", str(path))
    expect(page.locator("#transferStatus")).to_contain_text("片单快照格式")
    path.write_text("a" * 8193, encoding="utf-8")
    page.set_input_files("#liteFile", str(path))
    expect(page.locator("#transferStatus")).to_contain_text("8 KiB")


def test_public_collection_network_scope_pagination_and_conflicts(center):
    expect, worker, open_page = center
    worker.evaluate("""chrome.storage.local.set({
      watchList:[{key:"ss:1",title:"播放中的作品",latest:1,total:13,active:true,policy:"",episodes:[
        {number:1,path:"/video/BV123",at:22,peak:47,done:false}]}],
      watchSources:{"ss:1":AnimeCatalog.source({id:911111,title:"原名"})},
      watchNotes:{"ss:1":{note:"我的短评",score:9,updatedAt:1}}
    })""")
    page = open_page("shelf.html#sync")
    page.evaluate("""() => {
      window.calls = [];
      chrome.permissions.request = async () => window.allowed;
      const original = window.fetch;
      window.fetch = async (url,opts) => {
        if(!String(url).startsWith("https://api.bgm.tv/")) return original(url,opts);
        window.calls.push({url,opts});
        if(window.slow) return new Promise((_,reject)=>opts.signal.addEventListener("abort",()=>reject(Error())));
        if(window.rateLimited) return new Response("",{status:429});
        const offset = Number(new URL(url).searchParams.get("offset"));
        const row = id => ({subject_id:id,subject_type:2,private:false,type:3,rate:5,ep_status:8,
          comment:"敏感评论",subject:{id,type:2,name_cn:"海边电台"+id,eps:13,short_summary:"秘密情节"}});
        const data = offset ? [row(911113)] : [row(911111), row(911112), row(911112),
          {...row(1),private:true}, {...row(2),subject_type:1}, {...row(3),subject_id:300},
          {...row(4),type:1}, {...row(5),ep_status:10000}];
        return Response.json({total:9,data,offset,limit:50});
      };
    }""")
    page.fill("#collectionUser", "demo_user")
    page.select_option("#collectionType", "3")
    page.click("#fetchCollection")
    expect(page.locator("#transferStatus")).to_contain_text("未获联网权限")
    assert not page.evaluate("window.calls")
    page.evaluate("window.allowed=true")
    page.click("#fetchCollection")
    expect(page.locator(".transferLine")).to_have_count(2)
    first = page.evaluate("window.calls[0]")
    assert first["url"] == "https://api.bgm.tv/v0/users/demo_user/collections?subject_type=2&limit=50&offset=0&type=3"
    assert first["opts"]["credentials"] == "omit" and first["opts"]["redirect"] == "error"
    assert not first["opts"].get("body") and first["opts"]["referrerPolicy"] == "no-referrer"
    page.click("#collectionNext")
    expect(page.locator(".transferLine")).to_contain_text("海边电台911113")
    expect(page.locator("#collectionNext")).to_be_disabled()
    page.click("#collectionPrev")
    expect(page.locator(".transferLine")).to_have_count(2)
    page.check("#transferAll")
    conflict = page.locator(".transferLine[data-kind=conflict] input")
    expect(conflict).not_to_be_checked()
    conflict.check()
    before = worker.evaluate("chrome.storage.local.get(null)")
    worker.evaluate("chrome.storage.local.set({watchStatuses:{'ss:1':'hold'}})")
    page.click("#applyTransfer")
    expect(page.locator("#transferStatus")).to_contain_text("重新预览")
    assert not page.locator("#transferAll").is_checked()
    assert worker.evaluate("chrome.storage.local.get('watchList')")["watchList"] == before["watchList"]
    page.click("#fetchCollection")
    page.check("#transferAll")
    conflict.check()
    page.click("#applyTransfer")
    expect(page.locator("#transferStatus")).to_contain_text("已新增 1 部，更新 1 条")
    result = worker.evaluate("chrome.storage.local.get(null)")
    assert result["watchList"][0] == before["watchList"][0]
    assert result["watchNotes"]["ss:1"]["note"] == "我的短评" and result["watchNotes"]["ss:1"]["score"] == 9
    assert result["watchNotes"]["ss:1"]["reference"]["episode"] == 8
    assert result["watchStatuses"] == {"ss:1": "hold"}
    assert result["watchList"][1]["episodes"] == []
    for text in ("敏感评论", "秘密情节", "demo_user"):
        assert text not in json.dumps(result, ensure_ascii=False)
    assert worker.evaluate("chrome.storage.sync.get(null)") == {}
    page.evaluate("window.rateLimited=true")
    page.click("#fetchCollection")
    expect(page.locator("#transferStatus")).to_contain_text("过于频繁")
    page.evaluate("window.slow=true")
    page.click("#fetchCollection")
    page.click("#cancelTransfer")
    expect(page.locator("#syncPreview")).to_be_hidden()
    page.evaluate("""() => {
        const original = window.setTimeout;
        window.setTimeout = (fn,delay,...args)=>original(fn,delay===15000 ? 30 : delay,...args);
    }""")
    page.click("#fetchCollection")
    expect(page.locator("#transferStatus")).to_contain_text("读取超时")
    assert worker.evaluate("chrome.storage.local.get('watchList')")["watchList"] == result["watchList"]
