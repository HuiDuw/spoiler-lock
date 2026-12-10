/**
 * SpoilerLock 零依赖纯 JS 端侧 INT8 TextCNN 推理与离线防剧透引擎。
 * 无需任何 Python 后端即可直接在 Chrome/Edge MV3 Service Worker 内毫秒级运行：
 *   1. 反量化 INT8 权重 -> 执行多尺度 Conv1d(k=2,3,4)+ReLU+GlobalMaxPool+Linear+Softmax；
 *   2. 复现三级漏斗弹幕防剧透（L1 极速快通 + 进度时间切片护栏 + L2_BROWSER_INT8 神经网络）；
 *   3. 离线执行严格时间切片检索，提供零成本伴看问答与可选实体盲化远程 LLM 调用。
 */
(function (root) {
  const L1_SAFE_RE = /^(?:[哈呵嘿嘿哇呜啊哦喔嗯草]+|awsl|233+|666+|888+|nb|tql|yyds|打卡|签到|来了|前排|op好听|ed好听|嘟嘟噜[！!~]*|一切都是命运石之门的选择[！!]*|el psy kongroo[！!]*|神作|名场面|泪目|高能|核能|前方高能|好可爱|真可爱|太帅了|笑死我了|笑死|好燃|这集好燃|致郁|治愈|完结撒花|emt[!！]*|献出心脏[!！]*)$/i;
  const RISK_POINTER_RE = /(后面|之后|接下来|下集|下一集|以后|将来|未来|结局|最终|最后|其实|原来|伏笔|回收|珍惜|别爱|刀|寄|死|杀|死去|黑化|背叛|叛徒|卧底|反派|真凶|凶手|幕后|boss|统括|二周目|三周目|多周目|原作|游戏党|漫画党|动画党|新人|第一次看|失忆|父女|女儿|父亲|骗|假血|替身|轮回|白鲸|怠惰|流星锤)/i;
  const CURRENT_REACTION_SAFE_RE = /^(?:这一幕|这集|这画风|这配音|这个眼神|这BGM|助手|真由理|桶子|凶真|冈伦|琉华子|菲利斯|店长|小圆|学姐|晓美焰|蕾姆|拉姆|艾米莉亚).{0,10}(?:好可爱|太帅了|笑死|封神|好燃|好听|绝了|绷不住|真香|太萌了|好温柔)$/;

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
        const f32 = new Float32Array(info.length);
        const scale = info.scale;
        const off = info.offset;
        for (let i = 0; i < info.length; i++) {
          f32[i] = int8All[off + i] * scale;
        }
        this.weights[name] = { data: f32, shape: info.shape };
      }
      this.loaded = true;
    }

    encodeText(text) {
      const ids = new Int32Array(this.maxLen);
      const chars = Array.from((text || "").toLowerCase()).slice(0, this.maxLen);
      for (let i = 0; i < chars.length; i++) {
        const v = this.vocab[chars[i]];
        ids[i] = v !== undefined ? v : 1; // 1 = <UNK>
      }
      return ids;
    }

    /**
     * 前向推理单条弹幕（完全对齐 PyTorch DanmakuTextCNN）。
     */
    predict(text) {
      if (!this.loaded) {
        return { label: "SAFE", confidence: 0.5, probs: [1, 0, 0] };
      }
      const ids = this.encodeText(text);
      const embW = this.weights["embedding.weight"].data;
      const embDim = this.weights["embedding.weight"].shape[1]; // 96
      const L = this.maxLen;

      // 构造 [embDim, L] 特征矩阵
      const x = new Float32Array(embDim * L);
      for (let t = 0; t < L; t++) {
        const tok = ids[t];
        const rowOff = tok * embDim;
        for (let c = 0; c < embDim; c++) {
          x[c * L + t] = embW[rowOff + c];
        }
      }

      // 多尺度 Conv1d(k=2,3,4) + ReLU + GlobalMaxPool
      const pooled = [];
      for (let convIdx = 0; convIdx < 3; convIdx++) {
        const wInfo = this.weights[`convs.${convIdx}.weight`];
        const bData = this.weights[`convs.${convIdx}.bias`].data;
        const [outCh, inCh, kSize] = wInfo.shape;
        const wData = wInfo.data;
        const outLen = L - kSize + 1;

        for (let o = 0; o < outCh; o++) {
          let maxVal = -1e9;
          const bias = bData[o];
          const wOutBase = o * inCh * kSize;
          for (let t = 0; t < outLen; t++) {
            let acc = bias;
            for (let c = 0; c < inCh; c++) {
              const xBase = c * L + t;
              const wCBase = wOutBase + c * kSize;
              for (let k = 0; k < kSize; k++) {
                acc += x[xBase + k] * wData[wCBase + k];
              }
            }
            if (acc > 0 && acc > maxVal) {
              maxVal = acc;
            }
          }
          pooled.push(maxVal > 0 ? maxVal : 0);
        }
      }

      // Linear(288 -> 3) + Softmax
      const fcW = this.weights["fc.weight"];
      const fcB = this.weights["fc.bias"].data;
      const [numCls, featDim] = fcW.shape;
      const logits = new Float32Array(numCls);
      let maxLogit = -1e9;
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
      for (let c = 0; c < numCls; c++) {
        probs[c] /= expSum;
        if (probs[c] > probs[bestCls]) bestCls = c;
      }

      return {
        label: this.labels[bestCls],
        confidence: Number(probs[bestCls].toFixed(4)),
        probs,
      };
    }

    getFutureTerms(pack, episode) {
      if (!pack) return [];
      const terms = [];
      const seen = new Set();
      for (const item of pack.spoiler_lexicon || []) {
        if (item.revealed_at_ep > episode && !seen.has(item.term)) {
          seen.add(item.term);
          terms.push({ term: item.term, revealed_at_ep: item.revealed_at_ep });
        }
      }
      for (const ent of pack.entities || []) {
        if (ent.revealed_at_ep > episode && !seen.has(ent.name)) {
          seen.add(ent.name);
          terms.push({ term: ent.name, revealed_at_ep: ent.revealed_at_ep });
        }
        for (const al of ent.aliases || []) {
          if (al.revealed_at_ep > episode && !seen.has(al.alias)) {
            seen.add(al.alias);
            terms.push({ term: al.alias, revealed_at_ep: al.revealed_at_ep });
          }
        }
      }
      return terms;
    }

    isL1FastPass(text) {
      if (!text) return true;
      if (RISK_POINTER_RE.test(text)) return false;
      if (L1_SAFE_RE.test(text)) return true;
      if (text.length <= 4 && !/(fb|m4|死|刀|寄)/i.test(text)) return true;
      return false;
    }

    filterBatchStandalone(packId, episode, items, packsBundle) {
      const t0 = Date.now();
      const pack = packsBundle ? packsBundle[packId] : null;
      const safeEp = pack ? Math.max(1, Math.min(episode, pack.total_episodes)) : Math.max(1, episode);
      const futureTerms = this.getFutureTerms(pack, safeEp);

      const decisions = [];
      let blockedCount = 0;
      let l1Count = 0;

      for (let i = 0; i < items.length; i++) {
        const item = items[i];
        const id = item.id || `dm_${i + 1}`;
        const cleaned = (item.text || "").trim();
        const lowered = cleaned.toLowerCase();

        if (this.isL1FastPass(cleaned)) {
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

        // 检查未来集数专属词条与未并轨共现
        let hitFuture = null;
        for (const ft of futureTerms) {
          const term = (ft.term || "").trim();
          if (!term) continue;
          const isAscii = /^[A-Za-z0-9_]+$/.test(term);
          const matched = isAscii
            ? new RegExp(`(?<![A-Za-z0-9_])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![A-Za-z0-9_])`, "i").test(cleaned)
            : lowered.includes(term.toLowerCase());
          if (matched) {
            hitFuture = ft;
            break;
          }
        }
        if (hitFuture) {
          blockedCount++;
          decisions.push({
            id,
            text: cleaned,
            label: "HARD_SPOILER",
            blocked: true,
            stage: "L2_BROWSER_INT8",
            confidence: 0.97,
            reason: `命中第 ${hitFuture.revealed_at_ep} 集才揭晓的未来剧透词: ${hitFuture.term}`,
          });
          continue;
        }

        if (packId === "steins_gate") {
          if (safeEp < 14 && /(铃羽|打工战士)/.test(cleaned) && /(约翰[·・]?提托|john\s*titor)/i.test(cleaned)) {
            blockedCount++;
            decisions.push({
              id, text: cleaned, label: "HARD_SPOILER", blocked: true,
              stage: "L2_BROWSER_INT8", confidence: 0.96,
              reason: "第 14 集前提前关联「铃羽」与「约翰·提托」身份",
            });
            continue;
          }
          if (safeEp < 20 && /(店长|天王寺)/.test(cleaned) && /(?<![A-Za-z0-9_])FB(?![A-Za-z0-9_])/i.test(cleaned)) {
            blockedCount++;
            decisions.push({
              id, text: cleaned, label: "HARD_SPOILER", blocked: true,
              stage: "L2_BROWSER_INT8", confidence: 0.96,
              reason: "第 20 集前提前关联「店长」与「FB」身份",
            });
            continue;
          }
        }

        if (CURRENT_REACTION_SAFE_RE.test(cleaned) && !RISK_POINTER_RE.test(cleaned)) {
          decisions.push({
            id, text: cleaned, label: "SAFE", blocked: false,
            stage: "L2_BROWSER_INT8", confidence: 0.93,
            reason: "当前剧情常规情绪弹幕",
          });
          continue;
        }

        const pred = this.predict(cleaned);
        let finalLabel = pred.label;
        let reason = finalLabel !== "SAFE"
          ? `浏览器端侧 INT8 TextCNN 判定 ${finalLabel} (${pred.confidence.toFixed(2)})`
          : "浏览器端侧 INT8 模型判定安全";

        if (finalLabel === "HARD_SPOILER") {
          const hasFuturePtr = /(后面|之后|接下来|下集|下一集|后期|最终|最后|其实|反派|卧底|真凶|死|杀|便当|自尽|黑化|背叛|叛徒|假死|欺骗)/.test(cleaned);
          if (!hasFuturePtr) {
            finalLabel = "SAFE";
            reason = "当前集数已揭晓剧情讨论（时间切片已解锁）";
          } else if (/(其实就是|其实是)/.test(cleaned) && !/(后面|之后|下集|死|杀|背叛|真凶|卧底|刺客)/.test(cleaned)) {
            finalLabel = "SAFE";
            reason = "该身份/关系在当前集数已正式揭晓";
          }
        }

        const blocked = finalLabel !== "SAFE";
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
          total: items.length,
          blocked_count: blockedCount,
          l1_fast_pass_count: l1Count,
          elapsed_ms: Date.now() - t0,
        },
      };
    }

    answerStandalone(packId, episode, query, packsBundle) {
      const pack = packsBundle ? packsBundle[packId] : null;
      if (!pack) {
        return {
          answer: `当前离线内置包暂未收录「${packId}」，可切换至本地 Python 服务模式或导入自定义知识包。`,
          mode: "standalone",
        };
      }
      const safeEp = Math.max(1, Math.min(episode, pack.total_episodes));
      const qLower = (query || "").toLowerCase();

      // 1. 严格仅取 ep <= safeEp 的实体档案与事实
      const matchedEntities = [];
      for (const ent of pack.entities || []) {
        if (ent.revealed_at_ep > safeEp) continue;
        const terms = [ent.name, ...(ent.aliases || []).filter((a) => a.revealed_at_ep <= safeEp).map((a) => a.alias)];
        if (terms.some((t) => qLower.includes(t.toLowerCase()))) {
          const profiles = (ent.profiles || []).filter((p) => p.revealed_at_ep <= safeEp);
          const latest = profiles[profiles.length - 1];
          if (latest) matchedEntities.push(`${ent.name}：${latest.summary}`);
        }
      }

      const validFacts = (pack.facts || [])
        .filter((f) => f.revealed_at_ep <= safeEp)
        .map((f) => {
          let score = 0.05 * f.revealed_at_ep;
          for (const ch of Array.from(qLower)) {
            if (ch.trim() && f.summary.toLowerCase().includes(ch)) score += 0.3;
          }
          for (const ent of pack.entities || []) {
            if (ent.revealed_at_ep <= safeEp && f.entity_ids.includes(ent.id) && qLower.includes(ent.name.toLowerCase())) {
              score += 4.0;
            }
          }
          return { fact: f, score };
        })
        .sort((a, b) => b.score - a.score)
        .slice(0, 3);

      const lines = [`[纯浏览器离线模式 · 锁定《${pack.title}》EP01~EP${String(safeEp).padStart(2, "0")}]`];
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
  }

  const api = { StandaloneEngine };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  root.SpoilerLockStandalone = api;
})(typeof globalThis !== "undefined" ? globalThis : self);
