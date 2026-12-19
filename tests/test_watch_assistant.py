"""Verify the watch assistant against the extension, its timed pack and the offline API."""

import subprocess

from fastapi.testclient import TestClient

from spoiler_lock.config import PROJECT_ROOT, Settings
from spoiler_lock.server.app import create_app


def test_recap_scope_calendar_gaps_and_response_guard():
    script = r"""
    const assert = require("node:assert/strict");
    const S = require("./extension/shelf"), P = require("./extension/planner");
    require("./extension/updates"); require("./extension/hub_core");
    require("./extension/dossier_core"); require("./extension/textcnn_runtime");
    const A = require("./extension/assistant"), registry = require("./extension/assets/registry.json");
    const packs = require("./extension/assets/packs_bundle.json"), pack = packs.tide_letters;
    const now = new Date(2026,11,19,21);
    const ep = (number,at,done=false) => ({number,at,peak:at,done,path:"/video/BV77"+(number===1 ? "" : "?p="+number)});
    const row = {key:"pack:tide_letters",latest:2,title:"私人名",policy:"",total:2,active:true,
      episodes:[ep(1,70,true),ep(2,16)]};
    const state = {watchList:[row],watchActivity:{[P.dateKey(P.day(now,-8))]:{[row.key]:100}},
      watchNotes:{[row.key]:{reference:{episode:2,total:2,status:"done"}}}};
    const choice = () => A.choices(state,packs,registry.packs,now)[0];
    assert.equal(choice().gap,8);
    assert.deepEqual(choice().point,{episode:2,ms:16000});
    const view = A.windowFor(choice(),0);
    assert.equal(view.facts.length,2);
    assert.equal(A.windowFor(choice(),1).facts.length,0);
    assert.ok(!A.askLocal(view,"这封信是从哪里寄来的？").includes("旧灯塔"));
    const question = "信在哪里发现的？";
    const guardrail_report = {passed:true,risk_level:"safe",action_taken:"pass"};
    const answer = {guardrail_report,...A.payload(view,question),answer:"小满在石阶下发现了信。",
      retrieved_facts:[view.facts[1]]};
    assert.equal(A.checkedAnswer(view,question,answer),answer.answer);
    for (const patch of [{position_ms:null},{episode:1},{query:"另一问题"},{pack_id:"wrong"},
        {guardrail_report:{passed:false}},{retrieved_facts:[pack.facts[2]]},{retrieved_facts:[]},
        {answer:"海·图"},{answer:"岚舟"},{answer:"这封信来自灯塔"}]) {
      assert.equal(A.checkedAnswer(view,question,{...answer,...patch}),"",JSON.stringify(patch));
    }
    const recap = {...A.payload(view),title:pack.title,guardrail_report,summary:answer.answer,key_facts:view.facts};
    assert.equal(A.checkedAnswer(view,null,recap),answer.answer);
    assert.equal(A.checkedAnswer(view,null,{...recap,from_ep:2}),"");
    const base = apiBase => A.endpoint({apiBase,runMode:"local_backend"});
    assert.equal(base("http://127.0.0.1:8000/"),"http://127.0.0.1:8000");
    for (const url of ["https://example.org","https://localhost.example.org","http://user@localhost",
      "https://localhost?token=example","file:///local"]) assert.equal(base(url),"");
    row.episodes[1] = ep(2,17);
    assert.equal(A.windowFor(choice(),1).facts.length,1);
    row.episodes[1] = ep(2,65);
    assert.equal(A.windowFor(choice(),1).facts.length,2);
    row.episodes[0] = ep(1,16);
    assert.deepEqual(choice().point,{episode:1,ms:16000});
    assert.match(choice().reason,/第 1 集/);
    assert.equal(A.windowFor(choice(),0).facts.length,1);
    row.episodes.shift();
    assert.equal(A.windowFor(choice(),0),null);
    assert.match(choice().reason,/缺少第 1 集/);
    state.watchStatuses = {[row.key]:"hold"};
    assert.equal(choice(),undefined);
    state.watchStatuses = {};
    row.key = "pack:missing"; assert.match(choice().reason,/尚未启用/);
    row.key = "ss:3"; assert.match(choice().reason,/暂无匹配/);
    // A title match can suggest a pack but cannot provide a trusted progress point.
    row.title = pack.title;
    assert.equal(A.windowFor(choice(),0),null);
    const progress = {row,pack:packs.steins_gate,point:{episode:10,ms:null}};
    assert.equal(A.windowFor({...progress,gap:7},0).from,6);
    assert.equal(A.windowFor({...progress,gap:null},0).from,8);
    assert.equal(A.windowFor({...progress,gap:0},0).from,10);
    const ongoing = {...progress,point:{episode:10,ms:12000},gap:0};
    assert.equal(A.windowFor(ongoing,0).from,9);
    assert.equal(A.windowFor(ongoing,1).from,10);
    assert.ok(A.windowFor(ongoing,0).facts.every(f=>f.revealed_at_ep===9));
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


SEED = """() => chrome.storage.local.set({
    watchList:[
      {key:"ss:3",title:"其他作品",policy:"",active:true,total:12,latest:1,
        episodes:[{number:1,at:80,peak:80,done:true,path:"/video/BV99"}]},
      {key:"pack:tide_letters",title:"潮汐来信",policy:"",active:true,total:2,latest:2,
        episodes:[{number:1,at:90,peak:90,done:true,path:"/video/BV123"},
          {number:2,at:12,peak:95,done:false,path:"/video/BV123?p=2"}]},
      {key:"bgm:44",title:"这是一条待看",latest:0,active:false,policy:"",total:0,episodes:[]}
    ],
    watchNotes:{"pack:tide_letters":{score:9,note:"私密笔记",updatedAt:10}},
    watchUpdates:{"ss:3":{confirmed:[1,2,3]}},
    watchPlans:{"bgm:44":{days:[new Date().getDay()],time:"19:30",notify:false,lead:0}}
})"""


def test_assistant_real_extension_timeline_switch_and_rollback(center):
    expect, worker, open_page = center
    page = open_page("shelf.html#assistant")
    expect(page.locator("#assistantBody")).to_be_hidden()
    expect(page.locator("#assistantPicks")).to_contain_text("逛逛新番")
    worker.evaluate(SEED)
    expect(page.locator("#assistantWork")).to_have_value("pack:tide_letters")
    expect(page.locator("#assistantPicks > div")).to_have_count(3)
    expect(page.locator("#assistantPicks")).to_contain_text("19:30")
    expect(page.locator("#assistantPicks")).to_contain_text("共 2 集")
    assert page.locator("#assistantPicks a").first.get_attribute("href").endswith("BV123?p=2&t=12")
    expect(page.locator("#recapLimit")).to_contain_text("0:12")
    expect(page.locator("#recapFacts")).to_contain_text("没有邮票")
    for text in ("岚舟", "旧灯塔", "海图", "私密笔记"):
        assert text not in page.locator("#assistantView").text_content()
    expect(page.locator("#askService")).to_be_hidden()
    page.locator("#recapCharacters button").first.click()
    expect(page.locator("#assistantAnswer")).to_contain_text("小满")
    page.select_option("#recapSpan", "1")
    expect(page.locator("#assistantReply")).to_be_hidden()
    expect(page.locator("#recapFacts")).to_contain_text("还没有可展示")
    worker.evaluate("""async () => {
      const {watchList} = await chrome.storage.local.get("watchList");
      watchList[1].episodes[1].at = 17;
      await chrome.storage.local.set({watchList});
    }""")
    expect(page.locator("#recapFacts")).to_contain_text("旧灯塔")
    expect(page.locator("#recapFacts")).not_to_contain_text("海图")
    page.set_viewport_size({"width": 360, "height": 760})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.select_option("#assistantWork", "ss:3")
    expect(page.locator("#assistantReason")).to_contain_text("暂无匹配")
    expect(page.locator("#recapView")).to_be_hidden()
    expect(page.locator("#assistantQuery")).to_have_value("")
    page.select_option("#assistantWork", "bgm:44")
    expect(page.locator("#assistantReason")).to_contain_text("待看")
    page.select_option("#assistantWork", "pack:tide_letters")
    page.locator("#recapCharacters button").last.click()
    expect(page.locator("#assistantQuery")).to_have_value("岚舟是谁？")
    worker.evaluate("chrome.storage.local.set({watchUpdates:{'pack:tide_letters':{skipped:[1]}}})")
    expect(page.locator("#assistantReason")).to_contain_text("已跳过")
    expect(page.locator("#recapView")).to_be_hidden()
    expect(page.locator("#assistantQuery")).to_have_value("")
    assert "旧灯塔" not in page.locator("#assistantView").text_content()
    worker.evaluate("chrome.storage.local.set({watchList:[]})")
    expect(page.locator("#assistantBody")).to_be_hidden()
    expect(page.locator("#assistantPicks")).to_contain_text("逛逛新番")


def test_assistant_uses_real_offline_api_after_consent_and_rejects_late_data(center, tmp_path):
    expect, worker, open_page = center
    worker.evaluate(SEED)
    worker.evaluate("chrome.storage.local.set({runMode:'local_backend',apiBase:'http://127.0.0.1:8000'})")
    page = open_page("shelf.html#assistant")
    expect(page.locator("#askService")).to_be_visible()
    calls = []
    approved = False
    page.on("dialog", lambda d: d.accept() if approved else d.dismiss())
    cfg = Settings(llm_mode="mock", embedding_mode="local", db_path=str(tmp_path / "companion.db"),
                   packs_dir=str(PROJECT_ROOT / "data" / "packs"))
    with TestClient(create_app(cfg)) as client:
        def reply(route):
            req = route.request
            assert req.method == "POST"
            body = req.post_data_json
            calls.append(body)
            res = client.post("/api/" + req.url.split("/")[-1], json=body)
            route.fulfill(status=res.status_code, json=res.json())

        page.route("http://127.0.0.1:8000/api/**", reply)
        page.fill("#assistantQuery", "小满发现了什么？")
        page.click("#askService")
        assert not calls
        approved = True
        page.click("#askService")
        expect(page.locator("#replyMode")).to_contain_text("本地服务 · 剧情问答")
        assert calls == [{"pack_id": "tide_letters", "episode": 2, "position_ms": 12000,
                          "query": "小满发现了什么？", "enable_masking": True}]
        page.click("#recapService")
        expect(page.locator("#replyMode")).to_contain_text("本地服务 · 前情回顾")
        expect(page.locator("#assistantAnswer")).to_contain_text("没有邮票")
        assert calls[-1] == {"pack_id": "tide_letters", "from_ep": 1, "to_ep": 2, "position_ms": 12000}
        page.unroute("http://127.0.0.1:8000/api/**", reply)
    page.evaluate("""() => {
      const original = window.fetch;
      window.fetch = async (url,opts) => {
        if (!String(url).startsWith("http://127.0.0.1:")) return original(url,opts);
        if (window.waitForReply) return new Promise(resolve => {
          window.finishReply = () => resolve(Response.json({answer:"绝不能显示的迟到回答"}));
        });
        return new Response("失败详情不能显示",{status:503});
      };
    }""")
    page.click("#askService")
    expect(page.locator("#replyMode")).to_contain_text("已切回离线")
    expect(page.locator("#assistantAnswer")).to_contain_text("小满")
    page.evaluate("window.waitForReply=true")
    page.click("#askService")
    page.wait_for_function("typeof window.finishReply === 'function'")
    worker.evaluate("""async () => {
      const {watchList}=await chrome.storage.local.get("watchList");
      watchList[1].episodes[0].done=false; watchList[1].episodes[0].at=2;
      await chrome.storage.local.set({watchList});
    }""")
    expect(page.locator("#recapLimit")).to_contain_text("第 1 集 · 0:02")
    page.evaluate("window.finishReply()")
    expect(page.locator("#assistantReply")).to_be_hidden()
    for text in ("迟到回答", "失败详情", "小满", "旧灯塔", "没有邮票"):
        assert text not in page.locator("#assistantView").text_content()


def test_queue_to_specific_recap_while_playback_ticks_continue(center):
    expect, worker, open_page = center
    worker.evaluate(SEED)
    worker.evaluate("""async () => {
      const {watchList} = await chrome.storage.local.get('watchList');
      watchList.unshift({key:"pack:steins_gate",title:"命运石之门",policy:"",active:true,total:24,latest:1,
        episodes:[{number:1,at:80,peak:80,done:false,path:"/video/BV96"}]});
      await chrome.storage.local.set({watchList});
    }""")
    page = open_page("shelf.html#queue")
    page.set_viewport_size({"width": 360, "height": 800})
    line = page.locator("#resumeList .queueLine").filter(has_text="潮汐来信")
    expect(line).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    line.get_by_role("button", name="回顾").click()
    expect(page.locator("#assistantWork")).to_have_value("pack:tide_letters")
    assert page.url.endswith("#assistant")
    draft = page.locator("#assistantQuery")
    draft.fill("小满在石阶下")
    worker.evaluate("""async () => {
      const {watchList} = await chrome.storage.local.get('watchList');
      watchList[2].episodes[1].at=25;
      await chrome.storage.local.set({watchList});
    }""")
    expect(page.locator("#recapFacts")).to_contain_text("旧灯塔")
    expect(draft).to_be_focused()
    expect(draft).to_have_value("小满在石阶下")
    page.click("#askOffline")
    expect(page.locator("#assistantAnswer")).to_contain_text("小满")
    worker.evaluate("""async () => {
      const {watchList} = await chrome.storage.local.get('watchList');
      watchList[0].episodes[0].at=81; watchList[0].episodes[0].peak=81;
      await chrome.storage.local.set({watchList});
    }""")
    expect(page.locator("#assistantPicks")).to_contain_text("1:21")
    expect(page.locator("#assistantAnswer")).to_contain_text("小满")
    worker.evaluate("""async () => {
      const {watchList} = await chrome.storage.local.get('watchList');
      watchList[2].episodes[1].at=3;
      await chrome.storage.local.set({watchList});
    }""")
    expect(page.locator("#recapLimit")).to_contain_text("0:03")
    expect(draft).to_have_value("")
    expect(page.locator("#assistantReply")).to_be_hidden()
