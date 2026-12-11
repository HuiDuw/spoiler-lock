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


def test_studio_to_extension(client, tmp_path):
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
        for _ in range(3):
            page.click("#approve")
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        with page.expect_download() as download:
            page.click("#export")
        target = tmp_path / "export.json"
        download.value.save_as(target)
        result = json.loads(target.read_text(encoding="utf-8"))
        assert result["facts"][0]["summary"] == "灯塔没有亮。"
        assert result["facts"][0]["revealed_at_ms"] == 10125
        worker = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")
        page.goto(worker.url.rsplit("/", 1)[0] + "/popup.html")
        page.set_input_files("#packFileInput", target)
        playwright.expect(page.locator("#importStatus")).to_contain_text("已导入")
        assert worker.evaluate("async () => (await chrome.storage.local.get('customPacks')).customPacks.tide_letters") == result
        assert not errors
