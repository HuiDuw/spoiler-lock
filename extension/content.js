/**
 * SpoilerLock 隔离世界（ISOLATED world）内容脚本：
 * 1. 自动感知 B 站当前番剧名称与集数进度；
 * 2. 桥接 MAIN world 弹幕过滤请求与 Background Service Worker；
 * 3. 注入右下角暗黑辉光管风伴看悬浮窗（支持防剧透提问与被拦弹幕审计）。
 */
(function () {
  const blockedLog = [];
  let manualEpisode = null;

  function detectEpisodeFromPage() {
    if (manualEpisode !== null) return manualEpisode;
    const title = document.title || "";
    const match = title.match(/第\s*(\d{1,3})\s*[话集]/);
    if (match) return Number(match[1]);
    const epItem = document.querySelector("[class*='ep-item'][class*='cursor'], [class*='numberListItem'][class*='select']");
    if (epItem) {
      const m2 = (epItem.textContent || "").match(/(\d{1,3})/);
      if (m2) return Number(m2[1]);
    }
    return 5;
  }

  function detectPackIdFromPage() {
    const title = (document.title || "").toLowerCase();
    if (title.includes("命运石之门") || title.includes("steins")) {
      return "steins_gate";
    }
    if (title.includes("魔法少女小圆") || title.includes("madoka")) {
      return "madoka_magica";
    }
    if (title.includes("从零开始") || title.includes("re:0") || title.includes("re:zero")) {
      return "re_zero";
    }
    return null;
  }

  function sendBg(message) {
    return new Promise((resolve) => {
      try {
        chrome.runtime.sendMessage(message, (res) => {
          resolve(res || { ok: false });
        });
      } catch (_err) {
        resolve({ ok: false });
      }
    });
  }

  // 监听 MAIN world 发来的 seg.so 过滤请求
  window.addEventListener("message", async (event) => {
    if (event.source !== window || !event.data) return;
    if (event.data.type !== "SPOILER_LOCK_FILTER_REQUEST") return;

    const { requestId, items } = event.data;
    const ep = detectEpisodeFromPage();
    const detectedPack = detectPackIdFromPage();

    const res = await sendBg({
      type: "FILTER_DANMAKU",
      payload: {
        pack_id: detectedPack,
        episode: ep,
        items,
      },
    });

    if (!res.ok || !res.data) {
      window.postMessage(
        { type: "SPOILER_LOCK_FILTER_RESULT", requestId, ok: false, blockedIds: [] },
        "*"
      );
      return;
    }

    const blockedIds = [];
    for (const dec of res.data.decisions || []) {
      if (dec.blocked) {
        blockedIds.push(dec.id);
        blockedLog.unshift({
          text: dec.text,
          reason: dec.reason,
          label: dec.label,
          stage: dec.stage,
          ep,
        });
      }
    }
    if (blockedLog.length > 80) blockedLog.length = 80;
    refreshDrawerBlockedList();

    window.postMessage(
      { type: "SPOILER_LOCK_FILTER_RESULT", requestId, ok: true, blockedIds },
      "*"
    );
  });

  // 注入右下角伴看悬浮球与抽屉 UI
  function mountOverlayUI() {
    if (document.getElementById("sl-overlay-root")) return;
    const root = document.createElement("div");
    root.id = "sl-overlay-root";
    root.innerHTML = `
      <style>
        #sl-fab {
          position: fixed; right: 20px; bottom: 24px; z-index: 99999;
          background: #140e07; color: #ff9b26; border: 1px solid #ff9b26;
          border-radius: 999px; padding: 8px 14px; font-size: 12px; font-weight: 700;
          cursor: pointer; box-shadow: 0 4px 20px rgba(0,0,0,0.5); font-family: monospace;
        }
        #sl-drawer {
          position: fixed; right: 20px; bottom: 70px; width: 340px; max-height: 460px;
          z-index: 99999; background: #11151f; color: #e6edf7;
          border: 1px solid #252f45; border-radius: 12px; padding: 14px;
          display: none; flex-direction: column; gap: 10px;
          box-shadow: 0 12px 36px rgba(0,0,0,0.65); font-size: 12px;
        }
        #sl-drawer.open { display: flex; }
        .sl-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
        #sl-ep-input { width: 58px; background: #090b10; color: #ff9b26; border: 1px solid #252f45; border-radius: 6px; padding: 4px; text-align: center; }
        #sl-q-input { flex: 1; background: #090b10; color: #e6edf7; border: 1px solid #252f45; border-radius: 6px; padding: 6px 8px; }
        #sl-q-btn { background: #ff9b26; color: #090b10; border: none; border-radius: 6px; padding: 6px 10px; font-weight: 700; cursor: pointer; }
        #sl-q-ans { background: #171d2b; border-radius: 8px; padding: 8px; max-height: 130px; overflow-y: auto; white-space: pre-wrap; color: #cbd5e1; }
        #sl-dm-log { max-height: 140px; overflow-y: auto; display: flex; flex-direction: column; gap: 6px; }
        .sl-dm-item { background: rgba(244,63,94,0.1); border: 1px solid rgba(244,63,94,0.35); border-radius: 6px; padding: 6px; }
      </style>
      <button id="sl-fab">🛡️ SpoilerLock · 0 拦</button>
      <div id="sl-drawer">
        <div class="sl-row">
          <strong style="color:#ff9b26;">SpoilerLock 伴看护盾</strong>
          <label>锁定集数 EP <input id="sl-ep-input" type="number" min="1" max="999" value="${detectEpisodeFromPage()}" /></label>
        </div>
        <div class="sl-row">
          <input id="sl-q-input" type="text" placeholder="输入防剧透问题（如：铃羽是谁？）" />
          <button id="sl-q-btn">提问</button>
        </div>
        <div id="sl-q-ans">进度已锁定，回答绝不泄露后续剧情。</div>
        <div style="color:#8b9bb4; font-weight:600;">已拦截剧透弹幕日志</div>
        <div id="sl-dm-log"><span style="color:#64748b;">暂未拦截到剧透弹幕</span></div>
      </div>
    `;
    document.body.appendChild(root);

    const fab = document.getElementById("sl-fab");
    const drawer = document.getElementById("sl-drawer");
    fab.addEventListener("click", () => drawer.classList.toggle("open"));

    document.getElementById("sl-ep-input").addEventListener("change", (e) => {
      const val = Number(e.target.value);
      if (val >= 1) manualEpisode = val;
    });

    document.getElementById("sl-q-btn").addEventListener("click", async () => {
      const q = document.getElementById("sl-q-input").value.trim();
      if (!q) return;
      const ansBox = document.getElementById("sl-q-ans");
      ansBox.textContent = "时间切片检索中...";
      const res = await sendBg({
        type: "ASK_QA",
        payload: {
          pack_id: detectPackIdFromPage(),
          episode: detectEpisodeFromPage(),
          query: q,
        },
      });
      if (res.ok && res.data) {
        ansBox.textContent = res.data.answer;
      } else {
        ansBox.textContent = "未能连接本地 SpoilerLock 服务（请先运行 spoiler-lock serve）。";
      }
    });
  }

  function refreshDrawerBlockedList() {
    const fab = document.getElementById("sl-fab");
    if (fab) {
      fab.textContent = `🛡️ SpoilerLock · ${blockedLog.length} 拦`;
    }
    const logEl = document.getElementById("sl-dm-log");
    if (!logEl || !blockedLog.length) return;
    logEl.innerHTML = blockedLog
      .slice(0, 20)
      .map(
        (item) =>
          `<div class="sl-dm-item"><div style="color:#fda4af;">[EP${item.ep}] ${item.text}</div><div style="color:#94a3b8;font-size:11px;">${item.stage || "L2"} · ${item.reason}</div></div>`
      )
      .join("");
  }

  if (document.body) {
    mountOverlayUI();
  } else {
    window.addEventListener("DOMContentLoaded", mountOverlayUI);
  }
})();
