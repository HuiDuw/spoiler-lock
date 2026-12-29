"""Load the actual distribution in an offline browser, independently of the source tree."""

import zipfile

import pytest

from scripts.build_extension_zip import build_zip
from spoiler_lock import __version__


def test_offline_distribution_boot_and_navigation(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    folder = tmp_path / "unpacked"
    with zipfile.ZipFile(build_zip(tmp_path / "release.zip")) as bundle:
        assert bundle.testzip() is None
        bundle.extractall(folder)

    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True, offline=True,
        args=[f"--disable-extensions-except={folder}", f"--load-extension={folder}"],
    ) as ctx:
        ctx.set_default_timeout(8000)
        errors, external = [], []
        ctx.on("request", lambda r: external.append(r.url) if r.url.startswith(("http:", "https:")) else None)
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        base = worker.url.rsplit("/", 1)[0]
        page = ctx.new_page()
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(base + "/popup.html")
        pw.expect(page.locator(".brand")).to_contain_text(__version__)
        pw.expect(page.locator('[href="shelf.html#assistant"]')).to_be_visible()
        page.goto(base + "/shelf.html")
        page.click('#empty a[href="tour.html"]')
        pw.expect(page.locator("#demo")).to_be_visible()
        page.click("#jump")
        pw.expect(page.locator("#return")).to_be_visible()
        page.click("#start")
        pw.expect(page.locator("#seasonView")).to_be_visible()
        pw.expect(page.locator("#seasonSelect")).to_be_enabled()
        page.select_option("#seasonSelect", str(2026 * 4 + 3))
        page.click("#openSeasonPrefs")
        page.click('#prefGenres [data-option="奇幻"]')
        pw.expect(page.locator('#prefGenres [data-option="奇幻"]')).to_have_attribute("aria-pressed", "true")
        page.click("#closeSeasonPrefs")
        pw.expect(page.locator(".seasonCard").first.locator(".seasonGenres")).to_contain_text("奇幻")
        page.locator('.seasonCard [data-vote="like"]').first.click()
        pw.expect(page.locator("#undoSeasonVote")).to_be_visible()
        assert "watchList" not in worker.evaluate("chrome.storage.local.get(null)")
        page.locator(".seasonCard .cta").first.click()
        pw.expect(page.locator("#notice")).to_contain_text("加入待看")
        page.click('.views a[href="#sync"]')
        page.click(".syncFiles summary")
        page.click("#exportLite")
        pw.expect(page.locator(".transferLine")).to_have_count(1)
        for width in (320, 600, 1440):
            page.set_viewport_size({"width": width, "height": 830})
            for view in ("sync", "assistant", "season", "library", "queue", "calendar", "stats", "updates"):
                page.click(f'.views a[href="#{view}"]')
                pw.expect(page.locator(f"#{view}View")).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (width, view)
                if view == "season":
                    page.click("#openSeasonPrefs")
                    pw.expect(page.locator("#prefVotes .locateSeason")).to_have_count(1)
                    assert page.locator("#seasonPrefs").evaluate("el => el.scrollWidth <= el.clientWidth")
                    page.click("#closeSeasonPrefs")
        assert not external
        assert not errors
