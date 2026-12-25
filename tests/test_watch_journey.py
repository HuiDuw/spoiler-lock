"""First run through explicit linking and a voluntary trial in isolated Chromium."""

import json
import subprocess

import pytest

from eval.trial_report import parse, summarize
from spoiler_lock.config import PROJECT_ROOT


def test_first_discovery_player_join_link_and_recap(center):
    expect, worker, open_page = center
    popup = open_page("popup.html")
    expect(popup.locator("#pickFirst")).to_be_visible()
    page = open_page()
    page.set_viewport_size({"width": 360, "height": 720})
    expect(page.locator("#empty")).to_be_visible()
    page.click("#continue")
    page.select_option("#seasonSelect", str(2011 * 4))
    page.fill("#seasonQuery", "9717")
    page.get_by_role("button", name="加入待看 魔法少女小圆").click()
    expect(popup.locator("#pickFirst")).to_be_hidden()
    page.click("#notice button")
    expect(page.locator('[data-filter="pending"]')).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#cards article")).to_have_count(1)
    page.get_by_role("button", name="关联进度").click()
    expect(page.locator("#attachBox")).to_be_hidden()
    expect(page.locator("#attachHint")).to_contain_text("还没有本机播放记录")
    expect(page.locator("#media")).to_have_attribute("href", "https://www.bilibili.com/bangumi/media/md2539/")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    player = page.context.new_page()
    player.route("https://www.bilibili.com/video/**", lambda route: route.fulfill(
        body="<title>魔法少女小圆 第1话</title><body><video></video></body>", content_type="text/html; charset=utf-8"))
    player.goto("https://www.bilibili.com/video/BV123?from=discarded")
    player.on("dialog", lambda d: d.accept())
    player.evaluate("document.querySelector('video').currentTime=75")
    player.click("#sl-fab")
    player.click("#sl-follow")
    expect(page.locator("#attachBox")).to_be_visible()
    expect(page.locator("#attach")).to_have_value("")
    page.select_option("#attach", "pack:madoka_magica")
    expect(page.locator("#attachHint")).to_contain_text("第 1 集")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.once("dialog", lambda d: d.dismiss())
    page.click("#applySubject")
    assert len(worker.evaluate("chrome.storage.local.get('watchList')")["watchList"]) == 2
    page.once("dialog", lambda d: d.accept())
    page.click("#applySubject")
    expect(page.locator("#cards article")).to_have_count(1)
    expect(page.locator("#continue")).to_have_attribute("href", "https://www.bilibili.com/video/BV123?t=75")
    page.click("#notice button")
    expect(page.locator("#assistantWork")).to_have_value("pack:madoka_magica")
    expect(page.locator("#recapLimit")).to_contain_text("1:15")
    expect(page.locator("#recapFacts")).to_contain_text("还没有可展示")
    page.click('.views a[href="#queue"]')
    page.get_by_role("button", name="标记看完").click()
    expect(page.locator("#queueMessage")).to_contain_text("已标记看完")
    page.click('.views a[href="#assistant"]')
    expect(page.locator("#recapFacts b").first).to_have_text("第 1 集")
    state = worker.evaluate("chrome.storage.local.get(null)")
    assert set(state["watchSources"]) == {"pack:madoka_magica"}
    assert "trial" not in state
    page.click('.views a[href="#library"]')
    page.click("#discover")
    page.fill("#query", "9717")
    page.click("#matches button")
    page.click("#applySubject")
    expect(page.locator("#catalogStatus")).to_contain_text("已有播放记录")
    assert len(worker.evaluate("chrome.storage.local.get('watchList')")["watchList"]) == 1


def test_binding_dialog_survives_ticks_and_drops_stale_selection(center):
    expect, worker, open_page = center
    worker.evaluate("""() => chrome.storage.local.set({watchList:[
      {key:'bgm:9717',title:'魔法少女小圆',latest:0,episodes:[],total:0,active:false,policy:''},
      {key:'ss:1',title:'本机记录',latest:1,total:0,active:true,policy:'',
       episodes:[{number:1,at:4,peak:5,path:'/video/BV11',done:false}]}]})""")
    page = open_page("shelf.html#assistant")
    page.select_option("#assistantWork", "bgm:9717")
    page.locator("#assistantActions").get_by_text("关联进度").click()
    page.select_option("#attach", "ss:1")
    worker.evaluate("""async () => {
      const {watchList} = await chrome.storage.local.get('watchList');
      watchList[1].episodes[0].at = 5;
      watchList[1].title = '改过名称';
      await chrome.storage.local.set({watchList});
    }""")
    expect(page.locator("#attachHint")).to_contain_text("改过名称")
    expect(page.locator("#attach")).to_have_value("ss:1")
    worker.evaluate("""async () => {
      const {watchList} = await chrome.storage.local.get('watchList');
      await chrome.storage.local.set({watchList:watchList.slice(0,1)});
    }""")
    expect(page.locator("#catalogStatus")).to_contain_text("已移除")
    expect(page.locator("#attach")).to_have_value("")
    expect(page.locator("#applySubject")).to_have_text("保存资料")
    expect(page.locator("#recapView")).to_be_hidden()


