/**
 * SpoilerLock 零依赖纯 JS 端侧 INT8 TextCNN 推理与离线防剧透引擎。
 * 无需任何 Python 后端即可直接在 Chrome/Edge MV3 Service Worker 内毫秒级运行：
 *   1. 反量化 INT8 权重 -> 执行多尺度 Conv1d(k=2,3,4)+ReLU+GlobalMaxPool+Linear+Softmax；
 *   2. 优先执行进度和通用规则，再对剩余弹幕执行端侧模型推理；
 *   3. 离线执行严格时间切片检索，仅展示已解锁的角色与事实。
 */
(function (root) {
  const context = typeof module !== "undefined" && module.exports
    ? require("./context") : root.SpoilerContext;
  const semantic = typeof module !== "undefined" && module.exports
    ? require("./semantic") : root.SpoilerSemantic;
  const L1_SAFE_RE = /^(?:[哈呵嘿嘿哇呜啊哦喔嗯草]+|awsl|233+|666+|888+|nb|tql|yyds|打卡|签到|来了|前排|op好听|ed好听|嘟嘟噜[！!~]*|一切都是命运石之门的选择[！!]*|el psy kongroo[！!]*|神作|名场面|泪目|高能|核能|前方高能|好可爱|真可爱|太帅了|笑死我了|笑死|好燃|这集好燃|致郁|治愈|完结撒花|emt[!！]*|献出心脏[!！]*|v?\d+(?:\.\d+)+%?)$/i;
  const RISK_POINTER_RE = /(后面|之后|接下来|下集|下一集|以后|将来|未来|结局|最终|最后|其实|原来|伏笔|回收|珍惜|别爱|刀|寄|死|杀|死去|黑化|背叛|叛徒|卧底|反派|真凶|凶手|幕后|boss|统括|二周目|三周目|多周目|原作|游戏党|漫画党|动画党|新人|第一次看|失忆|父女|女儿|父亲|骗|假血|替身|轮回|白鲸|怠惰|流星锤)/i;
  const CURRENT_REACTION_SAFE_RE = /^(?:这一幕|这集|这画风|这配音|这个眼神|这BGM|助手|真由理|桶子|凶真|冈伦|琉华子|菲利斯|店长|小圆|学姐|晓美焰|蕾姆|拉姆|艾米莉亚).{0,10}(?:好可爱|太帅了|笑死|封神|好燃|好听|绝了|绷不住|真香|太萌了|好温柔)$/;

  function normalizeDanmakuText(raw) {
    return String(raw || "")
      .normalize("NFKC")
      .replace(/[\u00ad\u034f\u061c\u115f\u1160\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\u2800\u3164\ufe00-\ufe0f\ufeff]/g, "")
      .trim()
      .replace(/(?<=[\u3400-\u9fff])[\s·•‧・._\-/|\\~*+—–♡♥❤⭐★☆#@]{1,3}(?=[\u3400-\u9fff])/g, "")
      .replace(/(?<=[A-Za-z])(?:[·•‧・_*~|/+\\♡♥❤⭐★☆#@]{1,2}|\.(?=[A-Za-z]))(?=[A-Za-z0-9])/g, "");
  }

  // Keep the language policy in sync with generic_rule via the shared test corpus.
  const GENERIC_HARD = /^(?:要?领便当|会死|要下线|会复活|是内鬼|是卧底|会黑化)[!。]*$|(?:后面|接下来|之后|下一?集|最终|最后|结局|第\d+[集话]).{0,16}(?:会死|死了|被杀|牺牲|领便当|下线|复活|黑化|反水|背叛|真凶|团灭|反派|刀了|杀了)|(?:其实|原来|真实身份|真凶|凶手|幕后黑手).{0,8}(?:是|就是).{0,10}(?:卧底|凶手|反派|内鬼|真凶|幕后黑手|最终boss)|(?:真凶|凶手|幕后黑手|真实身份)就?是(?!谁|什么|哪|[?？])\S+|(?:剧透一下|结局剧透|剧透:).{2,}|全员(?:恶人|团灭|领便当|下线|皆死|寄了)|(?:大结局|真结局).{0,10}(?:全灭|死了|牺牲|黑化|反转|团灭)/i;
  const GENERIC_HINT = /珍惜现在|好好珍惜|最后的笑容|前面有多甜|准备纸巾|便当预警|刀子预警|发刀预警|(?:二周目|多周目|原作党|漫画党|小说党|游戏党).{0,14}(?:泪目|破防|笑而不语|懂的都懂|伏笔|注意|别爱|细节)|(?:记住|注意看).{0,14}(?:后面|之后|伏笔|回来看|有用)|(?:后面|下一?集|接下来).{0,10}(?:有刀|很刀|高能|反转|泪目|爆哭)|提前上香|先上炷?香|千万别爱上|后面虐哭|全员发刀/;
  const GENERIC_SAFE = /^(?:(?:请|求|大家)?(?:别|不要|禁止|拒绝)剧透[!啊啦]*|(?:这集|这一幕|这个)?(?:画风|作画|配音|bgm|op|ed)(?:真|太|好|很)?(?:好听|好看|棒|绝了|好棒|好强|好美|好帅|赞|不错|好喜欢)[!了啊]*)$/i;

  function genericRuleNormalized(cleaned) {
    const compact = cleaned.replace(/\s+/g, "");
    // Whole-line idioms must be checked before 最后…死了.
    if (semantic.isChatter(compact)) return "SAFE";
    if (GENERIC_HARD.test(compact)) return "HARD_SPOILER";
    if (GENERIC_HINT.test(compact)) return "MILD_HINT";
    if (/^(?:(?:我猜|我觉得|难道|会不会|他不会|她不会).{0,8}(?:凶手|真凶|卧底|反派)(?:吧|吗)?|(?:凶手|真凶|卧底)是谁)[?？]*$/.test(compact)) return "SAFE";
    if (GENERIC_SAFE.test(compact)) return "SAFE";
    return null;
  }

  function genericRule(text) {
    return genericRuleNormalized(normalizeDanmakuText(text));
  }

  function visible(item, ep, ms) {
    return item.revealed_at_ep < ep || (item.revealed_at_ep === ep &&
      (ms == null || (item.revealed_at_ms != null && item.revealed_at_ms <= ms)));
  }

  class StandaloneEngine {
    constructor() {
      this.loaded = false;
      this.maxLen = 64;
      this.labels = ["SAFE", "MILD_HINT", "HARD_SPOILER"];
      this.vocab = {};
      this.weights = {};
    }

    loadModel(binBuffer, meta) {
      const int8All = new Int8Array(binBuffer);
      this.maxLen = meta.max_len || 64;
      this.labels = meta.labels || ["SAFE", "MILD_HINT", "HARD_SPOILER"];
      this.vocab = meta.vocab || {};
      this.weights = {};

      for (const [name, info] of Object.entries(meta.tensors)) {
        const off = info.offset;
        const len = info.length;
        if (!Number.isInteger(off) || !Number.isInteger(len) || off < 0 || len < 0 || off + len > int8All.length) {
          throw new Error(`INT8 权重张量 ${name} 越界`);
        }
        const f32 = new Float32Array(len);
        const scale = info.scale;
        for (let i = 0; i < len; i++) {
          f32[i] = int8All[off + i] * scale;
        }
        this.weights[name] = { data: f32, shape: info.shape };
      }
      // 每个字符在每个卷积核位置的点积只计算一次。缓存与模型同寿命。
      this.projections = new Map();
      this.predictions = new Map();
      this.loaded = true;
    }

    encodeText(text) {
      const ids = new Int32Array(this.maxLen);
      const chars = Array.from(String(text ?? "").toLowerCase()).slice(0, this.maxLen);
      for (let i = 0; i < chars.length; i++) {
        const v = this.vocab[chars[i]];
        ids[i] = v !== undefined ? v : 1; // 1 = <UNK>
      }
      return ids;
    }

    project(token) {
      if (this.projections.has(token)) return this.projections.get(token);
      const emb = this.weights["embedding.weight"].data;
      const projected = [0, 1, 2].map(i => {
        const { data, shape: [channels, dim, k] } = this.weights["convs." + i + ".weight"];
        const values = new Float64Array(channels * k);
        for (let o = 0; o < channels; o++) {
          for (let c = 0; c < dim; c++) {
            const v = emb[token * dim + c];
            for (let j = 0; j < k; j++) {
              values[o * k + j] += v * data[(o * dim + c) * k + j];
            }
          }
        }
        return values;
      });
      this.projections.set(token, projected);
      return projected;
    }

    predict(text) {
      if (!this.loaded) throw new Error("模型未加载");
      // 按 Unicode 码点截断，避免 UTF-16 slice 劈裂代理对并与 Python 缓存键完全对齐。
      const allChars = Array.from(String(text ?? "").toLowerCase());
      const keyChars = allChars.slice(0, this.maxLen * 2);
      const key = keyChars.join("");
      const cached = this.predictions.get(key);
      if (cached) {
        this.predictions.delete(key);
        this.predictions.set(key, cached);
        return cached;
      }
      // 全部为 padding 的窗口相同，保留一个即可。只缓存模型输出，进度规则每次重算。
      const length = Math.min(keyChars.length, this.maxLen);
      const ids = new Int32Array(this.maxLen);
      for (let i = 0; i < length; i++) {
        const v = this.vocab[keyChars[i]];
        ids[i] = v !== undefined ? v : 1;
      }
      const x = Array.from(ids.subarray(0, length), id => this.project(id));
      const padding = this.project(0);
      const pooled = [];
      for (let i = 0; i < 3; i++) {
        const bias = this.weights["convs." + i + ".bias"].data;
        const k = this.weights["convs." + i + ".weight"].shape[2];
        const windows = Math.min(length + 1, this.maxLen - k + 1);
        for (let o = 0; o < bias.length; o++) {
          let best = 0;
          for (let t = 0; t < windows; t++) {
            let sum = bias[o];
            for (let j = 0; j < k; j++) {
              sum += (x[t + j] || padding)[i][o * k + j];
            }
            best = Math.max(best, sum);
          }
          pooled.push(best);
        }
      }

      // Linear(288 -> 3) + Softmax
      const fcW = this.weights["fc.weight"];
      const fcB = this.weights["fc.bias"].data;
      const [numCls, featDim] = fcW.shape;
      const logits = new Float32Array(numCls);
      let maxLogit = -Infinity;
      for (let c = 0; c < numCls; c++) {
        let sum = fcB[c];
        const rowOff = c * featDim;
        for (let f = 0; f < featDim; f++) {
          sum += pooled[f] * fcW.data[rowOff + f];
        }
        logits[c] = sum;
        if (sum > maxLogit) maxLogit = sum;
      }

      let expSum = 0;
      const probs = new Array(numCls);
      for (let c = 0; c < numCls; c++) {
        const e = Math.exp(logits[c] - maxLogit);
        probs[c] = e;
        expSum += e;
      }
      let bestCls = 0;
      if (!(expSum > 0) || !Number.isFinite(expSum)) {
        const uniform = 1 / Math.max(1, numCls);
        for (let c = 0; c < numCls; c++) probs[c] = uniform;
      } else {
        for (let c = 0; c < numCls; c++) {
          probs[c] /= expSum;
          if (probs[c] > probs[bestCls]) bestCls = c;
        }
      }

      const prediction = {
        label: this.labels[bestCls],
        confidence: Number(probs[bestCls].toFixed(4)),
        probs,
      };
      if (this.predictions.size >= 2048) this.predictions.delete(this.predictions.keys().next().value);
      this.predictions.set(key, prediction);
      return prediction;
    }

    getFutureTerms(pack, episode) {
      if (!pack) return [];
      const terms = [...(pack.spoiler_lexicon || [])];
      for (const ent of pack.entities || []) {
        terms.push({ term: ent.name, category: "future_entity", revealed_at_ep: ent.revealed_at_ep, revealed_at_ms: ent.revealed_at_ms });
        for (const al of ent.aliases || []) terms.push({ ...al, term: al.alias, category: "future_alias" });
      }
      return terms.filter(t => t.category === "outside_edition" || t.revealed_at_ep > episode);
    }

    isL1FastPass(text) {
      if (!text) return true;
      if (RISK_POINTER_RE.test(text)) return false;
      if (L1_SAFE_RE.test(text)) return true;
      if (Array.from(text).length <= 4 && !/(fb|m4|死|刀|寄)/i.test(text)) return true;
      return false;
    }

    filterBatchStandalone(packId, episode, items, packsBundle, rulesOnly = false, positionMs = null, enableSemantic = true, riskMode = "protect", useContext = true, useHistory = false) {
      const t0 = Date.now();
      const safeItems = Array.isArray(items) ? items : [];
      const pack = packsBundle && Object.hasOwn(packsBundle, packId) ? packsBundle[packId] : null;
      if (!pack) packId = "generic";
      const progress = Number.isInteger(episode) && episode > 0 ? episode : 0;
      const safeEp = pack ? Math.min(progress, pack.total_episodes) : progress;
      const safePosMs = typeof positionMs === "number" && Number.isFinite(positionMs) && positionMs >= 0
        ? Math.trunc(positionMs) : null;
      const mode = riskMode === "off" || riskMode === "balanced" ? riskMode : "protect";
      const completedEp = safePosMs == null ? safeEp : Math.max(0, safeEp - 1);
      const allTerms = this.getFutureTerms(pack, enableSemantic ? 0 : completedEp);
      const futureTerms = allTerms.filter(t => t.revealed_at_ep > completedEp).map(ft => {
        const term = normalizeDanmakuText(ft.term).toLowerCase();
        const boundary = /^[a-z0-9_]+$/.test(term)
          ? new RegExp('(?<![a-z0-9_])' + term + '(?![a-z0-9_])') : null;
        return { ...ft, matches: text => term && (boundary ? boundary.test(text) : text.includes(term)) };
      });

      const events = (pack?.events || []).filter(e => e.revealed_at_ep > completedEp).map(e => ({
        rule: e,
        groups: e.groups.map(group => group.map(raw => {
          const key = normalizeDanmakuText(raw).toLowerCase();
          if (/^[a-z0-9_]+$/.test(key)) {
            const boundary = new RegExp("(?<![a-z0-9_])" + key + "(?![a-z0-9_])");
            return text => boundary.test(text);
          }
          const term = key.replace(/\s+/g,"");
          return (_, compact) => term && compact.includes(term);
        }))
      }));
      const useRisk = enableSemantic && mode !== "off" && !pack;
      const contextual = useRisk && useContext && safePosMs != null ? context.classify(safeItems, safeEp, useHistory) : null;
      const check = enableSemantic && semantic.createGuard(safeEp, allTerms, (pack?.events || []).map(rule => ({rule})),
        safePosMs == null ? [] : pack?.facts || [], visible);
      const decisions = [];
      let blockedCount = 0;
      let l1Count = 0;

      for (let i = 0; i < safeItems.length; i++) {
        const item = safeItems[i] && typeof safeItems[i] === "object" ? safeItems[i] : {};
        const id = item.id || `dm_${i + 1}`;
        const cleaned = normalizeDanmakuText(item.text);
        const lowered = cleaned.toLowerCase();

        // 检查未来集数专属词条与未并轨共现
        // seg.so is prefetched: compare with the scheduled display time, not network time.
        const at = safePosMs != null && typeof item.video_time_sec === "number" && Number.isFinite(item.video_time_sec) && item.video_time_sec >= 0
          ? Math.round(item.video_time_sec * 1000) : safePosMs;
        if (events.length) {
          const compact = lowered.replace(/\s+/g,"");
          const event = events.find(e => !visible(e.rule, safeEp, at) &&
            e.groups.every(group => group.some(hit => hit(lowered,compact))));
          if (event) {
            blockedCount++;
            decisions.push({id, text:cleaned, label:"HARD_SPOILER", blocked:true,
              stage:"L2_BROWSER_INT8", confidence:0.96, reason:"命中未揭晓事件 " + event.rule.id});
            continue;
          }
        }
        const hitFuture = futureTerms.find(ft => !visible(ft, safeEp, at) && ft.matches(lowered));
        if (hitFuture) {
          blockedCount++;
          decisions.push({
            id,
            text: cleaned,
            label: "HARD_SPOILER",
            blocked: true,
            stage: "L2_BROWSER_INT8",
            confidence: 0.97,
            reason: hitFuture.category === "outside_edition" ? "命中本版未揭晓信息" :
              `命中第 ${hitFuture.revealed_at_ep} 集才揭晓的未来剧透词: ${hitFuture.term}`,
          });
          continue;
        }

        const generic = !pack && genericRuleNormalized(cleaned);
        if (generic) {
          const blocked = generic !== "SAFE";
          if (blocked) blockedCount++;
          decisions.push({ id, text: cleaned, label: generic, blocked,
            stage: "GENERIC_RULE", confidence: 0.9, reason: "通用语言规则" });
          continue;
        }

        const hit = check && check(lowered, at);
        if (hit) {
          const blocked = hit.label !== "SAFE";
          if (blocked) blockedCount++;
          decisions.push({ id, text: cleaned, blocked, stage: "L2_SEMANTIC", ...hit });
          continue;
        }

        const contextHit = contextual?.get(i);
        if (contextHit && (contextHit.blocked || mode === "balanced")) {
          if (contextHit.blocked) blockedCount++;
          decisions.push({ id, text: cleaned, ...contextHit });
          continue;
        }

        if (this.isL1FastPass(cleaned)) {
          const verdict = useRisk && Array.from(cleaned).length >= 4 && semantic.review(cleaned, false);
          if (verdict) {
            blockedCount++;
            decisions.push({id, text: cleaned, ...verdict});
            continue;
          }
          l1Count++;
          decisions.push({
            id,
            text: cleaned,
            label: "SAFE",
            blocked: false,
            stage: "L1_FAST_PASS",
            confidence: 0.99,
            reason: "L1 极速快通放行",
          });
          continue;
        }

        if (CURRENT_REACTION_SAFE_RE.test(cleaned) && !RISK_POINTER_RE.test(cleaned)) {
          decisions.push({
            id, text: cleaned, label: "SAFE", blocked: false,
            stage: "L2_BROWSER_INT8", confidence: 0.93,
            reason: "当前剧情常规情绪弹幕",
          });
          continue;
        }

        if (rulesOnly) continue;
        const pred = this.predict(cleaned);
        let finalLabel = pred.label;
        let reason = finalLabel !== "SAFE"
          ? `浏览器端侧 INT8 TextCNN 判定 ${finalLabel} (${pred.confidence.toFixed(2)})`
          : "浏览器端侧 INT8 模型判定安全";

        if (pack && finalLabel === "HARD_SPOILER") {
          const hasFuturePtr = /(后面|之后|接下来|下集|下一集|后期|最终|最后|其实|反派|卧底|真凶|死|杀|便当|自尽|黑化|背叛|叛徒|假死|欺骗)/.test(cleaned);
          if (!hasFuturePtr) {
            finalLabel = "SAFE";
            reason = "当前集数已揭晓剧情讨论（时间切片已解锁）";
          } else if (/(其实就是|其实是)/.test(cleaned) && !/(后面|之后|下集|死|杀|背叛|真凶|卧底|刺客)/.test(cleaned)) {
            finalLabel = "SAFE";
            reason = "该身份/关系在当前集数已正式揭晓";
          }
        }

        // Model-only hints are noisy on unseen shows. Explicit rules above always win.
        if (!pack && finalLabel === "MILD_HINT" && pred.confidence < 0.8) {
          finalLabel = "SAFE";
          reason = "通用模式下暗示证据不足";
        }
        const blocked = finalLabel !== "SAFE";
        const verdict = useRisk && (!blocked || mode === "balanced") && semantic.review(cleaned, blocked);
        if (verdict) {
          if (verdict.blocked) blockedCount++;
          decisions.push({id, text: cleaned, ...verdict});
          continue;
        }
        if (useRisk && mode === "balanced" && blocked) {
          const confidence = semantic.release(cleaned);
          if (confidence != null) {
            decisions.push({id, text: cleaned, label: "SAFE", blocked: false, stage: "L2_PRECISION",
              confidence, reason: "通用模式误拦复核"});
            continue;
          }
        }
        if (blocked) blockedCount++;
        decisions.push({
          id,
          text: cleaned,
          label: finalLabel,
          blocked,
          stage: "L2_BROWSER_INT8",
          confidence: pred.confidence,
          reason,
        });
      }

      return {
        pack_id: packId,
        episode: safeEp,
        decisions,
        stats: {
          total: safeItems.length,
          blocked_count: blockedCount,
          l1_fast_pass_count: l1Count,
          elapsed_ms: Date.now() - t0,
        },
      };
    }

    answerStandalone(packId, episode, query, packsBundle, positionMs = null) {
      const pack = packsBundle && Object.hasOwn(packsBundle, packId) ? packsBundle[packId] : null;
      if (!pack || typeof episode !== "number" || !Number.isFinite(episode) || episode <= 0) {
        return { answer: "需要匹配知识包并确认已看完的集数才能查询剧情。", mode: "standalone" };
      }
      const safeEp = Math.max(1, Math.min(Math.trunc(episode), pack.total_episodes));
      const safePosMs = typeof positionMs === "number" && Number.isFinite(positionMs) && positionMs >= 0
        ? Math.trunc(positionMs) : null;
      const qLower = String(query ?? "").toLowerCase();

      const unlocked = item => visible(item, safeEp, safePosMs);
      const matchedEntities = [];
      const entityTermMap = new Map();
      for (const ent of pack.entities || []) {
        if (!unlocked(ent)) continue;
        const terms = [ent.name, ...(ent.aliases || []).filter(unlocked).map((a) => a.alias)]
          .filter(Boolean)
          .map((t) => t.toLowerCase());
        entityTermMap.set(ent.id, terms);
        if (terms.some((t) => qLower.includes(t))) {
          const profiles = (ent.profiles || []).filter(unlocked).sort((a, b) =>
            a.revealed_at_ep - b.revealed_at_ep || (a.revealed_at_ms ?? Infinity) - (b.revealed_at_ms ?? Infinity));
          const latest = profiles[profiles.length - 1];
          if (latest) matchedEntities.push(`${ent.name}：${latest.summary}`);
        }
      }

      const stopChars = new Set(Array.from("的是了在有和与我你他她它这那哪谁吗呢啊吧么呀？?！!，,。.:：;；\"'“”‘’()（）【】[]"));
      const cleanChars = Array.from(qLower).filter((ch) => ch.trim() && !stopChars.has(ch));
      const uniqueChars = [...new Set(cleanChars)];
      const bigramSet = new Set();
      for (let i = 0; i + 1 < cleanChars.length; i++) {
        bigramSet.add(cleanChars[i] + cleanChars[i + 1]);
      }
      const bigrams = [...bigramSet];

      const minFactScore = cleanChars.length >= 2 ? 0.6 : 0.3;
      const validFacts = (pack.facts || [])
        .filter(unlocked)
        .map((f) => {
          const fLower = f.summary.toLowerCase();
          let score = 0;
          for (const ch of uniqueChars) {
            if (fLower.includes(ch)) score += 0.3;
          }
          for (const bg of bigrams) {
            if (fLower.includes(bg)) score += 1.0;
          }
          for (const eid of new Set(f.entity_ids || [])) {
            const terms = entityTermMap.get(eid);
            if (terms && terms.some((t) => qLower.includes(t))) {
              score += 4.0;
            }
          }
          for (const tag of f.tags || []) {
            const tLower = (tag || "").trim().toLowerCase();
            if (tLower && qLower.includes(tLower)) score += 1.5;
          }
          return { fact: f, score };
        })
        .filter(hit => hit.score >= minFactScore)
        .sort((a, b) => b.score - a.score)
        .slice(0, 3);

      const lines = [`[纯浏览器离线模式 · 锁定《${pack.title}》EP01~EP${String(safeEp).padStart(2, "0")}]`];
      if (safePosMs != null) lines.push("本集进度 " + (safePosMs / 1000).toFixed(1) + " 秒");
      if (!matchedEntities.length && !validFacts.length) return { answer: "当前进度没有匹配的已知事实。", mode: "standalone" };
      if (matchedEntities.length) {
        lines.push("【已解锁角色档案】");
        matchedEntities.slice(0, 3).forEach((l) => lines.push(`- ${l}`));
      }
      if (validFacts.length) {
        lines.push("【对应集数线索】");
        validFacts.forEach(({ fact }) => lines.push(`- [EP${String(fact.revealed_at_ep).padStart(2, "0")}] ${fact.summary}`));
      }
      lines.push(`以上内容严格锁定在第 ${safeEp} 集内，后续剧情已屏蔽。`);
      return { answer: lines.join("\n"), mode: "standalone" };
    }

    recapStandalone(packId, fromEp, toEp, packsBundle, positionMs = null) {
      const pack = packsBundle && Object.hasOwn(packsBundle, packId) ? packsBundle[packId] : null;
      if (!pack || typeof toEp !== "number" || !Number.isFinite(toEp) || toEp <= 0) {
        return { summary: "需要匹配知识包并确认已看完的集数才能生成前情提要。", mode: "standalone" };
      }
      const safeTo = Math.max(1, Math.min(Math.trunc(toEp), pack.total_episodes));
      const rawFrom = typeof fromEp === "number" && Number.isFinite(fromEp) && fromEp > 0 ? Math.trunc(fromEp) : 1;
      const safeFrom = Math.max(1, Math.min(rawFrom, safeTo));
      const safePosMs = typeof positionMs === "number" && Number.isFinite(positionMs) && positionMs >= 0
        ? Math.trunc(positionMs) : null;
      const unlocked = item => visible(item, safeTo, safePosMs);

      const characters = (pack.entities || []).filter(unlocked).slice(0, 6);
      const facts = (pack.facts || [])
        .filter(f => f.revealed_at_ep >= safeFrom && unlocked(f))
        .slice()
        .sort((a, b) => a.revealed_at_ep - b.revealed_at_ep || (a.revealed_at_ms ?? 0) - (b.revealed_at_ms ?? 0))
        .slice(-8);
      const openFs = (pack.foreshadowings || [])
        .filter(fs => visible({ revealed_at_ep: fs.planted_ep, revealed_at_ms: fs.planted_ms }, safeTo, safePosMs))
        .filter(fs => !visible({ revealed_at_ep: fs.resolved_ep, revealed_at_ms: fs.resolved_ms }, safeTo, safePosMs))
        .slice(0, 4);

      const rangeLabel = safeFrom === safeTo ? `第 ${safeTo} 集` : `第 ${safeFrom}～${safeTo} 集`;
      const lines = [`《${pack.title}》${rangeLabel}无剧透前情提要（离线）：`];
      if (safePosMs != null) lines.push(`截至本集 ${(safePosMs / 1000).toFixed(1)} 秒`);
      if (characters.length) {
        lines.push("【已登场角色】");
        for (const ch of characters) {
          const profiles = (ch.profiles || []).filter(unlocked).sort((a, b) =>
            a.revealed_at_ep - b.revealed_at_ep || (a.revealed_at_ms ?? Infinity) - (b.revealed_at_ms ?? Infinity));
          const latest = profiles[profiles.length - 1];
          lines.push(`- ${ch.name}` + (latest ? `：${latest.summary}` : ""));
        }
      }
      if (facts.length) {
        lines.push("【核心已发生剧情】");
        for (const f of facts) {
          lines.push(`- [EP${String(f.revealed_at_ep).padStart(2, "0")}] ${f.summary}`);
        }
      } else {
        lines.push("【核心已发生剧情】\n- 当前选定区间内暂无已解锁事实记录。");
      }
      if (openFs.length) {
        lines.push("【待解伏笔（真相已锁定）】");
        for (const fs of openFs) lines.push(`- ${fs.title}：${fs.planted_desc}`);
      }
      return {
        pack_id: packId,
        from_ep: safeFrom,
        to_ep: safeTo,
        position_ms: safePosMs,
        summary: lines.join("\n"),
        mode: "standalone",
      };
    }
  }

  const api = { StandaloneEngine, normalizeDanmakuText };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  root.SpoilerLockStandalone = api;
})(typeof globalThis !== "undefined" ? globalThis : self);
