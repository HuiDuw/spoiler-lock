import json
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from spoiler_lock.builder.pack_builder import PackBuilder
from spoiler_lock.config import PROJECT_ROOT, Settings
from spoiler_lock.server.app import create_app

SRT = "7\n00:00:00,500 --> 00:00:02,250\n阿澈：潮水来了。\n"
DATA = {"files": {"EP01.srt": SRT, "EP02.txt": "岚舟：雨停了。"},
        "title": "潮汐", "pack_id": "tide"}


@pytest.fixture
def client(tmp_path):
    cfg = Settings(db_path=str(tmp_path / "studio.db"), api_key="private-test-token",
                   api_base="https://example.invalid/v1", model="test-model")
    with TestClient(create_app(cfg)) as api:
        yield api


def test_build_and_export(client):
    result = client.post("/api/studio/build", json=DATA).json()
    assert result["mode"] == "heuristic"
    assert result["cues"][0]["number"] == 7
    assert result["coverage"]["1"] == {"facts": 1, "cues": 1, "cited": 1}
    pack = result["pack"]
    body = {"pack": pack, "files": DATA["files"], "approved": []}
    assert client.post("/api/studio/export", json=body).status_code == 422
    body["approved"] = [f["id"] for f in pack["facts"]]
    pack["facts"][0].update(summary="潮水到了。", revealed_at_ms=3500)
    assert client.post("/api/studio/export", json=body).json() == pack
    assert "private-test-token" not in client.get("/api/studio/config").text


@pytest.mark.parametrize("change", [
    lambda p: p["facts"][0].update(summary="岚舟出现了"),
    lambda p: p["facts"][0].update(tags=["岚舟"]),
    lambda p: p["facts"][0].update(entity_ids=[p["entities"][-1]["id"]]),
    lambda p: p["facts"][0].update(revealed_at_ms=2249),
    lambda p: p["facts"][1].update(revealed_at_ms=999999),
    lambda p: p["facts"][0]["evidence"].update(end_ms=2000),
    lambda p: p["facts"][0]["evidence"].update(cue_ids=[7, 8]),
    lambda p: p["facts"][0]["evidence"].update(source="EP02.txt"),
    lambda p: p["entities"][-1]["aliases"].append({"alias": "早熟别名", "revealed_at_ep": 1, "revealed_at_ms": 0}),
    lambda p: p["edges"].append({
        "id": "early_edge",
        "source": p["entities"][0]["id"],
        "target": p["entities"][-1]["id"],
        "relation": "未登场连边",
        "valid_from_ep": 1,
        "valid_from_ms": 0,
        "evidence": "test",
    }),
    lambda p: p["events"].extend([
        {
            "id": "dup_ev",
            "revealed_at_ep": 1,
            "revealed_at_ms": 2250,
            "groups": [["潮水"]],
            "evidence": dict(p["facts"][0]["evidence"]),
        },
        {
            "id": "dup_ev",
            "revealed_at_ep": 1,
            "revealed_at_ms": 2250,
            "groups": [["潮水"]],
            "evidence": dict(p["facts"][0]["evidence"]),
        },
    ]),
])
def test_export_rechecks_edits(client, change):
    pack = client.post("/api/studio/build", json=DATA).json()["pack"]
    change(pack)
    res = client.post("/api/studio/export", json={
        "pack": pack, "files": DATA["files"], "approved": [f["id"] for f in pack["facts"]]})
    assert res.status_code == 422


def test_ai_extract_only_cited_lines(client, monkeypatch):
    prompts = []

    def fake(self, system, prompt):
        prompts.append(prompt)
        return '{"facts":[{"summary":"潮水到了","cue_ids":[7]}]}'

    monkeypatch.setattr(PackBuilder, "_invoke_llm", fake)
    data = {**DATA, "files": {"EP01.srt": SRT + "\n8\n00:00:03,000 --> 00:00:04,000\n未被引用的对白\n"},
            "mode": "openai"}
    result = client.post("/api/studio/build", json=data).json()
    assert result["mode"] == "openai" and result["coverage"]["1"]["cited"] == 1
    fact = result["pack"]["facts"][0]
    res = client.post("/api/studio/reextract", json={**data, "fact": fact})
    assert res.json()["summary"] == "潮水到了"
    assert "未被引用" in prompts[0] and "未被引用" not in prompts[1]
    fact["evidence"]["cue_ids"] = [999]
    assert client.post("/api/studio/reextract", json={**data, "fact": fact}).status_code == 422
    assert len(prompts) == 2


