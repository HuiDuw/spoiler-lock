// 纯离线无剧透剧情档案 & 动态角色关系图谱（支持 Node 单测与浏览器独立扩展页）。
(function (root) {
  "use strict";

  function isVisible(item, episode, positionMs = null) {
    if (!item || !Number.isInteger(item.revealed_at_ep)) return false;
    if (item.revealed_at_ep < episode) return true;
    if (item.revealed_at_ep > episode) return false;
    if (positionMs == null) return true;
    return item.revealed_at_ms != null && item.revealed_at_ms <= positionMs;
  }

  // Old Hub links included the highest episode without a time. Only a matching
  // player point or a deliberately confirmed end-of-episode can override local progress.
  function playerPoint(params, pack) {
    if (params.get("pack") !== pack.pack_id || !["pack","ep","ms","end"].every(k => params.getAll(k).length <= 1))
      return null;
    const episode = Number(params.get("ep"));
    if (!/^[1-9]\d*$/.test(params.get("ep")) || episode > pack.total_episodes) return null;
    if (params.has("end")) return params.get("end") === "1" && !params.has("ms") ? {episode,ms:null} : null;
    const ms = params.get("ms");
    return /^\d+$/.test(ms) && Number(ms) <= 604800000 ? {episode,ms:Number(ms)} : null;
  }

  function scopeLabel(snap) {
    return `EP${String(snap.episode || 1).padStart(2, "0")}` +
      (snap.position_ms == null ? "" : ` · ${snap.position_ms / 1000} 秒`);
  }

  /**
   * 构造严格锁定到 (episode, positionMs) 的无剧透图谱、事实与伏笔快照。
   */
  function buildDossierSnapshot(pack, episode, positionMs = null) {
    if (!pack || typeof pack !== "object") {
      return {
        pack_id: "",
        title: "",
        episode: 0,
        total_episodes: 0,
        nodes: [],
        edges: [],
        facts: [],
        foreshadowings: [],
      };
    }
    const safeEp = Math.max(1, Math.min(Number(episode) || 1, pack.total_episodes || 1));
    const unlocked = row => isVisible(row, safeEp, positionMs);

    const nodes = [];
    const nodeIds = new Set();
    for (const ent of pack.entities || []) {
      if (!unlocked(ent)) continue;
      nodeIds.add(ent.id);
      const aliases = (ent.aliases || []).filter(unlocked).map(a => a.alias);
      const profiles = (ent.profiles || [])
        .filter(unlocked)
        .sort((a, b) => a.revealed_at_ep - b.revealed_at_ep || (a.revealed_at_ms ?? Infinity) - (b.revealed_at_ms ?? Infinity));
      const latest = profiles[profiles.length - 1];
      nodes.push({
        id: ent.id,
        name: ent.name,
        role_type: ent.role_type || "character",
        revealed_at_ep: ent.revealed_at_ep,
        aliases,
        summary: latest ? latest.summary : "截至当前进度已登场，暂无更多公开档案。",
      });
    }

    const edges = [];
    for (const edge of pack.edges || []) {
      if (!nodeIds.has(edge.source) || !nodeIds.has(edge.target)) continue;
      if (!isVisible({ revealed_at_ep: edge.valid_from_ep, revealed_at_ms: edge.valid_from_ms }, safeEp, positionMs)) continue;
      if (edge.valid_to_ep != null && edge.valid_to_ep < safeEp) continue;
      edges.push({
        id: edge.id,
        source: edge.source,
        target: edge.target,
        relation: edge.relation,
        valid_from_ep: edge.valid_from_ep,
        valid_from_ms: edge.valid_from_ms ?? null,
      });
    }

    const facts = (pack.facts || [])
      .filter(unlocked)
      .slice()
      .sort((a, b) => a.revealed_at_ep - b.revealed_at_ep || (a.revealed_at_ms ?? 0) - (b.revealed_at_ms ?? 0))
      .map(f => ({
        id: f.id,
        revealed_at_ep: f.revealed_at_ep,
        revealed_at_ms: f.revealed_at_ms ?? null,
        tags: f.tags || [],
        summary: f.summary,
      }));

    const foreshadowings = [];
    for (const fs of pack.foreshadowings || []) {
      const planted = isVisible({ revealed_at_ep: fs.planted_ep, revealed_at_ms: fs.planted_ms }, safeEp, positionMs);
      if (!planted) continue;
      const resolved = fs.resolved_ep != null &&
        isVisible({ revealed_at_ep: fs.resolved_ep, revealed_at_ms: fs.resolved_ms }, safeEp, positionMs);
      foreshadowings.push({
        id: fs.id,
        title: fs.title,
        planted_ep: fs.planted_ep,
        planted_desc: fs.planted_desc,
        status: resolved ? "resolved" : "open",
        resolved_ep: resolved ? fs.resolved_ep : null,
        resolved_desc: resolved ? (fs.resolved_desc || null) : null,
      });
    }

    return {
      pack_id: pack.pack_id,
      title: pack.title,
      episode: safeEp,
      position_ms: positionMs,
      total_episodes: pack.total_episodes,
      nodes,
      edges,
      facts,
      foreshadowings,
    };
  }

  /**
   * 仅基于已锁死快照做关键词搜索、角色聚焦与伏笔状态筛选（绝不越界读取未解锁数据）。
   */
  function filterDossierSnapshot(snapshot, options = {}) {
    if (!snapshot || typeof snapshot !== "object") {
      return {
        nodes: [], edges: [], facts: [], foreshadowings: [],
        focusNodeId: "", focusNeighborIds: [], focusEdgeIds: [],
      };
    }
    const q = String(options.query || "").normalize("NFKC").trim().toLowerCase();
    const rawFocusId = String(options.focusNodeId || "").trim();
    const fsStatus = ["open", "resolved"].includes(options.foreshadowStatus) ? options.foreshadowStatus : "all";

    const allNodes = snapshot.nodes || [];
    const allEdges = snapshot.edges || [];
    const allFacts = snapshot.facts || [];
    const allFs = snapshot.foreshadowings || [];

    const focusNode = rawFocusId ? allNodes.find(n => n.id === rawFocusId) || null : null;
    const focusNodeId = focusNode ? focusNode.id : "";
    const focusNeighborIds = new Set();
    const focusEdgeIds = new Set();
    if (focusNode) {
      focusNeighborIds.add(focusNode.id);
      for (const edge of allEdges) {
        if (edge.source === focusNode.id || edge.target === focusNode.id) {
          focusEdgeIds.add(edge.id);
          focusNeighborIds.add(edge.source);
          focusNeighborIds.add(edge.target);
        }
      }
    }

    const matchText = val => String(val || "").normalize("NFKC").toLowerCase().includes(q);

    const nodes = q
      ? allNodes.filter(n =>
          matchText(n.name) ||
          (n.aliases || []).some(matchText) ||
          matchText(n.summary)
        )
      : allNodes.slice();
    const visibleNodeIds = new Set(nodes.map(n => n.id));
    const edges = allEdges.filter(e => visibleNodeIds.has(e.source) && visibleNodeIds.has(e.target));

    let facts = allFacts.slice();
    if (focusNode) {
      const rawTerms = [focusNode.name, ...(focusNode.aliases || [])]
        .map(t => String(t || "").normalize("NFKC").trim().toLowerCase())
        .filter(Boolean);
      const cleanName = String(focusNode.name || "").normalize("NFKC").trim();
      if (/^[\u4e00-\u9fa5]{4,}$/.test(cleanName)) {
        const prefix = cleanName.slice(0, 2);
        const collision = allNodes.filter(n => n.id !== focusNode.id && String(n.name || "").startsWith(prefix));
        if (!collision.length && !rawTerms.includes(prefix)) rawTerms.push(prefix);
      }
      const termMatchers = rawTerms.map(t => {
        if (/^[a-z0-9_]+$/.test(t)) {
          const pat = new RegExp(`(?<![a-z0-9_])${t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![a-z0-9_])`);
          return hay => pat.test(hay);
        }
        return hay => hay.includes(t);
      });
      facts = facts.filter(f => {
        const hay = `${f.summary || ""} ${(f.tags || []).join(" ")}`.normalize("NFKC").toLowerCase();
        return termMatchers.some(fn => fn(hay));
      });
    }
    if (q) {
      facts = facts.filter(f => matchText(f.summary) || (f.tags || []).some(matchText));
    }

    let foreshadowings = allFs.filter(fs => fsStatus === "all" || fs.status === fsStatus);
    if (q) {
      foreshadowings = foreshadowings.filter(fs =>
        matchText(fs.title) || matchText(fs.planted_desc) || matchText(fs.resolved_desc)
      );
    }

    return {
      ...snapshot,
      nodes,
      edges,
      facts,
      foreshadowings,
      focusNodeId,
      focusNeighborIds: [...focusNeighborIds],
      focusEdgeIds: [...focusEdgeIds],
    };
  }

  function escXml(raw) {
    return String(raw || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function layoutGraphData(viewSnap, width = 680, height = 420, topPad = 0) {
    const nodes = viewSnap.nodes || [];
    const cx = Math.round(width / 2);
    const cy = Math.round(topPad + (height - topPad) / 2);
    const rx = Math.min(Math.round(width * 0.36), 120 + nodes.length * 14);
    const ry = Math.min(Math.round((height - topPad) * 0.36), 95 + nodes.length * 8);
    const pos = new Map();
    nodes.forEach((n, idx) => {
      const angle = (-Math.PI / 2) + (2 * Math.PI * idx) / nodes.length;
      pos.set(n.id, {
        x: nodes.length === 1 ? cx : Math.round(cx + rx * Math.cos(angle)),
        y: nodes.length === 1 ? cy : Math.round(cy + ry * Math.sin(angle)),
      });
    });

    const placedEdges = [];
    const seenMids = [];
    for (let idx = 0; idx < (viewSnap.edges || []).length; idx++) {
      const e = viewSnap.edges[idx];
      const a = pos.get(e.source), b = pos.get(e.target);
      if (!a || !b) continue;
      const dx = b.x - a.x, dy = b.y - a.y;
      const len = Math.hypot(dx, dy) || 1;
      const nx = -dy / len, ny = dx / len;
      let t = idx % 2 === 0 ? 0.5 : 0.44;
      let mx = Math.round(a.x + dx * t);
      let my = Math.round(a.y + dy * t);
      for (const prev of seenMids) {
        if (Math.hypot(mx - prev.mx, my - prev.my) < 34) {
          const shift = (idx % 2 === 0 ? 1 : -1) * 16;
          mx = Math.round(mx + nx * shift);
          my = Math.round(my + ny * shift);
        }
      }
      seenMids.push({ mx, my });
      const text = Array.from(String(e.relation || "")).slice(0, 14).join("");
      let estW = 14;
      for (const ch of text) estW += /[\u0000-\u00ff]/.test(ch) ? 6.5 : 11.2;
      placedEdges.push({
        edge: e,
        a,
        b,
        mx,
        my,
        label: text,
        pillW: Math.max(38, Math.round(estW)),
        pillH: 19,
      });
    }
    return { pos, placedEdges };
  }

  /**
   * 严格仅基于已锁死快照构建可独立保存的矢量关系图 SVG（绝不引入未解锁内容）。
   */
  function buildExportSvgMarkup(viewSnap, options = {}) {
    const W = Number(options.width) || 960;
    const H = Number(options.height) || 620;
    if (!viewSnap || !Array.isArray(viewSnap.nodes)) return "";
    const focusSet = new Set(viewSnap.focusNeighborIds || []);
    const focusEdgeSet = new Set(viewSnap.focusEdgeIds || []);
    const hasFocus = Boolean(viewSnap.focusNodeId);
    const epTag = scopeLabel(viewSnap);
    const headerTitle = `《${viewSnap.title || "未命名作品"}》 · ${epTag} 无剧透角色关系图 · SpoilerLock`;
    const subStats = `已解锁 ${viewSnap.nodes.length} 角色 · ${(viewSnap.edges || []).length} 条关系 · ${(viewSnap.facts || []).length} 条安全事实（已严格剔除后续剧透）`;

    const { pos, placedEdges } = layoutGraphData(viewSnap, W, H - 40, 54);
    const out = [
      `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">`,
      `<defs><linearGradient id="bgGrad" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#143631"/><stop offset="55%" stop-color="#0a1f1c"/><stop offset="100%" stop-color="#071513"/></linearGradient></defs>`,
      `<rect width="${W}" height="${H}" fill="url(#bgGrad)"/>`,
      `<rect x="18" y="16" width="${W - 36}" height="${H - 32}" rx="18" fill="none" stroke="#28524c" stroke-width="1.5"/>`,
      `<text x="38" y="48" font-family="system-ui,Microsoft YaHei,sans-serif" font-size="18" font-weight="bold" fill="#a2f2d2">${escXml(headerTitle)}</text>`,
      `<text x="38" y="70" font-family="system-ui,Microsoft YaHei,sans-serif" font-size="12" fill="#a6c4bd">${escXml(subStats)}</text>`,
    ];

    for (const item of placedEdges) {
      const active = !hasFocus || focusEdgeSet.has(item.edge.id);
      out.push(
        `<line x1="${item.a.x}" y1="${item.a.y}" x2="${item.b.x}" y2="${item.b.y}" ` +
        `stroke="${active ? "#5dd3b4" : "#224640"}" stroke-width="${active ? "2.4" : "1.3"}" stroke-opacity="${active ? "0.9" : "0.3"}"/>`
      );
    }
    for (const item of placedEdges) {
      const active = !hasFocus || focusEdgeSet.has(item.edge.id);
      out.push(
        `<rect x="${Math.round(item.mx - item.pillW / 2)}" y="${Math.round(item.my - 10)}" width="${item.pillW}" height="${item.pillH}" ` +
        `rx="6" fill="#0a1f1c" fill-opacity="${active ? "0.92" : "0.55"}" stroke="${active ? "#2f645b" : "#1c3b36"}" stroke-width="1"/>`
      );
      out.push(
        `<text x="${item.mx}" y="${item.my + 4}" text-anchor="middle" font-family="system-ui,Microsoft YaHei,sans-serif" ` +
        `font-size="11.5" fill="${active ? "#ffad85" : "#4b716b"}" opacity="${active ? "1" : "0.5"}">${escXml(item.label)}</text>`
      );
    }
    for (const n of viewSnap.nodes) {
      const p = pos.get(n.id);
      const isSelected = viewSnap.focusNodeId === n.id;
      const isNeighbor = !hasFocus || focusSet.has(n.id);
      out.push(`<g opacity="${isNeighbor ? "1" : "0.35"}">`);
      out.push(
        `<circle cx="${p.x}" cy="${p.y}" r="${isSelected ? 30 : 25}" fill="${isSelected ? "#1e5b51" : "#123a35"}" ` +
        `stroke="${isSelected ? "#ffad85" : (hasFocus && isNeighbor ? "#5dd3b4" : "#a2f2d2")}" stroke-width="${isSelected ? 3.2 : 2.2}"/>`
      );
      out.push(
        `<text x="${p.x}" y="${p.y + 4}" text-anchor="middle" font-family="system-ui,Microsoft YaHei,sans-serif" ` +
        `font-size="13" font-weight="bold" fill="#ffffff">${escXml(Array.from(String(n.name || "")).slice(0, 6).join(""))}</text>`
      );
      out.push(`</g>`);
    }
    out.push(`</svg>`);
    return out.join("\n");
  }

  /**
   * 严格基于当前进度已截断的无剧透快照生成 Markdown 笔记，绝不输出未解锁信息或未回收伏笔真相。
   */
  function exportDossierMarkdown(snapshot) {
    if (!snapshot || !snapshot.pack_id) return "";
    const epTag = scopeLabel(snapshot);
    const lines = [
      `# 《${snapshot.title || "未命名作品"}》无剧透剧情档案（截至 ${epTag}）`,
      "",
      `> 由 SpoilerLock 纯本地生成 · 角色 ${(snapshot.nodes || []).length} 名 · 关系 ${(snapshot.edges || []).length} 条 · 事实 ${(snapshot.facts || []).length} 条`,
      "",
      "## 已解锁角色",
    ];
    if (snapshot.nodes && snapshot.nodes.length) {
      for (const n of snapshot.nodes) {
        const aliasStr = n.aliases && n.aliases.length ? `（别名：${n.aliases.join("、")}）` : "";
        lines.push(`- **${n.name}**${aliasStr}：${n.summary || "暂未补充档案"}`);
      }
    } else {
      lines.push("- 暂无已解锁角色");
    }
    lines.push("", "## 当前人物关系");
    if (snapshot.edges && snapshot.edges.length) {
      const nameMap = new Map((snapshot.nodes || []).map(n => [n.id, n.name]));
      for (const e of snapshot.edges) {
        lines.push(`- ${nameMap.get(e.source) || e.source} —[${e.relation}]→ ${nameMap.get(e.target) || e.target}`);
      }
    } else {
      lines.push("- 暂无已解锁人物关系");
    }
    lines.push("", "## 已发生关键剧情");
    if (snapshot.facts && snapshot.facts.length) {
      for (const f of snapshot.facts) {
        lines.push(`- **[EP${String(f.revealed_at_ep).padStart(2, "0")}]** ${f.summary}`);
      }
    } else {
      lines.push("- 暂无已解锁剧情事实");
    }
    lines.push("", "## 伏笔追踪");
    if (snapshot.foreshadowings && snapshot.foreshadowings.length) {
      for (const fs of snapshot.foreshadowings) {
        if (fs.status === "resolved" && fs.resolved_desc) {
          lines.push(`- [已回收 · EP${fs.resolved_ep}] **${fs.title}**：${fs.planted_desc} → 揭晓：${fs.resolved_desc}`);
        } else {
          lines.push(`- [悬而未决 · EP${fs.planted_ep} 埋设] **${fs.title}**：${fs.planted_desc}`);
        }
      }
    } else {
      lines.push("- 暂无伏笔记录");
    }
    return lines.join("\n") + "\n";
  }

  function computeEpisodeDelta(pack, episode, positionMs = null) {
    const snap = buildDossierSnapshot(pack, episode, positionMs);
    const ep = snap.episode;
    if (!pack || !ep) {
      return { episode: 0, newNodeIds: [], newAliases: [], newEdgeIds: [], newFactIds: [], resolvedFsIds: [] };
    }
    const newNodeIds = snap.nodes.filter(n => n.revealed_at_ep === ep).map(n => n.id);
    const newAliases = [];
    for (const node of snap.nodes) {
      const rawEnt = (pack.entities || []).find(e => e.id === node.id);
      if (!rawEnt) continue;
      for (const al of rawEnt.aliases || []) {
        if (al.revealed_at_ep === ep && isVisible(al, ep, positionMs)) {
          newAliases.push({ nodeId: node.id, name: node.name, alias: al.alias });
        }
      }
    }
    const newEdgeIds = snap.edges.filter(e => e.valid_from_ep === ep).map(e => e.id);
    const newFactIds = snap.facts.filter(f => f.revealed_at_ep === ep).map(f => f.id);
    const resolvedFsIds = snap.foreshadowings
      .filter(fs => fs.status === "resolved" && fs.resolved_ep === ep)
      .map(fs => fs.id);
    return { episode: ep, newNodeIds, newAliases, newEdgeIds, newFactIds, resolvedFsIds };
  }

  const api = { isVisible, playerPoint, buildDossierSnapshot, filterDossierSnapshot, buildExportSvgMarkup, exportDossierMarkdown, computeEpisodeDelta };
  root.SpoilerDossier = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;

  if (typeof document === "undefined" || typeof chrome === "undefined" || !chrome.runtime?.getURL) return;

  const $ = id => document.getElementById(id);
  const SVG_NS = "http://www.w3.org/2000/svg";
  const scopeNames = {start:"起点保护",watch:"已同步追番",player:"播放器进度",manual:"手动查看"};
  let packs = {};
  let currentPackId = "";
  let limit, requestedEp = 1;
  let selectedNodeId = null;
  let lastViewSnap = null;
  let searchQuery = "";
  let fsFilter = "all";

  function renderGraph(viewSnap) {
    const svg = $("graphSvg");
    svg.replaceChildren();
    const nodes = viewSnap.nodes;
    if (!nodes.length) {
      const text = document.createElementNS(SVG_NS, "text");
      text.setAttribute("x", "340");
      text.setAttribute("y", "210");
      text.setAttribute("text-anchor", "middle");
      text.setAttribute("fill", "#a6c4bd");
      text.textContent = searchQuery ? "未在已解锁角色中找到匹配项" : "当前集数内暂无已解锁角色档案";
      svg.appendChild(text);
      return;
    }
    const focusSet = new Set(viewSnap.focusNeighborIds || []);
    const focusEdgeSet = new Set(viewSnap.focusEdgeIds || []);
    const hasFocus = Boolean(viewSnap.focusNodeId);

    const { pos, placedEdges } = layoutGraphData(viewSnap, 680, 420, 0);

    for (const item of placedEdges) {
      const e = item.edge;
      const active = !hasFocus || focusEdgeSet.has(e.id);
      const line = document.createElementNS(SVG_NS, "line");
      line.setAttribute("x1", item.a.x);
      line.setAttribute("y1", item.a.y);
      line.setAttribute("x2", item.b.x);
      line.setAttribute("y2", item.b.y);
      line.setAttribute("stroke", active ? "#5dd3b4" : "#224640");
      line.setAttribute("stroke-width", active ? "2.2" : "1.2");
      line.setAttribute("stroke-opacity", active ? "0.9" : "0.28");
      svg.appendChild(line);
    }

    for (const item of placedEdges) {
      const e = item.edge;
      const active = !hasFocus || focusEdgeSet.has(e.id);
      const pill = document.createElementNS(SVG_NS, "rect");
      pill.setAttribute("class", "edge-pill");
      pill.setAttribute("x", String(Math.round(item.mx - item.pillW / 2)));
      pill.setAttribute("y", String(Math.round(item.my - 10)));
      pill.setAttribute("width", String(item.pillW));
      pill.setAttribute("height", String(item.pillH));
      pill.setAttribute("rx", "6");
      pill.setAttribute("fill", "#0a1f1c");
      pill.setAttribute("fill-opacity", active ? "0.9" : "0.5");
      pill.setAttribute("stroke", active ? "#2d5f56" : "#1b3a35");
      pill.setAttribute("stroke-width", "1");
      svg.appendChild(pill);

      const label = document.createElementNS(SVG_NS, "text");
      label.setAttribute("x", item.mx);
      label.setAttribute("y", item.my + 4);
      label.setAttribute("text-anchor", "middle");
      label.setAttribute("font-size", "11");
      label.setAttribute("fill", active ? "#ffad85" : "#4b716b");
      label.setAttribute("opacity", active ? "1" : "0.45");
      label.textContent = item.label;
      svg.appendChild(label);
    }

    for (const n of nodes) {
      const p = pos.get(n.id);
      const g = document.createElementNS(SVG_NS, "g");
      g.setAttribute("class", "svg-node");
      g.setAttribute("data-node-id", n.id);
      const isSelected = viewSnap.focusNodeId === n.id;
      const isNeighbor = !hasFocus || focusSet.has(n.id);
      if (isSelected) g.setAttribute("data-focused", "true");
      g.setAttribute("opacity", isNeighbor ? "1" : "0.35");
      g.setAttribute("tabindex", "0");
      g.setAttribute("role", "button");
      g.setAttribute("aria-pressed", isSelected ? "true" : "false");
      g.setAttribute(
        "aria-label",
        `${n.name}（EP${String(n.revealed_at_ep).padStart(2, "0")} 登场），${isSelected ? "已聚焦，按回车取消" : "按回车聚焦关系"}`
      );

      const circle = document.createElementNS(SVG_NS, "circle");
      circle.setAttribute("cx", p.x);
      circle.setAttribute("cy", p.y);
      circle.setAttribute("r", isSelected ? "26" : "22");
      circle.setAttribute("fill", isSelected ? "#1e5b51" : "#123a35");
      circle.setAttribute("stroke", isSelected ? "#ffad85" : (hasFocus && isNeighbor ? "#5dd3b4" : "#a2f2d2"));
      circle.setAttribute("stroke-width", isSelected ? "3" : "2");

      const nameEl = document.createElementNS(SVG_NS, "text");
      nameEl.setAttribute("x", p.x);
      nameEl.setAttribute("y", p.y + 4);
      nameEl.setAttribute("text-anchor", "middle");
      nameEl.setAttribute("font-size", "12");
      nameEl.setAttribute("font-weight", "bold");
      nameEl.setAttribute("fill", "#ffffff");
      nameEl.textContent = n.name.slice(0, 5);

      const toggleNodeFocus = () => {
        selectedNodeId = selectedNodeId === n.id ? null : n.id;
        renderCurrent();
      };
      g.append(circle, nameEl);
      g.addEventListener("click", toggleNodeFocus);
      g.addEventListener("keydown", e => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          toggleNodeFocus();
        }
      });
      svg.appendChild(g);
    }
  }

  function renderDetail(baseSnap, viewSnap) {
    const detail = $("nodeDetail");
    detail.replaceChildren();
    const node = baseSnap.nodes.find(n => n.id === viewSnap.focusNodeId) || viewSnap.nodes[0] || baseSnap.nodes[0];
    if (!node) {
      const msg = document.createElement("strong");
      msg.textContent = "暂无已登场角色";
      detail.appendChild(msg);
      return;
    }
    const head = document.createElement("div");
    head.className = "detail-head";
    const title = document.createElement("strong");
    title.textContent = `${node.name}（EP${String(node.revealed_at_ep).padStart(2, "0")} 登场）`;
    head.appendChild(title);
    if (viewSnap.focusNodeId) {
      const clearBtn = document.createElement("button");
      clearBtn.type = "button";
      clearBtn.id = "clearFocusBtn";
      clearBtn.className = "clear-focus-btn";
      clearBtn.textContent = "取消聚焦";
      clearBtn.addEventListener("click", () => {
        selectedNodeId = null;
        renderCurrent();
      });
      head.appendChild(clearBtn);
    }
    const aliases = document.createElement("div");
    aliases.className = "aliases";
    aliases.textContent = node.aliases.length ? "已解锁别名：" + node.aliases.join("、") : "暂无已解锁别名";
    const summary = document.createElement("p");
    summary.textContent = node.summary;
    detail.append(head, aliases, summary);
  }

  function renderLists(baseSnap, viewSnap, delta = null) {
    const newFactSet = new Set(delta?.newFactIds || []);
    const resolvedFsSet = new Set(delta?.resolvedFsIds || []);
    const factsEl = $("factsList");
    factsEl.replaceChildren();
    $("factsHint").textContent = viewSnap.facts.length
      ? (viewSnap.facts.length === baseSnap.facts.length
        ? `已解锁 ${baseSnap.facts.length} 条事实`
        : `筛选显示 ${viewSnap.facts.length} / ${baseSnap.facts.length} 条`)
      : "暂无";
    if (!viewSnap.facts.length) {
      const empty = document.createElement("div");
      empty.className = "item";
      empty.textContent = viewSnap.focusNodeId
        ? "截至当前进度暂无提及该角色的事件。"
        : (searchQuery ? "未找到匹配的已解锁事件。" : "截至当前进度暂无已解锁事件。");
      factsEl.appendChild(empty);
    } else {
      for (const f of viewSnap.facts) {
        const isNew = newFactSet.has(f.id);
        const card = document.createElement("div");
        card.className = isNew ? "item is-new" : "item";
        const head = document.createElement("div");
        head.className = "item-head";
        const left = document.createElement("span");
        left.className = "item-tags";
        const epTag = document.createElement("span");
        epTag.className = "ep-tag";
        epTag.textContent = `EP${String(f.revealed_at_ep).padStart(2, "0")}` +
          (f.revealed_at_ms != null ? ` · ${(f.revealed_at_ms / 1000).toFixed(1)}s` : "");
        left.appendChild(epTag);
        if (isNew) {
          const badge = document.createElement("span");
          badge.className = "new-badge";
          badge.textContent = "本集新增";
          left.appendChild(badge);
        }
        const tags = document.createElement("small");
        tags.textContent = (f.tags || []).slice(0, 3).join(" · ");
        const body = document.createElement("div");
        body.textContent = f.summary;
        head.append(left, tags);
        card.append(head, body);
        factsEl.appendChild(card);
      }
    }

    const fsEl = $("fsList");
    fsEl.replaceChildren();
    if (!viewSnap.foreshadowings.length) {
      const empty = document.createElement("div");
      empty.className = "item";
      empty.textContent = baseSnap.foreshadowings.length
        ? "当前筛选条件下暂无符合的伏笔。"
        : "当前进度内尚未记录伏笔。";
      fsEl.appendChild(empty);
      return;
    }
    for (const fs of viewSnap.foreshadowings) {
      const isResolvedNow = resolvedFsSet.has(fs.id);
      const card = document.createElement("div");
      card.className = isResolvedNow ? "item is-new" : "item";
      const head = document.createElement("div");
      head.className = "item-head";
      const title = document.createElement("strong");
      title.textContent = fs.title;
      const right = document.createElement("span");
      right.className = "item-tags";
      if (isResolvedNow) {
        const newBadge = document.createElement("span");
        newBadge.className = "new-badge";
        newBadge.textContent = "本集回收";
        right.appendChild(newBadge);
      }
      const badge = document.createElement("span");
      badge.className = fs.status === "resolved" ? "fs-resolved" : "fs-open";
      badge.textContent = fs.status === "resolved"
        ? `EP${fs.resolved_ep} 已回收`
        : `EP${fs.planted_ep} 埋设 · 真相已锁定`;
      right.appendChild(badge);
      const body = document.createElement("div");
      body.textContent = fs.status === "resolved" && fs.resolved_desc
        ? `${fs.planted_desc} → 揭晓：${fs.resolved_desc}`
        : fs.planted_desc;
      head.append(title, right);
      card.append(head, body);
      fsEl.appendChild(card);
    }
  }

  function renderCurrent() {
    const pack = packs[currentPackId];
    if (!pack) return;
    const totalEps = pack.total_episodes || 1;
    const slider = $("epSlider");
    slider.max = String(totalEps);
    requestedEp = Math.max(1, Math.min(requestedEp, totalEps));
    slider.value = String(requestedEp);
    // Moving the slider or pressing an arrow may preview a target, never new content.
    const currentEp = Math.min(requestedEp, limit.episode);
    const currentMs = currentEp === limit.episode ? limit.ms : null;
    const pending = requestedEp > currentEp;
    $("prevEpBtn").disabled = requestedEp <= 1;
    $("nextEpBtn").disabled = requestedEp >= totalEps;
    $("epLabel").textContent = `EP${String(currentEp).padStart(2, "0")} / ${pack.total_episodes}`;
    $("msLabel").textContent = currentMs != null ? `· ${(currentMs / 1000).toFixed(1)} 秒` : "· 集末";
    $("lockBadge").textContent = `${scopeNames[limit.source]} · 《${pack.title}》 EP${String(currentEp).padStart(2, "0")}`;
    $("progressHint").textContent = pending ? `选中第 ${requestedEp} 集，确认后将显示后续剧情。` :
      limit.source === "start" ? "暂无可确认的连续进度，从第 1 集 0 秒开始。" :
      currentMs != null ? "本集仅展示已到时间点的内容。" : "调整档案范围不会修改片单。";
    $("revealEpBtn").hidden = !pending && currentMs == null;
    $("revealEpBtn").textContent = `显示至第 ${requestedEp} 集末`;
    $("resetEpBtn").hidden = limit.source !== "manual" && requestedEp === limit.episode;

    const delta = computeEpisodeDelta(pack, currentEp, currentMs);
    if ($("deltaSummary")) {
      const parts = [];
      if (delta.newNodeIds.length) parts.push(`${delta.newNodeIds.length} 名新角色`);
      if (delta.newAliases.length) parts.push(`${delta.newAliases.length} 个新别名`);
      if (delta.newEdgeIds.length) parts.push(`${delta.newEdgeIds.length} 条新关系`);
      if (delta.newFactIds.length) parts.push(`${delta.newFactIds.length} 条新事实`);
      if (delta.resolvedFsIds.length) parts.push(`${delta.resolvedFsIds.length} 条伏笔回收`);
      $("deltaSummary").textContent = parts.length
        ? `EP${String(currentEp).padStart(2, "0")} 本集新解锁：${parts.join(" · ")}`
        : `EP${String(currentEp).padStart(2, "0")} 本集无新解锁节点，展示此前累计安全档案`;
    }

    const baseSnap = buildDossierSnapshot(pack, currentEp, currentMs);
    if (selectedNodeId && !baseSnap.nodes.some(n => n.id === selectedNodeId)) selectedNodeId = null;
    const viewSnap = filterDossierSnapshot(baseSnap, {
      query: searchQuery,
      focusNodeId: selectedNodeId || "",
      foreshadowStatus: fsFilter,
    });
    lastViewSnap = viewSnap;
    if ($("clearSearchBtn")) $("clearSearchBtn").hidden = !searchQuery && !selectedNodeId && fsFilter === "all";
    $("nodeCount").textContent = String(viewSnap.nodes.length);
    $("edgeCount").textContent = String(viewSnap.edges.length);
    $("factCount").textContent = String(viewSnap.facts.length);
    $("openFsCount").textContent = String(baseSnap.foreshadowings.filter(f => f.status === "open").length);

    renderGraph(viewSnap);
    renderDetail(baseSnap, viewSnap);
    renderLists(baseSnap, viewSnap, delta);
  }

  async function init() {
    const watchKeys = ["watchList", "watchSources", "watchStatuses", "watchUpdates"];
    const [registry, builtIn] = await Promise.all([
      fetch(chrome.runtime.getURL("assets/registry.json")).then(r => r.json()),
      fetch(chrome.runtime.getURL("assets/packs_bundle.json")).then(r => r.json()).catch(() => ({})),
    ]);
    const stored = await chrome.storage.local.get(["customPacks", "hubPacks", "hubCatalog", ...watchKeys]);
    packs = SpoilerHub.merge(builtIn, stored, registry);
    const entries = SpoilerHub.latest(registry, stored.hubCatalog).packs;
    const list = Object.values(packs);
    if (!list.length) {
      $("statusMsg").hidden = false;
      $("statusMsg").textContent = "暂无已启用的知识包。";
      return;
    }
    const params = new URLSearchParams(location.search);
    const reqPack = params.get("pack") || "";
    currentPackId = Object.hasOwn(packs,reqPack) ? reqPack : list[0].pack_id;
    const start = {episode:1,ms:0,source:"start"};
    let unconfirmedPack = (params.has("pack") && !Object.hasOwn(packs,reqPack)) ||
      (!reqPack && ["ep","ms","end"].some(k => params.has(k))) || params.getAll("pack").length > 1;
    function initialLimit() {
      if (unconfirmedPack) return start;
      const pack = packs[currentPackId];
      if (currentPackId === reqPack && ["ep","ms","end"].some(k => params.has(k))) {
        const point = playerPoint(params,pack);
        return point ? {...point,source:"player"} : start;
      }
      const point = WatchShelf.dossierProgress(pack,stored,entries);
      return point ? {...point,source:"watch"} : start;
    }
    if (unconfirmedPack) {
      $("statusMsg").hidden = false;
      $("statusMsg").textContent = "未能确认链接中的作品，请在上方重新选择。";
    }
    limit = initialLimit();
    requestedEp = limit.episode;

    $("packSelect").replaceChildren(...list.map(p => new Option(`${p.title} (${p.total_episodes}集)`, p.pack_id)));
    $("packSelect").value = currentPackId;
    function resetLimit() {
      limit = initialLimit();
      requestedEp = limit.episode;
      selectedNodeId = null;
      renderCurrent();
    }
    $("packSelect").onchange = () => {
      currentPackId = $("packSelect").value;
      unconfirmedPack = false;
      $("statusMsg").hidden = true;
      resetLimit();
    };
    $("resetEpBtn").onclick = resetLimit;
    $("revealEpBtn").onclick = () => {
      limit = {episode:requestedEp, ms:null, source:"manual"};
      renderCurrent();
    };
    chrome.storage.onChanged.addListener((changes,area) => {
      if (area !== "local" || !watchKeys.some(key => changes[key])) return;
      for (const key of watchKeys) if (changes[key]) stored[key] = changes[key].newValue;
      if (limit.source === "player" || limit.source === "manual") return;
      const next = initialLimit();
      if (next.episode === limit.episode && next.ms === limit.ms && next.source === limit.source) return;
      requestedEp = requestedEp === limit.episode ? next.episode : Math.min(requestedEp,next.episode);
      limit = next;
      renderCurrent();
    });
    $("epSlider").oninput = () => {
      requestedEp = Number($("epSlider").value) || 1;
      renderCurrent();
    };
    const stepEpisode = deltaEp => {
      requestedEp += deltaEp;
      renderCurrent();
    };
    if ($("prevEpBtn")) $("prevEpBtn").onclick = () => stepEpisode(-1);
    if ($("nextEpBtn")) $("nextEpBtn").onclick = () => stepEpisode(1);
    document.addEventListener("keydown", e => {
      if (e.key === "Escape" && selectedNodeId) {
        selectedNodeId = null;
        renderCurrent();
        return;
      }
      const tag = document.activeElement?.tagName;
      if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") return;
      if (e.altKey || e.ctrlKey || e.metaKey) return;
      if (e.key === "ArrowLeft") stepEpisode(-1);
      else if (e.key === "ArrowRight") stepEpisode(1);
    });
    $("dossierSearch").oninput = () => {
      searchQuery = $("dossierSearch").value || "";
      renderCurrent();
    };
    $("clearSearchBtn").onclick = () => {
      searchQuery = "";
      selectedNodeId = null;
      fsFilter = "all";
      $("dossierSearch").value = "";
      document.querySelectorAll(".fs-filter-btn").forEach(btn => {
        btn.setAttribute("aria-pressed", btn.dataset.fsFilter === "all" ? "true" : "false");
      });
      renderCurrent();
    };
    document.querySelectorAll(".fs-filter-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        fsFilter = btn.dataset.fsFilter || "all";
        document.querySelectorAll(".fs-filter-btn").forEach(b => {
          b.setAttribute("aria-pressed", b === btn ? "true" : "false");
        });
        renderCurrent();
      });
    });

    const downloadBlob = (blob, filename) => {
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    };

    if ($("exportSvgBtn")) {
      $("exportSvgBtn").addEventListener("click", () => {
        if (!lastViewSnap) return;
        const svgText = buildExportSvgMarkup(lastViewSnap);
        const name = `spoilerlock-dossier-${lastViewSnap.pack_id}-ep${String(lastViewSnap.episode).padStart(2, "0")}.svg`;
        downloadBlob(new Blob([svgText], { type: "image/svg+xml;charset=utf-8" }), name);
      });
    }

    if ($("exportPngBtn")) {
      $("exportPngBtn").addEventListener("click", () => {
        const snap = lastViewSnap;
        if (!snap) return;
        const svgText = buildExportSvgMarkup(snap, { width: 960, height: 620 });
        const dataUrl = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svgText);
        const img = new Image();
        img.onload = () => {
          const canvas = document.createElement("canvas");
          canvas.width = 1920;
          canvas.height = 1240;
          const ctx2d = canvas.getContext("2d");
          if (ctx2d) {
            ctx2d.scale(2, 2);
            ctx2d.drawImage(img, 0, 0, 960, 620);
          }
          const name = `spoilerlock-dossier-${snap.pack_id}-ep${String(snap.episode).padStart(2, "0")}.png`;
          canvas.toBlob(blob => { if (blob) downloadBlob(blob, name); }, "image/png");
        };
        img.src = dataUrl;
      });
    }

    if ($("exportMdBtn")) {
      $("exportMdBtn").addEventListener("click", () => {
        if (!lastViewSnap) return;
        const md = exportDossierMarkdown(lastViewSnap);
        const name = `spoilerlock-dossier-${lastViewSnap.pack_id}-ep${String(lastViewSnap.episode).padStart(2, "0")}.md`;
        downloadBlob(new Blob([md], { type: "text/markdown;charset=utf-8" }), name);
      });
    }

    let copyMdResetTimer = null;
    if ($("copyMdBtn")) {
      $("copyMdBtn").addEventListener("click", async () => {
        const snap = lastViewSnap;
        if (!snap) return;
        const btn = $("copyMdBtn");
        const md = exportDossierMarkdown(snap);
        try {
          await navigator.clipboard.writeText(md);
          btn.textContent = "已复制 ✓";
          if (copyMdResetTimer) clearTimeout(copyMdResetTimer);
          copyMdResetTimer = setTimeout(() => {
            copyMdResetTimer = null;
            if ($("copyMdBtn")) $("copyMdBtn").textContent = "复制笔记 MD";
          }, 1800);
        } catch {
          if ($("statusMsg")) {
            $("statusMsg").hidden = false;
            $("statusMsg").textContent = "复制失败，请使用「导出笔记 MD」下载文件。";
          }
        }
      });
    }
    renderCurrent();
  }

  document.addEventListener("DOMContentLoaded", () => {
    init().catch(err => {
      $("statusMsg").hidden = false;
      $("statusMsg").textContent = "加载档案失败：" + (err?.message || err);
    });
  });
})(globalThis);
