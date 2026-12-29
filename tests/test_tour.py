"""The downloaded HTML and the extension exercise the same isolated example."""

from scripts.build_tour import OUTPUT, REPO, ROOT, render


def test_offline_tour_is_current_and_has_no_remote_dependencies():
    assert OUTPUT.read_bytes() == render()
    html = OUTPUT.read_text(encoding="utf-8")
    assert "connect-src 'none'" in html and "'unsafe-inline'" not in html
    assert "<script defer" not in html and 'src="http' not in html
    assert 'href="shelf.html' not in html and html.count(f'href="{REPO}#install"') == 2
    assert 'id="install"' in (ROOT / "README.md").read_text(encoding="utf-8")
    assert "潮汐来信" in html and "魔法少女小圆" not in html


def exercise(page, expect):
    expect(page.locator("#demo")).to_be_visible()
    expect(page.locator("#summary")).to_have_text("已隐藏 3 / 4 条")
    for width in (320, 411, 881, 1280):
        page.set_viewport_size({"width": width, "height": 950})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    frames = []

    def frame():
        frames.append(page.locator("#demo").inner_text())
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    def seek(seconds):
        page.locator("#time").evaluate("""(slider,at) => {
            slider.valueAsNumber=at;
            slider.dispatchEvent(new Event('input',{bubbles:true}));
        }""", seconds)

    first = page.locator("#advance").bounding_box()["y"]
    frame()
    page.locator("#jump").press("Enter")
    expect(page.locator("#return")).to_be_focused()
    expect(page.locator("#protection")).to_have_text("跳集保护中")
    seek(70)
    frame()
    assert all(word not in frames[-1] for word in ("没有邮票", "岚舟", "海图"))
    seek(20)
    page.locator("#return").press("Enter")
    expect(page.locator("#jump")).to_be_focused()
    expect(page.locator("#elapsed")).to_have_text("0:24")
    page.click("#advance")
    expect(page.locator("#comments")).to_contain_text("没有邮票")
    expect(page.locator("#recap")).to_contain_text("没有邮票")
    frame()
    page.locator("#time").press("ArrowLeft")
    frame()
    assert "没有邮票" not in frames[-1]
    page.click("#advance")
    page.click("#advance")
    expect(page.locator("#elapsed")).to_have_text("0:20")
    expect(page.locator("#summary")).to_have_text("已隐藏 1 / 4 条")
    frame()
    seek(16)
    frame()
    assert "岚舟" not in frames[-1] and "没有邮票" in frames[-1]
    page.click("#advance")
    expect(page.locator("#recap")).to_contain_text("岚舟")
    page.click("#advance")
    expect(page.locator("#summary")).to_have_text("已隐藏 0 / 4 条")
    expect(page.locator("#recap")).to_contain_text("海图")
    frame()
    page.click("#advance")
    expect(page.locator("#bookmark")).to_have_text("两集均已看完")
    seek(64)
    expect(page.locator("#bookmark")).to_contain_text("重看中 · 第 2 集 · 1:04")
    frame()
    assert "海图" not in frames[-1]
    assert abs(page.locator("#advance").bounding_box()["y"] - first) <= 1
    page.click("#move")
    expect(page.locator("#thisWeek")).to_have_text("周六 21:30")
    expect(page.locator("#nextWeek")).to_have_text("周五 20:00")
    frame()
    page.click("#skip")
    expect(page.locator("#thisWeek")).to_have_text("停播")
    expect(page.locator("#nextWeek")).to_have_text("周五 20:00")
    frame()
    page.click("#reset")
    frame()
    assert frames[-1] == frames[0]
    page.click("#jump")
    page.click("#advance")
    expect(page.locator("#protection")).to_have_text("按当前进度保护")
    expect(page.locator("#elapsed")).to_have_text("0:20")
    frame()
    return frames


def test_tour_does_not_access_network_or_change_watch_state(center):
    expect, worker, open_page = center
    page = open_page("start.html")
    ctx = page.context
    ctx.set_offline(True)
    external, errors = [], []
    ctx.on("request", lambda r: external.append(r.url) if r.url.startswith(("http:", "https:")) else None)
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    worker.evaluate("""chrome.storage.local.set({watchList:[{key:'ss:1',title:'片单里的私人记录',
        latest:1,total:10,active:true,policy:'',
        episodes:[{number:1,path:'/bangumi/play/ep123',done:false,at:15,peak:20}]}]})""")

    def state():
        return worker.evaluate("chrome.storage.local.get(['watchList','watchPlans','watchUpdates','watchActivity','watchNotes'])")

    before = state()
    page.click('a[href="tour.html"]')
    expect(page.locator("#start")).to_have_attribute("href", "shelf.html#season")
    installed = exercise(page, expect)
    assert "片单里的私人记录" not in page.locator("body").inner_text()
    assert state() == before
    page.goto(OUTPUT.as_uri())
    assert exercise(page, expect) == installed
    assert state() == before
    page.reload()
    expect(page.locator("#elapsed")).to_have_text("0:24")
    assert not external and not errors
