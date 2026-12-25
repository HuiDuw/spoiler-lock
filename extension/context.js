// One request = one work and episode. Mirror danmaku/context.py, including tie handling.
(function (root) {
  const node = typeof module !== "undefined" && module.exports;
  const data = node ? require("./semantic_data") : root.SpoilerSemanticData;
  const config = data.contextFeatures;
  const lead = new RegExp(config.lead, "u");
  const signals = Object.entries(config.signals).map(([k, p]) => [k, new RegExp(p, "u")]);
  const has = (flags, ...names) => names.some(name => flags.has(name));

  function number(token) {
    const value = token.replace(/[零〇一二两三四五六七八九]/gu, c =>
      c === "〇" ? "0" : c === "两" ? "2" : "零一二三四五六七八九".indexOf(c).toString());
    if (!value.includes("十")) return Number(value);
    const parts = value.split("十");
    return parts.length === 2 && parts.every(p => p.length <= 1)
      ? Number(parts[0] || 1) * 10 + Number(parts[1]) : 0;
  }

  function describe(raw, ep) {
    const chars = Array.from(String(raw ?? "").normalize("NFKC").toLowerCase().replace(/[\s\u200b-\u200f\ufeff]/gu, "")).slice(0, 96);
    const text = chars.join("");
    const flags = new Set();
    for (const [k, pattern] of signals) if (pattern.test(text)) flags.add(k);
    const pattern = /第([0-9]{1,3}|[零〇一二两三四五六七八九十]{1,3})[集话回]|(?:ep|(?<![0-9]))([0-9]{1,3})(?=[集话])|ep([0-9]{1,3})(?![0-9])/gu;
    const numbers = Array.from(text.matchAll(pattern), m => number(m[1] || m[2] || m[3]));
    const validEp = Number.isInteger(ep) && ep > 0 ? ep : 0;
    if (validEp && numbers.some(n => n > validEp)) flags.add("future_ep");
    else if (validEp && numbers.some(n => n > 0 && n <= validEp)) flags.add("known_ep");
    if (chars.length <= 8) flags.add("brief");
    const pairs = new Set();
    for (let i = 1; i < chars.length; i++) pairs.add(chars[i-1] + chars[i]);
    return {text, flags, pairs, length: chars.length};
  }

  function features(current, previous) {
    const {flags, pairs, text} = current;
    const out = new Set(flags);
    for (const [a,b] of config.links) if (flags.has(a) && flags.has(b)) out.add(a + "+" + b);
    const event = has(flags, "change", "ending_event");
    if (flags.has("future_ep") && event) out.add("future_event");
    if (flags.has("known_ep") && event) out.add("known_event");
    if (flags.has("future_ep") && flags.has("schedule")) out.add("future_schedule");
    for (const other of previous) {
      if (text === other.text) continue;
      let shared = false;
      for (const pair of other.pairs) if (pairs.has(pair)) { shared = true; break; }
      if (shared) out.add("shared");
      const cues = other.flags;
      if (has(cues, "ahead", "future_ep", "ending") && !has(cues, "hypothesis", "schedule", "meta")) {
        if (shared) out.add("shared_forecast");
        if (!shared && !lead.test(other.text)) continue;
        if (event && flags.has("brief")) out.add("short_followup");
        if (event && flags.has("continuation")) out.add("linked_event");
      }
      if (shared && cues.has("reaction")) out.add("echo_reaction");
      if (shared && cues.has("hint")) out.add("echo_hint");
    }
    return out;
  }

  function decide(flags, model) {
    let value = model.bias;
    for (const key of flags) value += model.weights[key] ?? 0;
    const grounded = has(flags, "future_ep", "linked_event", "short_followup", "ahead+change",
      "ahead+ending_event", "ending+ending_event", "shared_forecast");
    const blocked = grounded && value >= model.high && !has(flags, "hypothesis", "schedule", "meta", "reaction");
    const safe = value <= model.low && has(flags, "reaction", "meta", "known_ep", "schedule", "past") &&
      !has(flags, "future_ep", "ending_event", "hint", "ending", "ahead", "prediction", "linked_event", "short_followup");
    if (!blocked && !safe) return null;
    return {label: blocked ? "MILD_HINT" : "SAFE", blocked, stage: "L2_CONTEXT",
      confidence: Number((1 / (1 + Math.exp(-Math.abs(value) / model.scale))).toFixed(4)),
      reason: "通用模式上下文复核"};
  }

  function classify(items, episode, useHistory = false, model = data.contextModel) {
    const result = new Map();
    if (!Array.isArray(items) || !items.length) return result;
    const ordered = [];
    items.forEach((row, i) => {
      if (row && typeof row === "object" && typeof row.video_time_sec === "number" && Number.isFinite(row.video_time_sec) && row.video_time_sec >= 0) {
        ordered.push({i, at: Math.round(row.video_time_sec * 1000), desc: describe(row.text ?? "", episode)});
      }
    });
    if (useHistory) ordered.sort((a,b) => a.at - b.at);
    let end = 0;
    for (const {i, at, desc} of ordered) {
      if (desc.length < 4 || desc.length >= 96) continue;
      if (useHistory) while (ordered[end].at < at) end++;
      let start = Math.max(0, end - config.max_previous);
      while (start > 0 && start < end && ordered[start].at === ordered[start-1].at) start++;
      const cutoff = Math.max(at - config.window_ms, Math.floor(at / 360000) * 360000);
      const past = [];
      for (let j = start; j < end; j++) if (ordered[j].at >= cutoff) past.push(ordered[j].desc);
      const hit = decide(features(desc, past), model);
      if (hit) result.set(i, hit);
    }
    return result;
  }

  const api = {classify, describe, features, decide};
  if (node) module.exports = api;
  else root.SpoilerContext = api;
})(globalThis);
