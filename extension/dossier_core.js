// Shared, progress-limited data for the dossier and watch assistant.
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

  const api = {isVisible, playerPoint, scopeLabel, buildDossierSnapshot};
  root.DossierCore = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
