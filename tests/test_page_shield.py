"""B 站评论区、楼中楼与右侧推荐标题防剧透护盾单元测试与 Chromium 端到端测试。"""

import json
import subprocess

import pytest

from spoiler_lock.config import PROJECT_ROOT


def test_page_shield_sentence_splitting_and_auto_pause():
    script = r"""
    const assert = require('node:assert/strict');
    const P = require('./extension/page_shield');

    // 短评论不分拆（NFKC 会将全角标点规范化）
    assert.deepEqual(P.splitSentences('这集作画好稳！'), ['这集作画好稳!']);

    // 长评论按句拆解且能分离出单句剧透
    const longComment = '这一段音乐太棒了！分镜也超级绝。不过其实打工战士就是他的亲生女儿，后面会死。大家继续看吧！';
    const parts = P.splitSentences(longComment);
    assert.ok(parts.length >= 3);
    assert.ok(parts.some(s => s.includes('后面会死')));

    // 超长无句号片段按子句二次切分且限制最多 8 段
    const ultraLong = Array.from({length: 15}, (_, i) => `第${i + 1}段很长的剧情评价内容`).join('，');
    const chunks = P.splitSentences(ultraLong);
    assert.ok(chunks.length >= 2 && chunks.length <= 8);

    // 已看完作品自动暂停页面遮罩；手动锁定集数时不自动暂停
    const finishedRow = {
      key: 'pack:steins_gate', title: '命运石之门', total: 2, policy: '', active: true, latest: 2,
      episodes: [
        {number: 1, path: '/bangumi/play/ep1', at: 100, peak: 100, done: true},
        {number: 2, path: '/bangumi/play/ep2', at: 100, peak: 100, done: true},
      ],
    };
    const watchingRow = {
      ...finishedRow,
      episodes: [finishedRow.episodes[0], {number: 2, path: '/bangumi/play/ep2', at: 20, peak: 20, done: false}],
    };
    assert.equal(P.shouldAutoPause({manualEpisode: null, follow: finishedRow}), true);
    assert.equal(P.shouldAutoPause({manualEpisode: 1, follow: finishedRow}), false);
    assert.equal(P.shouldAutoPause({manualEpisode: null, follow: watchingRow}), false);
    assert.equal(P.shouldAutoPause({manualEpisode: null, follow: null}), false);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_bilibili_comments_shadow_dom_and_recommendations_shield(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(7500)
        errors = []
        ctx.on("page", lambda p: p.on("pageerror", lambda err: errors.append(str(err))))
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        base = worker.url.rsplit("/", 1)[0]

        html = """<!doctype html><meta charset="utf-8">
        <title>某不知名日常番 第2集_哔哩哔哩</title>
        <body>
          <div id="bilibili-player"><div class="bpx-player-video-wrap"><video></video></div></div>
          <div id="shadow-mount"></div>
          <div class="comment-list">
            <div class="reply-item"><span class="reply-content" id="light-safe">这集分镜绝了，BGM 好听！</span></div>
            <div class="reply-item"><span class="reply-content" id="light-long-spoiler">作画真的非常精细，氛围也拉满。顺便一提后面主角在第10集会死而且反转超虐。太震撼了。</span></div>
          </div>
          <div class="reco_list">
            <div class="video-page-card-small">
              <a id="reco-spoiler-link" href="/video/BV999"><span class="title" id="reco-spoiler" title="【深度解析】为什么主角在结局会黑化背叛">【深度解析】为什么主角在结局会黑化背叛</span></a>
            </div>
            <div class="video-page-card-small">
              <a id="reco-safe-link" href="/video/BV111"><span class="title" id="reco-safe" title="第一集 OP 无损高燃剪辑">第一集 OP 无损高燃剪辑</span></a>
            </div>
          </div>
          <script>
            const mount = document.getElementById('shadow-mount');
            const comments = document.createElement('bili-comments');
            const cRoot = comments.attachShadow({mode: 'open'});
            const thread = document.createElement('bili-comment-thread-renderer');
            const main = document.createElement('bili-comment-renderer');
            const mRoot = main.attachShadow({mode: 'open'});
            const mRich = document.createElement('bili-rich-text');
            const mRichRoot = mRich.attachShadow({mode: 'open'});
            mRichRoot.innerHTML = '<div id="contents">原作党笑而不语，前面有多甜后面就多虐</div>';
            mRoot.appendChild(mRich);

            const reply = document.createElement('bili-comment-reply-renderer');
            const rRoot = reply.attachShadow({mode: 'open'});
            const rRich = document.createElement('bili-rich-text');
            const rRichRoot = rRich.attachShadow({mode: 'open'});
            rRichRoot.innerHTML = '<div id="contents">剧透一下：真凶就是会长</div>';
            rRoot.appendChild(rRich);

            thread.append(main, reply);
            cRoot.appendChild(thread);
            mount.appendChild(comments);
            window.__cRoot = cRoot;
            window.__mRichRoot = mRichRoot;
            window.__rRichRoot = rRichRoot;
          </script>
        </body>"""

        page = ctx.new_page()
        page.route("https://www.bilibili.com/video/**", lambda route: route.fulfill(
            body=html, content_type="text/html; charset=utf-8"))
        page.goto("https://www.bilibili.com/video/BV888")

        # 1. 验证 Light DOM、Shadow DOM 主评/楼中楼与推荐标题均按预期被遮罩或放行
        pw.expect(page.locator("#light-long-spoiler")).to_have_attribute("data-sl-shield", "hidden")
        pw.expect(page.locator("#light-safe")).not_to_have_attribute("data-sl-shield", "hidden")
        pw.expect(page.locator("#reco-spoiler")).to_have_attribute("data-sl-shield", "hidden")
        pw.expect(page.locator("#reco-safe")).not_to_have_attribute("data-sl-shield", "hidden")

        assert page.evaluate("window.__mRichRoot.querySelector('#contents').getAttribute('data-sl-shield')") == "hidden"
        assert page.evaluate("window.__rRichRoot.querySelector('#contents').getAttribute('data-sl-shield')") == "hidden"

        # 2. 验证隐藏态推荐标题点击只显影而不跳转（点击切换会变为 revealed，再点一次恢复 hidden）
        page.click("#reco-spoiler")
        pw.expect(page.locator("#reco-spoiler")).to_have_attribute("data-sl-shield", "revealed")
        assert page.url.endswith("/video/BV888")

        # 通过 #reco-spoiler 自己的 data-sl-mask-id 精确定位其遮罩按钮切换回 hidden
        reco_mask_id = page.locator("#reco-spoiler").get_attribute("data-sl-mask-id")
        page.click(f'.sl-mask-pill[data-sl-mask-for="{reco_mask_id}"]')
        pw.expect(page.locator("#reco-spoiler")).to_have_attribute("data-sl-shield", "hidden")
        light_mask_id = page.locator("#light-long-spoiler").get_attribute("data-sl-mask-id")
        pill_for_light = page.locator(f'.sl-mask-pill[data-sl-mask-for="{light_mask_id}"]')
        pill_for_light.click()
        pw.expect(page.locator("#light-long-spoiler")).to_have_attribute("data-sl-shield", "revealed")
        pill_for_light.click()
        pw.expect(page.locator("#light-long-spoiler")).to_have_attribute("data-sl-shield", "hidden")

        # 3. 验证动态插入的异步评论被 MutationObserver 自动遮罩
        page.evaluate("""() => {
          const div = document.createElement('div');
          div.className = 'reply-item';
          div.innerHTML = '<span class="reply-content" id="light-async">下一集反派要领便当了</span>';
          document.querySelector('.comment-list').appendChild(div);
        }""")
        pw.expect(page.locator("#light-async")).to_have_attribute("data-sl-shield", "hidden")

        # 4. 验证在弹窗关闭推荐标题护盾后，推荐遮罩立即取消而评论区保持
        popup = ctx.new_page()
        popup.goto(base + "/popup.html")
        popup.uncheck("#shieldRecommendations")
        popup.click("#btnSave")
        pw.expect(popup.locator("#saveStatus")).to_contain_text("已保存")
        pw.expect(page.locator("#reco-spoiler")).not_to_have_attribute("data-sl-shield", "hidden")
        pw.expect(page.locator("#light-async")).to_have_attribute("data-sl-shield", "hidden")

        # 重新启用推荐标题护盾
        popup.check("#shieldRecommendations")
        popup.click("#btnSave")
        pw.expect(page.locator("#reco-spoiler")).to_have_attribute("data-sl-shield", "hidden")

        # 5. 验证将本剧全部看完后自动解除所有评论与推荐遮罩
        worker.evaluate("""async () => {
          await chrome.storage.local.set({
            watchList: [{
              key: 'title:某不知名日常番', title: '某不知名日常番', total: 2, policy: '', active: true, latest: 2,
              episodes: [
                {number: 1, path: '/video/BV888', at: 100, peak: 100, done: true},
                {number: 2, path: '/video/BV888', at: 100, peak: 100, done: true},
              ],
            }],
          });
        }""")
        pw.expect(page.locator("#light-long-spoiler")).not_to_have_attribute("data-sl-shield", "hidden")
        pw.expect(page.locator("#reco-spoiler")).not_to_have_attribute("data-sl-shield", "hidden")
        assert page.evaluate("window.__mRichRoot.querySelector('#contents').getAttribute('data-sl-shield')") is None
        assert not errors
