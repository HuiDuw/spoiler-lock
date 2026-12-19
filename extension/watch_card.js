// 离线追番战报卡生成与 PNG 导出工具（纯本地 Canvas 渲染，无任何外部请求）。
(function (root) {
  "use strict";

  function buildSummary({ rows = [], activity = {}, notes = {}, statuses = {}, period = 30, now = new Date() }) {
    const planner = root.WatchPlanner || (typeof require === "function" ? require("./planner") : null);
    const shelf = root.WatchShelf || (typeof require === "function" ? require("./shelf") : null);
    const stats = planner && shelf ? planner.summary(rows, activity, now, period) : { daily: [], total: 0, active: 0, ranking: [] };

    let completedEps = 0;
    let finishedShows = 0;
    let holdShows = 0;
    let droppedShows = 0;
    let activeShows = 0;
    let pendingShows = 0;
    for (const row of rows) {
      const st = shelf ? shelf.stats(row) : null;
      if (st) completedEps += st.completed;
      const status = shelf?.statusOf(row,statuses,st);
      if (status === "dropped") droppedShows++;
      else if (status === "hold") holdShows++;
      else if (status === "pending") pendingShows++;
      else if (status === "done") finishedShows++;
      else activeShows++;
    }

    const scored = [];
    for (const row of rows) {
      const entry = notes?.[row.key];
      if (entry && Number.isInteger(entry.score) && entry.score > 0) {
        scored.push({
          key: row.key,
          title: row.title,
          score: entry.score,
          note: entry.note || "",
        });
      }
    }
    scored.sort((a, b) => b.score - a.score || a.title.localeCompare(b.title));
    const avgScore = scored.length
      ? Math.round((scored.reduce((s, r) => s + r.score, 0) / scored.length) * 10) / 10
      : null;

    const topRated = scored.slice(0, 3);
    const topWatched = stats.ranking.slice(0, 5).map(([row, ms]) => ({
      key: row.key,
      title: row.title,
      ms,
      score: notes?.[row.key]?.score || 0,
      status: statuses?.[row.key] || "",
    }));

    return {
      period,
      generatedDate: planner ? planner.dateKey(now) : new Date(now).toISOString().slice(0, 10),
      totalShows: rows.length,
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
    const minutes = Math.floor(ms / 60000);
    if (!ms) return "0 分钟";
    if (minutes < 1) return Math.max(1, Math.floor(ms / 1000)) + " 秒";
    if (minutes < 60) return minutes + " 分钟";
    return Math.floor(minutes / 60) + " 小时 " + (minutes % 60) + " 分钟";
  }

  function clipText(ctx, text, maxWidth) {
    const chars = Array.from(String(text || ""));
    if (ctx.measureText(chars.join("")).width <= maxWidth) return chars.join("");
    while (chars.length > 1 && ctx.measureText(chars.join("") + "…").width > maxWidth) {
      chars.pop();
    }
    return chars.join("") + "…";
  }

  function roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.roundRect(x, y, w, h, r);
  }

  function renderCanvas(canvas, summary) {
    canvas.width = 1080;
    canvas.height = 1350;
    const ctx = canvas.getContext("2d");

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
    ctx.fillText(`近 ${summary.period} 天观影总览`, 72, 160);
    ctx.fillStyle = "#b5d3cb";
    ctx.font = "24px system-ui, 'Microsoft YaHei', sans-serif";
    const parts = [`在看 ${summary.activeShows ?? 0}`];
    if (summary.pendingShows) parts.push(`待看 ${summary.pendingShows}`);
    parts.push(`已看完 ${summary.finishedShows ?? 0}`);
    if (summary.holdShows) parts.push(`搁置 ${summary.holdShows}`);
    if (summary.droppedShows) parts.push(`弃番 ${summary.droppedShows}`);
    ctx.fillText(
      clipText(ctx, `统计日期：${summary.generatedDate}　·　共 ${summary.totalShows} 部（${parts.join(" · ")}）`, 936),
      72,
      206,
    );

    // 3. 四宫格核心数据卡片
    const cards = [
      ["累计观看时长", formatDuration(summary.totalMs), true],
      ["活跃观影天数", `${summary.activeDays} 天`, false],
      ["累计看完集数", `${summary.completedEps} 集`, false],
      ["已看完 / 均分", `${summary.finishedShows} 部` + (summary.avgScore != null ? ` · ★${summary.avgScore}` : ""), false],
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
      ctx.fillText(clipText(ctx, val, 400), x + 28, y + 102);
    });

    // 4. Top 5 观看作品排行
    ctx.fillStyle = "#a2f2d2";
    ctx.font = "bold 28px system-ui, 'Microsoft YaHei', sans-serif";
    ctx.fillText("最常观看作品排行", 72, 622);
    const maxMs = Math.max(1, ...(summary.topWatched.map(w => w.ms)));
    if (!summary.topWatched.length) {
      ctx.fillStyle = "#88aba2";
      ctx.font = "24px system-ui, 'Microsoft YaHei', sans-serif";
      ctx.fillText("近段时间内暂无前台播放时长记录，可开启时长统计自动累计。", 72, 680);
    } else {
      summary.topWatched.forEach((item, idx) => {
        const y = 656 + idx * 78;
        ctx.fillStyle = "#123430";
        roundRect(ctx, 72, y, 936, 62, 14);
        ctx.fill();
        const barW = Math.max(24, Math.round((item.ms / maxMs) * 420));
        ctx.fillStyle = idx === 0 ? "#ff956d" : "#2c8c74";
        roundRect(ctx, 72, y, barW, 62, 14);
        ctx.fill();

        ctx.fillStyle = "#ffffff";
        ctx.font = "bold 24px system-ui, 'Microsoft YaHei', sans-serif";
        const scoreTag = item.score ? ` · ★${item.score}` : "";
        ctx.fillText(clipText(ctx, `${idx + 1}. ${item.title}${scoreTag}`, 640), 96, y + 40);
        ctx.textAlign = "right";
        ctx.fillStyle = "#dcf5ed";
        ctx.font = "22px system-ui, 'Microsoft YaHei', sans-serif";
        ctx.fillText(formatDuration(item.ms), 984, y + 40);
        ctx.textAlign = "left";
      });
    }

    // 5. 本机评分精选与短评
    ctx.fillStyle = "#a2f2d2";
    ctx.font = "bold 28px system-ui, 'Microsoft YaHei', sans-serif";
    ctx.fillText("个人高分佳作与短评", 72, 1086);
    if (!summary.topRated.length) {
      ctx.fillStyle = "#88aba2";
      ctx.font = "24px system-ui, 'Microsoft YaHei', sans-serif";
      ctx.fillText("在「管理进度」中为喜欢的番剧打分和写短评，即刻生成高分墙。", 72, 1140);
    } else {
      summary.topRated.forEach((item, idx) => {
        const y = 1114 + idx * 54;
        ctx.fillStyle = "#ffd166";
        ctx.font = "bold 24px system-ui, 'Microsoft YaHei', sans-serif";
        ctx.fillText(`★ ${item.score}/10`, 72, y + 26);
        ctx.fillStyle = "#ffffff";
        ctx.font = "24px system-ui, 'Microsoft YaHei', sans-serif";
        const suffix = item.note ? ` — “${item.note}”` : "";
        ctx.fillText(clipText(ctx, `${item.title}${suffix}`, 820), 192, y + 26);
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
    ctx.fillText("SpoilerLock · 100% 本机离线追番助手 & 端侧防剧透护盾", 72, 1316);
    return canvas;
  }

  const api = { buildSummary, renderCanvas, formatDuration, clipText };
  root.WatchCard = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
