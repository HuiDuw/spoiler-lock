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

    // 集数提取与自定义屏蔽词匹配验证（含前导零集号与 0 集排除）
    assert.equal(P.extractEpisodeNumber('第12集 命运的抉择'), 12);
    assert.equal(P.extractEpisodeNumber('第03集 危机降临'), 3);
    assert.equal(P.extractEpisodeNumber('EP4 真凶现身'), 4);
    assert.equal(P.extractEpisodeNumber('EP01 序章'), 1);
    assert.equal(P.extractEpisodeNumber('P7 下集预告'), 7);
    assert.equal(P.extractEpisodeNumber('P04 结尾'), 4);
    assert.equal(P.extractEpisodeNumber('03 秘密'), 3);
    assert.equal(P.extractEpisodeNumber('003'), 3);
    assert.equal(P.extractEpisodeNumber('第1集：回忆EP2'), 2);
    assert.equal(P.extractEpisodeNumber('第0集 预告'), null);
    assert.equal(P.extractEpisodeNumber('00 宣传'), null);
    assert.equal(P.extractEpisodeNumber('PV 宣传片'), null);

    const activeKws = P.collectActiveKeywords({
      global: ['剧透狗', '  剧透狗  ', '结局杀'],
      works: {'pack:steins_gate': ['牧濑红莉栖死了', '牧濑红莉栖死了'], 'pack:other': ['无关词']},
    }, 'title:某番', 'steins_gate');
    assert.deepEqual(activeKws, ['剧透狗', '结局杀', '牧濑红莉栖死了']);
    assert.equal(P.matchCustomKeyword('其实 牧濑红莉栖死了 太刀了', activeKws), '牧濑红莉栖死了');
    assert.equal(P.matchCustomKeyword('牧\u034f···濑\ufe0f红莉栖死了', activeKws), '牧濑红莉栖死了');
    assert.equal(P.matchCustomKeyword('这集作画真稳', activeKws), null);

    // ASCII 词边界隔离与拆字混淆折叠验证
    const asciiKws = ['SERN', 'FB', 'L'];
    assert.equal(P.matchCustomKeyword('S·E·R·N 阴谋要曝光了', asciiKws), 'SERN');
    assert.equal(P.matchCustomKeyword('F/B 是谁啊', asciiKws), 'FB');
    assert.equal(P.matchCustomKeyword('FB appears in ep20', asciiKws), 'FB');
    assert.equal(P.matchCustomKeyword('feedback from bilibili saying hello', asciiKws), null);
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
          <div class="ep-list">
            <a class="ep-item" id="ep-link-1" href="/bangumi/play/ep101"><img class="ep-cover" id="ep-thumb-1" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"><span class="ep-title" id="ep-title-1">第1集 序章的开始</span></a>
            <a class="ep-item" id="ep-link-2" href="/bangumi/play/ep102"><img class="ep-cover" id="ep-thumb-2" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"><span class="ep-title" id="ep-title-2">第2集 日常与邂逅</span></a>
            <a class="ep-item" id="ep-link-3" href="/bangumi/play/ep103"><img class="ep-cover" id="ep-thumb-3" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"><span class="ep-title" id="ep-title-3">第3集 会长的秘密崩溃与背叛</span></a>
          </div>
          <div class="reco_list">
            <div class="video-page-card-small">
              <div class="pic"><img id="reco-spoiler-thumb" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"></div>
              <img class="avatar" id="reco-spoiler-avatar" width="24" height="24" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7">
              <a id="reco-spoiler-link" href="/video/BV999"><span class="title" id="reco-spoiler" title="【深度解析】为什么主角在结局会黑化背叛">【深度解析】为什么主角在结局会黑化背叛</span></a>
            </div>
            <div class="video-page-card-small">
              <div class="pic"><img id="reco-safe-thumb" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"></div>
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
        pw.expect(page.locator("#reco-spoiler-thumb")).to_have_attribute("data-sl-thumb-shield", "hidden")
        pw.expect(page.locator("#reco-spoiler-avatar")).not_to_have_attribute("data-sl-thumb-shield", "hidden")
        pw.expect(page.locator("#reco-safe")).not_to_have_attribute("data-sl-shield", "hidden")
        pw.expect(page.locator("#reco-safe-thumb")).not_to_have_attribute("data-sl-thumb-shield", "hidden")

        assert page.evaluate("window.__mRichRoot.querySelector('#contents').getAttribute('data-sl-shield')") == "hidden"
        assert page.evaluate("window.__rRichRoot.querySelector('#contents').getAttribute('data-sl-shield')") == "hidden"

        # 2. 验证隐藏态推荐标题点击只显影而不跳转（标题与封面缩略图同步切换显影/隐藏）
        page.click("#reco-spoiler")
        pw.expect(page.locator("#reco-spoiler")).to_have_attribute("data-sl-shield", "revealed")
        pw.expect(page.locator("#reco-spoiler-thumb")).to_have_attribute("data-sl-thumb-shield", "revealed")
        assert page.url.endswith("/video/BV888")

        # 通过 #reco-spoiler 自己的 data-sl-mask-id 精确定位其遮罩按钮切换回 hidden
        reco_mask_id = page.locator("#reco-spoiler").get_attribute("data-sl-mask-id")
        page.click(f'.sl-mask-pill[data-sl-mask-for="{reco_mask_id}"]')
        pw.expect(page.locator("#reco-spoiler")).to_have_attribute("data-sl-shield", "hidden")
        pw.expect(page.locator("#reco-spoiler-thumb")).to_have_attribute("data-sl-thumb-shield", "hidden")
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

        # 4.5 验证未解锁选集标题及封面缩略图同步遮罩（当前第2集：第1/2集放行，第3集隐藏）、自定义屏蔽词与快捷键
        pw.expect(page.locator("#ep-title-1")).not_to_have_attribute("data-sl-shield", "hidden")
        pw.expect(page.locator("#ep-thumb-1")).not_to_have_attribute("data-sl-thumb-shield", "hidden")
        pw.expect(page.locator("#ep-title-2")).not_to_have_attribute("data-sl-shield", "hidden")
        pw.expect(page.locator("#ep-title-3")).to_have_attribute("data-sl-shield", "hidden")
        pw.expect(page.locator("#ep-thumb-3")).to_have_attribute("data-sl-thumb-shield", "hidden")

        # 隐藏态下点击选集只显影而不跳页，封面同步显影
        page.click("#ep-title-3")
        pw.expect(page.locator("#ep-title-3")).to_have_attribute("data-sl-shield", "revealed")
        pw.expect(page.locator("#ep-thumb-3")).to_have_attribute("data-sl-thumb-shield", "revealed")
        assert page.url.endswith("/video/BV888")

        # Alt+Shift+S 快捷键打开护盾抽屉，添加自定义屏蔽词拦截此前放行的 #light-safe
        page.keyboard.press("Alt+Shift+S")
        pw.expect(page.locator("#sl-drawer")).to_be_visible()
        page.click("#sl-keywords-box summary")
        page.fill("#sl-kw-input", "BGM 好听")
        page.click("#sl-kw-add")
        pw.expect(page.locator("#light-safe")).to_have_attribute("data-sl-shield", "hidden")

        # Alt+Shift+M 一键临时显影与重新隐藏
        page.keyboard.press("Alt+Shift+S")
        pw.expect(page.locator("#sl-drawer")).to_be_hidden()
        page.keyboard.press("Alt+Shift+M")
        pw.expect(page.locator("#light-safe")).to_have_attribute("data-sl-shield", "revealed")
        page.keyboard.press("Alt+Shift+M")
        pw.expect(page.locator("#light-safe")).to_have_attribute("data-sl-shield", "hidden")

        # 5. 验证将本剧全部看完后自动解除所有评论与推荐及选集遮罩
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
        pw.expect(page.locator("#reco-spoiler-thumb")).not_to_have_attribute("data-sl-thumb-shield", "hidden")
        pw.expect(page.locator("#ep-title-3")).not_to_have_attribute("data-sl-shield", "hidden")
        pw.expect(page.locator("#ep-thumb-3")).not_to_have_attribute("data-sl-thumb-shield", "hidden")
        assert page.evaluate("window.__mRichRoot.querySelector('#contents').getAttribute('data-sl-shield')") is None
        assert not errors


