"""Shared isolated Chromium watch-center fixture."""

import json
import shutil

import pytest

from spoiler_lock.config import PROJECT_ROOT


@pytest.fixture
def loopback_extension(tmp_path):
    """Model one approved origin in a disposable profile.

    Headless Chromium cannot accept a native optional-host dialog. Use the real
    permissions API against a test-only copy with just this grant. Production
    manifest, refusal and revocation tests use the unmodified extension.
    """
    root = tmp_path / "approved-extension"
    shutil.copytree(PROJECT_ROOT / "extension", root, ignore=shutil.ignore_patterns("_metadata"))
    path = root / "manifest.json"
    manifest = json.loads(path.read_bytes())
    host = "http://127.0.0.1/*"
    manifest["optional_host_permissions"].remove(host)
    assert manifest["host_permissions"] == []
    manifest["host_permissions"].append(host)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return root


@pytest.fixture
def center(tmp_path, request):
    pw = pytest.importorskip("playwright.sync_api")
    extension = request.getfixturevalue("loopback_extension") if "loopback_extension" in request.fixturenames else PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        timezone_id="Asia/Shanghai", locale="zh-CN",
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(7000)
        errors = []
        ctx.on("page", lambda p: p.on("pageerror", lambda error: errors.append(str(error))))
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        base = worker.url.rsplit("/", 1)[0]

        def open_page(path="shelf.html"):
            page = ctx.new_page()
            page.goto(f"{base}/{path}")
            return page

        yield pw.expect, worker, open_page
        assert not errors
