// Shared, progress-limited data for the dossier and watch assistant.
(function (root) {
  "use strict";

  function isValidMs(value) {
    return typeof value === "number" && Number.isFinite(value) && value >= 0;
  }

  function isVisible(item, episode, positionMs = null) {
    if (!item || !Number.isInteger(item.revealed_at_ep)) return false;
    if (item.revealed_at_ep < episode) return true;
    if (item.revealed_at_ep > episode) return false;
    if (positionMs == null) return true;
    // 非法时间戳统一 fail-closed，避免字符串/布尔值隐式转换造成提前泄露。
    if (!isValidMs(positionMs)) return false;
    return isValidMs(item.revealed_at_ms) && item.revealed_at_ms <= positionMs;
  }

  // Old Hub links included the highest episode without a time. Only a matching
  // player point or a deliberately confirmed end-of-episode can override local progress.
  function playerPoint(params, pack) {
    if (!params || typeof params.get !== "function" || typeof params.getAll !== "function" || !pack || typeof pack !== "object")
      return null;
    const totalEps = Number.isInteger(pack.total_episodes) && pack.total_episodes > 0 ? pack.total_episodes : 0;
    if (!totalEps) return null;
    if (params.get("pack") !== pack.pack_id || !["pack","ep","ms","end"].every(k => params.getAll(k).length <= 1))
      return null;
    const epRaw = params.get("ep");
    if (typeof epRaw !== "string" || !/^[1-9]\d*$/.test(epRaw)) return null;
    const episode = Number(epRaw);
    if (!Number.isSafeInteger(episode) || episode > totalEps) return null;
    if (params.has("end")) return params.get("end") === "1" && !params.has("ms") ? {episode,ms:null} : null;
    const ms = params.get("ms");
    return typeof ms === "string" && /^\d+$/.test(ms) && Number(ms) <= 604800000 ? {episode,ms:Number(ms)} : null;
  }

  function scopeLabel(snap) {
    const rawEp = Number(snap && snap.episode);
    const ep = Number.isFinite(rawEp) && rawEp >= 1 ? Math.floor(rawEp) : 1;
    const ms = snap && snap.position_ms;
    return `EP${String(ep).padStart(2, "0")}` +
      (isValidMs(ms) ? ` · ${ms / 1000} 秒` : "");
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
        position_ms: null,
        total_episodes: 0,
        nodes: [],
        edges: [],
        facts: [],
        foreshadowings: [],
      };
    }
    const rawTotal = Number(pack.total_episodes);
    const totalEps = Number.isFinite(rawTotal) && rawTotal >= 1 ? Math.floor(rawTotal) : 1;
    const rawEp = Number(episode);
    const safeEp = Number.isFinite(rawEp) ? Math.max(1, Math.min(Math.floor(rawEp), totalEps)) : 1;
    // 对外保留合法时间戳或 0，对内用 -1 阻断非法时间戳下的同集内容泄露。
    let publicMs = null;
    let gateMs = null;
    if (positionMs != null) {
      if (isValidMs(positionMs)) {
        publicMs = positionMs;
        gateMs = positionMs;
      } else {
        publicMs = 0;
        gateMs = -1;
      }
    }
    const unlocked = row => isVisible(row, safeEp, gateMs);
    const rankProfileMs = v => (isValidMs(v) ? v : Infinity);
    const rankFactMs = v => (isValidMs(v) ? v : 0);

    const nodes = [];
    const nodeIds = new Set();
    for (const ent of Array.isArray(pack.entities) ? pack.entities : []) {
      if (!unlocked(ent)) continue;
      nodeIds.add(ent.id);
      const aliases = (Array.isArray(ent.aliases) ? ent.aliases : []).filter(unlocked).map(a => a.alias);
      const profiles = (Array.isArray(ent.profiles) ? ent.profiles : [])
        .filter(unlocked)
        .sort((a, b) => {
          if (a.revealed_at_ep !== b.revealed_at_ep) return a.revealed_at_ep - b.revealed_at_ep;
          const ra = rankProfileMs(a.revealed_at_ms);
          const rb = rankProfileMs(b.revealed_at_ms);
          return ra === rb ? 0 : ra - rb;
        });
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
    for (const edge of Array.isArray(pack.edges) ? pack.edges : []) {
      if (!edge || !nodeIds.has(edge.source) || !nodeIds.has(edge.target)) continue;
      if (!isVisible({ revealed_at_ep: edge.valid_from_ep, revealed_at_ms: edge.valid_from_ms }, safeEp, gateMs)) continue;
      if (Number.isInteger(edge.valid_to_ep)) {
        if (edge.valid_to_ep < safeEp) continue;
        if (edge.valid_to_ep === safeEp && gateMs != null && isValidMs(edge.valid_to_ms) && edge.valid_to_ms < gateMs) continue;
      }
      edges.push({
        id: edge.id,
        source: edge.source,
        target: edge.target,
        relation: edge.relation,
        valid_from_ep: edge.valid_from_ep,
        valid_from_ms: isValidMs(edge.valid_from_ms) ? edge.valid_from_ms : null,
      });
    }

    const facts = (Array.isArray(pack.facts) ? pack.facts : [])
      .filter(unlocked)
      .slice()
      .sort((a, b) => (a.revealed_at_ep - b.revealed_at_ep) || (rankFactMs(a.revealed_at_ms) - rankFactMs(b.revealed_at_ms)))
      .map(f => ({
        id: f.id,
        revealed_at_ep: f.revealed_at_ep,
        revealed_at_ms: isValidMs(f.revealed_at_ms) ? f.revealed_at_ms : null,
        tags: Array.isArray(f.tags) ? f.tags : [],
        summary: f.summary,
      }));

    const foreshadowings = [];
    for (const fs of Array.isArray(pack.foreshadowings) ? pack.foreshadowings : []) {
      if (!fs) continue;
      const planted = isVisible({ revealed_at_ep: fs.planted_ep, revealed_at_ms: fs.planted_ms }, safeEp, gateMs);
      if (!planted) continue;
      const resolved = fs.resolved_ep != null &&
        isVisible({ revealed_at_ep: fs.resolved_ep, revealed_at_ms: fs.resolved_ms }, safeEp, gateMs);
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
      position_ms: publicMs,
      total_episodes: totalEps,
      nodes,
      edges,
      facts,
      foreshadowings,
    };
  }

  const api = {isVisible, playerPoint, scopeLabel, buildDossierSnapshot};
  root.DossierCore = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