def test_custom_keyword_also_filters_seg_so_danmaku(tmp_path):
    """验证自定义屏蔽词同时生效于 B 站 seg.so Protobuf 弹幕流。"""
    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
    codec_path = (extension / "protobuf_codec.js").as_posix()
    raw_seg = subprocess.check_output(
        [
            "node", "-e",
            f"const c = require({json.dumps(codec_path)});"
            "const b = c.buildTestSegReply(["
            "{id:1, progressMs:2000, content:'作画好稳呀'},"
            "{id:2, progressMs:4000, content:'偷偷说一句大反派其实是路人甲'}"
            "]);"
            "process.stdout.write(Buffer.from(b).toString('base64'));",
        ],
        cwd=PROJECT_ROOT,
        text=True,
    )
    import base64
    seg_bytes = base64.b64decode(raw_seg)

    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(7500)
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        worker.evaluate("""async () => {
          await chrome.storage.local.set({
            customKeywords: { global: ['路人甲'], works: {} },
          });
        }""")
        page = ctx.new_page()

        def handle(route):
            url = route.request.url
            if "/x/v2/dm/web/seg.so" in url:
                route.fulfill(body=seg_bytes, content_type="application/octet-stream")
            elif "/video/" in url:
                route.fulfill(body="<title>自定义词验证番 第1集_哔哩哔哩</title><body><video></video></body>", content_type="text/html; charset=utf-8")
            else:
                route.abort()

        page.route("https://**/*", handle)
        page.goto("https://www.bilibili.com/video/BV777")
        page.wait_for_function("""async () => {
          const r = await fetch('https://api.bilibili.com/x/v2/dm/web/seg.so?type=1&oid=1&segment_index=1');
          window.__segBuf = await r.arrayBuffer();
          return true;
        }""")
        buf_b64 = page.evaluate("""() => {
          const u = new Uint8Array(window.__segBuf);
          let s = '';
          for (let i = 0; i < u.length; i++) s += String.fromCharCode(u[i]);
          return btoa(s);
        }""")
        decoded_texts = subprocess.check_output(
            [
                "node", "-e",
                f"const c = require({json.dumps(codec_path)});"
                f"const buf = Buffer.from({json.dumps(buf_b64)}, 'base64');"
                "const d = c.decodeSegReply(new Uint8Array(buf).buffer);"
                "console.log(JSON.stringify(d.elems.map(e => e.content)));",
            ],
            cwd=PROJECT_ROOT,
            text=True,
        ).strip()
        items = json.loads(decoded_texts)
        assert items == ["作画好稳呀"]

        # 核对本集剧透拦截热力时间轴显示与峰值统计，并点击热力柱交互定位
        page.click("#sl-fab")
        pw.expect(page.locator("#sl-heatmap")).to_be_visible()
        pw.expect(page.locator("#sl-hm-title")).to_contain_text("1 条")
        pw.expect(page.locator("#sl-hm-peak")).to_contain_text("峰值 00:00 (1 条)")
        page.locator("#sl-hm-bars button.sl-hm-bar").first.click()
        pw.expect(page.locator("#sl-hm-detail")).to_be_visible()
        pw.expect(page.locator("#sl-hm-detail")).to_contain_text("拦截 1 条剧透")