def test_studio_to_extension(client, tmp_path, monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
    with playwright.sync_playwright() as pw, pw.chromium.launch_persistent_context(
        str(tmp_path / "chromium"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as context:
        context.set_default_timeout(7000)
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def respond(route):
            req = route.request
            url = urlsplit(req.url)
            res = client.request(req.method, url.path + "?" + url.query, content=req.post_data_buffer,
                                 headers={"Content-Type": "application/json"})
            route.fulfill(status=res.status_code, content_type=res.headers.get("content-type"), body=res.content)

        page.route("http://127.0.0.1:8000/**", respond)
        page.goto("http://127.0.0.1:8000/")
        page.wait_for_selector("#packSelect option", state="attached")
        page.check("#timedMode")
        page.fill("#episodeSeconds", "6.125")
        with page.expect_request("**/graph?*position_ms=6125*"):
            page.locator("#episodeSeconds").blur()
        page.click('a[href="/studio"]')
        page.set_input_files("#files", {"name": "EP01.srt", "mimeType": "text/plain", "buffer": SRT.encode()})
        playwright.expect(page.locator("#fileList")).to_contain_text("EP01.srt")
        page.click("#fileList button")
        page.click("#demo")
        page.screenshot(path=tmp_path / "setup.png")
        page.click("#build")
        page.wait_for_selector("#summary")
        assert "灯塔" in page.inner_text("#lines")
        assert page.locator("#export").is_disabled()
        page.screenshot(path=tmp_path / "desk.png", full_page=True)
        page.click('[data-view="catalog"]')
        page.select_option("#collection", "events")
        page.click("#newRow")
        page.fill("[name=groups]", "潮汐，潮水\n潮位")
        page.click("#recordForm .primary")
        playwright.expect(page.locator("#recordMessage")).to_contain_text("已应用")
        page.select_option("#collection", "spoiler_lexicon")
        page.click("#newRow")
        page.fill("[name=term]", "续篇的灯塔管理员")
        page.fill("#recordFields [name=revealed_at_ms]", "12345")
        page.check("[name=outsideEdition]")
        assert page.locator("#recordFields [name=revealed_at_ep]").is_hidden()
        page.uncheck("[name=outsideEdition]")
        assert page.input_value("#recordFields [name=revealed_at_ms]") == "12345"
        page.check("[name=outsideEdition]")
        page.click("#recordForm .primary")
        playwright.expect(page.locator("#recordMessage")).to_contain_text("已应用")
        page.uncheck("[name=outsideEdition]")
        assert page.input_value("#recordFields [name=revealed_at_ep]") == "1"
        page.click('[data-view="simulator"]')
        page.select_option("#examples", "letter_origin")
        playwright.expect(page.locator("#outcome")).to_contain_text("拦截")
        page.screenshot(path=tmp_path / "example.png", full_page=True)
        page.fill("#probeSec", "16.8")
        playwright.expect(page.locator("#outcome")).to_contain_text("放行")
        page.select_option("#probeEp", "1")
        page.fill("#probe", "潮汐潮位")
        page.fill("#probeSec", "9.499")
        playwright.expect(page.locator("#outcome")).to_contain_text("拦截")
        page.click("#probeObfuscate")
        playwright.expect(page.locator("#obfuscateOutcome")).to_contain_text("4/4")
        page.screenshot(path=tmp_path / "simulator.png", full_page=True)
        page.fill("#probeSec", "9.500")
        playwright.expect(page.locator("#outcome")).to_contain_text("放行")
        page.fill("#probe", "那封信就是从那里寄来的")
        playwright.expect(page.locator("#outcome")).to_contain_text("语义识别")
        page.uncheck("#probeSemantic")
        playwright.expect(page.locator("#outcome")).to_contain_text("放行")
        page.click('[data-view="report"]')
        playwright.expect(page.locator("#verdict")).to_contain_text("校验通过")
        page.click('[data-view="desk"]')
        page.fill("#seconds", "9.499")
        assert page.locator("#approve").is_disabled()
        page.fill("#seconds", "10.125")
        page.fill("#summary", "岚舟出现")
        assert page.locator("#approve").is_disabled()
        page.once("dialog", lambda dialog: dialog.accept())
        page.click("#redo")
        page.wait_for_function("document.querySelector('#summary').value.includes('灯塔')")
        page.fill("#summary", "灯塔没有亮。")
        page.click("#approve")
        page.locator("#facts button").first.click()
        page.fill("#tags", "夜晚，灯塔")
        assert "0 / 4" in page.inner_text("#count")
        page.click("#approve")
        page.click("#save")
        page.wait_for_function("document.querySelector('#notice').textContent.includes('已保存在')")
        page.reload()
        page.click("#resume")
        page.wait_for_selector("#summary")
        assert "1 / 4" in page.inner_text("#count")
        for idx in range(3):
            if idx == 0:
                page.press("#summary", "Control+Enter")
            else:
                page.click("#approve")
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        with page.expect_download() as download:
            page.click("#export")
        target = tmp_path / "export.json"
        download.value.save_as(target)
        result = json.loads(target.read_text(encoding="utf-8"))
        assert result["events"][-1]["groups"] == [["潮汐", "潮水"], ["潮位"]]
        term = result["spoiler_lexicon"][-1]
        assert term["category"] == "outside_edition" and term["revealed_at_ep"] == 3
        assert term.get("revealed_at_ms") is None and term.get("entity_id") is None
        assert result["facts"][0]["summary"] == "灯塔没有亮。"
        assert result["facts"][0]["revealed_at_ms"] == 10125
        page.click("#restart")
        page.fill("#slug", "second_project")
        page.check('input[value="openai"]')
        replies = iter(["bad", "bad"] + ['{"facts":[{"summary":"灯塔与潮水","cue_ids":[1]}]}'] * 4)
        def fake_reply(self, system, prompt):
            if "[#3]" in prompt and "[#1]" not in prompt:
                return '{"facts":[{"summary":"收到一封信","cue_ids":[3]}]}'
            if "[#2]" in prompt and "[#1]" not in prompt:
                return '{"facts":[{"summary":"发现海图","cue_ids":[2]}]}'
            return next(replies)
        monkeypatch.setattr(PackBuilder, "_invoke_llm", fake_reply)
        page.click("#build")
        page.wait_for_selector("#retryJob")
        page.reload()
        page.wait_for_selector("#retryJob")
        page.click("#retryJob")
        playwright.expect(page.locator("#usage")).to_contain_text("请求")
        page.click("#save")
        playwright.expect(page.locator("#notice")).to_contain_text("已保存在")
        page.click("#restart")
        assert page.locator("#projects option").count() == 2
        worker = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")
        page.goto(worker.url.rsplit("/", 1)[0] + "/popup.html")
        page.set_input_files("#packFileInput", target)
        playwright.expect(page.locator("#importStatus")).to_contain_text("已导入")
        assert worker.evaluate("async () => (await chrome.storage.local.get('customPacks')).customPacks.tide_letters") == result
        assert not errors



def test_ai_job_resume_alias_and_event(client, monkeypatch):
    import time

    calls = []

    def provider(self, system, prompt):
        calls.append(prompt)
        if "第 1 集" in prompt:
            return json.dumps({"entities": [{"name": "阿澈", "aliases": ["小澈"], "cue_ids": [7]}],
                               "facts": [{"summary": "潮水来了", "cue_ids": [7]}]})
        assert "小澈" in prompt
        if len(calls) <= 3:
            return "bad reply"
        return json.dumps({"entities": [{"name": "小澈", "cue_ids": [7]}],
                           "facts": [{"summary": "小澈看见船", "cue_ids": [7], "entity_names": ["小澈"]}],
                           "events": [{"kind": "identity", "groups": [["小澈"], ["船主"]],
                                       "entity_names": ["小澈"], "cue_ids": [7]}]})

    monkeypatch.setattr(PackBuilder, "_invoke_llm", provider)
    body = {**DATA, "files": {"EP01.srt": SRT, "EP02.srt": SRT.replace("阿澈：潮水来了", "小澈是船主")},
            "mode": "openai"}
    response = client.post("/api/studio/jobs", json=body)
    assert response.status_code == 202
    url = "/api/studio/jobs/" + response.json()["id"]

    def wait():
        for _ in range(100):
            status = client.get(url).json()
            if status["state"] in {"done", "failed"}:
                return status
            time.sleep(0.03)
        pytest.fail("job timed out")

    failed = wait()
    assert failed["state"] == "failed" and failed["done"] == 1 and failed["total"] == 2
    assert "private-test-token" not in str(failed)
    assert client.post(url + "/retry").status_code == 202
    done = wait()
    assert done["state"] == "done" and done["done"] == 2
    assert len(calls) == 4 and done["result"]["usage"]["cache_hits"] == 1
    pack = done["result"]["pack"]
    assert len(pack["entities"]) == 1
    event = pack["events"][0]
    assert event["entity_ids"] == [pack["entities"][0]["id"]]
    assert event["revealed_at_ms"] == 2250 and event["evidence"]["source"] == "EP02.srt"
    assert client.post(url + "/retry").status_code == 409
    assert client.delete(url).is_success and client.get(url).status_code == 404
    payload = {"pack": pack, "files": body["files"], "approved": [f["id"] for f in pack["facts"]]}
    assert client.post("/api/studio/export", json=payload).is_success
    event["evidence"]["cue_ids"] = [999]
    assert client.post("/api/studio/export", json=payload).status_code == 422


def test_event_replay_and_legacy(client):
    import subprocess

    pack = json.loads((PROJECT_ROOT / "data/packs/tide_letters.json").read_bytes())
    simulation = {"pack": pack, "episode": 2, "text": "信件灯塔"}
    for at, expected in [(16799, True), (16800, False), (None, False)]:
        res = client.post("/api/studio/simulate", json={**simulation, "position_ms": at})
        assert res.json()["blocked"] is expected
    for obf in ("岚·舟", "岚/舟", "岚\u200b舟"):
        res = client.post("/api/studio/simulate", json={"pack": pack, "episode": 1, "text": obf})
        assert res.json()["blocked"] is True
    for groups in [[["x"]], [[], ["abc"]], [["  "], ["test"]]]:
        pack["events"][0]["groups"] = groups
        assert client.post("/api/studio/simulate", json=simulation).status_code == 422
    subprocess.run(["node", "-e", """
      const fs = require('node:fs');
      const path = require('node:path');
      const validate = require('./extension/pack_validation');
      const packs = require('./extension/assets/packs_bundle.json');
      const assert = require('node:assert/strict');
      validate(packs.madoka_magica);
      for (const dir of ['data/packs', 'hub/packs']) {
        for (const file of fs.readdirSync(dir)) {
          if (file.endsWith('.json')) {
            validate(JSON.parse(fs.readFileSync(path.join(dir, file), 'utf8')));
          }
        }
      }
      for (const edit of [
        p => p.events[0].groups = [[]], p => p.events[0].revealed_at_ms = 10,
        p => p.schema_version = 3, p => p.events[0].entity_ids = ['bad'],
        p => p.events[0].evidence = null
      ]) {
        const pack = structuredClone(packs.tide_letters);
        edit(pack);
        assert.throws(() => validate(pack));
      }
      // 时间轴不变量与连字符英文词边界校验
      const baseInv = {
        pack_id: 'js_inv', title: 'JS校验', total_episodes: 3,
        entities: [
          { id: 'a', name: '主角', revealed_at_ep: 1, aliases: [], profiles: [] },
          { id: 'b', name: '后续角色', revealed_at_ep: 2, aliases: [], profiles: [] },
        ],
        facts: [{ id: 'f1', revealed_at_ep: 1, summary: '主角遇到 CD-MailX', entity_ids: ['a'], tags: [] }],
        spoiler_lexicon: [{ term: 'D-Mail', revealed_at_ep: 2, category: 'plot' }],
        edges: [], foreshadowings: [], events: [],
      };
      validate(structuredClone(baseInv));
      const badFact = structuredClone(baseInv);
      badFact.facts[0].entity_ids = ['b'];
      assert.throws(() => validate(badFact), /尚未登场/);
      const badEdge = structuredClone(baseInv);
      badEdge.edges = [{ id: 'e1', source: 'a', target: 'b', relation: '搭档', valid_from_ep: 1 }];
      assert.throws(() => validate(badEdge), /早于实体登场/);
      const badAlias = structuredClone(baseInv);
      badAlias.entities[1].aliases = [{ alias: '早熟别名', revealed_at_ep: 1 }];
      assert.throws(() => validate(badAlias), /早于本体登场/);
    """], cwd=PROJECT_ROOT, check=True)


def test_studio_build_and_export_with_vtt(client):
    vtt = (
        "WEBVTT\nKind: captions\nLanguage: zh-CN\n\n"
        "NOTE 头部注释\n\n"
        "00:01.000 --> 00:03.500 align:center\n"
        "<v 小满>海边的灯塔闪烁着蓝光。\n"
    )
    payload = {
        "files": {"EP01.vtt": vtt, "EP02.txt": "阿澈：那不是普通的灯。"},
        "title": "VTT测试番",
        "pack_id": "vtt_studio_demo",
    }
    res = client.post("/api/studio/build", json=payload)
    assert res.status_code == 200
    built = res.json()
    assert built["coverage"]["1"] == {"cues": 1, "cited": 1, "facts": 1}
    pack = built["pack"]
    assert pack["facts"][0]["revealed_at_ms"] == 3500
    assert "<v" not in pack["facts"][0]["summary"]

    export_res = client.post(
        "/api/studio/export",
        json={"pack": pack, "files": payload["files"], "approved": [f["id"] for f in pack["facts"]]},
    )
    assert export_res.status_code == 200
    assert export_res.json()["pack_id"] == "vtt_studio_demo"


def test_draft_store_timed_future_terms_and_simulate_cleanup(client, monkeypatch) -> None:
    """验证 DraftStore 支持同集秒级未来词切片与 metadata 标注，且 simulate 后关闭临时 LLM 客户端。"""
    from spoiler_lock.engine.llm_client import LLMClient
    from spoiler_lock.schemas import AliasEntry, Entity, EpisodeFact, SpoilerPack, SpoilerTerm
    from spoiler_lock.server.studio import DraftStore

    pack = SpoilerPack(
        pack_id="timed_draft_demo",
        title="秒级模拟测试",
        total_episodes=2,
        entities=[
            Entity(
                id="hero",
                name="夜行者",
                role_type="character",
                revealed_at_ep=1,
                revealed_at_ms=12000,
                aliases=[AliasEntry(alias="零号代号", revealed_at_ep=1, revealed_at_ms=12000)],
            )
        ],
        facts=[
            EpisodeFact(
                id="f1",
                entity_ids=["hero"],
                summary="钟声在海边响起。",
                revealed_at_ep=1,
                revealed_at_ms=5000,
            )
        ],
        spoiler_lexicon=[
            SpoilerTerm(term="钟楼密匙", revealed_at_ep=1, revealed_at_ms=12000, category="plot"),
        ],
    )

    draft = DraftStore(pack)
    future_early = draft.get_future_spoiler_terms("timed_draft_demo", 1, 5000)
    assert {t.term for t in future_early} == {"钟楼密匙", "夜行者", "零号代号"}
    entity_terms = {t.term: t for t in future_early if t.entity_id == "hero"}
    assert entity_terms["夜行者"].category == "future_entity"
    assert entity_terms["零号代号"].category == "future_alias"
    assert draft.get_future_spoiler_terms("timed_draft_demo", 1, 15000) == []

    close_calls = 0
    orig_aclose = LLMClient.aclose

    async def _counting_aclose(self):
        nonlocal close_calls
        close_calls += 1
        return await orig_aclose(self)

    monkeypatch.setattr(LLMClient, "aclose", _counting_aclose)

    pack_json = pack.model_dump()
    r_early = client.post(
        "/api/studio/simulate",
        json={"pack": pack_json, "text": "钟楼密匙真好看", "episode": 1, "position_ms": 5000},
    )
    assert r_early.status_code == 200
    assert r_early.json()["blocked"] is True

    r_late = client.post(
        "/api/studio/simulate",
        json={"pack": pack_json, "text": "钟楼密匙真好看", "episode": 1, "position_ms": 15000},
    )
    assert r_late.status_code == 200
    assert r_late.json()["blocked"] is False
    assert close_calls == 2


def test_studio_validation_origin_and_job_cancel_lifecycle(client, monkeypatch):
    import threading
    import time

    # 1. 非法文件名、空白标题、非法 pack_id 与空白模拟文本必须立即被 422 拒绝（不占用任务队列）
    for bad_name in ("..", ".", "   ", "EP01\n.srt"):
        res = client.post("/api/studio/jobs", json={**DATA, "files": {bad_name: SRT}})
        assert res.status_code == 422
    assert client.post("/api/studio/jobs", json={**DATA, "title": "   "}).status_code == 422
    assert client.post("/api/studio/jobs", json={**DATA, "pack_id": "generic"}).status_code == 422
    assert client.post("/api/studio/jobs", json={**DATA, "files": {"noep.srt": SRT}}).status_code == 422

    pack = client.post("/api/studio/build", json=DATA).json()["pack"]
    assert client.post(
        "/api/studio/simulate",
        json={"pack": pack, "text": "   ", "episode": 1},
    ).status_code == 422

    # 2. 事件引用未知或尚未登场实体必须被 export 拒绝
    bad_event_pack = json.loads(json.dumps(pack))
    bad_event_pack["events"].append({
        "id": "bad_cast_event",
        "revealed_at_ep": 1,
        "revealed_at_ms": 2250,
        "groups": [["潮水"], ["来了"]],
        "entity_ids": ["ghost_entity"],
        "evidence": dict(bad_event_pack["facts"][0]["evidence"]),
    })
    assert client.post(
        "/api/studio/export",
        json={"pack": bad_event_pack, "files": DATA["files"], "approved": [f["id"] for f in bad_event_pack["facts"]]},
    ).status_code == 422

    # 3. 跨站/非回环 Origin 写请求必须被 403 拦截
    assert client.post("/api/studio/build", json=DATA, headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/studio/build", json=DATA, headers={"Origin": "null"}).status_code == 403
    assert client.post("/api/studio/build", json=DATA, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.post("/api/studio/build", json=DATA, headers={"Origin": "http://127.0.0.1:8000"}).status_code == 200

    # 4. 运行中任务支持协同取消，取消后可清理或续跑且不会写入旧结果
    entered = threading.Event()
    release = threading.Event()
    call_count = 0

    def slow_provider(self, system, prompt):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            entered.set()
            release.wait(timeout=5)
        return '{"facts":[{"summary":"潮水到了","cue_ids":[7]}]}'

    monkeypatch.setattr(PackBuilder, "_invoke_llm", slow_provider)
    job_id = client.post("/api/studio/jobs", json={**DATA, "mode": "openai"}).json()["id"]
    url = f"/api/studio/jobs/{job_id}"
    assert entered.wait(timeout=3)
    cancel_res = client.post(url + "/cancel")
    assert cancel_res.status_code == 200 and cancel_res.json()["cancelled"] is True
    assert client.delete(url).status_code == 409
    release.set()

    for _ in range(100):
        status = client.get(url).json()
        if status["state"] in {"done", "failed"}:
            break
        time.sleep(0.02)
    assert status["state"] == "failed" and status["error"] == "任务已取消" and status["result"] is None
    assert client.post(url + "/cancel").status_code == 409
    assert client.delete(url).status_code == 200
    assert client.get(url).status_code == 404

    # 5. simulate 对超限草稿包返回 413
    oversized = json.loads(json.dumps(pack))
    oversized["facts"][0]["summary"] = "x" * 2_050_000
    assert client.post(
        "/api/studio/simulate",
        json={"pack": oversized, "text": "潮水", "episode": 1},
    ).status_code == 413


def test_build_jobs_close_prevents_new_submissions(tmp_path):
    from fastapi import HTTPException
    from spoiler_lock.server.studio import Build, BuildJobs

    jobs = BuildJobs(Settings(db_path=str(tmp_path / "closed.db")))
    jobs.close()
    with pytest.raises(HTTPException) as exc:
        jobs.submit(Build(**DATA))
    assert exc.value.status_code == 503

