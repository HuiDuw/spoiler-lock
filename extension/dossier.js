// 纯离线无剧透剧情档案 & 动态角色关系图谱（支持 Node 单测与浏览器独立扩展页）。
(function (root) {
  "use strict";

  const {isVisible,playerPoint,scopeLabel,buildDossierSnapshot} = root.DossierCore || require("./dossier_core");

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
    const opts = options && typeof options === "object" ? options : {};
    const q = String(opts.query || "").normalize("NFKC").trim().toLowerCase();
    const rawFocusId = String(opts.focusNodeId || "").trim();
    const fsStatus = ["open", "resolved"].includes(opts.foreshadowStatus) ? opts.foreshadowStatus : "all";

    const allNodes = Array.isArray(snapshot.nodes) ? snapshot.nodes : [];
    const allEdges = Array.isArray(snapshot.edges) ? snapshot.edges : [];
    const allFacts = Array.isArray(snapshot.facts) ? snapshot.facts : [];
    const allFs = Array.isArray(snapshot.foreshadowings) ? snapshot.foreshadowings : [];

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
        const collision = allNodes.filter(
          n => n.id !== focusNode.id && String(n.name || "").normalize("NFKC").trim().startsWith(prefix)
        );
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
    return String(raw ?? "")
      // 移除 XML 1.0 非法控制字符，避免导出的 SVG 无法解析或 PNG 渲染失败。
      .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/g, "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function sanitizeFilenamePart(raw) {
    const cleaned = String(raw ?? "")
      .normalize("NFKC")
      .replace(/[^A-Za-z0-9_-]+/g, "_")
      .replace(/^_+|_+$/g, "")
      .slice(0, 64);
    return cleaned && cleaned !== ".." ? cleaned : "dossier";
  }

  function singleLine(raw) {
    return String(raw ?? "").replace(/\r?\n+/g, " ").trim();
  }

  function truncateCodePoints(raw, maxLen) {
    return Array.from(String(raw ?? "")).slice(0, maxLen).join("");
  }

  /**
   * 按 NFKC 归一化大小写无关拆分高亮片段，严格映射回原文码点且不触发正则注入或拆断代理对。
   */
  function splitHighlightSegments(text, query) {
    const source = String(text ?? "");
    const needle = String(query ?? "").normalize("NFKC").trim().toLowerCase();
    if (!source || !needle) return [{ text: source, match: false }];

    const chars = Array.from(source);
    let normText = "";
    const charIndexByNorm = [];
    for (let i = 0; i < chars.length; i++) {
      const part = chars[i].normalize("NFKC").toLowerCase();
      for (let j = 0; j < part.length; j++) charIndexByNorm.push(i);
      normText += part;
    }

    const ranges = [];
    let from = 0;
    while (from <= normText.length - needle.length) {
      const idx = normText.indexOf(needle, from);
      if (idx === -1) break;
      const startChar = charIndexByNorm[idx];
      const endChar = charIndexByNorm[idx + needle.length - 1] + 1;
      if (ranges.length && startChar <= ranges[ranges.length - 1][1]) {
        ranges[ranges.length - 1][1] = Math.max(ranges[ranges.length - 1][1], endChar);
      } else {
        ranges.push([startChar, endChar]);
      }
      from = idx + needle.length;
    }

    if (!ranges.length) return [{ text: source, match: false }];
    const segments = [];
    let cursor = 0;
    for (const [start, end] of ranges) {
      if (start > cursor) segments.push({ text: chars.slice(cursor, start).join(""), match: false });
      segments.push({ text: chars.slice(start, end).join(""), match: true });
      cursor = end;
    }
    if (cursor < chars.length) segments.push({ text: chars.slice(cursor).join(""), match: false });
    return segments;
  }

  function layoutGraphData(viewSnap, width = 680, height = 420, topPad = 0) {
    const W = Math.max(240, Math.round(Number(width) || 680));
    const H = Math.max(200, Math.round(Number(height) || 420));
    const padTop = Math.max(0, Math.min(H - 120, Math.round(Number(topPad) || 0)));
    const nodes = Array.isArray(viewSnap?.nodes) ? viewSnap.nodes.filter(Boolean) : [];
    const pos = new Map();
    if (!nodes.length) return { pos, placedEdges: [] };

    const nodeR = 26;
    const padX = Math.max(48, nodeR + 22);
    const padY = Math.max(42, nodeR + 18);
    const cx = Math.round(W / 2);
    const cy = Math.round(padTop + (H - padTop) / 2);
    const rx = Math.max(40, Math.min(Math.round((W - padX * 2) * 0.5), 110 + nodes.length * 14));
    const ry = Math.max(36, Math.min(Math.round((H - padTop - padY * 2) * 0.5), 90 + nodes.length * 8));

    nodes.forEach((n, idx) => {
      const angle = (-Math.PI / 2) + (2 * Math.PI * idx) / nodes.length;
      pos.set(n.id, {
        x: nodes.length === 1 ? cx : Math.round(cx + rx * Math.cos(angle)),
        y: nodes.length === 1 ? cy : Math.round(cy + ry * Math.sin(angle)),
      });
    });

    const clampPill = (x, y, pillW, pillH) => {
      const minX = Math.round(pillW / 2 + 8);
      const maxX = Math.max(minX, Math.round(W - pillW / 2 - 8));
      const minY = Math.round(padTop + pillH / 2 + 8);
      const maxY = Math.max(minY, Math.round(H - pillH / 2 - 8));
      return {
        x: Math.max(minX, Math.min(maxX, Math.round(x))),
        y: Math.max(minY, Math.min(maxY, Math.round(y))),
      };
    };

    const rectsOverlap = (ax, ay, aw, ah, bx, by, bw, bh, gap = 6) =>
      Math.abs(ax - bx) * 2 < (aw + bw + gap * 2) &&
      Math.abs(ay - by) * 2 < (ah + bh + gap * 2);

    const nodeBoxes = nodes.map(n => {
      const p = pos.get(n.id);
      return { id: n.id, x: p.x, y: p.y, w: nodeR * 2, h: nodeR * 2 };
    });

    // 统计无序节点对的平行边数量，以便对多条边分配对称弧线避免重叠。
    const rawEdges = (Array.isArray(viewSnap?.edges) ? viewSnap.edges : [])
      .filter(e => e && pos.has(e.source) && pos.has(e.target));
    const pairCounts = new Map();
    const pairSeen = new Map();
    for (const e of rawEdges) {
      const key = e.source === e.target
        ? `self:${e.source}`
        : (e.source < e.target ? `${e.source}\0${e.target}` : `${e.target}\0${e.source}`);
      pairCounts.set(key, (pairCounts.get(key) || 0) + 1);
    }

    const placedEdges = [];
    const placedBoxes = [];
    const scoreCandidate = (x, y, pillW, pillH) => {
      let score = 0;
      for (const box of placedBoxes) {
        if (rectsOverlap(x, y, pillW, pillH, box.x, box.y, box.w, box.h, 6)) {
          const ox = (pillW + box.w) / 2 + 6 - Math.abs(x - box.x);
          const oy = (pillH + box.h) / 2 + 6 - Math.abs(y - box.y);
          score += ox * oy * 4;
        }
      }
      for (const nb of nodeBoxes) {
        if (rectsOverlap(x, y, pillW, pillH, nb.x, nb.y, nb.w, nb.h, 4)) {
          const ox = (pillW + nb.w) / 2 + 4 - Math.abs(x - nb.x);
          const oy = (pillH + nb.h) / 2 + 4 - Math.abs(y - nb.y);
          score += ox * oy * 6;
        }
      }
      return score;
    };

    for (let idx = 0; idx < rawEdges.length; idx++) {
      const e = rawEdges[idx];
      const a = pos.get(e.source), b = pos.get(e.target);
      const isSelfLoop = e.source === e.target;
      const key = isSelfLoop
        ? `self:${e.source}`
        : (e.source < e.target ? `${e.source}\0${e.target}` : `${e.target}\0${e.source}`);
      const totalInPair = pairCounts.get(key) || 1;
      const ordinal = pairSeen.get(key) || 0;
      pairSeen.set(key, ordinal + 1);

      const text = truncateCodePoints(e.relation, 14);
      let estW = 14;
      for (const ch of text) estW += /[\u0000-\u00ff]/.test(ch) ? 6.5 : 11.2;
      const pillW = Math.max(38, Math.round(estW));
      const pillH = 19;

      let pathD = null;
      let baseX;
      let baseY;
      let nx = 0;
      let ny = -1;
      let tx = 1;
      let ty = 0;

      if (isSelfLoop) {
        const vx = a.x - cx;
        const vy = a.y - cy;
        const vLen = Math.hypot(vx, vy) || 1;
        const dirX = Math.hypot(vx, vy) < 1 ? 0 : vx / vLen;
        const dirY = Math.hypot(vx, vy) < 1 ? -1 : vy / vLen;
        const perpX = -dirY;
        const perpY = dirX;
        const loopReach = 54 + ordinal * 24;
        const spread = 24 + ordinal * 10;
        const c1x = Math.round(a.x + dirX * loopReach + perpX * spread);
        const c1y = Math.round(a.y + dirY * loopReach + perpY * spread);
        const c2x = Math.round(a.x + dirX * loopReach - perpX * spread);
        const c2y = Math.round(a.y + dirY * loopReach - perpY * spread);
        pathD = `M ${a.x} ${a.y} C ${c1x} ${c1y}, ${c2x} ${c2y}, ${a.x} ${a.y}`;
        baseX = a.x + dirX * (loopReach * 0.78);
        baseY = a.y + dirY * (loopReach * 0.78);
        nx = dirX;
        ny = dirY;
        tx = perpX;
        ty = perpY;
      } else {
        const dx = b.x - a.x, dy = b.y - a.y;
        const len = Math.hypot(dx, dy) || 1;
        tx = dx / len;
        ty = dy / len;
        nx = -dy / len;
        ny = dx / len;
        if (totalInPair > 1) {
          const offsetStep = 30;
          const centered = ordinal - (totalInPair - 1) / 2;
          const curveOffset = Math.round(centered * offsetStep * 2);
          const qx = Math.round((a.x + b.x) / 2 + nx * curveOffset);
          const qy = Math.round((a.y + b.y) / 2 + ny * curveOffset);
          pathD = `M ${a.x} ${a.y} Q ${qx} ${qy} ${b.x} ${b.y}`;
          baseX = 0.25 * a.x + 0.5 * qx + 0.25 * b.x;
          baseY = 0.25 * a.y + 0.5 * qy + 0.25 * b.y;
        } else {
          const t = idx % 2 === 0 ? 0.5 : 0.44;
          baseX = a.x + dx * t;
          baseY = a.y + dy * t;
        }
      }

      const start = clampPill(baseX, baseY, pillW, pillH);
      let best = { x: start.x, y: start.y, score: scoreCandidate(start.x, start.y, pillW, pillH) };
      if (best.score > 0) {
        const ringOffsets = [
          [0, 24], [0, -24], [28, 0], [-28, 0],
          [0, 48], [0, -48], [32, 24], [-32, 24], [32, -24], [-32, -24],
          [0, 72], [0, -72], [56, 0], [-56, 0],
          [54, 34], [-54, 34], [54, -34], [-54, -34],
        ];
        for (const [nOff, tOff] of ringOffsets) {
          const cand = clampPill(baseX + nx * nOff + tx * tOff, baseY + ny * nOff + ty * tOff, pillW, pillH);
          const sc = scoreCandidate(cand.x, cand.y, pillW, pillH);
          if (sc < best.score) {
            best = { x: cand.x, y: cand.y, score: sc };
            if (sc === 0) break;
          }
        }
      }

      placedBoxes.push({ x: best.x, y: best.y, w: pillW, h: pillH });
      placedEdges.push({
        edge: e,
        a,
        b,
        mx: best.x,
        my: best.y,
        label: text,
        pillW,
        pillH,
        pathD,
        isSelfLoop,
      });
    }
    return { pos, placedEdges };
  }

  /**
   * 严格仅基于已锁死快照构建可独立保存的矢量关系图 SVG（绝不引入未解锁内容）。
   */
  function buildExportSvgMarkup(viewSnap, options = {}) {
    const W = Math.max(320, Math.min(4096, Math.round(Number(options?.width) || 960)));
    const H = Math.max(240, Math.min(4096, Math.round(Number(options?.height) || 620)));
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

    if (!viewSnap.nodes.length) {
      out.push(
        `<text x="${Math.round(W / 2)}" y="${Math.round(H / 2)}" text-anchor="middle" ` +
        `font-family="system-ui,Microsoft YaHei,sans-serif" font-size="15" fill="#a6c4bd">当前进度暂无已解锁角色档案</text>`
      );
    }

    for (const item of placedEdges) {
      const active = !hasFocus || focusEdgeSet.has(item.edge.id);
      const stroke = active ? "#5dd3b4" : "#224640";
      const sw = active ? "2.4" : "1.3";
      const so = active ? "0.9" : "0.3";
      if (item.pathD) {
        out.push(
          `<path d="${item.pathD}" fill="none" stroke="${stroke}" stroke-width="${sw}" stroke-opacity="${so}"/>`
        );
      } else {
        out.push(
          `<line x1="${item.a.x}" y1="${item.a.y}" x2="${item.b.x}" y2="${item.b.y}" ` +
          `stroke="${stroke}" stroke-width="${sw}" stroke-opacity="${so}"/>`
        );
      }
    }
    for (const item of placedEdges) {
      const active = !hasFocus || focusEdgeSet.has(item.edge.id);
      out.push(
        `<rect x="${Math.round(item.mx - item.pillW / 2)}" y="${Math.round(item.my - item.pillH / 2)}" width="${item.pillW}" height="${item.pillH}" ` +
        `rx="6" fill="#0a1f1c" fill-opacity="${active ? "0.92" : "0.55"}" stroke="${active ? "#2f645b" : "#1c3b36"}" stroke-width="1"/>`
      );
      out.push(
        `<text x="${item.mx}" y="${item.my + 4}" text-anchor="middle" font-family="system-ui,Microsoft YaHei,sans-serif" ` +
        `font-size="11.5" fill="${active ? "#ffad85" : "#4b716b"}" opacity="${active ? "1" : "0.5"}">${escXml(item.label)}</text>`
      );
    }
    for (const n of viewSnap.nodes) {
      const p = n && pos.get(n.id);
      if (!p) continue;
      const isSelected = viewSnap.focusNodeId === n.id;
      const isNeighbor = !hasFocus || focusSet.has(n.id);
      out.push(`<g opacity="${isNeighbor ? "1" : "0.35"}">`);
      out.push(
        `<circle cx="${p.x}" cy="${p.y}" r="${isSelected ? 30 : 25}" fill="${isSelected ? "#1e5b51" : "#123a35"}" ` +
        `stroke="${isSelected ? "#ffad85" : (hasFocus && isNeighbor ? "#5dd3b4" : "#a2f2d2")}" stroke-width="${isSelected ? 3.2 : 2.2}"/>`
      );
      out.push(
        `<text x="${p.x}" y="${p.y + 4}" text-anchor="middle" font-family="system-ui,Microsoft YaHei,sans-serif" ` +
        `font-size="13" font-weight="bold" fill="#ffffff">${escXml(truncateCodePoints(n.name, 6))}</text>`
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
      `# 《${singleLine(snapshot.title || "未命名作品")}》无剧透剧情档案（截至 ${epTag}）`,
      "",
      `> 由 SpoilerLock 纯本地生成 · 角色 ${(snapshot.nodes || []).length} 名 · 关系 ${(snapshot.edges || []).length} 条 · 事实 ${(snapshot.facts || []).length} 条`,
      "",
      "## 已解锁角色",
    ];
    if (snapshot.nodes && snapshot.nodes.length) {
      for (const n of snapshot.nodes) {
        const cleanAliases = Array.isArray(n.aliases) ? n.aliases.map(singleLine).filter(Boolean) : [];
        const aliasStr = cleanAliases.length ? `（别名：${cleanAliases.join("、")}）` : "";
        lines.push(`- **${singleLine(n.name)}**${aliasStr}：${singleLine(n.summary) || "暂未补充档案"}`);
      }
    } else {
      lines.push("- 暂无已解锁角色");
    }
    lines.push("", "## 当前人物关系");
    if (snapshot.edges && snapshot.edges.length) {
      const nameMap = new Map((snapshot.nodes || []).map(n => [n.id, singleLine(n.name)]));
      for (const e of snapshot.edges) {
        lines.push(`- ${nameMap.get(e.source) || singleLine(e.source)} —[${singleLine(e.relation)}]→ ${nameMap.get(e.target) || singleLine(e.target)}`);
      }
    } else {
      lines.push("- 暂无已解锁人物关系");
    }
    lines.push("", "## 已发生关键剧情");
    if (snapshot.facts && snapshot.facts.length) {
      for (const f of snapshot.facts) {
        const epNum = Number.isInteger(f.revealed_at_ep) ? f.revealed_at_ep : 0;
        lines.push(`- **[EP${String(epNum).padStart(2, "0")}]** ${singleLine(f.summary)}`);
      }
    } else {
      lines.push("- 暂无已解锁剧情事实");
    }
    lines.push("", "## 伏笔追踪");
    if (snapshot.foreshadowings && snapshot.foreshadowings.length) {
      for (const fs of snapshot.foreshadowings) {
        const title = singleLine(fs.title);
        const planted = singleLine(fs.planted_desc);
        if (fs.status === "resolved") {
          const resolvedDesc = singleLine(fs.resolved_desc);
          const reveal = resolvedDesc ? ` → 揭晓：${resolvedDesc}` : "";
          lines.push(`- [已回收 · EP${fs.resolved_ep}] **${title}**：${planted}${reveal}`);
        } else {
          lines.push(`- [悬而未决 · EP${fs.planted_ep} 埋设] **${title}**：${planted}`);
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
    const gateMs = positionMs == null
      ? null
      : (typeof positionMs === "number" && Number.isFinite(positionMs) && positionMs >= 0 ? positionMs : -1);
    const newNodeIds = snap.nodes.filter(n => n.revealed_at_ep === ep).map(n => n.id);
    const newAliases = [];
    for (const node of snap.nodes) {
      const rawEnt = (pack.entities || []).find(e => e.id === node.id);
      if (!rawEnt) continue;
      for (const al of rawEnt.aliases || []) {
        if (al.revealed_at_ep === ep && isVisible(al, ep, gateMs)) {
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

  const api = {
    isVisible,
    playerPoint,
    scopeLabel,
    buildDossierSnapshot,
    filterDossierSnapshot,
    layoutGraphData,
    splitHighlightSegments,
    sanitizeFilenamePart,
    buildExportSvgMarkup,
    exportDossierMarkdown,
    computeEpisodeDelta,
  };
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
  let statusNoticeOwner = "";
  let copyMdResetTimer = null;
  let pngExporting = false;
  const pendingObjectUrls = new Set();

  function showStatus(msg, kind = "info", owner = "link") {
    const el = $("statusMsg");
    if (!el) return;
    statusNoticeOwner = owner;
    el.dataset.kind = kind;
    el.textContent = msg;
    el.hidden = false;
  }

  function clearStatus(owner = "") {
    const el = $("statusMsg");
    if (!el) return;
    if (owner && statusNoticeOwner !== owner) return;
    statusNoticeOwner = "";
    delete el.dataset.kind;
    el.textContent = "";
    el.hidden = true;
  }

  function appendHighlighted(container, text, query) {
    const segments = splitHighlightSegments(text, query);
    for (const seg of segments) {
      if (!seg.text) continue;
      if (seg.match) {
        const mark = document.createElement("mark");
        mark.className = "sl-hl";
        mark.textContent = seg.text;
        container.appendChild(mark);
      } else {
        container.appendChild(document.createTextNode(seg.text));
      }
    }
  }

  function revokeTrackedObjectUrl(entry) {
    if (!entry) return;
    clearTimeout(entry.timer);
    if (pendingObjectUrls.delete(entry)) {
      try { URL.revokeObjectURL(entry.url); } catch {}
    }
  }

  function flushObjectUrls() {
    for (const entry of Array.from(pendingObjectUrls)) revokeTrackedObjectUrl(entry);
    if (copyMdResetTimer) {
      clearTimeout(copyMdResetTimer);
      copyMdResetTimer = null;
    }
  }

  window.addEventListener("pagehide", flushObjectUrls);

  function renderGraph(viewSnap) {
    const svg = $("graphSvg");
    const activeEl = document.activeElement;
    const prevKeyboardNodeId = activeEl && svg.contains(activeEl)
      ? activeEl.getAttribute("data-node-id")
      : null;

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
      const edgeEl = document.createElementNS(SVG_NS, item.pathD ? "path" : "line");
      if (item.pathD) {
        edgeEl.setAttribute("d", item.pathD);
        edgeEl.setAttribute("fill", "none");
      } else {
        edgeEl.setAttribute("x1", item.a.x);
        edgeEl.setAttribute("y1", item.a.y);
        edgeEl.setAttribute("x2", item.b.x);
        edgeEl.setAttribute("y2", item.b.y);
      }
      edgeEl.setAttribute("stroke", active ? "#5dd3b4" : "#224640");
      edgeEl.setAttribute("stroke-width", active ? "2.2" : "1.2");
      edgeEl.setAttribute("stroke-opacity", active ? "0.9" : "0.28");
      svg.appendChild(edgeEl);
    }

    for (const item of placedEdges) {
      const e = item.edge;
      const active = !hasFocus || focusEdgeSet.has(e.id);
      const pillGroup = document.createElementNS(SVG_NS, "g");
      const tip = document.createElementNS(SVG_NS, "title");
      tip.textContent = String(e.relation || "");
      pillGroup.appendChild(tip);

      const pill = document.createElementNS(SVG_NS, "rect");
      pill.setAttribute("class", "edge-pill");
      pill.setAttribute("x", String(Math.round(item.mx - item.pillW / 2)));
      pill.setAttribute("y", String(Math.round(item.my - item.pillH / 2)));
      pill.setAttribute("width", String(item.pillW));
      pill.setAttribute("height", String(item.pillH));
      pill.setAttribute("rx", "6");
      pill.setAttribute("fill", "#0a1f1c");
      pill.setAttribute("fill-opacity", active ? "0.9" : "0.5");
      pill.setAttribute("stroke", active ? "#2d5f56" : "#1b3a35");
      pill.setAttribute("stroke-width", "1");

      const label = document.createElementNS(SVG_NS, "text");
      label.setAttribute("x", item.mx);
      label.setAttribute("y", item.my + 4);
      label.setAttribute("text-anchor", "middle");
      label.setAttribute("font-size", "11");
      label.setAttribute("fill", active ? "#ffad85" : "#4b716b");
      label.setAttribute("opacity", active ? "1" : "0.45");
      label.textContent = item.label;
      pillGroup.append(pill, label);
      svg.appendChild(pillGroup);
    }

    const nodeEls = [];
    for (let idx = 0; idx < nodes.length; idx++) {
      const n = nodes[idx];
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

      const tip = document.createElementNS(SVG_NS, "title");
      tip.textContent = n.aliases && n.aliases.length ? `${n.name}（${n.aliases.join("、")}）` : n.name;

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
      nameEl.textContent = truncateCodePoints(n.name, 5);

      const toggleNodeFocus = () => {
        selectedNodeId = selectedNodeId === n.id ? null : n.id;
        renderCurrent();
      };
      g.append(tip, circle, nameEl);
      g.addEventListener("click", toggleNodeFocus);
      g.addEventListener("keydown", e => {
        if (e.isComposing || e.keyCode === 229) return;
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          toggleNodeFocus();
          return;
        }
        if (e.altKey || e.ctrlKey || e.metaKey || nodeEls.length <= 1) return;
        let nextIdx = -1;
        if (e.key === "ArrowRight" || e.key === "ArrowDown") nextIdx = (idx + 1) % nodeEls.length;
        else if (e.key === "ArrowLeft" || e.key === "ArrowUp") nextIdx = (idx - 1 + nodeEls.length) % nodeEls.length;
        else if (e.key === "Home") nextIdx = 0;
        else if (e.key === "End") nextIdx = nodeEls.length - 1;
        if (nextIdx >= 0) {
          e.preventDefault();
          e.stopPropagation();
          nodeEls[nextIdx].focus();
        }
      });
      nodeEls.push(g);
      svg.appendChild(g);
    }

    // 重绘 SVG 后恢复键盘焦点，避免回车聚焦/取消聚焦后焦点丢失回 body。
    if (prevKeyboardNodeId) {
      const targetIdx = nodes.findIndex(n => n.id === prevKeyboardNodeId);
      if (targetIdx >= 0) nodeEls[targetIdx].focus();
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
    appendHighlighted(title, node.name, searchQuery);
    title.appendChild(document.createTextNode(`（EP${String(node.revealed_at_ep).padStart(2, "0")} 登场）`));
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
    if (node.aliases.length) {
      aliases.appendChild(document.createTextNode("已解锁别名："));
      appendHighlighted(aliases, node.aliases.join("、"), searchQuery);
    } else {
      aliases.textContent = "暂无已解锁别名";
    }
    const summary = document.createElement("p");
    appendHighlighted(summary, node.summary, searchQuery);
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
        appendHighlighted(tags, (f.tags || []).slice(0, 3).join(" · "), searchQuery);
        const body = document.createElement("div");
        appendHighlighted(body, f.summary, searchQuery);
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
      appendHighlighted(title, fs.title, searchQuery);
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
      const fsText = fs.status === "resolved" && fs.resolved_desc
        ? `${fs.planted_desc} → 揭晓：${fs.resolved_desc}`
        : fs.planted_desc;
      appendHighlighted(body, fsText, searchQuery);
      head.append(title, right);
      card.append(head, body);
      fsEl.appendChild(card);
    }
  }

  function safeTotalEpisodes(pack) {
    const raw = Number(pack && pack.total_episodes);
    return Number.isFinite(raw) && raw >= 1 ? Math.floor(raw) : 1;
  }

  function renderCurrent() {
    const pack = packs[currentPackId];
    if (!pack) return;
    const totalEps = safeTotalEpisodes(pack);
    const slider = $("epSlider");
    slider.max = String(totalEps);
    requestedEp = Math.max(1, Math.min(Math.floor(Number(requestedEp) || 1), totalEps));
    slider.value = String(requestedEp);
    // Moving the slider or pressing an arrow may preview a target, never new content.
    const safeLimitEp = Math.max(1, Math.min(limit.episode, totalEps));
    const currentEp = Math.min(requestedEp, safeLimitEp);
    const currentMs = currentEp === safeLimitEp ? limit.ms : null;
    const pending = requestedEp > currentEp;
    $("prevEpBtn").disabled = requestedEp <= 1;
    $("nextEpBtn").disabled = requestedEp >= totalEps;
    $("epLabel").textContent = `EP${String(currentEp).padStart(2, "0")} / ${totalEps}`;
    $("msLabel").textContent = currentMs != null ? `· ${(currentMs / 1000).toFixed(1)} 秒` : "· 集末";
    $("lockBadge").textContent = `${scopeNames[limit.source]} · 《${pack.title}》 EP${String(currentEp).padStart(2, "0")}`;
    $("progressHint").textContent = pending ? `选中第 ${requestedEp} 集，确认后将显示后续剧情。` :
      limit.source === "start" ? "暂无可确认的连续进度，从第 1 集 0 秒开始。" :
      currentMs != null ? "本集仅展示已到时间点的内容。" : "调整档案范围不会修改片单。";
    $("revealEpBtn").hidden = !pending && currentMs == null;
    $("revealEpBtn").textContent = `显示至第 ${requestedEp} 集末`;
    $("resetEpBtn").hidden = limit.source !== "manual" && requestedEp === safeLimitEp;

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
    const packKeys = ["customPacks", "hubPacks", "hubCatalog"];
    const allSyncKeys = [...packKeys, ...watchKeys];
    const [registry, builtIn] = await Promise.all([
      fetch(chrome.runtime.getURL("assets/registry.json")).then(r => r.json()),
      fetch(chrome.runtime.getURL("assets/packs_bundle.json")).then(r => r.json()).catch(() => ({})),
    ]);
    const stored = await chrome.storage.local.get(allSyncKeys);
    packs = SpoilerHub.merge(builtIn, stored, registry);
    let entries = SpoilerHub.latest(registry, stored.hubCatalog).packs;
    const list = Object.values(packs);
    if (!list.length) {
      showStatus("暂无已启用的知识包。", "warn", "empty");
      return;
    }
    const params = new URLSearchParams(location.search);
    const reqPack = params.get("pack") || "";
    currentPackId = Object.hasOwn(packs, reqPack) ? reqPack : list[0].pack_id;
    const start = {episode:1,ms:0,source:"start"};
    let unconfirmedPack = (params.has("pack") && !Object.hasOwn(packs, reqPack)) ||
      (!reqPack && ["ep","ms","end"].some(k => params.has(k))) || params.getAll("pack").length > 1;
    let hasInvalidPoint = false;
    function initialLimit() {
      hasInvalidPoint = false;
      if (unconfirmedPack) return start;
      const pack = packs[currentPackId];
      if (currentPackId === reqPack && ["ep","ms","end"].some(k => params.has(k))) {
        const point = playerPoint(params, pack);
        if (point) return {...point, source:"player"};
        hasInvalidPoint = true;
        return start;
      }
      const point = WatchShelf.dossierProgress(pack, stored, entries);
      return point ? {...point, source:"watch"} : start;
    }
    limit = initialLimit();
    if (unconfirmedPack) {
      showStatus("未能确认链接中的作品，请在上方重新选择。", "warn", "link");
    } else if (hasInvalidPoint) {
      showStatus("链接中的集数或时间点无效，已安全回退至起点保护。", "warn", "link");
    }
    requestedEp = limit.episode;

    $("packSelect").replaceChildren(...list.map(p => new Option(`${p.title} (${safeTotalEpisodes(p)}集)`, p.pack_id)));
    $("packSelect").value = currentPackId;
    function resetLimit() {
      limit = initialLimit();
      requestedEp = limit.episode;
      selectedNodeId = null;
      if (hasInvalidPoint) {
        showStatus("链接中的集数或时间点无效，已安全回退至起点保护。", "warn", "link");
      }
      renderCurrent();
    }
    $("packSelect").onchange = () => {
      currentPackId = $("packSelect").value;
      unconfirmedPack = false;
      hasInvalidPoint = false;
      clearStatus();
      resetLimit();
    };
    $("resetEpBtn").onclick = resetLimit;
    $("revealEpBtn").onclick = () => {
      limit = {episode:requestedEp, ms:null, source:"manual"};
      renderCurrent();
    };
    chrome.storage.onChanged.addListener((changes,area) => {
      if (area !== "local" || !allSyncKeys.some(key => changes[key])) return;
      for (const key of allSyncKeys) if (changes[key]) stored[key] = changes[key].newValue;
      const packChanged = packKeys.some(key => changes[key]);
      if (packChanged) {
        packs = SpoilerHub.merge(builtIn, stored, registry);
        entries = SpoilerHub.latest(registry, stored.hubCatalog).packs;
        const nextList = Object.values(packs);
        if (!nextList.length) {
          currentPackId = "";
          lastViewSnap = null;
          $("packSelect").replaceChildren();
          showStatus("暂无已启用的知识包。", "warn", "empty");
          return;
        }
        if (!Object.hasOwn(packs, currentPackId)) {
          currentPackId = nextList[0].pack_id;
          unconfirmedPack = true;
          limit = start;
          requestedEp = 1;
          selectedNodeId = null;
          showStatus("当前作品的知识包已变更或移除，已安全切换并回退至起点保护。", "warn", "link");
        }
        $("packSelect").replaceChildren(...nextList.map(p => new Option(`${p.title} (${safeTotalEpisodes(p)}集)`, p.pack_id)));
        $("packSelect").value = currentPackId;
        const totalEps = safeTotalEpisodes(packs[currentPackId]);
        if (limit.episode > totalEps) {
          limit = { ...limit, episode: totalEps, ms: 0 };
        }
        requestedEp = Math.max(1, Math.min(requestedEp, totalEps));
        // 若正在查看手动/播放器进度且发生知识包热修复，仍需重绘以应用最新防剧透规则。
        if (limit.source === "player" || limit.source === "manual") {
          renderCurrent();
          return;
        }
      }
      if (limit.source === "player" || limit.source === "manual") return;
      const next = initialLimit();
      if (!packChanged && next.episode === limit.episode && next.ms === limit.ms && next.source === limit.source) return;
      requestedEp = requestedEp === limit.episode ? next.episode : Math.min(requestedEp, next.episode);
      limit = next;
      renderCurrent();
    });
    $("epSlider").oninput = () => {
      const pack = packs[currentPackId];
      const totalEps = safeTotalEpisodes(pack);
      const val = Number($("epSlider").value);
      requestedEp = Number.isFinite(val) ? Math.max(1, Math.min(Math.floor(val), totalEps)) : 1;
      renderCurrent();
    };
    const stepEpisode = deltaEp => {
      const pack = packs[currentPackId];
      if (!pack) return;
      const totalEps = safeTotalEpisodes(pack);
      requestedEp = Math.max(1, Math.min(requestedEp + deltaEp, totalEps));
      renderCurrent();
    };
    if ($("prevEpBtn")) $("prevEpBtn").onclick = () => stepEpisode(-1);
    if ($("nextEpBtn")) $("nextEpBtn").onclick = () => stepEpisode(1);
    document.addEventListener("keydown", e => {
      if (e.isComposing || e.keyCode === 229) return;
      if (e.key === "Escape" && selectedNodeId) {
        selectedNodeId = null;
        renderCurrent();
        return;
      }
      const active = document.activeElement;
      const tag = active?.tagName;
      if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA" || active?.isContentEditable) return;
      if (e.altKey || e.ctrlKey || e.metaKey) return;
      if (e.key === "/") {
        e.preventDefault();
        $("dossierSearch")?.focus();
        return;
      }
      if (active?.closest?.("#graphSvg")) return;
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

    const buildExportFilename = (snap, ext) =>
      `spoilerlock-dossier-${sanitizeFilenamePart(snap.pack_id)}-ep${String(snap.episode).padStart(2, "0")}.${ext}`;

    const downloadBlob = (blob, filename) => {
      let entry = null;
      try {
        const url = URL.createObjectURL(blob);
        entry = { url, timer: null };
        pendingObjectUrls.add(entry);
        const a = document.createElement("a");
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        try {
          a.click();
        } finally {
          a.remove();
        }
        entry.timer = setTimeout(() => revokeTrackedObjectUrl(entry), 10000);
        clearStatus("export");
        return true;
      } catch {
        if (entry) revokeTrackedObjectUrl(entry);
        showStatus("导出失败，请重试或检查浏览器下载权限。", "error", "export");
        return false;
      }
    };

    if ($("exportSvgBtn")) {
      $("exportSvgBtn").addEventListener("click", () => {
        if (!lastViewSnap) return;
        const svgText = buildExportSvgMarkup(lastViewSnap);
        if (!svgText) {
          showStatus("当前快照无法生成 SVG。", "error", "export");
          return;
        }
        const name = buildExportFilename(lastViewSnap, "svg");
        downloadBlob(new Blob([svgText], { type: "image/svg+xml;charset=utf-8" }), name);
      });
    }

    if ($("exportPngBtn")) {
      $("exportPngBtn").addEventListener("click", () => {
        const snap = lastViewSnap;
        if (!snap || pngExporting) return;
        const svgText = buildExportSvgMarkup(snap, { width: 960, height: 620 });
        if (!svgText) {
          showStatus("当前快照无法生成 PNG。", "error", "export");
          return;
        }
        pngExporting = true;
        const btn = $("exportPngBtn");
        btn.disabled = true;
        let svgUrl = "";
        let released = false;
        const release = () => {
          if (released) return;
          released = true;
          pngExporting = false;
          if ($("exportPngBtn")) $("exportPngBtn").disabled = false;
          if (svgUrl) {
            try { URL.revokeObjectURL(svgUrl); } catch {}
            svgUrl = "";
          }
        };
        try {
          const svgBlob = new Blob([svgText], { type: "image/svg+xml;charset=utf-8" });
          svgUrl = URL.createObjectURL(svgBlob);
          const img = new Image();
          img.onload = () => {
            const canvas = document.createElement("canvas");
            try {
              canvas.width = 1920;
              canvas.height = 1240;
              const ctx2d = canvas.getContext("2d");
              if (!ctx2d) {
                release();
                showStatus("无法初始化画布，请改用「导出 SVG」。", "error", "export");
                return;
              }
              ctx2d.scale(2, 2);
              ctx2d.drawImage(img, 0, 0, 960, 620);
              const name = buildExportFilename(snap, "png");
              canvas.toBlob(blob => {
                canvas.width = 0;
                canvas.height = 0;
                release();
                if (!blob) {
                  showStatus("PNG 编码失败，请改用「导出 SVG」。", "error", "export");
                  return;
                }
                downloadBlob(blob, name);
              }, "image/png");
            } catch {
              canvas.width = 0;
              canvas.height = 0;
              release();
              showStatus("PNG 导出失败，请改用「导出 SVG」。", "error", "export");
            }
          };
          img.onerror = () => {
            release();
            showStatus("SVG 渲染为图片失败，请改用「导出 SVG」。", "error", "export");
          };
          img.src = svgUrl;
        } catch {
          release();
          showStatus("PNG 导出失败，请改用「导出 SVG」。", "error", "export");
        }
      });
    }

    if ($("exportMdBtn")) {
      $("exportMdBtn").addEventListener("click", () => {
        if (!lastViewSnap) return;
        const md = exportDossierMarkdown(lastViewSnap);
        if (!md) {
          showStatus("当前快照无法生成 Markdown 笔记。", "error", "export");
          return;
        }
        const name = buildExportFilename(lastViewSnap, "md");
        downloadBlob(new Blob([md], { type: "text/markdown;charset=utf-8" }), name);
      });
    }

    if ($("copyMdBtn")) {
      $("copyMdBtn").addEventListener("click", async () => {
        const snap = lastViewSnap;
        if (!snap) return;
        const btn = $("copyMdBtn");
        const md = exportDossierMarkdown(snap);
        if (!md) {
          showStatus("当前快照无法生成 Markdown 笔记。", "error", "export");
          return;
        }
        try {
          if (!navigator.clipboard || typeof navigator.clipboard.writeText !== "function") {
            throw new Error("clipboard unavailable");
          }
          await navigator.clipboard.writeText(md);
          clearStatus("export");
          btn.textContent = "已复制 ✓";
          if (copyMdResetTimer) clearTimeout(copyMdResetTimer);
          copyMdResetTimer = setTimeout(() => {
            copyMdResetTimer = null;
            if ($("copyMdBtn")) $("copyMdBtn").textContent = "复制笔记 MD";
          }, 1800);
        } catch {
          showStatus("复制失败，请使用「导出笔记 MD」下载文件。", "error", "export");
        }
      });
    }
    renderCurrent();
  }

  document.addEventListener("DOMContentLoaded", () => {
    init().catch(err => {
      showStatus("加载档案失败：" + (err?.message || err), "error", "init");
    });
  });
})(globalThis);