def test_page_shield_lru_cache_and_guard_dedup():
    script = r"""
    const assert = require('node:assert/strict');
    const P = require('./extension/page_shield');

    const cache = P.createLruCache(3);
    cache.set('k1', true);
    cache.set('k2', false);
    cache.set('k3', true);
    assert.equal(cache.size, 3);
    // 访问 k1 刷新热序，插入 k4 时应淘汰最久未访问的 k2
    assert.equal(cache.get('k1'), true);
    cache.set('k4', false);
    assert.equal(cache.size, 3);
    assert.equal(cache.has('k2'), false);
    assert.equal(cache.has('k1'), true);
    assert.equal(cache.has('k3'), true);
    assert.equal(cache.get('k4'), false);
    cache.clear();
    assert.equal(cache.size, 0);
    """
    subprocess.run(["node", "-e", script], cwd=PROJECT_ROOT, check=True)


def test_page_shield_large_dom_and_shadow_root_gc(tmp_path):
    """验证 2500+ 节点大规模页面增量扫描、后置 attachShadow、卸载清理与链接守卫不重复绑定。"""
    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(7500)
        errors = []
        ctx.on("page", lambda p: p.on("pageerror", lambda err: errors.append(str(err))))

        html = """<!doctype html><meta charset="utf-8">
        <title>压测番 第1集_哔哩哔哩</title>
        <body>
          <div id="bilibili-player"><div class="bpx-player-video-wrap"><video></video></div></div>
          <div id="noise-container"></div>
          <div id="shadow-mount"></div>
          <div class="reco_list">
            <a id="reco-link" href="/video/BV555">
              <span class="title" id="reco-title" title="后面第10集真凶死了太惨了">后面第10集真凶死了太惨了</span>
            </a>
          </div>
          <div class="comment-list"></div>
          <script>
            const noise = document.getElementById('noise-container');
            const frag = document.createDocumentFragment();
            for (let i = 0; i < 2500; i++) {
              const span = document.createElement('span');
              span.textContent = 'n' + i;
              frag.appendChild(span);
            }
            noise.appendChild(frag);

            const mount = document.getElementById('shadow-mount');
            const comments = document.createElement('bili-comments');
            const cRoot = comments.attachShadow({mode: 'open'});
            const renderer = document.createElement('bili-comment-renderer');
            const rRoot = renderer.attachShadow({mode: 'open'});
            const rich = document.createElement('bili-rich-text');
            // 故意先插入 DOM 再后置 attachShadow，检验潜在自定义宿主巡检
            rRoot.appendChild(rich);
            cRoot.appendChild(renderer);
            mount.appendChild(comments);
            setTimeout(() => {
              const richRoot = rich.attachShadow({mode: 'open'});
              richRoot.innerHTML = '<div id="contents">剧透一下：第12集黑幕是会长</div>';
              window.__richRoot = richRoot;
            }, 30);
          </script>
        </body>"""

        page = ctx.new_page()
        page.route("https://www.bilibili.com/video/**", lambda route: route.fulfill(
            body=html, content_type="text/html; charset=utf-8"))
        page.goto("https://www.bilibili.com/video/BV666")

        pw.expect(page.locator("#reco-title")).to_have_attribute("data-sl-shield", "hidden")
        page.wait_for_function("() => window.__richRoot && window.__richRoot.querySelector('#contents')?.getAttribute('data-sl-shield') === 'hidden'")

        # 推荐卡片应只有 1 枚药丸，且点击显影后再手动隐藏后再次点击仍不误跳转
        assert page.locator("#reco-link").get_attribute("data-sl-link-guarded") == "1"
        assert page.locator(".reco_list .sl-mask-pill").count() == 1
        page.click("#reco-title")
        pw.expect(page.locator("#reco-title")).to_have_attribute("data-sl-shield", "revealed")
        assert page.url.endswith("/video/BV666")
        page.locator(".reco_list .sl-mask-pill").click()
        pw.expect(page.locator("#reco-title")).to_have_attribute("data-sl-shield", "hidden")
        page.click("#reco-title")
        pw.expect(page.locator("#reco-title")).to_have_attribute("data-sl-shield", "revealed")
        assert page.url.endswith("/video/BV666")

        # 卸载 bili-comments 宿主并插入一条普通评论触发重扫，页面已遮罩计数应只剩推荐卡片的 1 条
        page.evaluate("""() => {
          document.getElementById('shadow-mount').innerHTML = '';
          const div = document.createElement('div');
          div.className = 'reply-item';
          div.innerHTML = '<span class="reply-content" id="new-safe">这一幕作画真不错</span>';
          document.querySelector('.comment-list').appendChild(div);
        }""")
        pw.expect(page.locator("#sl-page-shield")).to_contain_text("页面已遮罩 1 条剧透内容")
        assert not errors


