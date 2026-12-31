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


def test_assistant_groups_same_work_preserves_actions_and_fills_other_choices(center):
    expect, worker, open_page = center
    worker.evaluate("""async () => {
      const watchList = ["三种提醒都在这里","可以接着看的另一部","今晚还有一部","备用"].map((title,i)=>({
        title,key:"ss:"+(i+1),policy:"",active:true,total:12,latest:1,
        episodes:[{number:1,at:80,peak:80,done:false,path:"/bangumi/play/ep"+(10+i)}]
      }));
      const schedule = time=>({days:[new Date().getDay()],time,notify:false,lead:0});
      await chrome.storage.local.set({watchList, watchUpdates:{"ss:1":{confirmed:[1,2,3]}},
        watchPlans:{"ss:1":schedule("19:30"),"ss:3":schedule("21:00")}});
    }""")
    page = open_page("shelf.html#assistant")
    picks = page.locator("#assistantPicks")
    expect(picks.locator("strong")).to_have_text(["三种提醒都在这里", "今晚还有一部", "可以接着看的另一部"])
    card = picks.locator('[data-work="ss:1"]')
    expect(card.locator("a")).to_have_count(3)
    expect(card).to_contain_text("共 2 集")
    expect(card).to_contain_text("19:30")
    expect(card.locator("a").first).to_have_attribute("href", "https://www.bilibili.com/bangumi/play/ep10?t=80")
    schedule = card.locator('[href="#queue/agenda"]')
    schedule.focus()
    worker.evaluate("""async () => {
      const {watchPlans} = await chrome.storage.local.get("watchPlans");
      watchPlans["ss:1"].time = "20:15";
      await chrome.storage.local.set({watchPlans});
    }""")
    expect(card).to_contain_text("20:15")
    expect(schedule).to_be_focused()
    for width in (320, 375, 768, 1280):
        page.set_viewport_size({"width": width, "height": 740})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    picks.locator('[data-work="ss:3"] a').press("Enter")
    expect(page.locator('#agendaList [data-work="ss:3"] h3')).to_be_focused()
    assert page.url.endswith("#queue/agenda")
    page.click('.views a[href="#assistant"]')
    card.locator('[href="#queue/catchup"]').click()
    expect(page.locator('#catchupList [data-work="ss:1"] h3')).to_be_focused()
    assert page.url.endswith("#queue/catchup")
    assert (worker.evaluate("chrome.storage.local.get('watchList')"))["watchList"][0]["latest"] == 1
    page.click('#queueTabs a[href="#queue/resume"]')
    expect(page.locator("#resumeList")).to_contain_text("上次 1:20")
    expect(page.locator("#resumeList")).not_to_contain_text("最远")
    page.click('.views a[href="#library"]')
    expect(page.locator("#detail")).to_contain_text("上次 1:20")
    expect(page.locator("#detail")).not_to_contain_text("最远")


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


def test_assistant_uses_real_offline_api_after_consent_and_rejects_late_data(center, tmp_path, loopback_extension):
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
            if req.url.endswith("/api/extension/check"):
                assert body == {}
                return route.fulfill(json={"status": "ok", "llm_mode": "mock", "extension_api": 1})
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
        if (String(url).endsWith('/api/extension/check'))
          return Response.json({extension_api:1,status:'ok',llm_mode:'mock'});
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


