"""Shared isolated Chromium watch-center fixture."""

import pytest

from spoiler_lock.config import PROJECT_ROOT


@pytest.fixture
def center(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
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
