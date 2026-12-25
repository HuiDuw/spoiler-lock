// Keep in sync with danmaku/semantic.py. Runs before TextCNN, including the fast path.
(function (root) {
  const node = typeof module !== "undefined" && module.exports;
  const data = node ? require("./semantic_data") : root.SpoilerSemanticData;
  const chatter = new RegExp("^(?:" + Object.values(data.generic_chatter).join("|") + ")[啊呢呀?!~。…]*$", "i");
  const sceneChatter = new RegExp("^(?:" + data.scene_chatter + ")[?]*$", "u");
  const knownChatter = new RegExp("^(?:" + data.known_chatter + ")$", "u");
  function isChatter(compact) {
    // 按 Unicode 码点计数，与 Python semantic.py 的 len(compact) <= 48 严格一致。
    return typeof compact === "string" && Array.from(compact).length <= 48 && chatter.test(compact);
  }

  const words = new Map();
  for (const [concept, phrases] of Object.entries(data.concepts)) {
    for (const phrase of phrases) words.set(phrase, concept);
  }
  const tokens = new RegExp([...words.keys()].sort((a, b) => b.length - a.length)
    .map(s => s.replace(/[.*+?^$(){}|[\]\\]/g, "\\$&")).join("|"), "gu");
  const synonyms = new Map();
  for (const group of data.synonyms) for (const word of group) synonyms.set(word, group);

  const actions = new Map(Object.entries(data.actions).map(([kind, seeds]) =>
    [kind, new Set(seeds.flatMap(word => synonyms.get(word) || [word]))]));

  function keyOf(text) {
    return String(text ?? "").normalize("NFKC").toLowerCase().replace(/[\s·•・._~*/\\|+\-—♡❤⭐★☆#@]+/gu, "");
  }

  function features(text) {
    const result = new Set();
    let last, end = 0;
    for (const hit of text.matchAll(tokens)) {
      const key = words.get(hit[0]);
      result.add(key);
      if (last && last !== key && hit.index - end <= 32 &&
          Array.from(text.slice(end, hit.index)).length <= 16) result.add(last + "/" + key);
      last = key;
      end = hit.index + hit[0].length;
    }
    return result;
  }

// Binary n-grams plus weighted concept and discourse cues. Keep in sync with risk.py.
  const model = data.riskModel;
  const weights = Int8Array.from(atob(model.weights), c => c.charCodeAt(0));
  if (model.format !== 1 || weights.length !== 32768) throw new Error("Invalid risk classifier");

  function bucket(name) {
    let value = 2166136261;
    for (const c of name) value = Math.imul(value ^ c.codePointAt(0), 16777619);
    return value & 32767;
  }
  const PAD_START = bucket("^"), PAD_END = bucket("$");

  function cleanText(text) {
    return keyOf(text).replace(/[,，。!、:;「」“”‘’'"()【】\[\]]+/gu, "");
  }

  function vectorize(text) {
    const clean = Array.from(cleanText(text)).slice(0, 96).join("");
    const seq = ["^", ...clean, "$"];
    const vector = new Map();
    for (let i = 0; i < seq.length; i++) {
      let gram = "";
      for (let j = i; j < Math.min(i + 3, seq.length); j++) {
        gram += seq[j];
        vector.set(bucket(gram), 1);
      }
    }
    for (const name of features(clean)) vector.set(bucket("concept:" + name), 3);
    for (const [name, phrases] of Object.entries(data.signals)) {
      if (phrases.some(word => clean.includes(word))) vector.set(bucket("signal:" + name), 4);
    }
    return vector;
  }

  function score(text, vector = vectorize(text)) {
    let total = model.bias;
    for (const [index, value] of vector) total += weights[index] * value;
    return total;
  }

  function review(text, blocked) {
    if (Array.from(text).length > 96) return null;
    const vector = vectorize(text);
    const total = score(text, vector);
    const risk = total >= model.high;
    if (risk === blocked) return null;
    const clean = cleanText(text);
    if (risk) {
      const found = features(clean);
      if (clean.includes("剧透") || ["ordinary", "food", "guess", "deny", "request"].some(k => found.has(k)) ||
          data.uncertain.some(word => clean.includes(word))) return null;
    } else {
      if (total > model.low || data.preserve.some(word => clean.includes(word))) return null;
      let evidence = 0;
      for (const [i, x] of vector) {
        if (i !== PAD_START && i !== PAD_END && weights[i] < 0) evidence += weights[i] * x;
      }
      if (evidence > -12) return null;
    }
    return {label: risk ? "MILD_HINT" : "SAFE", blocked: risk, stage: "L2_RISK_MODEL",
      confidence: Number((1 / (1 + Math.exp(-Math.abs(total) / model.scale))).toFixed(4)),
      reason: "通用模式离线语义分类器复核"};
  }

  const precision = data.precisionModel;
  const precisionWeights = precision && Int8Array.from(atob(precision.weights), c => c.charCodeAt(0));
  if (precision && (precision.format !== 1 || precisionWeights.length !== 32768)) {
    throw new Error("Invalid precision model");
  }

  const speech = Object.fromEntries(Object.entries(data.discourse).map(([name, pattern]) =>
    [name, new RegExp(pattern, name === "ordinary" ? "gu" : "u")]));
  function ordinary(clean, flags, ctx) {
    const any = (set, ...names) => names.some(k => set.has(k));
    if (Array.from(clean).length > 36 || any(flags, "future_ep", "known_ep", "change")) return false;
    const tail = clean.replace(speech.ordinary, "");
    if (speech.veto.test(tail) || any(features(tail), "death", "turn", "traitor", "reveal",
      "payoff", "knowing", "scarce", "last", "reader")) return false;
    const rest = ctx.describe(tail, 1).flags;
    if (any(rest, "change", "prediction", "future_ep", "known_ep")) return false;
    if (rest.has("hint") && (!tail.includes("剧透") || !tail.includes("弹幕")
      || ctx.describe(tail.replaceAll("剧透", ""), 1).flags.has("hint"))) return false;
    if (rest.has("ending_event")) {
      return !any(rest, "ahead", "ending", "hint") && /要是我|换成我|换作我|假如我|如果我/.test(tail)
        && !/被|真|了|以后/.test(tail);
    }
    if (speech.question.test(tail) || speech.commentary.test(tail)) return true;
    return tail !== clean && !any(rest, "ahead", "ending", "hint");
  }

  function release(text) {
    const n = Array.from(text).length;
    if (!precision || n < 4 || n > 96) return null;
    const ctx = node ? require("./context") : root.SpoilerContext;
    const clean = cleanText(text);
    const {flags} = ctx.describe(clean, 1);
    const veto = precision.veto.some(k => flags.has(k)) || precision.preserve.some(w => clean.includes(w))
      || ((flags.has("ending") || flags.has("prediction")) &&
        !["hypothesis", "reaction", "meta", "schedule"].some(k => flags.has(k)));
    const second = !precision.legacy && ordinary(clean, flags, ctx);
    if (veto && !second) return null;
    const vector = vectorize(text);
    if (score(text, vector) > (second ? -4 : precision.risk_ceiling)) return null;
    for (const name of ctx.describe(text, 0).flags) vector.set(bucket("cue:" + name), 3);
    if (![...vector.keys()].some(i => precisionWeights[i] < 0 && i !== PAD_START && i !== PAD_END)) return null;
    let total = precision.bias;
    for (const [index, x] of vector) total += precisionWeights[index] * x;
    if (total > precision.low && !(second && total <= -32)) return null;
    return Number((1 / (1 + Math.exp(total / precision.scale))).toFixed(4));
  }

  const samples = data.prototypes.map(([label, reason, text]) => [features(keyOf(text)), label, reason]);
  function retrieve(text, uncertain) {
    const query = features(text);
    if (query.size < 3) return null;
    let best = 0, negative = 0, decision = null;
    for (const [sample, label, reason] of samples) {
      let count = 0;
      for (const feature of sample) if (query.has(feature)) count++;
      const score = count / Math.sqrt(query.size * sample.size);
      if (label === "SAFE") negative = Math.max(negative, score);
      else if (score > best) {
        best = score;
        decision = {label, reason, confidence: Number(score.toFixed(4))};
      }
    }
    if (negative === 1 && best <= 1 - data.min_margin && Array.from(text).length <= 24) {
      return {label: "SAFE", reason: "日常讨论或猜测，与安全示例一致", confidence: 0.9};
    }
    return !uncertain && best >= data.min_similarity && best - negative >= data.min_margin ? decision : null;
  }

  function matcher(key) {
    if (!/^[a-z0-9_]+$/.test(key)) return text => key && text.includes(key);
    const re = new RegExp("(?<![a-z0-9_])" + key + "(?![a-z0-9_])");
    return text => re.test(text);
  }

  function createGuard(ep, terms, events, facts, visible) {
    const unlocks = new Map(), hidden = [], cast = new Set();
    for (const rule of terms) {
      const key = keyOf(rule.term);
      if (Array.from(key).length < 2) continue;
      if (rule.category === "future_entity" || rule.category === "future_alias") cast.add(key);
      if (!unlocks.has(key)) unlocks.set(key, []);
      unlocks.get(key).push(rule);
      if (rule.revealed_at_ep >= ep) hidden.push({rule, key, hit: matcher(key)});
    }
    const rules = events.map(({rule}) => ({
      rule, groups: rule.groups.map(group => group.flatMap(word =>
        (synonyms.get(word) || [word]).map(keyOf).map(key => ({key, hit: matcher(key)}))))
    }));
    const scenes = new Map();
    if (rules.length) for (const fact of (facts || [])) {
      const ms = fact.revealed_at_ms;
      if (fact.revealed_at_ep === ep && typeof ms === "number" && Number.isFinite(ms) && ms >= 0) {
        scenes.set(ms, scenes.has(ms) ? null : {summary: keyOf(fact.summary), ids: fact.entity_ids || []});
      }
    }
    const times = [...scenes.keys()].sort((a,b) => a-b);
    function sceneAt(at) {
      if (typeof at !== "number" || !Number.isFinite(at) || at < 0) return null;
      let lo = 0, hi = times.length;
      while (lo < hi) {
        const mid = (lo + hi) >>> 1;
        if (times[mid] <= at) lo = mid + 1;
        else hi = mid;
      }
      return lo && at - times[lo-1] <= data.context_ms ? scenes.get(times[lo-1]) : null;
    }
    const hard = (reason, confidence) => ({label: "HARD_SPOILER", reason, confidence});
    return (text, at) => {
      if (typeof text !== "string") return null;
      const key = keyOf(text);
      let revealed = unlocks.has(key) && unlocks.get(key).every(rule => visible(rule, ep, at));
      if (key !== text.toLowerCase()) for (const t of hidden) {
        if (!visible(t.rule, ep, at)) {
          if (t.hit(key)) return hard("符号分隔的未解锁词条", 0.96);
        }
      }
      const clean = key.replace(/[,，。!、:;「」“”‘’'"()【】\[\]]+/gu, "");
      const scene = times.length ? sceneAt(at) : null;
      const uncertain = data.uncertain.some(word => clean.includes(word));
      for (const {rule, groups} of rules) {
        const matches = groups.map(group => group.find(t => t.hit(key))?.key);
        const missing = matches.filter(word => !word).length;
        if (visible(rule, ep, at)) {
          if (!missing) {
            let residual = clean;
            for (const word of matches) residual = residual.replace(word, "");
            for (const word of data.connectors) residual = residual.replaceAll(word, "");
            if (!residual) revealed = true;
          }
          continue;
        }
        if (uncertain) continue;
        if (!missing) return hard("未揭晓事件的同义表达", 0.94);
        if (missing !== 1) continue;
        if (!scene || !groups[matches.indexOf(undefined)].some(t => t.hit(scene.summary))) continue;
        const location = (rule.kind ?? "plot") === "plot" &&
          data.references.some(ref => clean.includes(ref)) && data.relations.some(rel => clean.includes(rel));
        const person = actions.has(rule.kind) && matches.some(word => actions.get(rule.kind).has(word)) &&
          groups.length === 2 && scene.ids.length === 1 && rule.entity_ids?.length === 1 &&
          scene.ids[0] === rule.entity_ids[0] && data.pronouns.some(word => clean.startsWith(word));
        if (location || person) return hard("结合刚揭晓的场景指向未来事件", 0.9);
      }
      if (revealed) return {label: "SAFE", reason: "仅复述已解锁词条或事件", confidence: 0.96};
      if (cast.size && Array.from(clean).length <= 64) {
        const match = knownChatter.exec(clean);
        if (match && cast.has(match[1]) && match.slice(1).every(word =>
          !word || unlocks.get(word)?.every(rule => visible(rule, ep, at))))
          return {label: "SAFE", reason: "仅讨论已登场人物和已解锁内容", confidence: 0.93};
      }
      if (scene && sceneChatter.test(clean))
        return {label: "SAFE", reason: "当前场景中的物品位置或来源提问", confidence: 0.9};
      return retrieve(clean, uncertain);
    };
  }
  if (node) module.exports = {createGuard, score, review, release, isChatter};
  else root.SpoilerSemantic = {createGuard, score, review, release, isChatter};
})(globalThis);