def test_wbi_seg_so_endpoint_is_also_intercepted(tmp_path):
    """验证 B 站新版 /x/v2/dm/wbi/web/seg.so 弹幕分片路径同样被零闪烁过滤。"""
    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
    codec_path = (extension / "protobuf_codec.js").as_posix()
    raw_seg = subprocess.check_output(
        [
            "node", "-e",
            f"const c = require({json.dumps(codec_path)});"
            "const b = c.buildTestSegReply(["
            "{id:1, progressMs:1500, content:'画风真好呀'},"
            "{id:2, progressMs:3500, content:'后面第10集主角会死太刀了'}"
            "]);"
            "process.stdout.write(Buffer.from(b).toString('base64'));",
        ],
        cwd=PROJECT_ROOT,
        text=True,
    )
    import base64
    seg_bytes = base64.b64decode(raw_seg)

    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(7500)
        page = ctx.new_page()

        def handle(route):
            url = route.request.url
            if "/x/v2/dm/wbi/web/seg.so" in url:
                route.fulfill(body=seg_bytes, content_type="application/octet-stream")
            elif "/video/" in url:
                route.fulfill(body="<title>WBI测试番 第1集_哔哩哔哩</title><body><video></video></body>", content_type="text/html; charset=utf-8")
            else:
                route.abort()

        page.route("https://**/*", handle)
        page.goto("https://www.bilibili.com/video/BV321")
        page.wait_for_function("""async () => {
          const r = await fetch('https://api.bilibili.com/x/v2/dm/wbi/web/seg.so?type=1&oid=1&segment_index=1');
          window.__wbiBuf = await r.arrayBuffer();
          return true;
        }""")
        buf_b64 = page.evaluate("""() => {
          const u = new Uint8Array(window.__wbiBuf);
          let s = '';
          for (let i = 0; i < u.length; i++) s += String.fromCharCode(u[i]);
          return btoa(s);
        }""")
        decoded_texts = subprocess.check_output(
            [
                "node", "-e",
                f"const c = require({json.dumps(codec_path)});"
                f"const buf = Buffer.from({json.dumps(buf_b64)}, 'base64');"
                "const d = c.decodeSegReply(new Uint8Array(buf).buffer);"
                "console.log(JSON.stringify(d.elems.map(e => e.content)));",
            ],
            cwd=PROJECT_ROOT,
            text=True,
        ).strip()
        assert json.loads(decoded_texts) == ["画风真好呀"]


