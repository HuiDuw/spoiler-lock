// 纯离线无剧透剧情档案 & 动态角色关系图谱（支持 Node 单测与浏览器独立扩展页）。
(function (root) {
  "use strict";

  function isVisible(item, episode, positionMs = null) {
    if (!item || !Number.isInteger(item.revealed_at_ep)) return false;
    if (item.revealed_at_ep < episode) return true;
    if (item.revealed_at_ep > episode) return false;
    if (item.revealed_at_ms != null) {
      return positionMs != null && item.revealed_at_ms <= positionMs;
    }
    return positionMs == null;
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
      if (edge.valid_from_ep > safeEp) continue;
      if (edge.valid_to_ep != null && edge.valid_to_ep < safeEp) continue;
      edges.push({
        id: edge.id,
        source: edge.source,
        target: edge.target,
        relation: edge.relation,
        valid_from_ep: edge.valid_from_ep,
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
      total_episodes: pack.total_episodes,
      nodes,
      edges,
      facts,
      foreshadowings,
    };
  }

  const api = { isVisible, buildDossierSnapshot };
  root.SpoilerDossier = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;

  if (typeof document === "undefined" || typeof chrome === "undefined" || !chrome.runtime?.getURL) return;

  const $ = id => document.getElementById(id);
  const SVG_NS = "http://www.w3.org/2000/svg";
  let packs = {};
  let currentPackId = "";
  let currentEp = 1;
  let currentMs = null;
  let selectedNodeId = null;

  function renderGraph(snap) {
    const svg = $("graphSvg");
    svg.replaceChildren();
    const nodes = snap.nodes;
    if (!nodes.length) {
      const text = document.createElementNS(SVG_NS, "text");
      text.setAttribute("x", "340");
      text.setAttribute("y", "210");
      text.setAttribute("text-anchor", "middle");
      text.setAttribute("fill", "#a6c4bd");
      text.textContent = "当前集数内暂无已解锁角色档案";
      svg.appendChild(text);
      return;
    }
    const cx = 340, cy = 210;
    const rx = Math.min(230, 120 + nodes.length * 14);
    const ry = Math.min(145, 95 + nodes.length * 8);
    const pos = new Map();
    nodes.forEach((n, idx) => {
      const angle = (-Math.PI / 2) + (2 * Math.PI * idx) / nodes.length;
      pos.set(n.id, {
        x: nodes.length === 1 ? cx : Math.round(cx + rx * Math.cos(angle)),
        y: nodes.length === 1 ? cy : Math.round(cy + ry * Math.sin(angle)),
      });
    });

    for (const e of snap.edges) {
      const a = pos.get(e.source), b = pos.get(e.target);
      if (!a || !b) continue;
      const active = !selectedNodeId || selectedNodeId === e.source || selectedNodeId === e.target;
      const line = document.createElementNS(SVG_NS, "line");
      line.setAttribute("x1", a.x);
      line.setAttribute("y1", a.y);
      line.setAttribute("x2", b.x);
      line.setAttribute("y2", b.y);
      line.setAttribute("stroke", active ? "#5dd3b4" : "#224640");
      line.setAttribute("stroke-width", active ? "2.2" : "1.2");
      line.setAttribute("stroke-opacity", active ? "0.9" : "0.35");
      svg.appendChild(line);

      const mx = Math.round((a.x + b.x) / 2);
      const my = Math.round((a.y + b.y) / 2) - 5;
      const label = document.createElementNS(SVG_NS, "text");
      label.setAttribute("x", mx);
      label.setAttribute("y", my);
      label.setAttribute("text-anchor", "middle");
      label.setAttribute("font-size", "11");
      label.setAttribute("fill", active ? "#ffad85" : "#4b716b");
      label.textContent = e.relation.slice(0, 14);
      svg.appendChild(label);
    }

    for (const n of nodes) {
      const p = pos.get(n.id);
      const g = document.createElementNS(SVG_NS, "g");
      g.setAttribute("class", "svg-node");
      g.setAttribute("data-node-id", n.id);
      const isSelected = selectedNodeId === n.id;

      const circle = document.createElementNS(SVG_NS, "circle");
      circle.setAttribute("cx", p.x);
      circle.setAttribute("cy", p.y);
      circle.setAttribute("r", isSelected ? "26" : "22");
      circle.setAttribute("fill", isSelected ? "#1e5b51" : "#123a35");
      circle.setAttribute("stroke", isSelected ? "#ffad85" : "#a2f2d2");
      circle.setAttribute("stroke-width", isSelected ? "3" : "2");

      const nameEl = document.createElementNS(SVG_NS, "text");
      nameEl.setAttribute("x", p.x);
      nameEl.setAttribute("y", p.y + 4);
      nameEl.setAttribute("text-anchor", "middle");
      nameEl.setAttribute("font-size", "12");
      nameEl.setAttribute("font-weight", "bold");
      nameEl.setAttribute("fill", "#ffffff");
      nameEl.textContent = n.name.slice(0, 5);

      g.append(circle, nameEl);
      g.addEventListener("click", () => {
        selectedNodeId = selectedNodeId === n.id ? null : n.id;
        renderCurrent();
      });
      svg.appendChild(g);
    }
  }

  function renderDetail(snap) {
    const detail = $("nodeDetail");
    detail.replaceChildren();
    const node = snap.nodes.find(n => n.id === selectedNodeId) || snap.nodes[0];
    if (!node) {
      const msg = document.createElement("strong");
      msg.textContent = "暂无已登场角色";
      detail.appendChild(msg);
      return;
    }
    const title = document.createElement("strong");
    title.textContent = `${node.name}（EP${String(node.revealed_at_ep).padStart(2, "0")} 登场）`;
    const aliases = document.createElement("div");
    aliases.className = "aliases";
    aliases.textContent = node.aliases.length ? "已解锁别名：" + node.aliases.join("、") : "暂无已解锁别名";
    const summary = document.createElement("p");
    summary.textContent = node.summary;
    detail.append(title, aliases, summary);
  }

  function renderLists(snap) {
    const factsEl = $("factsList");
    factsEl.replaceChildren();
    $("factsHint").textContent = snap.facts.length ? `已解锁 ${snap.facts.length} 条事实` : "暂无";
    for (const f of snap.facts) {
      const card = document.createElement("div");
      card.className = "item";
      const head = document.createElement("div");
      head.className = "item-head";
      const epTag = document.createElement("span");
      epTag.className = "ep-tag";
      epTag.textContent = `EP${String(f.revealed_at_ep).padStart(2, "0")}` +
        (f.revealed_at_ms != null ? ` · ${(f.revealed_at_ms / 1000).toFixed(1)}s` : "");
      const tags = document.createElement("small");
      tags.textContent = (f.tags || []).slice(0, 3).join(" · ");
      const body = document.createElement("div");
      body.textContent = f.summary;
      head.append(epTag, tags);
      card.append(head, body);
      factsEl.appendChild(card);
    }

    const fsEl = $("fsList");
    fsEl.replaceChildren();
    if (!snap.foreshadowings.length) {
      const empty = document.createElement("div");
      empty.className = "item";
      empty.textContent = "当前进度内尚未记录伏笔。";
      fsEl.appendChild(empty);
      return;
    }
    for (const fs of snap.foreshadowings) {
      const card = document.createElement("div");
      card.className = "item";
      const head = document.createElement("div");
      head.className = "item-head";
      const title = document.createElement("strong");
      title.textContent = fs.title;
      const badge = document.createElement("span");
      badge.className = fs.status === "resolved" ? "fs-resolved" : "fs-open";
      badge.textContent = fs.status === "resolved"
        ? `EP${fs.resolved_ep} 已回收`
        : `EP${fs.planted_ep} 埋设 · 真相已锁定`;
      const body = document.createElement("div");
      body.textContent = fs.status === "resolved" && fs.resolved_desc
        ? `${fs.planted_desc} → 揭晓：${fs.resolved_desc}`
        : fs.planted_desc;
      head.append(title, badge);
      card.append(head, body);
      fsEl.appendChild(card);
    }
  }

  function renderCurrent() {
    const pack = packs[currentPackId];
    if (!pack) return;
    const slider = $("epSlider");
    slider.max = String(pack.total_episodes || 1);
    currentEp = Math.max(1, Math.min(currentEp, pack.total_episodes || 1));
    slider.value = String(currentEp);
    $("epLabel").textContent = `EP${String(currentEp).padStart(2, "0")} / ${pack.total_episodes}`;
    $("msLabel").textContent = currentMs != null ? `· ${(currentMs / 1000).toFixed(1)} 秒进度锁死` : "";
    $("lockBadge").textContent = `锁定 《${pack.title}》 EP${String(currentEp).padStart(2, "0")}`;

    const snap = buildDossierSnapshot(pack, currentEp, currentMs);
    $("nodeCount").textContent = String(snap.nodes.length);
    $("edgeCount").textContent = String(snap.edges.length);
    $("factCount").textContent = String(snap.facts.length);
    $("openFsCount").textContent = String(snap.foreshadowings.filter(f => f.status === "open").length);

    renderGraph(snap);
    renderDetail(snap);
    renderLists(snap);
  }

  async function init() {
    const [stored, registry, builtIn] = await Promise.all([
      chrome.storage.local.get(["customPacks", "hubPacks"]),
      fetch(chrome.runtime.getURL("assets/registry.json")).then(r => r.json()),
      fetch(chrome.runtime.getURL("assets/packs_bundle.json")).then(r => r.json()).catch(() => ({})),
    ]);
    packs = SpoilerHub.merge(builtIn, stored, registry);
    const list = Object.values(packs);
    if (!list.length) {
      $("statusMsg").hidden = false;
      $("statusMsg").textContent = "暂无已启用的知识包。";
      return;
    }
    const params = new URLSearchParams(location.search);
    const reqPack = params.get("pack") || "";
    const reqEp = Number(params.get("ep"));
    const reqMs = params.get("ms");
    currentPackId = packs[reqPack] ? reqPack : list[0].pack_id;
    currentEp = Number.isInteger(reqEp) && reqEp >= 1 ? reqEp : 1;
    currentMs = reqMs != null && /^\d+$/.test(reqMs) ? Number(reqMs) : null;

    $("packSelect").replaceChildren(...list.map(p => new Option(`${p.title} (${p.total_episodes}集)`, p.pack_id)));
    $("packSelect").value = currentPackId;
    $("packSelect").onchange = () => {
      currentPackId = $("packSelect").value;
      currentEp = 1;
      currentMs = null;
      selectedNodeId = null;
      renderCurrent();
    };
    $("epSlider").oninput = () => {
      currentEp = Number($("epSlider").value) || 1;
      currentMs = null;
      renderCurrent();
    };
    renderCurrent();
  }

  document.addEventListener("DOMContentLoaded", () => {
    init().catch(err => {
      $("statusMsg").hidden = false;
      $("statusMsg").textContent = "加载档案失败：" + (err?.message || err);
    });
  });
})(globalThis);