def test_checked_answer_obfuscation_and_helpers():
    script = r"""
    const assert = require("node:assert/strict");
    const P = require("./extension/planner");
    require("./extension/shelf"); require("./extension/updates"); require("./extension/hub_core");
    require("./extension/dossier_core"); require("./extension/textcnn_runtime");
    const A = require("./extension/assistant"), registry = require("./extension/assets/registry.json");
    const packs = require("./extension/assets/packs_bundle.json"), pack = packs.tide_letters;
    const now = new Date(2026,11,19,21);
    const ep = (number,at,done=false) => ({number,at,peak:at,done,path:"/video/BV77"+(number===1 ? "" : "?p="+number)});
    const row = {key:"pack:tide_letters",latest:2,title:"潮汐来信",policy:"",total:2,active:true,
      episodes:[ep(1,70,true),ep(2,16)]};
    // skipped 字段损坏时，dossierCursor 遵循 fail-closed 锁定回顾且 choices 不抛出异常。
    const brokenChoice = A.choices({watchList:[row],watchUpdates:{[row.key]:{skipped:"broken"}}},packs,registry.packs,now)[0];
    assert.equal(brokenChoice.point,undefined);
    const state = {watchList:[row]};
    const choice = A.choices(state,packs,registry.packs,now)[0];
    assert.ok(choice.point);
    const view = A.windowFor(choice,0);
    const question = "信在哪里发现的？";
    const guardrail_report = {passed:true,risk_level:"safe",action_taken:"pass"};
    const base = {guardrail_report,...A.payload(view,question),answer:"小满在石阶下发现了信。",
      retrieved_facts:[view.facts[1]]};
    assert.equal(A.checkedAnswer(view,question,base),base.answer);
    // 连续分隔符、反引号、隐蔽控制/双向覆写字符与异常 violations 字段均须拦截。
    for (const patch of [
      {answer:"海····图"},
      {answer:"旧`灯`塔"},
      {answer:"岚____舟"},
      {answer:"小满\u202e发现了信"},
      {answer:"小满\u0000发现了信"},
      {guardrail_report:{...guardrail_report,violations:"leaked"}},
      {guardrail_report:{...guardrail_report,violations:{bad:1}}},
      {retrieved_facts:[{...view.facts[1],summary:null}]},
    ]) {
      assert.equal(A.checkedAnswer(view,question,{...base,...patch}),"",JSON.stringify(patch));
    }
    assert.equal(A.checkedAnswer(null,question,base),"");
    assert.equal(A.checkedAnswer(view,question,null),"");
    // 空白/零宽词条不得导致所有正常回答被空串 includes 误杀，outside_edition 始终拦截。
    const edgePack = structuredClone(pack);
    edgePack.spoiler_lexicon.push(
      {term:"   ",revealed_at_ep:99,category:"plot"},
      {term:"\u200b",revealed_at_ep:99,category:"plot"},
      {term:"禁透秘闻",revealed_at_ep:1,category:"outside_edition"}
    );
    edgePack.events.push({id:"broken_evt",revealed_at_ep:99,groups:[null,[]]});
    const edgeView = A.windowFor({...choice,pack:edgePack},0);
    assert.equal(A.checkedAnswer(edgeView,question,base),base.answer);
    assert.equal(A.checkedAnswer(edgeView,question,{...base,answer:"这里提到了禁透秘闻"}), "");
    // 超界集数钳制与非法 span 一致回退到自动范围。
    const clamped = A.windowFor({row,pack:packs.steins_gate,point:{episode:999,ms:null},gap:null},2);
    assert.equal(clamped.episode,packs.steins_gate.total_episodes);
    assert.equal(clamped.from,packs.steins_gate.total_episodes-2);
    assert.equal(A.formatFactTime(null),"");
    assert.equal(A.formatFactTime(12500),"12.5 秒");
    assert.equal(A.formatFactTime(75000),"1:15");
    const recapText = A.formatRecapText(view);
    assert.ok(recapText.includes("《潮汐来信》"));
    assert.ok(recapText.includes("没有邮票"));
    assert.ok(!recapText.includes("旧灯塔"));
    assert.ok(!recapText.includes("岚舟"));
    // endpoint 异常入参防护。
    assert.equal(A.endpoint(null),"");
    assert.equal(A.endpoint({runMode:"local_backend",apiBase:null}),"");
    assert.equal(A.endpoint({runMode:"local_backend",apiBase:"http://127.0.0.1:8000/#hash"}),"");
    assert.equal(A.choices({watchList:null},null,null,now).length,0);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_assistant_ime_shortcuts_copy_and_guidance(center):
    expect, worker, open_page = center
    worker.evaluate(SEED)
    worker.evaluate("chrome.storage.local.set({runMode:'local_backend',apiBase:'https://example.org'})")
    page = open_page("shelf.html#assistant")
    expect(page.locator("#assistantWork")).to_have_value("pack:tide_letters")
    # 无效本机服务地址时隐藏 AI 按钮并明确提示原因。
    expect(page.locator("#askService")).to_be_hidden()
    expect(page.locator("#assistantMode")).to_have_attribute("data-warn", "true")
    expect(page.locator("#assistantMode")).to_contain_text("地址无效")
    # 注入可控剪贴板以验证一键复制内容严格锁定当前进度。
    page.evaluate("""() => {
      window.copiedTexts = [];
      Object.defineProperty(navigator, 'clipboard', {
        configurable: true,
        value: {writeText: async text => { window.copiedTexts.push(text); }}
      });
    }""")
    page.locator("#copyRecap").click()
    expect(page.locator("#copyRecap")).to_contain_text("已复制")
    copied_recap = page.evaluate("window.copiedTexts.at(-1)")
    assert "没有邮票" in copied_recap
    for leaked in ("旧灯塔", "岚舟", "海图"):
        assert leaked not in copied_recap
    # 纯空白提交给出明确提示而非静默无响应。
    draft = page.locator("#assistantQuery")
    draft.fill("   ")
    page.click("#askOffline")
    expect(page.locator("#replyMode")).to_contain_text("提示")
    expect(page.locator("#assistantAnswer")).to_contain_text("请先输入")
    # 中文 IME 组合输入期间按 Ctrl+Enter 不得误触发提交（输入新内容时旧提示已正常收起）。
    draft.fill("小满发现了什么")
    expect(page.locator("#assistantReply")).to_be_hidden()
    page.evaluate("""() => {
      const el = document.getElementById('assistantQuery');
      el.dispatchEvent(new CompositionEvent('compositionstart', {bubbles:true}));
      el.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', ctrlKey:true, isComposing:true, bubbles:true, cancelable:true}));
    }""")
    expect(page.locator("#assistantReply")).to_be_hidden()
    # 结束组合后按 Ctrl+Enter 正常发起离线查找并支持一键复制。
    page.evaluate("""() => {
      const el = document.getElementById('assistantQuery');
      el.dispatchEvent(new CompositionEvent('compositionend', {bubbles:true}));
      el.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', ctrlKey:true, bubbles:true, cancelable:true}));
    }""")
    expect(page.locator("#replyMode")).to_contain_text("离线查找")
    expect(page.locator("#assistantAnswer")).to_contain_text("小满")
    page.locator("#copyReply").click()
    expect(page.locator("#copyReply")).to_contain_text("已复制")
    copied_reply = page.evaluate("window.copiedTexts.at(-1)")
    assert "小满" in copied_reply
    assert "旧灯塔" not in copied_reply
    # 组合输入期间 Escape 不得关闭当前回复；正常状态 Escape 仅隐藏回复并保留草稿。
    page.evaluate("""() => {
      const el = document.getElementById('assistantQuery');
      el.dispatchEvent(new CompositionEvent('compositionstart', {bubbles:true}));
      el.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', isComposing:true, bubbles:true, cancelable:true}));
    }""")
    expect(page.locator("#assistantReply")).to_be_visible()
    page.evaluate("""() => {
      const el = document.getElementById('assistantQuery');
      el.dispatchEvent(new CompositionEvent('compositionend', {bubbles:true}));
      document.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true, cancelable:true}));
    }""")
    expect(page.locator("#assistantReply")).to_be_hidden()
    expect(draft).to_have_value("小满发现了什么")
    # 切换回顾范围保留草稿，且在当前集无事实时提供一键切回自动范围引导。
    page.select_option("#recapSpan", "1")
    expect(draft).to_have_value("小满发现了什么")
    expect(page.locator("#recapFacts")).to_contain_text("还没有可展示")
    page.get_by_role("button", name="改为自动范围查看前情").click()
    expect(page.locator("#recapSpan")).to_have_value("0")
    expect(page.locator("#recapFacts")).to_contain_text("没有邮票")
    # '/' 快捷键聚焦提问框，窄屏 360px 无水平溢出。
    page.evaluate("document.activeElement?.blur()")
    page.keyboard.press("/")
    expect(draft).to_be_focused()
    page.set_viewport_size({"width": 360, "height": 760})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_assistant_unrelated_tick_oversized_response_and_confirm_race(center, tmp_path, loopback_extension):
    expect, worker, open_page = center
    worker.evaluate(SEED)
    worker.evaluate("""async () => {
      const {watchList} = await chrome.storage.local.get('watchList');
      watchList.unshift({key:"pack:steins_gate",title:"命运石之门",policy:"",active:true,total:24,latest:1,
        episodes:[{number:1,at:80,peak:80,done:false,path:"/video/BV96"}]});
      await chrome.storage.local.set({watchList,runMode:'local_backend',apiBase:'http://127.0.0.1:8000'});
    }""")
    page = open_page("shelf.html#assistant")
    expect(page.locator("#assistantWork")).to_have_value("pack:steins_gate")
    # 已在 #assistant 时调用 openWatchAssistant 立即切换目标作品。
    page.evaluate("window.openWatchAssistant('pack:tide_letters')")
    expect(page.locator("#assistantWork")).to_have_value("pack:tide_letters")
    page.on("dialog", lambda d: d.accept())
    # 超大响应体（>512KB）应被安全拦截并切回离线。
    page.evaluate("""() => {
      window.originalFetch = window.fetch;
      window.serviceCalls = 0;
      window.fetch = async (url, opts) => {
        if (String(url).endsWith('/api/extension/check'))
          return Response.json({extension_api:1,status:'ok',llm_mode:'mock'});
        if (!String(url).startsWith("http://127.0.0.1:")) return window.originalFetch(url, opts);
        window.serviceCalls++;
        if (window.mode === 'oversize') {
          return new Response("x".repeat(600 * 1024), {status: 200, headers: {"Content-Type":"application/json"}});
        }
        if (window.mode === '503') {
          return new Response("内部错误堆栈不能展示", {status: 503});
        }
        return new Promise(resolve => { window.finishValid = data => resolve(Response.json(data)); });
      };
    }""")
    draft = page.locator("#assistantQuery")
    draft.fill("小满发现了什么？")
    page.evaluate("window.mode='oversize'")
    page.click("#askService")
    expect(page.locator("#replyMode")).to_contain_text("已切回离线")
    expect(page.locator("#assistantAnswer")).to_contain_text("小满")
    page.evaluate("window.mode='503'")
    page.click("#askService")
    expect(page.locator("#replyMode")).to_contain_text("本地服务暂不可用 · 已切回离线")
    assert "内部错误堆栈" not in page.locator("#assistantView").text_content()
    # 请求挂起期间，其他作品的普通播放 tick 不得丢弃当前作品的合法结果或清空草稿。
    page.evaluate("window.mode='defer'")
    page.click("#askService")
    page.wait_for_function("typeof window.finishValid === 'function'")
    worker.evaluate("""async () => {
      const {watchList} = await chrome.storage.local.get('watchList');
      watchList[0].episodes[0].at = 82; watchList[0].episodes[0].peak = 82;
      await chrome.storage.local.set({watchList});
    }""")
    expect(page.locator("#assistantPicks")).to_contain_text("1:22")
    cfg = Settings(llm_mode="mock", embedding_mode="local", db_path=str(tmp_path / "companion2.db"),
                   packs_dir=str(PROJECT_ROOT / "data" / "packs"))
    with TestClient(create_app(cfg)) as client:
        valid = client.post("/api/qa", json={
            "pack_id": "tide_letters", "episode": 2, "position_ms": 12000,
            "query": "小满发现了什么？", "enable_masking": True,
        }).json()
    page.evaluate("data => window.finishValid(data)", valid)
    expect(page.locator("#replyMode")).to_contain_text("本地服务 · 剧情问答")
    expect(draft).to_have_value("小满发现了什么？")
    # 确认弹窗期间若作品发生切换，不得继续发送旧请求。
    page.evaluate("""() => {
      window.beforeRaceCalls = window.serviceCalls;
      window.confirm = () => {
        const sel = document.getElementById('assistantWork');
        sel.value = 'pack:steins_gate';
        sel.dispatchEvent(new Event('change'));
        return true;
      };
    }""")
    page.click("#askService")
    assert page.evaluate("window.serviceCalls === window.beforeRaceCalls")
    expect(page.locator("#assistantWork")).to_have_value("pack:steins_gate")