def test_task_ratings_without_player_and_mixed_exports(center, tmp_path):
    expect, worker, open_page = center
    page = open_page("start.html#trial")
    page.set_viewport_size({"width": 320, "height": 680})
    expect(page.locator("#watchRating")).to_be_hidden()
    page.click("#begin")
    expect(page.locator("#rating")).to_be_hidden()
    expect(page.locator("#watchVotes button")).to_have_count(18)
    blocked = page.locator('[data-task="link"][data-outcome="blocked"]')
    blocked.click()
    expect(blocked).to_have_attribute("aria-pressed", "true")
    blocked.click()
    expect(blocked).to_have_attribute("aria-pressed", "false")
    with page.expect_download() as legacy:
        page.click("#export")
    old = tmp_path / "old.json"
    legacy.value.save_as(old)
    assert json.loads(old.read_bytes())["format"] == "spoilerlock-trial-v1"
    page.click('[data-task="link"][data-outcome="hard"]')
    blocked.click()
    page.click('[data-task="resume"][data-outcome="easy"]')
    expect(page.locator("#week")).to_contain_text("继续观看 · 顺利")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    other = open_page("shelf.html#assistant")
    assert not other.evaluate("""async () => (await chrome.runtime.sendMessage({
        type:"TRIAL",payload:{type:"watch",task:"add",value:"easy"}})).ok""")
    page.click("#stop")
    expect(page.locator("#watchRating")).to_be_hidden()
    with page.expect_download() as exported:
        page.click("#export")
    new = tmp_path / "new.json"
    exported.value.save_as(new)
    assert parse(new)[0]["watch"] == {"link": "blocked", "resume": "easy"}
    report = summarize([old, new])
    assert report["exports_with_watch_ratings_by_day"] == [1, 0, 0, 0, 0, 0, 0]
    assert report["watch_rated_days"]["link"] == dict(easy=0, hard=0, blocked=1)
    assert report["watch_rated_days"]["resume"]["easy"] == 1
    assert report["total"] == 0 and report["hidden_share"] is None
    page.on("dialog", lambda d: d.accept())
    page.click("#clear")
    expect(page.locator("#phase")).to_have_text("默认关闭")
    assert not worker.evaluate("chrome.storage.local.get('trial')")
    data = json.loads(new.read_bytes())
    for invalid in ({"url": "easy"}, {"link": "private"}, {"resume": []}, None, True, "private"):
        data["days"][0]["watch"] = invalid
        new.write_text(json.dumps(data), encoding="utf8")
        with pytest.raises(ValueError):
            parse(new)
    new.write_text('{"format":"private",' + old.read_text(encoding="utf8")[1:], encoding="utf8")
    with pytest.raises(ValueError, match="重复字段"):
        parse(new)


def test_trial_whitelist_and_day_boundaries():
    subprocess.run(["node", "-e", """
      const T=require('./extension/trial'), assert=require('node:assert/strict');
      let state=T.update(null,{type:"start"},100);
      const rate={type:"watch",task:"recap",value:"easy",title:"private"};
      for (const patch of [{task:"__proto__"},{task:["recap"]},{value:"private"},{value:["easy"]}])
        assert.equal(T.update(state,{...rate,...patch},100), state);
      assert.equal(T.update(state,rate,107),state);
      state=T.update(state,rate,106);
      state.days[6].watch.link="private";
      state.days[6].watch.other="private";
      state.days[6].rating="private";
      state.days[6].hidden="private";
      const out=T.report(state);
      assert.equal(out.format,"spoilerlock-trial-v2");
      assert.deepEqual(out.days[6].watch,{recap:"easy"});
      assert.ok(!JSON.stringify(out).includes("private"));
      assert.equal(T.update(T.update(state,{type:"stop"},106),rate,106).enabled,false);
    """], cwd=PROJECT_ROOT, check=True)


def test_workbench_and_extension_a11y_and_narrow_viewport(center):
    """回归验证 Web 伴看工作台与扩展核心页面的无障碍语义、停止按钮及 360px 窄屏无横向溢出。"""
    expect, _worker, open_page = center

    # 1. 静态检查 Web 伴看台停止生成按钮、ARIA 语义、键盘焦点与移动端适配
    workbench_html = (PROJECT_ROOT / "src" / "spoiler_lock" / "server" / "static" / "index.html").read_text(encoding="utf-8")
    for snippet in (
        'id="btnStopAsk"',
        "function stopQaStream()",
        'aria-live="polite"',
        'role="tablist"',
        'role="dialog" aria-modal="true"',
        ":focus-visible",
        "@media (max-width: 760px)",
        "@media (max-width: 420px)",
        "prefers-reduced-motion: reduce",
        "e.isComposing || e.keyCode === 229",
    ):
        assert snippet in workbench_html, f"index.html 缺少预期内容: {snippet}"

    # 2. 静态检查 player.css 关键词表单选择器优先级与焦点环
    player_css = (PROJECT_ROOT / "extension" / "player.css").read_text(encoding="utf-8")
    assert "#sl-overlay-root .sl-kw-form select" in player_css
    assert ".sl-mask-pill:focus-visible" in player_css

    # 3. 360px 窄屏实测各扩展核心页均无横向溢出且核心 live region 存在
    for path, selector in (
        ("popup.html", '#saveStatus[aria-live="polite"]'),
        ("shelf.html", '#notice[aria-live="polite"]'),
        ("hub.html", '#status[aria-live="polite"]'),
        ("corrections.html", '#savedStatus[aria-live="polite"]'),
        ("start.html", '#sandboxResult[aria-live="polite"]'),
    ):
        page = open_page(path)
        page.set_viewport_size({"width": 360, "height": 720})
        expect(page.locator(selector)).to_have_count(1)
        overflow = page.evaluate("document.documentElement.scrollWidth - innerWidth")
        assert overflow <= 0, f"{path} 在 360px 窄屏下横向溢出 {overflow}px"
        page.close()