def test_page_shield_nested_reco_dedup_modern_ep_guard_and_retry(tmp_path):
    """验证推荐嵌套标题去重、新版选集容器守卫与表情图免误遮、以及异步失败不污染缓存。"""
    pw = pytest.importorskip("playwright.sync_api")
    extension = PROJECT_ROOT / "extension"
    with pw.sync_playwright() as driver, driver.chromium.launch_persistent_context(
        str(tmp_path / "profile"), channel="chromium", headless=True,
        args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"],
    ) as ctx:
        ctx.set_default_timeout(7500)
        errors = []
        ctx.on("page", lambda p: p.on("pageerror", lambda err: errors.append(str(err))))

        html = """<!doctype html><meta charset="utf-8">
        <title>去重测试番 第02集_哔哩哔哩</title>
        <body>
          <div id="bilibili-player"><div class="bpx-player-video-wrap"><video></video></div></div>
          <div id="reco_list">
            <div class="video-page-card-small">
              <div class="pic"><img id="nested-thumb" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"></div>
              <img class="emote" id="nested-emote" width="48" height="48" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7">
              <div class="info">
                <a id="nested-link" href="/video/BV777" title="后面主角在结局黑化背叛">
                  <span class="title" id="nested-title" title="后面主角在结局黑化背叛">后面主角在结局黑化背叛</span>
                </a>
              </div>
            </div>
          </div>
          <div class="ep-modern-list">
            <div class="numberListItem_wrap__abc" id="modern-ep-3">
              <img class="ep-cover" id="modern-ep-thumb-3" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7">
              <a href="/bangumi/play/ep303"><span class="title_txt__xyz" id="modern-ep-title-3">第03集 幕后黑手曝光</span></a>
            </div>
          </div>
          <script>
            document.getElementById('modern-ep-3').addEventListener('click', () => {
              window.__modernEpClicked = true;
            });
          </script>
        </body>"""

        page = ctx.new_page()
        page.route("https://www.bilibili.com/video/**", lambda route: route.fulfill(
            body=html, content_type="text/html; charset=utf-8"))
        page.goto("https://www.bilibili.com/video/BV909")

        # 1. 嵌套 a[title] > .title 只生成 1 枚遮罩药丸，不重复遮罩；表情图不被误遮
        pw.expect(page.locator("#nested-title")).to_have_attribute("data-sl-shield", "hidden")
        assert page.locator("#nested-link").get_attribute("data-sl-shield") is None
        assert page.locator("#reco_list .sl-mask-pill").count() == 1
        pw.expect(page.locator("#nested-thumb")).to_have_attribute("data-sl-thumb-shield", "hidden")
        pw.expect(page.locator("#nested-emote")).not_to_have_attribute("data-sl-thumb-shield", "hidden")

        # 2. 新版 numberListItem 前导零未解锁选集标题与封面同步隐藏，且点击只显影不触发导航
        pw.expect(page.locator("#modern-ep-title-3")).to_have_attribute("data-sl-shield", "hidden")
        pw.expect(page.locator("#modern-ep-thumb-3")).to_have_attribute("data-sl-thumb-shield", "hidden")
        page.click("#modern-ep-title-3")
        pw.expect(page.locator("#modern-ep-title-3")).to_have_attribute("data-sl-shield", "revealed")
        pw.expect(page.locator("#modern-ep-thumb-3")).to_have_attribute("data-sl-thumb-shield", "revealed")
        assert page.url.endswith("/video/BV909")

        # 3. 药丸无障碍状态随显影/隐藏切换
        pill = page.locator("#reco_list .sl-mask-pill")
        pw.expect(pill).to_have_attribute("aria-pressed", "false")
        pill.click()
        pw.expect(pill).to_have_attribute("aria-pressed", "true")
        pw.expect(page.locator("#nested-title")).to_have_attribute("data-sl-shield", "revealed")
        assert not errors

    # 4. Node 单测：filterChunks 短暂失败时不将未决内容永久缓存为安全，下次扫描可重试命中
    node_script = r"""
    const assert = require('node:assert/strict');
    const P = require('./extension/page_shield');

    const attrs = new Map();
    const styleMap = new Map();
    const el = {
      isConnected: true,
      textContent: '这一段内容需要后端复核',
      style: {
        set filter(v) { styleMap.set('filter', v); },
        set opacity(v) { styleMap.set('opacity', v); },
        set userSelect(v) { styleMap.set('user-select', v); },
        removeProperty(k) { styleMap.delete(k); },
      },
      getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
      setAttribute(k, v) { attrs.set(k, String(v)); },
      removeAttribute(k) { attrs.delete(k); },
      getRootNode() { return rootDoc; },
      closest() { return null; },
      parentNode: { insertBefore() {} },
    };
    const pillAttrs = new Map();
    const pill = {
      type: 'button',
      className: 'sl-mask-pill',
      textContent: '',
      setAttribute(k, v) { pillAttrs.set(k, String(v)); },
      getAttribute(k) { return pillAttrs.has(k) ? pillAttrs.get(k) : null; },
      addEventListener() {},
      remove() {},
    };
    const rootDoc = {
      documentElement: null,
      querySelectorAll(sel) {
        if (sel.includes('.reply-content')) return [el];
        return [];
      },
      querySelector(sel) {
        if (sel.includes('sl-mask-pill')) return pillAttrs.size ? pill : null;
        return null;
      },
      createElement() { return pill; },
    };
    global.document = rootDoc;
    global.MutationObserver = class { observe() {} disconnect() {} };
    global.ShadowRoot = class {};
    global.HTMLElement = class {};

    let call = 0;
    const ctrl = P.createController({
      engine: { filterBatchStandalone: () => ({ decisions: [] }) },
      getPacks: () => ({}),
      getContext: () => ({
        pack_id: 'generic', episode: 0, playing: 1, manualEpisode: null,
        config: { enabled: true, riskMode: 'protect', shieldComments: true, shieldRecommendations: true, shieldEpisodeTitles: true },
        customKeywords: [],
      }),
      filterChunks: async ({ items }) => {
        call++;
        if (call === 1) return { ok: false };
        return { ok: true, data: { decisions: items.map(it => ({ id: it.id, blocked: true })) } };
      },
      onCountChange: () => {},
    });

    (async () => {
      await ctrl.scanNow();
      assert.equal(el.getAttribute('data-sl-shield'), null);
      assert.equal(ctrl.getDiagnostics().cacheSize, 0);
      await ctrl.scanNow();
      assert.equal(el.getAttribute('data-sl-shield'), 'hidden');
      assert.equal(ctrl.getDiagnostics().cacheSize, 1);
      // 模拟异步期间节点卸载，不应再将其重新遮罩
      el.isConnected = false;
      ctrl.clearMasks();
      await ctrl.scanNow();
      assert.equal(ctrl.getMaskedCount(), 0);
    })().catch(err => { console.error(err); process.exit(1); });
    """
    subprocess.run(["node", "-e", node_script], cwd=PROJECT_ROOT, check=True)


