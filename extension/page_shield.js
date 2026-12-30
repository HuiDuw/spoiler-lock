// Bilibili comments, nested replies and recommendation title spoiler shield (supports Shadow DOM).
(function (root) {
  "use strict";

  const VALID_SENTENCE_SPLIT = /[。！？!?；;\n]+/u;
  const CLAUSE_SPLIT = /[，,、\s]+/u;
  const MAX_CHUNKS = 8;
  const MAX_KEYWORDS_PER_LIST = 80;

  function normalizeText(raw) {
    return String(raw || "")
      .normalize("NFKC")
      .replace(/[\u00ad\u034f\u061c\u115f\u1160\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\u2800\u3164\ufe00-\ufe0f\ufeff]/gu, "")
      .replace(/\s+/gu, " ")
      .trim();
  }

  /**
   * 折叠汉字间 1~3 个拆字混淆分隔符及孤立 ASCII 字母拆字，保留小数与英文词边界。
   */
  function deobfuscateCjk(raw) {
    return normalizeText(raw)
      .replace(/(?<=[\u3400-\u9fff])[\s·•‧・._\-/|\\~*+—–♡♥❤⭐★☆#@]{1,3}(?=[\u3400-\u9fff])/gu, "")
      .replace(/(?<=[A-Za-z])(?:[·•‧・_*~|/+\\♡♥❤⭐★☆#@]{1,2}|\.(?=[A-Za-z]))(?=[A-Za-z0-9])/gu, "");
  }

  /**
   * 从选集/分P 文本中提取正整数集号（1..9999），无法识别返回 null。
   * 遇多个集号（如“第1集：回忆EP2”）取最大值以保守防剧透。
   */
  function extractEpisodeNumber(raw) {
    const clean = normalizeText(raw);
    if (!clean) return null;
    const nums = [];
    const globalPatterns = [
      /第\s*0*([1-9]\d{0,3})\s*[话話集]/gu,
      /\b(?:EP|E|P)\s*0*([1-9]\d{0,3})(?=\b|\s|[:：._\-|])/giu,
    ];
    for (const re of globalPatterns) {
      let m;
      while ((m = re.exec(clean)) !== null) {
        const num = Number(m[1]);
        if (Number.isInteger(num) && num >= 1 && num <= 9999) nums.push(num);
      }
    }
    const leadPatterns = [
      /^0*([1-9]\d{0,3})(?:\s+|[:：.\-、]+)\S/u,
      /^0*([1-9]\d{0,3})$/u,
    ];
    for (const re of leadPatterns) {
      const m = re.exec(clean);
      if (!m) continue;
      const num = Number(m[1]);
      if (Number.isInteger(num) && num >= 1 && num <= 9999) nums.push(num);
    }
    return nums.length ? Math.max(...nums) : null;
  }

  /**
   * 清洗自定义屏蔽词列表：NFKC + 去空白 + 过滤控制字符 + 忽略大小写去重，限制最多 80 条。
   */
  function normalizeKeywordList(list) {
    if (!Array.isArray(list)) return [];
    const out = [];
    const seen = new Set();
    for (const raw of list) {
      if (typeof raw !== "string") continue;
      const clean = normalizeText(raw).replace(/[\p{Cc}\p{Cf}]/gu, "");
      if (clean.length < 1 || clean.length > 40) continue;
      const key = clean.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(clean);
      if (out.length >= MAX_KEYWORDS_PER_LIST) break;
    }
    return out;
  }

  /**
   * 合并全局屏蔽词与当前作品专属屏蔽词。
   */
  function collectActiveKeywords(store, workKey, packId) {
    if (!store || typeof store !== "object") return [];
    const merged = [
      ...normalizeKeywordList(store.global),
      ...(workKey && store.works ? normalizeKeywordList(store.works[workKey]) : []),
      ...(packId && packId !== "generic" && store.works && ("pack:" + packId) !== workKey
        ? normalizeKeywordList(store.works["pack:" + packId])
        : []),
    ];
    return normalizeKeywordList(merged);
  }

  /**
   * 预编译自定义屏蔽词匹配器，单次扫描内复用正则与反混淆结果。
   */
  function compileKeywordMatchers(keywords) {
    if (!Array.isArray(keywords) || !keywords.length) return [];
    const compiled = [];
    for (const kw of keywords) {
      const needle = deobfuscateCjk(kw).toLowerCase();
      if (!needle) continue;
      if (/^[a-z0-9_]+$/.test(needle)) {
        compiled.push({ kw, needle, re: new RegExp(`(?<![a-z0-9_])${needle}(?![a-z0-9_])`) });
      } else {
        compiled.push({ kw, needle, re: null });
      }
    }
    return compiled;
  }

  function matchCompiledKeyword(text, compiled) {
    if (!compiled.length) return null;
    const clean = deobfuscateCjk(text).toLowerCase();
    if (!clean) return null;
    for (const entry of compiled) {
      if (entry.re ? entry.re.test(clean) : clean.includes(entry.needle)) return entry.kw;
    }
    return null;
  }

  /**
   * 使用自定义词表做同源反混淆匹配；纯 ASCII 词施加词边界隔离防止误杀英文单词，返回命中的屏蔽词或 null。
   */
  function matchCustomKeyword(text, keywords) {
    return matchCompiledKeyword(text, compileKeywordMatchers(keywords));
  }

  function splitSentences(raw) {
    const clean = normalizeText(raw);
    if (clean.length < 2) return [];
    const pieces = clean.split(VALID_SENTENCE_SPLIT).map(s => s.trim()).filter(s => s.length >= 2);
    if (clean.length <= 48 && pieces.length <= 1) return [clean];

    const parts = [];
    const seen = new Set();
    const push = segment => {
      const s = segment.trim();
      if (s.length < 2 || seen.has(s) || parts.length >= MAX_CHUNKS) return;
      seen.add(s);
      parts.push(s);
    };

    for (const s of pieces) {
      if (s.length <= 60) {
        push(s);
        continue;
      }
      let buf = "";
      for (const clause of s.split(CLAUSE_SPLIT)) {
        if (!clause) continue;
        if (!buf) {
          buf = clause;
        } else if (buf.length + clause.length + 1 <= 48) {
          buf += " " + clause;
        } else {
          push(buf);
          buf = clause;
        }
        if (parts.length >= MAX_CHUNKS) break;
      }
      if (buf) push(buf);
      if (parts.length >= MAX_CHUNKS) break;
    }
    return parts.length ? parts : [clean.slice(0, 60)];
  }

  function shouldAutoPause(ctx) {
    if (!ctx || ctx.gap || ctx.manualEpisode !== null && ctx.manualEpisode !== undefined) return false;
    const shelf = root.WatchShelf || (typeof require === "function" ? require("./shelf") : null);
    if (!ctx.follow || !shelf?.stats) return false;
    return shelf.stats(ctx.follow).finished === true;
  }

  // Zero is a confirmed locked boundary. Only an unknown episode falls back
  // to text classification instead of comparing the episode numbers.
  function episodeTitleBoundary(ctx) {
    if (ctx.manualEpisode != null) return ctx.manualEpisode;
    if (ctx.watchUnavailable) return 0;
    if (ctx.gap) return ctx.episode;
    return ctx.playing || null;
  }

  /**
   * 构造有界 LRU 缓存，避免长页面无限增长内存。
   */
  function createLruCache(maxSize = 2048) {
    const limit = Math.max(1, Number(maxSize) || 2048);
    const store = new Map();
    return {
      get size() {
        return store.size;
      },
      has(key) {
        return store.has(key);
      },
      get(key) {
        if (!store.has(key)) return undefined;
        const val = store.get(key);
        store.delete(key);
        store.set(key, val);
        return val;
      },
      set(key, value) {
        if (store.has(key)) store.delete(key);
        else if (store.size >= limit) {
          const oldest = store.keys().next().value;
          if (oldest !== undefined) store.delete(oldest);
        }
        store.set(key, value);
      },
      clear() {
        store.clear();
      },
    };
  }

  const LIGHT_COMMENT_SELECTORS = [
    ".reply-item .reply-content",
    ".sub-reply-item .sub-reply-content",
    ".root-reply-container .reply-content",
    ".sub-reply-container .sub-reply-content",
    ".comment-list .reply-content",
  ].join(", ");

  const RECO_SELECTORS = [
    ".video-page-card-small .title",
    ".reco_list .title",
    ".rec-list .title",
    ".recommend-list-v1 .title",
    ".recommend-video-card .title",
    ".bpx-player-ending-related-item-title",
    "#reco_list .info a[title]",
    "#recommend-list .title",
    ".video-card-common .title",
    ".video-page-operator-card-small .title",
  ].join(", ");

  const EPISODE_TITLE_SELECTORS = [
    ".ep-item .ep-title",
    "[class*='epList'] [class*='epTitle']",
    "[class*='numberListItem'] [class*='title']",
    ".video-pod__item .title-txt",
    ".pod-item .title",
    ".list-box .part",
    ".multi-page .part",
  ].join(", ");

  const DANMAKU_LIST_SELECTORS = [
    ".bpx-player-dm-list .dm-info-dm",
    ".danmaku-info-row .danmaku-info-dm",
  ].join(", ");

  const CARD_CONTAINER_SELECTORS = [
    ".video-page-card-small",
    ".video-page-operator-card-small",
    ".bpx-player-ending-related-item",
    ".bili-video-card",
    ".recommend-video-card",
    ".video-card-common",
    ".ep-item",
    "[class*='numberListItem']",
    ".video-pod__item",
    ".pod-item",
    ".list-box li",
    ".multi-page li",
  ].join(", ");

  const THUMB_SELECTORS = [
    ".pic img",
    ".pic-box img",
    ".b-img__inner img",
    ".cover img",
    ".ep-cover img",
    "picture img",
    "img",
  ].join(", ");

  const SHADOW_STYLE_CSS = `
    [data-sl-shield="hidden"] {
      filter: blur(7px) !important;
      opacity: 0.45 !important;
      user-select: none !important;
      transition: filter 0.15s ease, opacity 0.15s ease;
    }
    [data-sl-thumb-shield="hidden"] {
      filter: blur(12px) !important;
      opacity: 0.45 !important;
      transition: filter 0.15s ease, opacity 0.15s ease;
    }
    .sl-mask-pill {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      margin: 0 6px 4px 0;
      padding: 2px 8px;
      border-radius: 999px;
      border: 1px solid #395451;
      background: #112b29;
      color: #a2f2d2;
      font: 12px/1.5 system-ui, "Microsoft YaHei", sans-serif;
      cursor: pointer;
      vertical-align: middle;
    }
    .sl-mask-pill[data-revealed="true"] {
      background: #234541;
      color: #e6f4f1;
    }
  `;

  function createController({ engine, getPacks, getContext, filterChunks, onCountChange }) {
    const decisionCache = createLruCache(2048);
    const trackedShadowRoots = new Set();
    const potentialHosts = new Set();
    const rootObservers = new WeakMap();
    const maskedElements = new Set();
    let initialDiscovered = false;
    let timer = null;
    let scheduleSince = 0;
    let scanning = false;
    let rescanNeeded = false;
    let idSeq = 0;

    function isOwnOverlayNode(node) {
      return Boolean(node && node.nodeType === 1 &&
        (node.classList?.contains("sl-mask-pill") || node.hasAttribute?.("data-sl-page-style")));
    }

    function isInsideMaskPill(node) {
      if (!node) return false;
      const el = node.nodeType === 1 ? node : node.parentElement;
      return Boolean(el?.closest?.(".sl-mask-pill"));
    }

    function injectShadowStyle(shadowRoot) {
      if (!shadowRoot || shadowRoot.querySelector("[data-sl-page-style]")) return;
      const style = document.createElement("style");
      style.setAttribute("data-sl-page-style", "1");
      style.textContent = SHADOW_STYLE_CSS;
      shadowRoot.appendChild(style);
    }

    function registerShadowRoot(sr) {
      if (!sr) return false;
      const isNew = !trackedShadowRoots.has(sr);
      if (isNew) trackedShadowRoots.add(sr);
      observeRoot(sr);
      return isNew;
    }

    function discoverSubtree(node) {
      if (!node) return;
      if (node.nodeType === 1) {
        if (node.tagName?.includes("-")) potentialHosts.add(node);
        if (node.shadowRoot && registerShadowRoot(node.shadowRoot)) {
          discoverSubtree(node.shadowRoot);
        }
      }
      if (typeof document.createTreeWalker !== "function" || typeof NodeFilter === "undefined") return;
      const walker = document.createTreeWalker(node, NodeFilter.SHOW_ELEMENT);
      let el = walker.nextNode();
      while (el) {
        if (el.tagName?.includes("-")) potentialHosts.add(el);
        if (el.shadowRoot && registerShadowRoot(el.shadowRoot)) {
          discoverSubtree(el.shadowRoot);
        }
        el = walker.nextNode();
      }
    }

    function observeRoot(nodeRoot) {
      if (!nodeRoot || rootObservers.has(nodeRoot)) return;
      if (typeof ShadowRoot !== "undefined" && nodeRoot instanceof ShadowRoot) injectShadowStyle(nodeRoot);
      const observer = new MutationObserver(mutations => {
        let shouldSchedule = false;
        for (const m of mutations) {
          if (m.type === "attributes" && m.attributeName?.startsWith("data-sl-")) continue;
          if (isInsideMaskPill(m.target) || isOwnOverlayNode(m.target)) continue;
          if (m.type === "childList") {
            const added = [...m.addedNodes];
            const removed = [...m.removedNodes];
            if ((added.length || removed.length) &&
                added.every(isOwnOverlayNode) &&
                removed.every(isOwnOverlayNode)) {
              continue;
            }
            for (const n of added) {
              if (n.nodeType === 1) discoverSubtree(n);
            }
          }
          shouldSchedule = true;
        }
        if (shouldSchedule) schedule();
      });
      observer.observe(nodeRoot, {
        childList: true,
        subtree: true,
        characterData: true,
        attributes: true,
        attributeFilter: ["title"],
      });
      rootObservers.set(nodeRoot, observer);
    }

    function collectActiveRoots() {
      if (!initialDiscovered) {
        initialDiscovered = true;
        discoverSubtree(document.documentElement || document);
      }
      for (const host of potentialHosts) {
        if (!host.isConnected) {
          potentialHosts.delete(host);
          continue;
        }
        if (host.shadowRoot && !trackedShadowRoots.has(host.shadowRoot)) {
          registerShadowRoot(host.shadowRoot);
          discoverSubtree(host.shadowRoot);
        }
      }
      const active = [document];
      for (const sr of trackedShadowRoots) {
        if (!sr.host || !sr.host.isConnected) {
          rootObservers.get(sr)?.disconnect();
          rootObservers.delete(sr);
          trackedShadowRoots.delete(sr);
          continue;
        }
        active.push(sr);
      }
      return active;
    }

    function insideCommentHost(el) {
      let cur = el;
      while (cur) {
        if (cur instanceof HTMLElement) {
          const tag = cur.tagName;
          if (tag === "BILI-COMMENT-RENDERER" || tag === "BILI-COMMENT-REPLY-RENDERER" ||
              tag === "BILI-COMMENT-THREAD-RENDERER" || tag === "BILI-COMMENTS") {
            return true;
          }
        }
        cur = cur.parentNode || (cur instanceof ShadowRoot ? cur.host : null);
      }
      return false;
    }

    function collectTargets(enableComments, enableRecos, enableEpTitles) {
      const targets = [];
      const seenEl = new Set();
      const roots = collectActiveRoots();

      for (const r of roots) {
        if (enableComments) {
          for (const el of r.querySelectorAll(LIGHT_COMMENT_SELECTORS)) {
            if (!seenEl.has(el)) {
              seenEl.add(el);
              targets.push({ el, kind: "comment", text: normalizeText(el.textContent) });
            }
          }
          for (const el of r.querySelectorAll(DANMAKU_LIST_SELECTORS)) {
            if (!seenEl.has(el)) {
              seenEl.add(el);
              targets.push({ el, kind: "comment", text: normalizeText(el.textContent) });
            }
          }
          for (const rich of r.querySelectorAll("bili-rich-text")) {
            if (!insideCommentHost(rich)) continue;
            const inner = rich.shadowRoot?.querySelector("#contents") || rich.querySelector("#contents") || rich;
            if (inner && !seenEl.has(inner)) {
              seenEl.add(inner);
              targets.push({ el: inner, kind: "comment", text: normalizeText(inner.textContent) });
            }
          }
        }
        if (enableRecos) {
          const recoNodes = [...r.querySelectorAll(RECO_SELECTORS)];
          const recoSet = new Set(recoNodes);
          for (const el of recoNodes) {
            if (seenEl.has(el)) continue;
            // 若外层链接（如 a[title]）内部已包含更精确的 .title 节点，则跳过外层避免双药丸重复遮罩。
            if (el.querySelectorAll && [...el.querySelectorAll(".title")].some(child => child !== el && recoSet.has(child))) {
              continue;
            }
            seenEl.add(el);
            const text = normalizeText(el.getAttribute("title") || el.textContent);
            targets.push({ el, kind: "recommendation", text });
          }
        }
        if (enableEpTitles) {
          for (const el of r.querySelectorAll(EPISODE_TITLE_SELECTORS)) {
            if (!seenEl.has(el)) {
              seenEl.add(el);
              const text = normalizeText(el.getAttribute("title") || el.textContent);
              targets.push({ el, kind: "episode_title", text, epNum: extractEpisodeNumber(text) });
            }
          }
        }
      }
      return targets.filter(t => t.text.length > 2 || (t.kind === "episode_title" && t.epNum != null));
    }

    function findCardThumbnails(el, kind) {
      if (kind !== "recommendation" && kind !== "episode_title") return [];
      const card = el.closest?.(CARD_CONTAINER_SELECTORS);
      if (!card) return [];
      const out = [];
      const seen = new Set();
      for (const img of card.querySelectorAll(THUMB_SELECTORS)) {
        if (seen.has(img)) continue;
        seen.add(img);
        if (img.closest?.(".sl-mask-pill")) continue;
        const cls = String(img.className || "").toLowerCase();
        if (/(?:avatar|face|badge|icon|logo|emoji|emote)/.test(cls)) continue;
        const inCoverWrap = Boolean(
          img.closest?.(".pic, .pic-box, .b-img__inner, .cover, .ep-cover") ||
          /(?:cover|thumb|poster)/.test(cls)
        );
        // 非显式封面容器内的小尺寸图（如 UP 主角标/图标）跳过；封面占位 1x1 图保留防护以防止懒加载换图瞬间闪漏。
        if (!inCoverWrap && img.naturalWidth > 1 && img.naturalWidth < 40 && img.naturalHeight > 1 && img.naturalHeight < 28) continue;
        if (!inCoverWrap && (img.width > 1 && img.width < 36) && (img.height > 1 && img.height < 28)) continue;
        out.push(img);
      }
      return out;
    }

    function safeMaskId(raw) {
      return typeof raw === "string" && /^m\d+$/.test(raw) ? raw : "";
    }

    function queryMaskPill(rootNode, maskId) {
      const safe = safeMaskId(maskId);
      if (!safe || !rootNode?.querySelector) return null;
      return rootNode.querySelector(`.sl-mask-pill[data-sl-mask-for="${safe}"]`);
    }

    function syncThumbnails(el, maskId, kind, revealed) {
      const rootNode = el.getRootNode?.();
      const safe = safeMaskId(maskId);
      const thumbs = new Set(findCardThumbnails(el, kind));
      if (safe && rootNode?.querySelectorAll) {
        for (const existing of rootNode.querySelectorAll(`[data-sl-thumb-for="${safe}"]`)) {
          thumbs.add(existing);
        }
      }
      for (const img of thumbs) {
        if (revealed === null) {
          img.removeAttribute("data-sl-thumb-shield");
          img.removeAttribute("data-sl-thumb-for");
          img.style.removeProperty("filter");
          img.style.removeProperty("opacity");
          continue;
        }
        if (safe) img.setAttribute("data-sl-thumb-for", safe);
        if (revealed) {
          img.setAttribute("data-sl-thumb-shield", "revealed");
          img.style.removeProperty("filter");
          img.style.removeProperty("opacity");
        } else {
          img.setAttribute("data-sl-thumb-shield", "hidden");
          img.style.filter = "blur(12px)";
          img.style.opacity = "0.45";
        }
      }
    }

    function setRevealed(el, pill, revealed) {
      const maskId = el.getAttribute("data-sl-mask-id");
      const kind = el.getAttribute("data-sl-kind");
      el.setAttribute("data-sl-shield", revealed ? "revealed" : "hidden");
      syncThumbnails(el, maskId, kind, revealed);
      if (revealed) {
        el.style.removeProperty("filter");
        el.style.removeProperty("opacity");
        el.style.removeProperty("user-select");
        pill.setAttribute("data-revealed", "true");
        pill.setAttribute("aria-pressed", "true");
        pill.textContent = "已显示 · 点击重新隐藏";
      } else {
        el.style.filter = "blur(7px)";
        el.style.opacity = "0.45";
        el.style.userSelect = "none";
        pill.setAttribute("data-revealed", "false");
        pill.setAttribute("aria-pressed", "false");
        const epNum = el.getAttribute("data-sl-ep");
        pill.textContent = kind === "episode_title"
          ? (epNum ? `🛡 第 ${epNum} 集未解锁标题 · 点击显影` : "🛡 疑似剧透选集标题 · 点击显影")
          : kind === "recommendation"
            ? "🛡 疑似剧透标题 · 点击显影"
            : "🛡 疑似含后续剧情 · 点击查看";
      }
    }

    function ensureMask(el, kind, epNum = null) {
      const state = el.getAttribute("data-sl-shield");
      if (state === "hidden" || state === "revealed") {
        const prevKind = el.getAttribute("data-sl-kind");
        const prevEp = el.getAttribute("data-sl-ep");
        const nextEp = epNum != null ? String(epNum) : null;
        el.setAttribute("data-sl-kind", kind);
        if (nextEp != null) el.setAttribute("data-sl-ep", nextEp);
        else el.removeAttribute("data-sl-ep");
        if (state === "hidden") {
          const maskId = el.getAttribute("data-sl-mask-id");
          syncThumbnails(el, maskId, kind, false);
          if (prevKind !== kind || prevEp !== nextEp) {
            const rootNode = el.getRootNode?.();
            const pill = queryMaskPill(rootNode, maskId);
            if (pill) setRevealed(el, pill, false);
          }
        }
        maskedElements.add(el);
        return;
      }
      const rootNode = el.getRootNode();
      if (rootNode instanceof ShadowRoot) injectShadowStyle(rootNode);
      const maskId = safeMaskId(el.getAttribute("data-sl-mask-id")) || ("m" + (++idSeq));
      el.setAttribute("data-sl-mask-id", maskId);
      el.setAttribute("data-sl-kind", kind);
      if (epNum != null) el.setAttribute("data-sl-ep", String(epNum));
      else el.removeAttribute("data-sl-ep");

      let pill = queryMaskPill(rootNode, maskId);
      if (!pill) {
        pill = document.createElement("button");
        pill.type = "button";
        pill.className = "sl-mask-pill";
        pill.setAttribute("data-sl-mask-for", maskId);
        pill.addEventListener("click", event => {
          event.preventDefault();
          event.stopPropagation();
          const nowRevealed = el.getAttribute("data-sl-shield") === "revealed";
          setRevealed(el, pill, !nowRevealed);
        });
        el.parentNode?.insertBefore(pill, el);
      }

      if (kind === "recommendation" || kind === "episode_title") {
        const guardTarget = el.closest?.("a, .ep-item, [class*='numberListItem'], .video-pod__item, .pod-item, .list-box li, .multi-page li, .bpx-player-ending-related-item") ||
          (el.tagName === "A" ? el : null);
        if (guardTarget && !guardTarget.hasAttribute("data-sl-link-guarded")) {
          guardTarget.setAttribute("data-sl-link-guarded", "1");
          guardTarget.addEventListener("click", event => {
            if (isInsideMaskPill(event.target)) return;
            const hiddenEl = guardTarget.getAttribute("data-sl-shield") === "hidden"
              ? guardTarget
              : guardTarget.querySelector?.('[data-sl-shield="hidden"]');
            if (!hiddenEl) return;
            event.preventDefault();
            event.stopPropagation();
            const curMaskId = hiddenEl.getAttribute("data-sl-mask-id");
            const curRoot = hiddenEl.getRootNode?.() || rootNode;
            const currentPill = queryMaskPill(curRoot, curMaskId);
            if (currentPill) setRevealed(hiddenEl, currentPill, true);
          }, true);
        }
      }
      setRevealed(el, pill, false);
      maskedElements.add(el);
    }

    function removeMask(el) {
      const maskId = el.getAttribute("data-sl-mask-id");
      const kind = el.getAttribute("data-sl-kind");
      const rootNode = el.getRootNode();
      queryMaskPill(rootNode, maskId)?.remove();
      syncThumbnails(el, maskId, kind, null);
      el.removeAttribute("data-sl-shield");
      el.removeAttribute("data-sl-kind");
      el.removeAttribute("data-sl-ep");
      el.removeAttribute("data-sl-mask-id");
      el.style.removeProperty("filter");
      el.style.removeProperty("opacity");
      el.style.removeProperty("user-select");
      maskedElements.delete(el);
    }

    function clearMasks(kindFilter = null) {
      let changed = false;
      for (const el of [...maskedElements]) {
        if (kindFilter && el.getAttribute("data-sl-kind") !== kindFilter) continue;
        removeMask(el);
        changed = true;
      }
      if (changed) updateCount();
    }

    function activeCount() {
      let count = 0;
      for (const el of [...maskedElements]) {
        if (!el.isConnected) {
          maskedElements.delete(el);
          continue;
        }
        if (el.getAttribute("data-sl-shield")) count++;
      }
      return count;
    }

    function updateCount() {
      onCountChange?.(activeCount());
    }

    function toggleAllRevealed() {
      const active = [...maskedElements].filter(el => el.isConnected && el.getAttribute("data-sl-shield"));
      if (!active.length) return { count: 0, revealed: false };
      const shouldReveal = active.some(el => el.getAttribute("data-sl-shield") === "hidden");
      for (const el of active) {
        const maskId = el.getAttribute("data-sl-mask-id");
        const rootNode = el.getRootNode();
        const pill = queryMaskPill(rootNode, maskId);
        if (pill) setRevealed(el, pill, shouldReveal);
      }
      return { count: active.length, revealed: shouldReveal };
    }

    async function scanNow() {
      if (scanning) {
        rescanNeeded = true;
        return;
      }
      scanning = true;
      try {
        observeRoot(document.documentElement || document);
        const ctx = getContext();
        const cfg = ctx.config || {};
        const enableEpTitles = cfg.shieldEpisodeTitles !== false;
        if (!cfg.enabled || shouldAutoPause(ctx) || (!cfg.shieldComments && !cfg.shieldRecommendations && !enableEpTitles)) {
          clearMasks();
          return;
        }
        if (!cfg.shieldComments) clearMasks("comment");
        if (!cfg.shieldRecommendations) clearMasks("recommendation");
        if (!enableEpTitles) clearMasks("episode_title");

        const targets = collectTargets(!!cfg.shieldComments, !!cfg.shieldRecommendations, enableEpTitles);
        const packs = getPacks();
        const riskMode = ctx.pack ? cfg.riskMode : ctx.pageRisk || ctx.follow?.policy || cfg.riskMode;
        const activeKeywords = normalizeKeywordList(ctx.customKeywords || []);
        const compiledKeywords = compileKeywordMatchers(activeKeywords);
        const currentEp = episodeTitleBoundary(ctx);
        const pageSig = [ctx.pack_id, ctx.episode, currentEp, riskMode, activeKeywords.join("\u001f")].join("|");

        const pendingTargets = [];
        const uniqueChunks = new Map();

        for (const item of targets) {
          const cacheKey = pageSig + "|" + item.kind + "|" + (item.epNum ?? "") + "|" + item.text;
          if (item.kind === "episode_title" && item.epNum != null && currentEp !== null) {
            if (item.epNum > currentEp) {
              decisionCache.set(cacheKey, true);
              ensureMask(item.el, item.kind, item.epNum);
              continue;
            }
            // 已看过的选集（epNum <= currentEp）：仅在命中用户自定义屏蔽词时才遮罩，避免模型误拦日常词汇如“序章”。
            const hitKw = !!matchCompiledKeyword(item.text, compiledKeywords);
            decisionCache.set(cacheKey, hitKw);
            if (hitKw) ensureMask(item.el, item.kind, item.epNum);
            else removeMask(item.el);
            continue;
          }
          if (matchCompiledKeyword(item.text, compiledKeywords)) {
            decisionCache.set(cacheKey, true);
            ensureMask(item.el, item.kind, item.epNum);
            continue;
          }
          if (decisionCache.has(cacheKey)) {
            if (decisionCache.get(cacheKey)) ensureMask(item.el, item.kind, item.epNum);
            else removeMask(item.el);
            continue;
          }
          if (item.text.length <= 2) {
            decisionCache.set(cacheKey, false);
            removeMask(item.el);
            continue;
          }
          const chunks = splitSentences(deobfuscateCjk(item.text));
          if (!chunks.length) {
            decisionCache.set(cacheKey, false);
            continue;
          }
          const items = chunks.map((text, idx) => ({ id: `fast_${idx}`, text }));
          const fast = engine.filterBatchStandalone(
            ctx.pack_id, ctx.episode, items, packs, true, null, true, riskMode, false, false
          );
          if (fast.decisions.some(d => d.blocked)) {
            decisionCache.set(cacheKey, true);
            ensureMask(item.el, item.kind, item.epNum);
            continue;
          }
          const decided = new Set(fast.decisions.map(d => d.id));
          const restChunks = items.filter(c => !decided.has(c.id)).map(c => c.text);
          if (!restChunks.length) {
            decisionCache.set(cacheKey, false);
            continue;
          }
          for (const chunk of restChunks) {
            if (!uniqueChunks.has(chunk)) uniqueChunks.set(chunk, "c_" + uniqueChunks.size);
          }
          pendingTargets.push({ ...item, cacheKey, chunks: restChunks });
        }

        if (uniqueChunks.size && typeof filterChunks === "function") {
          const chunkItems = [...uniqueChunks.entries()].map(([text, id]) => ({ id, text }));
          const verdictMap = new Map();
          for (let i = 0; i < chunkItems.length; i += 64) {
            const batch = chunkItems.slice(i, i + 64);
            const resp = await filterChunks({
              pack_id: ctx.pack_id,
              episode: ctx.episode,
              position_ms: null,
              riskMode,
              items: batch,
            });
            if (resp?.ok && Array.isArray(resp.data?.decisions)) {
              for (const d of resp.data.decisions) {
                if (typeof d?.id === "string" && typeof d?.blocked === "boolean") {
                  verdictMap.set(d.id, d.blocked);
                }
              }
            }
          }
          const latestCtx = getContext();
          const latestRisk = latestCtx.pack ? (latestCtx.config?.riskMode) : latestCtx.pageRisk || latestCtx.follow?.policy || latestCtx.config?.riskMode;
          const latestEp = episodeTitleBoundary(latestCtx);
          const latestKws = normalizeKeywordList(latestCtx.customKeywords || []);
          const latestSig = [latestCtx.pack_id, latestCtx.episode, latestEp, latestRisk, latestKws.join("\u001f")].join("|");
          if (latestSig === pageSig && latestCtx.config?.enabled && !shouldAutoPause(latestCtx)) {
            const latestCfg = latestCtx.config;
            for (const target of pendingTargets) {
              const kindEnabled = target.kind === "comment"
                ? !!latestCfg.shieldComments
                : target.kind === "recommendation"
                  ? !!latestCfg.shieldRecommendations
                  : latestCfg.shieldEpisodeTitles !== false;
              const blocked = target.chunks.some(chunk => verdictMap.get(uniqueChunks.get(chunk)) === true);
              const allResolved = target.chunks.every(chunk => verdictMap.has(uniqueChunks.get(chunk)));
              // 仅在命中剧透或全部分片均拿到明确判定时才写入缓存，防止服务短暂异常把剧透永久放行。
              if (blocked || allResolved) decisionCache.set(target.cacheKey, blocked);
              if (!kindEnabled || !target.el.isConnected) continue;
              if (blocked) ensureMask(target.el, target.kind, target.epNum);
              else if (allResolved) removeMask(target.el);
            }
          }
        }
        updateCount();
      } finally {
        scanning = false;
        if (rescanNeeded) {
          rescanNeeded = false;
          schedule();
        }
      }
    }

    function schedule() {
      const now = Date.now();
      if (!scheduleSince) scheduleSince = now;
      const elapsed = now - scheduleSince;
      // 连续高频变更时限制最长等待 600ms，避免防抖饥饿导致剧透延迟遮罩。
      if (elapsed >= 600 && timer) return;
      if (timer) clearTimeout(timer);
      const delay = Math.max(0, Math.min(180, 600 - elapsed));
      timer = setTimeout(() => {
        timer = null;
        scheduleSince = 0;
        scanNow().catch(() => {});
      }, delay);
    }

    function resetCache(relock = false) {
      decisionCache.clear();
      if (relock) for (const el of maskedElements) {
        if (!el.isConnected || el.getAttribute("data-sl-shield") !== "revealed") continue;
        const pill = queryMaskPill(el.getRootNode(),el.getAttribute("data-sl-mask-id"));
        if (pill) setRevealed(el,pill,false);
      }
    }

    function getDiagnostics() {
      return {
        cacheSize: decisionCache.size,
        trackedShadowRoots: trackedShadowRoots.size,
        potentialHosts: potentialHosts.size,
        maskedCount: activeCount(),
      };
    }

    return {
      schedule,
      scanNow,
      clearMasks,
      resetCache,
      toggleAllRevealed,
      getMaskedCount: activeCount,
      getDiagnostics,
    };
  }

  const api = {
    normalizeText,
    deobfuscateCjk,
    splitSentences,
    extractEpisodeNumber,
    normalizeKeywordList,
    collectActiveKeywords,
    matchCustomKeyword,
    shouldAutoPause,
    episodeTitleBoundary,
    createLruCache,
    createController,
  };
  root.PageShield = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
