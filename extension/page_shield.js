// Bilibili comments, nested replies and recommendation title spoiler shield (supports Shadow DOM).
(function (root) {
  "use strict";

  const VALID_SENTENCE_SPLIT = /[。！？!?；;\n]+/u;
  const CLAUSE_SPLIT = /[，,、\s]+/u;
  const MAX_CHUNKS = 8;

  function normalizeText(raw) {
    return String(raw || "")
      .normalize("NFKC")
      .replace(/[\u200b-\u200f\ufeff]/gu, "")
      .replace(/\s+/gu, " ")
      .trim();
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
    if (!ctx || ctx.manualEpisode !== null && ctx.manualEpisode !== undefined) return false;
    const shelf = root.WatchShelf || (typeof require === "function" ? require("./shelf") : null);
    if (!ctx.follow || !shelf?.stats) return false;
    return shelf.stats(ctx.follow).finished === true;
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
  ].join(", ");

  const SHADOW_STYLE_CSS = `
    [data-sl-shield="hidden"] {
      filter: blur(7px) !important;
      opacity: 0.45 !important;
      user-select: none !important;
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
    const decisionCache = new Map();
    const observedRoots = new WeakSet();
    const maskedElements = new Set();
    let timer = null;
    let scanning = false;
    let rescanNeeded = false;
    let idSeq = 0;

    function injectShadowStyle(shadowRoot) {
      if (!shadowRoot || shadowRoot.querySelector("[data-sl-page-style]")) return;
      const style = document.createElement("style");
      style.setAttribute("data-sl-page-style", "1");
      style.textContent = SHADOW_STYLE_CSS;
      shadowRoot.appendChild(style);
    }

    function observeRoot(nodeRoot) {
      if (!nodeRoot || observedRoots.has(nodeRoot)) return;
      observedRoots.add(nodeRoot);
      if (nodeRoot instanceof ShadowRoot) injectShadowStyle(nodeRoot);
      const observer = new MutationObserver(mutations => {
        for (const m of mutations) {
          if (m.type === "attributes" && m.attributeName?.startsWith("data-sl-")) continue;
          const added = [...m.addedNodes];
          if (added.length && added.every(n => n instanceof HTMLElement &&
              (n.classList?.contains("sl-mask-pill") || n.hasAttribute?.("data-sl-page-style")))) {
            continue;
          }
          schedule();
          return;
        }
      });
      observer.observe(nodeRoot, {
        childList: true,
        subtree: true,
        characterData: true,
        attributes: true,
        attributeFilter: ["title"],
      });
    }

    function walkRoots(nodeRoot, results = []) {
      results.push(nodeRoot);
      const all = nodeRoot.querySelectorAll ? nodeRoot.querySelectorAll("*") : [];
      for (const el of all) {
        if (el.shadowRoot) {
          observeRoot(el.shadowRoot);
          walkRoots(el.shadowRoot, results);
        }
      }
      return results;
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

    function collectTargets(enableComments, enableRecos) {
      const targets = [];
      const seenEl = new Set();
      const roots = walkRoots(document);

      for (const r of roots) {
        if (enableComments) {
          for (const el of r.querySelectorAll(LIGHT_COMMENT_SELECTORS)) {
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
          for (const el of r.querySelectorAll(RECO_SELECTORS)) {
            if (!seenEl.has(el)) {
              seenEl.add(el);
              const text = normalizeText(el.getAttribute("title") || el.textContent);
              targets.push({ el, kind: "recommendation", text });
            }
          }
        }
      }
      return targets.filter(t => t.text.length > 2);
    }

    function setRevealed(el, pill, revealed) {
      el.setAttribute("data-sl-shield", revealed ? "revealed" : "hidden");
      if (revealed) {
        el.style.removeProperty("filter");
        el.style.removeProperty("opacity");
        el.style.removeProperty("user-select");
        pill.setAttribute("data-revealed", "true");
        pill.textContent = "已显示 · 点击重新隐藏";
      } else {
        el.style.filter = "blur(7px)";
        el.style.opacity = "0.45";
        el.style.userSelect = "none";
        pill.setAttribute("data-revealed", "false");
        const kind = el.getAttribute("data-sl-kind");
        pill.textContent = kind === "recommendation"
          ? "🛡 疑似剧透标题 · 点击显影"
          : "🛡 疑似含后续剧情 · 点击查看";
      }
    }

    function ensureMask(el, kind) {
      const state = el.getAttribute("data-sl-shield");
      if (state === "hidden" || state === "revealed") {
        maskedElements.add(el);
        return;
      }
      const rootNode = el.getRootNode();
      if (rootNode instanceof ShadowRoot) injectShadowStyle(rootNode);
      const maskId = el.getAttribute("data-sl-mask-id") || ("m" + (++idSeq));
      el.setAttribute("data-sl-mask-id", maskId);
      el.setAttribute("data-sl-kind", kind);

      let pill = rootNode.querySelector?.(`.sl-mask-pill[data-sl-mask-for="${maskId}"]`) || null;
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

      if (kind === "recommendation" && !el.hasAttribute("data-sl-link-guarded")) {
        el.setAttribute("data-sl-link-guarded", "1");
        const anchor = el.closest?.("a") || (el.tagName === "A" ? el : null);
        if (anchor) {
          anchor.addEventListener("click", event => {
            if (el.getAttribute("data-sl-shield") !== "hidden") return;
            event.preventDefault();
            event.stopPropagation();
            const currentPill = rootNode.querySelector?.(`.sl-mask-pill[data-sl-mask-for="${maskId}"]`);
            if (currentPill) setRevealed(el, currentPill, true);
          }, true);
        }
      }
      setRevealed(el, pill, false);
      maskedElements.add(el);
    }

    function removeMask(el) {
      const maskId = el.getAttribute("data-sl-mask-id");
      const rootNode = el.getRootNode();
      if (maskId && rootNode?.querySelector) {
        rootNode.querySelector(`.sl-mask-pill[data-sl-mask-for="${maskId}"]`)?.remove();
      }
      el.removeAttribute("data-sl-shield");
      el.removeAttribute("data-sl-kind");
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

    function updateCount() {
      let count = 0;
      for (const el of maskedElements) {
        if (!el.isConnected) {
          maskedElements.delete(el);
          continue;
        }
        if (el.getAttribute("data-sl-shield")) count++;
      }
      onCountChange?.(count);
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
        if (!cfg.enabled || shouldAutoPause(ctx) || (!cfg.shieldComments && !cfg.shieldRecommendations)) {
          clearMasks();
          return;
        }
        if (!cfg.shieldComments) clearMasks("comment");
        if (!cfg.shieldRecommendations) clearMasks("recommendation");

        const targets = collectTargets(!!cfg.shieldComments, !!cfg.shieldRecommendations);
        const packs = getPacks();
        const riskMode = ctx.pack ? cfg.riskMode : ctx.pageRisk || ctx.follow?.policy || cfg.riskMode;
        const pageSig = [ctx.pack_id, ctx.episode, riskMode].join("|");

        const pendingTargets = [];
        const uniqueChunks = new Map();

        for (const item of targets) {
          const cacheKey = pageSig + "|" + item.kind + "|" + item.text;
          if (decisionCache.has(cacheKey)) {
            if (decisionCache.get(cacheKey)) ensureMask(item.el, item.kind);
            else removeMask(item.el);
            continue;
          }
          const chunks = splitSentences(item.text);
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
            ensureMask(item.el, item.kind);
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
              for (const d of resp.data.decisions) verdictMap.set(d.id, !!d.blocked);
            }
          }
          const latestCtx = getContext();
          const latestRisk = latestCtx.pack ? (latestCtx.config?.riskMode) : latestCtx.pageRisk || latestCtx.follow?.policy || latestCtx.config?.riskMode;
          const latestSig = [latestCtx.pack_id, latestCtx.episode, latestRisk].join("|");
          if (latestSig === pageSig && latestCtx.config?.enabled && !shouldAutoPause(latestCtx)) {
            for (const target of pendingTargets) {
              const blocked = target.chunks.some(chunk => verdictMap.get(uniqueChunks.get(chunk)) === true);
              decisionCache.set(target.cacheKey, blocked);
              if (blocked) ensureMask(target.el, target.kind);
              else removeMask(target.el);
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
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => {
        timer = null;
        scanNow().catch(() => {});
      }, 180);
    }

    function resetCache() {
      decisionCache.clear();
    }

    return { schedule, scanNow, clearMasks, resetCache };
  }

  const api = { normalizeText, splitSentences, shouldAutoPause, createController };
  root.PageShield = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