def test_page_shield_rejects_non_boolean_backend_verdict():
    """验证后端返回 blocked 为 null/undefined 或非字符串 id 时不强转为 false 且不污染缓存。"""
    node_script = r"""
    const assert = require('node:assert/strict');
    const P = require('./extension/page_shield');

    const attrs = new Map();
    const styleMap = new Map();
    const el = {
      isConnected: true,
      textContent: '这条评论需要严格布尔判定',
      style: {
        set filter(v) { styleMap.set('filter', v); },
        set opacity(v) { styleMap.set('opacity', v); },
        set userSelect(v) { styleMap.set('user-select', v); },
        removeProperty(k) { styleMap.delete(k); },
      },
      getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
      setAttribute(k, v) { attrs.set(k, String(v)); },
      removeAttribute(k) { attrs.delete(k); },
      getRootNode() { return rootDoc; },
      closest() { return null; },
      parentNode: { insertBefore() {} },
    };
    const pillAttrs = new Map();
    const pill = {
      type: 'button',
      className: 'sl-mask-pill',
      textContent: '',
      setAttribute(k, v) { pillAttrs.set(k, String(v)); },
      getAttribute(k) { return pillAttrs.has(k) ? pillAttrs.get(k) : null; },
      addEventListener() {},
      remove() {},
    };
    const rootDoc = {
      documentElement: null,
      querySelectorAll(sel) {
        if (sel.includes('.reply-content')) return [el];
        return [];
      },
      querySelector(sel) {
        if (sel.includes('sl-mask-pill')) return pillAttrs.size ? pill : null;
        return null;
      },
      createElement() { return pill; },
    };
    global.document = rootDoc;
    global.MutationObserver = class { observe() {} disconnect() {} };
    global.ShadowRoot = class {};
    global.HTMLElement = class {};

    let call = 0;
    const ctrl = P.createController({
      engine: { filterBatchStandalone: () => ({ decisions: [] }) },
      getPacks: () => ({}),
      getContext: () => ({
        pack_id: 'generic', episode: 0, playing: 1, manualEpisode: null,
        config: { enabled: true, riskMode: 'protect', shieldComments: true, shieldRecommendations: true, shieldEpisodeTitles: true },
        customKeywords: [],
      }),
      filterChunks: async ({ items }) => {
        call++;
        if (call === 1) {
          return {
            ok: true,
            data: {
              decisions: items.flatMap(it => [
                { id: it.id, blocked: null },
                { id: 123, blocked: false },
              ]),
            },
          };
        }
        return { ok: true, data: { decisions: items.map(it => ({ id: it.id, blocked: undefined })) } };
      },
      onCountChange: () => {},
    });

    (async () => {
      await ctrl.scanNow();
      assert.equal(el.getAttribute('data-sl-shield'), null);
      assert.equal(ctrl.getDiagnostics().cacheSize, 0);
      await ctrl.scanNow();
      assert.equal(el.getAttribute('data-sl-shield'), null);
      assert.equal(ctrl.getDiagnostics().cacheSize, 0);
    })().catch(err => { console.error(err); process.exit(1); });
    """
    subprocess.run(["node", "-e", node_script], cwd=PROJECT_ROOT, check=True)
