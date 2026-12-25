// 离线追番战报卡生成与 PNG 导出工具（纯本地 Canvas 渲染，无任何外部请求）。
(function (root) {
  "use strict";

  function buildSummary({ rows = [], activity = {}, notes = {}, statuses = {}, period = 30, now = new Date() } = {}) {
    const planner = root.WatchPlanner || (typeof require === "function" ? require("./planner") : null);
    const shelf = root.WatchShelf || (typeof require === "function" ? require("./shelf") : null);
    const safeRows = Array.isArray(rows) ? rows.filter(r => r && typeof r === "object") : [];
    const safePeriod = Number.isInteger(period) && period > 0 ? period : 30;
    const nowDate = now instanceof Date && Number.isFinite(now.getTime()) ? now : (() => {
      const parsed = new Date(now);
      return Number.isFinite(parsed.getTime()) ? parsed : new Date();
    })();
    const stats = planner && shelf ? planner.summary(safeRows, activity, nowDate, safePeriod) : { daily: [], total: 0, active: 0, ranking: [] };

    let completedEps = 0;
    let finishedShows = 0;
    let holdShows = 0;
    let droppedShows = 0;
    let activeShows = 0;
    let pendingShows = 0;
    for (const row of safeRows) {
      const st = shelf ? shelf.stats(row) : null;
      if (st) completedEps += st.completed;
      const status = shelf?.statusOf(row,statuses,st);
      if (status === "dropped") droppedShows++;
      else if (status === "hold") holdShows++;
      else if (status === "pending") pendingShows++;
      else if (status === "done") finishedShows++;
      else activeShows++;
    }

    const validScore = value => (Number.isInteger(value) && value >= 1 && value <= 10 ? value : 0);
    const scored = [];
    for (const row of safeRows) {
      const entry = notes?.[row.key];
      const score = validScore(entry?.score);
      if (score > 0) {
        scored.push({
          key: row.key,
          title: String(row.title || ""),
          score,
          note: typeof entry.note === "string" ? entry.note.trim() : "",
        });
      }
    }
    scored.sort((a, b) => b.score - a.score || a.title.localeCompare(b.title, "zh"));
    const avgScore = scored.length
      ? Math.round((scored.reduce((s, r) => s + r.score, 0) / scored.length) * 10) / 10
      : null;

    const topRated = scored.slice(0, 3);
    const topWatched = stats.ranking.slice(0, 5).map(([row, ms]) => ({
      key: row.key,
      title: String(row.title || ""),
      ms,
      score: validScore(notes?.[row.key]?.score),
      status: statuses?.[row.key] || "",
    }));

    return {
      period: safePeriod,
      generatedDate: planner ? planner.dateKey(nowDate) : nowDate.toISOString().slice(0, 10),
      totalShows: safeRows.length,
      totalMs: stats.total,
      activeDays: stats.active,
      completedEps,
      finishedShows,
      holdShows,
      droppedShows,
      activeShows,
      pendingShows,
      ratedCount: scored.length,
      avgScore,
      topWatched,
      topRated,
    };
  }

  function formatDuration(ms) {
    if (typeof ms !== "number" || !Number.isFinite(ms) || ms <= 0) return "0 分钟";
    if (ms < 1000) return "不足 1 秒";
    const minutes = Math.floor(ms / 60000);
    if (minutes < 1) return Math.floor(ms / 1000) + " 秒";
    if (minutes < 60) return minutes + " 分钟";
    return Math.floor(minutes / 60) + " 小时 " + (minutes % 60) + " 分钟";
  }

  function sanitizeSingleLine(text) {
    return String(text ?? "")
      .replace(/[\r\n\t]+/g, " ")
      .replace(/\p{Cc}/gu, "")
      .trim();
  }

  function clipText(ctx, text, maxWidth) {
    const clean = sanitizeSingleLine(text);
    if (!clean) return "";
    if (!(maxWidth > 0)) return "";
    if (ctx.measureText(clean).width <= maxWidth) return clean;
    const chars = Array.from(clean);
    let lo = 0;
    let hi = chars.length;
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1;
      if (ctx.measureText(chars.slice(0, mid).join("") + "…").width <= maxWidth) {
        lo = mid;
      } else {
        hi = mid - 1;
      }
    }
    if (lo === 0) return ctx.measureText("…").width <= maxWidth ? "…" : "";
    return chars.slice(0, lo).join("") + "…";
  }

  function roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    if (typeof ctx.roundRect === "function") {
      ctx.roundRect(x, y, w, h, r);
      return;
    }
    // 兼容无原生 ctx.roundRect 的 Canvas 环境
    const cr = Math.max(0, Math.min(r, w / 2, h / 2));
    ctx.moveTo(x + cr, y);
    ctx.arcTo(x + w, y, x + w, y + h, cr);
    ctx.arcTo(x + w, y + h, x, y + h, cr);
    ctx.arcTo(x, y + h, x, y, cr);
    ctx.arcTo(x, y, x + w, y, cr);
    ctx.closePath();
  }

  function renderCanvas(canvas, summary) {
    canvas.width = 1080;
    canvas.height = 1350;
    const ctx = canvas.getContext("2d");
    if (!ctx) throw Error("当前环境不支持 Canvas 2D 渲染");
    ctx.textAlign = "left";
    ctx.textBaseline = "alphabetic";

    const safe = summary || {};
    const topWatched = Array.isArray(safe.topWatched) ? safe.topWatched.slice(0, 5) : [];
    const topRated = Array.isArray(safe.topRated) ? safe.topRated.slice(0, 3) : [];

    // 1. 深青渐层背景卡片
    const grad = ctx.createLinearGradient(0, 0, 1080, 1350);
    grad.addColorStop(0, "#0b2421");
    grad.addColorStop(0.55, "#112f2b");
    grad.addColorStop(1, "#081715");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, 1080, 1350);

    // 装饰光晕
    ctx.fillStyle = "rgba(162, 242, 210, 0.06)";
    ctx.beginPath();
    ctx.arc(930, 140, 260, 0, Math.PI * 2);
    ctx.fill();

    // 2. 头部标题栏
    ctx.fillStyle = "#a2f2d2";
    ctx.font = "bold 24px system-ui, 'Microsoft YaHei', sans-serif";
    ctx.fillText("SPOILERLOCK · 本机追番战报卡", 72, 94);
    ctx.fillStyle = "#ffffff";
    ctx.font = "bold 52px system-ui, 'Microsoft YaHei', sans-serif";
    ctx.fillText(clipText(ctx, `近 ${safe.period ?? 30} 天观影总览`, 936), 72, 160);
    ctx.fillStyle = "#b5d3cb";
    ctx.font = "24px system-ui, 'Microsoft YaHei', sans-serif";
    const parts = [`在看 ${safe.activeShows ?? 0}`];
    if (safe.pendingShows) parts.push(`待看 ${safe.pendingShows}`);
    parts.push(`已看完 ${safe.finishedShows ?? 0}`);
    if (safe.holdShows) parts.push(`搁置 ${safe.holdShows}`);
    if (safe.droppedShows) parts.push(`弃番 ${safe.droppedShows}`);
    ctx.fillText(
      clipText(ctx, `统计日期：${safe.generatedDate || ""}　·　共 ${safe.totalShows ?? 0} 部（${parts.join(" · ")}）`, 936),
      72,
      206,
    );

    // 3. 四宫格核心数据卡片
    const cards = [
      ["累计观看时长", formatDuration(safe.totalMs), true],
      ["活跃观影天数", `${safe.activeDays ?? 0} 天`, false],
      ["累计看完集数", `${safe.completedEps ?? 0} 集`, false],
      ["已看完 / 均分", `${safe.finishedShows ?? 0} 部` + (safe.avgScore != null ? ` · ★${safe.avgScore}` : ""), false],
    ];
    cards.forEach(([label, val, accent], idx) => {
      const col = idx % 2;
      const row = Math.floor(idx / 2);
      const x = 72 + col * 482;
      const y = 250 + row * 158;
      ctx.fillStyle = accent ? "#185148" : "#123430";
      roundRect(ctx, x, y, 454, 138, 22);
      ctx.fill();
      ctx.strokeStyle = accent ? "#47a88f" : "#284c47";
      ctx.lineWidth = 2;
      ctx.stroke();

      ctx.fillStyle = "#a8ccc3";
      ctx.font = "22px system-ui, 'Microsoft YaHei', sans-serif";
      ctx.fillText(label, x + 28, y + 48);
      ctx.fillStyle = "#ffffff";
      ctx.font = "bold 36px system-ui, 'Microsoft YaHei', sans-serif";
      ctx.fillText(clipText(ctx, val, 398), x + 28, y + 102);
    });

    // 4. Top 5 观看作品排行
    ctx.fillStyle = "#a2f2d2";
    ctx.font = "bold 28px system-ui, 'Microsoft YaHei', sans-serif";
    ctx.fillText("最常观看作品排行", 72, 622);
    const maxMs = Math.max(1, ...topWatched.map(w => (Number.isFinite(w?.ms) && w.ms > 0 ? w.ms : 0)));
    if (!topWatched.length) {
      ctx.fillStyle = "#88aba2";
      ctx.font = "24px system-ui, 'Microsoft YaHei', sans-serif";
      ctx.fillText(clipText(ctx, "近段时间内暂无前台播放时长记录，可开启时长统计自动累计。", 936), 72, 680);
    } else {
      topWatched.forEach((item, idx) => {
        const y = 656 + idx * 78;
        ctx.fillStyle = "#123430";
        roundRect(ctx, 72, y, 936, 62, 14);
        ctx.fill();
        const itemMs = Number.isFinite(item?.ms) && item.ms > 0 ? item.ms : 0;
        const barRatio = Math.max(0, Math.min(1, itemMs / maxMs));
        const barW = Math.max(24, Math.round(barRatio * 420));
        ctx.fillStyle = idx === 0 ? "#ff956d" : "#2c8c74";
        roundRect(ctx, 72, y, barW, 62, 14);
        ctx.fill();

        // 先测算右侧时长文本宽度，避免超长时长与左侧标题重叠
        ctx.font = "22px system-ui, 'Microsoft YaHei', sans-serif";
        const durText = formatDuration(itemMs);
        const durWidth = Math.ceil(ctx.measureText(durText).width);
        ctx.textAlign = "right";
        ctx.fillStyle = "#dcf5ed";
        ctx.fillText(durText, 984, y + 40);
        ctx.textAlign = "left";

        ctx.fillStyle = "#ffffff";
        ctx.font = "bold 24px system-ui, 'Microsoft YaHei', sans-serif";
        const scoreTag = Number.isInteger(item?.score) && item.score >= 1 && item.score <= 10 ? ` · ★${item.score}` : "";
        const titleMaxW = Math.max(120, 984 - 96 - durWidth - 28);
        ctx.fillText(clipText(ctx, `${idx + 1}. ${item?.title || ""}${scoreTag}`, titleMaxW), 96, y + 40);
      });
    }

    // 5. 本机评分精选与短评
    ctx.fillStyle = "#a2f2d2";
    ctx.font = "bold 28px system-ui, 'Microsoft YaHei', sans-serif";
    ctx.fillText("个人高分佳作与短评", 72, 1086);
    if (!topRated.length) {
      ctx.fillStyle = "#88aba2";
      ctx.font = "24px system-ui, 'Microsoft YaHei', sans-serif";
      ctx.fillText(clipText(ctx, "在「管理进度」中为喜欢的番剧打分和写短评，即刻生成高分墙。", 936), 72, 1140);
    } else {
      topRated.forEach((item, idx) => {
        const y = 1114 + idx * 54;
        ctx.fillStyle = "#ffd166";
        ctx.font = "bold 24px system-ui, 'Microsoft YaHei', sans-serif";
        const badgeText = `★ ${item?.score ?? 0}/10`;
        const badgeW = Math.ceil(ctx.measureText(badgeText).width);
        ctx.fillText(badgeText, 72, y + 26);

        // 根据评分徽章实际宽度动态计算标题起笔坐标与可用宽度，严格控制在 1008px 右边界内
        const textX = Math.max(192, 72 + badgeW + 20);
        const titleMaxW = Math.max(120, 1008 - textX);
        ctx.fillStyle = "#ffffff";
        ctx.font = "24px system-ui, 'Microsoft YaHei', sans-serif";
        const cleanNote = sanitizeSingleLine(item?.note);
        const suffix = cleanNote ? ` — “${cleanNote}”` : "";
        ctx.fillText(clipText(ctx, `${item?.title || ""}${suffix}`, titleMaxW), textX, y + 26);
      });
    }

    // 6. 底部水印
    ctx.strokeStyle = "#284c47";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(72, 1280);
    ctx.lineTo(1008, 1280);
    ctx.stroke();

    ctx.fillStyle = "#88aba2";
    ctx.font = "22px system-ui, 'Microsoft YaHei', sans-serif";
    ctx.fillText(clipText(ctx, "SpoilerLock · 100% 本机离线追番助手 & 端侧防剧透护盾", 936), 72, 1316);
    return canvas;
  }

  const api = { buildSummary, renderCanvas, formatDuration, clipText };
  root.WatchCard = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
