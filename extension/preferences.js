"use strict";

const RISK_MODE_NAMES = {protect:"保护优先", balanced:"平衡", off:"基础"};
const PREFERENCE_DEFAULTS = {
  dock: "right",
  compact: false,
  enabled: true,
  runMode: "standalone",
  apiBase: "http://127.0.0.1:8000",
  strict: true,
  offlineFallback: false,
  protection: "auto",
  riskMode: "protect",
  useContext: true,
  useHistory: false,
  collectCorrections: false,
  shieldComments: true,
  shieldRecommendations: true,
  shieldEpisodeTitles: true,
};

// Popup and guide share the same origin. Serialize their read/check/write cycle,
// but keep previews in memory and only write fields edited on this page.
class PreferenceDraft {
  constructor(defaults, render) {
    this.defaults = defaults;
    this.render = render;
    this.saved = {...defaults};
    this.pending = new Map();
    this.busy = true;
    this._onChanged = null;
  }

  async load() {
    try {
      await navigator.locks.request("spoilerlock-preferences", async () => {
        const raw = await chrome.storage.local.get(this.defaults);
        this.saved = {...this.defaults, ...(raw && typeof raw === "object" ? raw : {})};
        // 避免重复调用 load() 时叠加注册存储变更监听器。
        if (!this._onChanged) {
          this._onChanged = (changes, area) => {
            if (area !== "local" || !changes || typeof changes !== "object") return;
            const changed = Object.keys(this.defaults).filter(key => Object.hasOwn(changes, key) &&
              (changes[key].newValue ?? this.defaults[key]) !== this.saved[key]);
            if (!changed.length) return;
            for (const key of changed) this.accept(key, changes[key].newValue ?? this.defaults[key]);
            if (!this.busy) this.render("sync", changed);
          };
          chrome.storage.onChanged.addListener(this._onChanged);
        }
      });
    } catch {
      this.busy = true;
      this.render("failed");
      return;
    }
    this.busy = false;
    this.render("load");
  }

  accept(key, value) {
    if (!Object.hasOwn(this.defaults, key)) return;
    const next = value ?? this.defaults[key];
    this.saved[key] = next;
    if (this.pending.get(key)?.value === next) this.pending.delete(key);
  }

  value(key) {
    if (this.pending.has(key)) return this.pending.get(key).value;
    return Object.hasOwn(this.saved, key) ? this.saved[key] : this.defaults[key];
  }

  edit(key, value) {
    if (this.busy || !Object.hasOwn(this.defaults, key)) return;
    if (value === this.saved[key]) this.pending.delete(key);
    else this.pending.set(key, {base:this.pending.get(key)?.base ?? this.saved[key], value});
    this.render("edit");
  }

  get conflicts() {
    return [...this.pending.keys()].filter(key => this.pending.get(key).base !== this.saved[key]);
  }

  resolve(keep) {
    for (const key of this.conflicts) {
      if (keep) this.pending.get(key).base = this.saved[key];
      else this.pending.delete(key);
    }
    this.render("edit");
  }

  discard() {
    this.pending.clear();
    this.render("edit");
  }

  async save() {
    if (this.busy || this.conflicts.length) return;
    this.busy = true;
    this.render("saving");
    let status = "failed";
    try {
      const result = await chrome.runtime.sendMessage({
        type:"SAVE_PREFERENCES", edits:Object.fromEntries(this.pending)
      });
      if (result?.connection) return result.connection;
      if (!result?.ok) throw new Error();
      const current = await chrome.storage.local.get(this.defaults);
      for (const key of Object.keys(this.defaults)) this.accept(key, current?.[key] ?? this.defaults[key]);
      status = result.conflict ? "sync" : "saved";
    } catch {
      // Preserve the user's draft on storage failure.
      status = "failed";
    } finally {
      this.busy = false;
      this.render(status);
    }
  }
}

const PREFERENCE_LABELS = {
  dock: "侧边栏位置",
  compact: "精简界面",
  enabled: "弹幕护盾开关",
  runMode: "运行模式",
  apiBase: "本地服务地址",
  strict: "严格超时策略",
  offlineFallback: "离线降级回退",
  protection: "默认防护策略",
  riskMode: "全局策略",
  useContext: "上下文时间窗",
  useHistory: "本地历史特征",
  collectCorrections: "逐条纠错收集",
  shieldComments: "评论区护盾",
  shieldRecommendations: "推荐标题护盾",
  shieldEpisodeTitles: "选集标题护盾",
};

// Both forms use these controls. Resolving a conflict never commits the draft.
function bindPreferenceActions(draft, saveButton) {
  const el = id => document.getElementById(id);
  el("takeLatest").onclick = () => draft.resolve(false);
  el("keepDraft").onclick = () => draft.resolve(true);
  el("undoDraft").onclick = () => draft.discard();
  return () => {
    const conflicts = draft.conflicts;
    saveButton.disabled = draft.busy || !!conflicts.length;
    el("undoDraft").hidden = draft.busy || !draft.pending.size;
    el("prefConflict").hidden = !conflicts.length;
    if (!conflicts.length) return;
    const fields = conflicts.map(key => {
      if (key === "riskMode" && Object.hasOwn(RISK_MODE_NAMES, draft.saved.riskMode)) {
        return "全局策略（最新为" + RISK_MODE_NAMES[draft.saved.riskMode] + "）";
      }
      return Object.hasOwn(PREFERENCE_LABELS, key) ? PREFERENCE_LABELS[key] : key;
    });
    el("prefMessage").textContent = "其他页面已更改" + fields.join("和") + "。请核对后再保存。";
  };
}
