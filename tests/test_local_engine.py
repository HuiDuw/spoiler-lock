"""Connect the real extension, permission checks and ASGI origin gate end to end."""

from contextlib import contextmanager
import json
import shutil
import socket
import subprocess
from threading import Thread
from time import monotonic, sleep

from fastapi.testclient import TestClient
import pytest
from pydantic import ValidationError
from typer.testing import CliRunner
import uvicorn

from spoiler_lock import cli
from spoiler_lock.config import PROJECT_ROOT, Settings
from spoiler_lock.server.app import create_app


ID = "ab" * 16
ORIGIN = "chrome-extension://" + ID
CHECK = "/api/extension/check"


def settings(tmp_path, extension_id=""):
    return Settings(
        llm_mode="mock", embedding_mode="local", api_key="", _env_file=None, extension_id=extension_id,
        packs_dir=str(PROJECT_ROOT / "data/packs"), hub_packs_dir="", db_path=str(tmp_path / "engine.db"),
    )


def test_cli_pairing_is_opt_in_and_loopback_only(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(cli.uvicorn, "run", lambda app, **kw: calls.append((app, kw)))
    monkeypatch.setattr(cli, "get_settings", lambda: settings(tmp_path))
    runner = CliRunner()
    for bad in ["*", "a" * 31, "0" * 32, ID + "/", ORIGIN, ID.upper()]:
        with pytest.raises(ValidationError):
            settings(tmp_path, bad)
        assert runner.invoke(cli.app, ["serve", "--extension-id", bad]).exit_code != 0
    assert runner.invoke(cli.app, ["serve", "--extension-id", ID, "--host", "0.0.0.0"]).exit_code != 0
    assert not calls
    result = runner.invoke(cli.app, ["serve", "--extension-id", ID, "--host", "[::1]", "--port", "8030"])
    assert result.exit_code == 0, result.output
    app, kwargs = calls.pop()
    assert kwargs["host"] == "::1" and kwargs["port"] == 8030
    assert app.state.settings.extension_id == ID and ID in result.output


def test_extension_origin_is_limited_to_selected_client_and_player_actions(tmp_path):
    config = settings(tmp_path)
    app = create_app(config)
    headers = {"Origin": ORIGIN, "Sec-Fetch-Site": "none"}
    options = dict(base_url="http://127.0.0.1:8000", client=("127.0.0.1", 9010))
    endpoints = {
        CHECK: {},
        "/api/qa": dict(pack_id="tide_letters", episode=1, query="小满是谁？"),
        "/api/recap": dict(pack_id="tide_letters", from_ep=1, to_ep=1),
        "/api/danmaku/filter": {"items": [{"id": "1", "text": "好看"}]},
    }
    with TestClient(app, **options) as client:
        assert client.get("/health").status_code == 200
        for path, body in endpoints.items():
            assert client.post(path, json=body, headers=headers).status_code == 403
        config.extension_id = ID
        for path, body in endpoints.items():
            assert client.post(path, json=body, headers=headers).status_code == 200
            for changed in [
                {"Origin": "chrome-extension://" + "b" * 32}, {"Origin": ORIGIN + "/"},
                {"Origin": "https://example.com"}, {"Sec-Fetch-Site": "cross-site"},
                {"Content-Type": "text/plain"}, {"Host": "example.com"},
            ]:
                assert client.post(path, json=body, headers={**headers, **changed}).status_code == 403
        assert client.post(CHECK, json={}).status_code == 403
        for restricted in ["/api/arena", "/api/studio/build", "/api/qa/stream"]:
            assert client.post(restricted, json={}, headers=headers).status_code == 403
        assert client.post("/api/qa", headers=[("origin", ORIGIN), ("origin", "null")], json={}).status_code == 403
        assert client.put("/api/qa", json={}, headers=headers).status_code == 403
        assert client.post(CHECK, json={}, headers=headers).json() == {
            "extension_api": 1, "llm_mode": "mock", "status": "ok",
        }
    with TestClient(app, base_url=options["base_url"], client=("192.0.2.1", 9020)) as outside:
        assert outside.post(CHECK, json={}, headers=headers).status_code == 403


@contextmanager
def loopback_service(app):
    # Use only this process's bound port. No shared developer server, API key or external model.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", proxy_headers=False))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = monotonic() + 12
            while thread.is_alive() and not server.started and monotonic() < deadline:
                sleep(0.02)
            assert server.started
            yield "http://127.0.0.1:" + str(listener.getsockname()[1])
        finally:
            server.should_exit = True
            thread.join(8)
            assert not thread.is_alive()


def test_popup_requires_real_post_then_qa_recap_and_danmaku_work(center, loopback_extension, tmp_path):
    expect, worker, open_page = center
    extension_id = worker.evaluate("chrome.runtime.id")
    config = settings(tmp_path)
    app = create_app(config)
    requests = []

    @app.middleware("http")
    async def observe(request, call_next):
        result = await call_next(request)
        requests.append((request.method, request.url.path, request.headers.get("origin"), result.status_code))
        return result

    with loopback_service(app) as base:
        popup = open_page("popup.html")
        popup.click("#advanced summary")
        popup.select_option("#selRunMode", "local_backend")
        popup.fill("#inpApiBase", base)
        port = base.rsplit(":", 1)[1]
        expect(popup.locator("#launchCommand")).to_have_value(
            "spoiler-lock serve --include-hub --extension-id " + extension_id + " --port " + port
        )
        popup.click("#btnSave")
        expect(popup.locator("#saveStatus")).to_contain_text("服务没有允许当前扩展")
        assert not worker.evaluate("chrome.storage.local.get(['runMode','apiBase'])")
        assert requests == [("POST", CHECK, "chrome-extension://" + extension_id, 403)]
        config.extension_id = extension_id
        popup.click("#btnSave")
        expect(popup.locator("#statusText")).to_contain_text("本机服务已连接 · 模拟模式")
        assert worker.evaluate("chrome.storage.local.get(['runMode','apiBase'])") == {
            "runMode": "local_backend", "apiBase": base,
        }
        worker.evaluate("""chrome.storage.local.set({watchList:[{
          key:'pack:tide_letters',title:'潮汐来信',active:true,total:2,latest:2,policy:'',
          episodes:[{number:1,done:true,at:90,peak:90,path:'/bangumi/play/ep1'},
                    {number:2,done:false,at:42,peak:42,path:'/bangumi/play/ep2'}]}]})""")
        assistant = open_page("shelf.html#assistant")
        assistant.on("dialog", lambda d: d.accept())
        assistant.fill("#assistantQuery", "小满发现了什么？")
        assistant.click("#askService")
        expect(assistant.locator("#replyMode")).to_contain_text("本地服务 · 剧情问答")
        assistant.click("#recapService")
        expect(assistant.locator("#replyMode")).to_contain_text("本地服务 · 前情回顾")
        assert "海图" not in assistant.locator("#assistantAnswer").inner_text()
        for message, payload, field in [
            ("ASK_QA", {"episode": 2, "query": "小满发现了什么？"}, "answer"),
            ("GET_RECAP", {"from_ep": 1, "to_ep": 2}, "summary"),
        ]:
            response = popup.evaluate("m=>chrome.runtime.sendMessage(m)", {
                "type": message, "payload": {"pack_id": "tide_letters", "position_ms": 42000, **payload},
            })
            assert response["ok"] and set(response["data"]) == {field}
            assert "海图" not in response["data"][field]
        result = popup.evaluate("""chrome.runtime.sendMessage({type:'FILTER_DANMAKU',payload:{
          pack_id:'generic',episode:0,items:[{id:'1',text:'好听',video_time_sec:2.1}]}})""")
        assert result["ok"] and result["data"]["decisions"] == [{"id": "1", "blocked": False}]
        api_paths = {"/api/recap", "/api/qa", "/api/danmaku/filter"}
        assert {path for _, path, _, _ in requests} == {CHECK, *api_paths}
        assert all(method == "POST" and origin == "chrome-extension://" + extension_id and status == 200
                   for method, _, origin, status in requests[1:])
        config.extension_id = "c" * 32
        popup.click("#btnPing")
        expect(popup.locator("#statusText")).to_contain_text("没有允许当前扩展")


def test_default_permission_refusal_and_saved_legacy_connection_send_nothing(center):
    expect, worker, open_page = center
    state = worker.evaluate("chrome.permissions.getAll()")
    assert set(state["origins"]) == {"https://www.bilibili.com/bangumi/play/*", "https://www.bilibili.com/video/*"}
    assert set(state["permissions"]) == {"storage", "alarms"}
    worker.evaluate("""() => {
      const original = self.fetch;
      self.unexpected = [];
      self.fetch = (url,opts) => {
        if(!String(url).startsWith('http')) return original(url,opts);
        self.unexpected.push(url);
        return Promise.reject(Error('unexpected request'));
      };
    }""")
    popup = open_page("popup.html")
    popup.evaluate("""() => {
      window.grants=[];
      chrome.permissions.request=async p=>{window.grants.push(p);return false};
    }""")
    popup.click("#advanced summary")
    popup.select_option("#selRunMode", "local_backend")
    popup.fill("#inpApiBase", "http://localhost:8190")
    assert not popup.evaluate("window.grants")
    popup.click("#btnSave")
    expect(popup.locator("#saveStatus")).to_contain_text("未获本机访问权限")
    assert popup.evaluate("window.grants") == [{"origins": ["http://localhost/*"]}]
    assert not worker.evaluate("chrome.storage.local.get(['runMode','apiBase'])")
    popup.click("#undoDraft")
    worker.evaluate("chrome.storage.local.set({runMode:'local_backend'})")
    expect(popup.locator("#statusText")).to_contain_text("尚未授权")
    result = popup.evaluate("""chrome.runtime.sendMessage({type:'ASK_QA',payload:{
       pack_id:'tide_letters',episode:1,query:'这个问题留在本机'}})""")
    assert not result["ok"]
    assert not worker.evaluate("self.unexpected")
    assert popup.evaluate("window.grants") == [{"origins": ["http://localhost/*"]}]


def test_disconnect_without_a_permission_event_keeps_unrelated_drafts(center):
    expect, worker, open_page = center
    worker.evaluate("chrome.storage.local.set({runMode:'local_backend',compact:false})")
    page = open_page()
    assert not page.evaluate("chrome.runtime.sendMessage({type:'DISCONNECT_LOCAL'})")["ok"]
    assert worker.evaluate("chrome.storage.local.get('runMode')")["runMode"] == "local_backend"
    popup = open_page("popup.html")
    popup.click("#advanced summary")
    expect(popup.locator("#selRunMode")).to_have_value("local_backend")
    popup.check("#compact")
    popup.once("dialog", lambda d: d.dismiss())
    popup.click("#disconnectLocal")
    expect(popup.locator("#selRunMode")).to_have_value("local_backend")
    popup.once("dialog", lambda d: d.accept())
    popup.click("#disconnectLocal")
    expect(popup.locator("#saveStatus")).to_contain_text("其他更改未保存")
    expect(popup.locator("#selRunMode")).to_have_value("standalone")
    expect(popup.locator("#disconnectLocal")).to_be_hidden()
    expect(popup.locator("#compact")).to_be_checked()
    assert worker.evaluate("chrome.storage.local.get(['runMode','compact'])") == {
        "runMode": "standalone", "compact": False,
    }
    popup.reload()
    expect(popup.locator("#selRunMode")).to_have_value("standalone")
    expect(popup.locator("#btnSave")).to_be_enabled()
    expect(popup.locator("#compact")).not_to_be_checked()


def test_player_never_shows_server_error_unverified_facts_or_future_text(center, loopback_extension):
    from test_player_link import open_player

    expect, worker, open_page = center
    worker.evaluate("""async ()=>{
      const real=self.fetch;
      self.fetch=async (url,opts)=>{
        if(!String(url).startsWith('http:'))return real(url,opts);
        if(url.endsWith('/api/extension/check'))return Response.json({status:'ok',extension_api:1,llm_mode:'mock'});
        const body=JSON.parse(opts.body);
        const facts=packsBundle[body.pack_id].facts;
        const data={...body,title:'潮汐来信',answer:'此处先记住灯塔',summary:'此处先记住灯塔',
          guardrail_report:{passed:true,risk_level:'safe',action_taken:'pass',violations:[]},
          retrieved_facts:[facts[0]],key_facts:[facts[0]]};
        if(self.variant==='http')return Response.json({answer:'禁止展示的错误',summary:'禁止展示的错误'},{status:500});
        if(self.variant==='fact')data.retrieved_facts=data.key_facts=[facts.at(-1)];
        if(self.variant==='wrong')data.position_ms+=1;
        if(self.variant==='future')data.answer=data.summary='阿澈看到海图';
        if(self.variant==='preview')data.guardrail_report.original_leaked_preview='禁止展示的错误';
        return Response.json(data);
      };
      await chrome.storage.local.set({runMode:'local_backend',offlineFallback:false});
    }""")
    home = open_page()
    player = open_player(home.context, title="潮汐来信 第1集")
    answer = player.locator("#sl-answer")
    for action in ["#sl-ask", "#sl-recap"]:
        for variant in ["valid", "wrong", "valid", "future", "valid", "preview", "valid", "fact", "http"]:
            worker.evaluate("v=>self.variant=v", variant)
            player.fill("#sl-query", "小满看见了什么？")
            player.click(action)
            if variant == "valid":
                expect(answer).to_have_text("此处先记住灯塔")
                expect(player.locator("#sl-copy-answer")).to_be_visible()
            else:
                expect(answer).to_contain_text("暂时无法" if variant == "http" else "未通过进度核对")
                expect(player.locator("#sl-copy-answer")).to_be_hidden()
                assert "禁止展示的错误" not in answer.text_content()
                assert "海图" not in answer.text_content()


def test_loopback_requests_are_bounded_private_and_do_not_follow_redirects():
    subprocess.run(["node", "-e", r"""
    const a=require('node:assert/strict'), L=require('./extension/loopback');
    const m=require('./extension/manifest.json'), id='b'.repeat(32);
    a.deepEqual(m.host_permissions,[]);
    a.deepEqual([...L.origins,'https://api.bgm.tv/*'].sort(),m.optional_host_permissions.sort());
    a.ok(!JSON.stringify(m).includes("raw.githubusercontent.com"));
    a.equal(L.command("http://localhost:9010",id),
        "spoiler-lock serve --include-hub --extension-id "+id+" --host localhost --port 9010");
    a.equal(L.command("http://[::1]:8000",id),
        "spoiler-lock serve --include-hub --extension-id "+id+" --host ::1");
    a.ok(!L.command("http://127.0.0.1:8123/$(untrusted)",id).includes("untrusted"));
    for (const invalid of ["http://127.1","http://localhost:0","https://localhost?","file:///local",
        "http://127.0.0.1:8000/#","http://localhost:80@somewhere","http://localhost\\example.org",
        "http://127.0.0.1:8080\n/path","https://localhost:65536"]) {
      a.equal(L.endpoint(invalid),"",invalid);
      a.equal(L.command(invalid,id),"");
    }
    const base='http://127.0.0.1:8000', sent=[];
    let grant=true;
    const current={runMode:'local_backend',apiBase:base};
    global.chrome={permissions:{contains:async p=>grant&&p.origins[0]==='http://127.0.0.1/*'},
      storage:{local:{get:async ()=>current}}};
    let valid=false;
    global.fetch=async (url,options)=>{sent.push({url,options});return Response.json(
      valid ? {status:"ok",extension_api:1,llm_mode:"mock"} : {status:"ok"})};
    (async ()=>{
      await a.rejects(L.post(base,"/api/qa",{query:"not for another server"}));
      a.equal(sent[0].url,base+"/api/extension/check");
      a.equal(sent[0].options.body,"{}");
      a.equal(sent.length,1);
      valid=true;
      await L.post(base,"/api/qa",{query:"test"});
      a.equal(sent.length,3);
      a.equal(sent[1].url,base+"/api/extension/check");
      a.equal(sent[2].url,base+"/api/qa");
      current.runMode='standalone';
      await a.rejects(L.post(base,"/api/qa",{query:"do not send after switching mode"}));
      current.runMode='local_backend';
      for(const {options:o} of sent){
        a.equal(o.redirect,"error");a.equal(o.credentials,"omit");
        a.equal(o.referrerPolicy,"no-referrer");a.equal(o.cache,"no-store");
      }
      grant=false;
      await a.rejects(L.post(base,"/api/qa",{query:"test"}));
      a.equal((await L.check(base)).reason,"permission");
      a.equal(sent.length,3);
      await a.rejects(L.read(new Response("x".repeat(5000)),100));
      await a.rejects(L.read(new Response("{}",{headers:{"Content-Length":"200"}}),100));
      await a.rejects(L.read(new Response(new Uint8Array([123,255,125]))));
      a.deepEqual(await L.read(Response.json({ok:true})),{ok:true});
    })().catch(e=>{console.error(e);process.exitCode=1});
    """], cwd=PROJECT_ROOT, check=True)


def test_upgrade_then_disconnect_drops_only_loopback_grants(tmp_path):
    """Simulate the prior required hosts, then reload the actual current manifest."""
    pw = pytest.importorskip("playwright.sync_api")
    folder = tmp_path / "upgrade"
    shutil.copytree(PROJECT_ROOT / "extension", folder, ignore=shutil.ignore_patterns("_metadata"))
    path = folder / "manifest.json"
    current = path.read_bytes()
    old = json.loads(current)
    old["version"] = "0.50.0"
    old["host_permissions"] = ["http://127.0.0.1/*", "http://localhost/*", "https://raw.githubusercontent.com/*"]
    old["optional_host_permissions"] = ["https://api.bgm.tv/*"]
    old["background"]["service_worker"] = "old_worker.js"
    (folder / "old_worker.js").write_text("chrome.runtime.onInstalled.addListener(()=>{});", encoding="utf-8")
    path.write_text(json.dumps(old), encoding="utf-8")
    args = [f"--disable-extensions-except={folder}", f"--load-extension={folder}"]
    with pw.sync_playwright() as driver:
        def launch():
            return driver.chromium.launch_persistent_context(
                str(tmp_path / "profile"), channel="chromium", headless=True, args=args,
            )

        with launch() as ctx:
            original = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
            original.evaluate("""chrome.storage.local.set({runMode:'local_backend',compact:true,
              watchList:[{key:'ss:100',title:'雨',active:true,total:12,policy:'',latest:1,
              episodes:[{number:1,at:42,peak:42,done:false,path:'/bangumi/play/ep14'}]}]})""")
        path.write_bytes(current)
        with launch() as ctx:
            ctx.set_default_timeout(7000)
            ctx.set_offline(True)
            worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
            origins = worker.evaluate("chrome.permissions.getAll()")["origins"]
            assert "https://raw.githubusercontent.com/*" not in origins
            popup = ctx.new_page()
            popup.goto(worker.url.rsplit("/", 1)[0] + "/popup.html")
            popup.click("#advanced summary")
            if "http://127.0.0.1/*" in origins:
                popup.once("dialog", lambda d: d.accept())
                popup.click("#disconnectLocal")
                pw.expect(popup.locator("#selRunMode")).to_have_value("standalone")
                pw.expect(popup.locator("#saveStatus")).to_contain_text("已切回离线模式")
                pw.expect(popup.locator("#disconnectLocal")).to_be_hidden()
                assert worker.evaluate("chrome.storage.local.get('runMode')")["runMode"] == "standalone"
            assert set(worker.evaluate("chrome.permissions.getAll()")["origins"]) == {
                "https://www.bilibili.com/bangumi/play/*", "https://www.bilibili.com/video/*",
            }
            data = worker.evaluate("chrome.storage.local.get(['compact','watchList'])")
            assert data["compact"] and data["watchList"][0]["episodes"][0]["at"] == 42
