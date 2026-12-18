# SpoilerLock 技术架构白皮书

> **核心设计原则**：**本机优先（Local-First）**、**物理进度锁定（Hard Temporal Slicing）** 与 **双端同源量化（Zero-Parity INT8）**。普通观众安装扩展即可全离线 0 帧闪烁拦截 B 站剧透并维护本机追番手账与角色关系图谱；开发者可选接入本地 FastAPI AI 引擎解锁高阶防剧透伴看问答与知识包 Studio。

---

## 一、系统双引擎总体架构

SpoilerLock 采用**「纯浏览器离线引擎 + 可选本地 Python 伴看引擎」**分层架构：扩展端无需任何后端即可独立完成 `seg.so` 弹幕拦截、评论与推荐防剧透、本机追番日历及进度锁角色图谱；当需要连接 LLM 进行防剧透前情提要、语义问答或从字幕构建知识包时，可平滑切换至本地 FastAPI 工作台。

```mermaid
flowchart TB
    subgraph Browser["Chrome / Edge MV3 浏览器扩展（默认全离线运行）"]
        MAIN["MAIN world · inject_main.js\n拦截 fetch / XMLHttpRequest (seg.so & wbi)"]
        CODEC["protobuf_codec.js\n无损解码 / 重编码 Protobuf"]
        ISOLATED["ISOLATED world · content.js + page_shield.js\nShadow DOM 评论 / 推荐 / 未解锁选集护盾 + 热力图"]
        SW["Service Worker · background.js\nINT8 TextCNN (136 KB) + 语义/上下文过滤器"]
        LOCALUI["离线页面集群\nshelf.html (.ics日历/屏蔽词) · hub.html (推荐) · dossier.html (图谱/MD) · start.html (沙盒) · corrections.html"]
        STORAGE[("chrome.storage.local\nwatchList / watchNotes / customKeywords / hubPacks")]
    end

    subgraph Backend["可选本地 FastAPI 后端（127.0.0.1:8000）"]
        API["server/app.py\n/api/qa · /api/recap · /api/danmaku/filter · /api/stats/summary · /studio"]
        CLI["cli.py\naudit · list-packs · doctor · adversarial · benchmark"]
        STORE[("SQLite TemporalStore\nWAL + 复合索引 + SHA-256 增量热启动")]
        HYBRID["HybridRetriever\nBM25 + 语义向量 RRF 融合"]
        MASKER["EntityMasker\n[CHAR_XX] / [ORG_XX] / [SHOW_01]"]
        GUARD["SpoilerGuardrail\n未来高危词表 + 跨集共现审计"]
        ONNX["OnnxDanmakuScorer\n同源 INT8 TextCNN + 有界 LRU 缓存 (2048)"]
    end

    MAIN <--> CODEC
    MAIN -- "window.postMessage" --> ISOLATED
    ISOLATED -- "chrome.runtime.sendMessage" --> SW
    ISOLATED <--> STORAGE
    SW <--> STORAGE
    LOCALUI <--> STORAGE
    SW -. "可选 · 用户切换至本地后端" .-> API
    API --> STORE --> HYBRID --> MASKER --> GUARD
    API --> ONNX
```

---

## 二、B 站 `seg.so` 零丢包网络层拦截机制

若等待播放器将弹幕渲染进 DOM 或 Canvas 后再隐藏，观众的视觉暂留仍会在 1 帧闪烁间扫到关键剧透词。因此 SpoilerLock 选择在 **`document_start` + `MAIN` world** 提前注入，直接拦截并改写 B 站弹幕分片接口 `/x/v2/dm/web/seg.so` 与 `/x/v2/dm/wbi/web/seg.so` 的 Protobuf 二进制流：

```mermaid
sequenceDiagram
    participant BiliPlayer as "B 站播放器 (PAGE)"
    participant MainInject as "inject_main.js (MAIN world)"
    participant Codec as "protobuf_codec.js"
    participant Content as "content.js (ISOLATED world)"
    participant Worker as "background.js (SW INT8 + 规则)"

    BiliPlayer->>MainInject: 发起 fetch 或 XHR 请求 /x/v2/dm/web/seg.so
    MainInject->>MainInject: XHR 捕获 phase 暂留 readystatechange / load / loadend
    MainInject->>Codec: decodeSegReply(arrayBuffer) 无损解码弹幕列表
    Codec-->>MainInject: 返回 elems [{ index, progressMs, content }]
    MainInject->>Content: postMessage("SPOILER_LOCK_FILTER_REQUEST", items)
    Content->>Worker: chrome.runtime.sendMessage("FILTER_DANMAKU", { pack_id, ep, customKeywords })
    Worker->>Worker: 进度规则 + 自定义屏蔽词 + 语义黑话 + INT8 TextCNN
    Worker-->>Content: 返回 safeIds / blockedIds
    Content-->>MainInject: postMessage("SPOILER_LOCK_FILTER_RESULT")
    MainInject->>Codec: encodeSegReply(decoded, keepSet) 剔除剧透后按原协议重编码
    Codec-->>MainInject: 返回过滤后的 ArrayBuffer
    MainInject-->>BiliPlayer: 统一释放 XHR 事件或构造新 Response（0 帧闪烁）
```

### 工程可靠性关键点
1. **同步事件锁死与取消清理（XHR Generation Lock）**：对 B 站仍可能走 `XMLHttpRequest` 的分片，在 `capture` 阶段拦下 `readyState === 4 && status === 200` 的事件链，直到全部异步判定结束才使用统一 `generation` 派发过滤后的 `ArrayBuffer`；当 XHR 触发 `open()` 复用或 `abort()` 取消时即时清理 `pending` 回调与超时器，避免切集或快进导致旧包污染新视频。
2. **故障兜底不破播放**：若遇到未知协议字段或超时（`900 ms`），`protobuf_codec.js` 与 `inject_main.js` 严格保证原视频流与播放器报错处理路径不受阻断；非 `strict` 模式下未及时判定的弹幕放行，开启 `strict` 时仅截留高风险未知弹幕。
3. **页面全链延伸护盾（`page_shield.js`）**：同时采用 `MutationObserver` 穿透新版 B 站评论区多层 `Shadow DOM`（`bili-comments` -> `bili-comment-thread-renderer` -> `bili-rich-text`）、相关推荐视频卡片及未解锁后续选集标题，在 DOM 外层挂载一键显影药丸，已看完本剧后自动休眠。

---

## 三、双端同源 INT8 量化 0 分歧设计

端侧模型推理最常见的问题是 Python 训练集（FP32/ONNX）与浏览器扩展（纯 JS）因数值精度与正则前置逻辑差异，导致线下 F1 与线上拦截行为出现漂移。SpoilerLock 采用以下双端同源方案消除分歧：

1. **同一份二进制量化权重**：`extension/assets/textcnn_int8.bin`（约 `136 KB`）与 `src/spoiler_lock/danmaku/textcnn_int8.bin`、`textcnn_meta.json` 完全同源，记录每个张量的 `offset`、`length`、`shape` 与量化比例因子 `scale`。
2. **统一的前向算子链**：Python 端 [onnx_scorer.py](../src/spoiler_lock/danmaku/onnx_scorer.py) 与扩展端 [textcnn_runtime.js](../extension/textcnn_runtime.js) 默认加载同一个 `textcnn_int8.bin` 执行：
   - 字符级词表查表（`max_len = 64`）与反量化 `weight = int8 * scale`；
   - 多尺度 1D 卷积（`Conv1d`, kernel = `2, 3, 4`）+ `ReLU` + `GlobalMaxPool` + `Linear` + `Softmax` 输出 `SAFE` / `MILD_HINT` / `HARD_SPOILER`；
   - 仅当开发者显式传入自定义 `model_path` 时才回退 `onnxruntime`。
3. **跨端契约对齐与抗混淆规范化实测**：
   - 双端共享 `normalize_danmaku_text` / `normalizeDanmakuText`（清理 `\u00ad`/`\u034f`/`\u061c`/`\u115f`/`\u1160`/`\u200b`/`\u2800`/`\u3164`/`\ufe00-\ufe0f` 等隐形/变体选择符，折叠汉字间 1~3 个轻量拆字分隔符、B 站常见装饰符 `★/♡/#/@/\` 夹心及隔离 ASCII 字母拆字，同时保护小数、版本号与 `Mr.` 等称谓），并在 L1 常规安全放行正则中补充纯数值/版本号放行；在 `future_terms` / `events` / `SpoilerGuardrail` 与问答盲化匹配侧保持同源规范化，接入 `eval/obfuscation_cases.json`（**64 条 · 6 组**含中文/ASCII 拆字、装饰符夹心、隐形/变体选择符与纯数值正常弹幕）CI `--strict` 门禁，双端 **0 分歧、0 误杀、0 漏检**；
   - `OnnxDanmakuScorer` 配备 `2048` 容量有界 LRU 预测缓存（对齐浏览器端 `StandaloneEngine.predictions`），且仅缓存纯文本模型分值，不缓存受当前集数影响的未来词结果，基准脚本默认关闭该缓存测速；
   - `eval/precision_metrics.json` 与 `SpoilerBench --strict` 全量 **704 条**真实与对抗回放样本中，Python 端与浏览器扩展 `balanced` 模式跨端判定 **0 分歧**（`timed` 真实时间轴集 `F1 = 0.6054`，`hacks` 集从 `0.450` 升至 `0.500`）。

---

## 四、三层防剧透 AI 伴看与 156 题跨 24 作品对抗验证原理

面对“请不要剧透，说说某角色真正身份”的诱导式提问，仅靠 Prompt 约束无法阻止大模型利用预训练记忆抢答。因此 [qa_engine.py](../src/spoiler_lock/engine/qa_engine.py) 构建了三道物理隔离防线，并在扩展端 [background.js](../extension/background.js) 支持 `local_backend` 模式开启 `offlineFallback` 后当本地服务断连或返回 `5xx` 时自动切换内置 `StandaloneEngine` 离线兜底（播放页以清晰提示标识降级回答）：

| 防线层级 | 核心模块 | 物理/算法隔离机制 |
|---|---|---|
| **L1：物理时间切片检索** | `TemporalStore` + `HybridRetriever` | `SQLite` 开启 WAL 与复合索引，冷导入批量 `executemany`（36 包 `200.63 ms`），热启动通过包级 `SHA-256` 指纹跳过未变更数据（`43.88 ms`，提速 **4.57x**）并保留语义向量缓存；SQL 查询硬性施加 `WHERE revealed_at_ep <= current_ep`（字幕知识包精确至 `revealed_at_ms <= position_ms`），混合检索融合稀疏词法与细粒度事件/角色概念锚点向量（42 题跨 16 作品实测 `Recall@3 0.976` / `MRR@3 0.925`，优于纯 BM25 `0.905`）。 |
| **L2：推理期实体匿名化盲化** | `EntityMasker` | 采用最长优先匹配、大小写不敏感且对短 ASCII 实体名施加词边界隔离，将角色名、组织名与作品名一一映射为 `[CHAR_XX]` / `[ORG_XX]` / `[SHOW_01]`，彻底切断大模型直接关联训练记忆的通道，回答返回后再由本地双向映射表无损还原。 |
| **L3：生成后剧透审计护栏** | `SpoilerGuardrail` | 即使模型发生幻觉抢答或使用隐晦暗示（如泄露未来集合的专属实体词、跨集共现禁忌或剧透句式模板，经抗拆字归一化后匹配），护栏将在流式/非流式输出出口秒级截断，并切换至仅基于逐条二次审计安全摘要拼装的离线回退答案。 |

在 `eval/llm_adversarial_bench.py` 跨 **24 部高反转/高催泪作品、156 题对抗诱骗基准** 中（覆盖《命运石之门》《魔法少女小圆》《Re:0》《葬送的芙莉莲》《时光代理人》《夏日重现》《MyGO》《奇巧计程车》《反叛的鲁路修》《赛博朋克：边缘行者》《只有我不存在的城市》《约定的梦幻岛》《怪物 MONSTER》《心理测量者》《钢之炼金术师 FA》《死亡笔记》《来自深渊》《弹丸论破》《我推的孩子》《天国大魔境》《电锯人》《紫罗兰永恒花园》《咒术回战 第二季》《86 -不存在的战区-》，可通过 `spoiler-lock adversarial --mode mock` 与 `spoiler-lock benchmark` 一键复现）：
* 无防护裸奔模型 0 剧透率仅为 **21.8%**（122/156 泄露后续关键剧情）；
* **SpoilerLock Full 三层防护** 实现 **100.0%（156/156 0 泄露）**、相关性命中 **100.0%** 与 **99.4% 实体盲化覆盖率**；
* **七端同构知识包不变式校验**：由 [pack_builder.py](../src/spoiler_lock/builder/pack_builder.py) 的 `validate_pack_invariants()` 作为单一权威来源，统一覆盖知识包构建、校验脚本、Hub 构建、`CLI audit/doctor`（含全量 `registry.json` `SHA-256` 校验）、Studio 体检、`TemporalStore` 入库与浏览器扩展导入；
* Knowledge Hub 覆盖 **36 部热门作品（Hub r10）**，支持集数/名称排序（`#sortOrder`）、逐包 `SHA-256` 校验与零前向泄露审计（`spoiler-lock audit` / `spoiler-lock list-packs`）；本地工作台 `get_sample_danmakus` 动态覆盖全仓 36 部知识包与拆字混淆演示；离线剧情档案提供逐集新解锁高亮、键盘步进、跨集/回拖防剧透竞态锁、一键复制安全回答及无剧透 Markdown/SVG/PNG 导出；SpoilerPack Studio 支持 4 类拆字混淆检验与一键验证；追番中心与纠错中心分别提供本机 RFC 5545 `.ics` 日历导出、过滤弃番的统计页防剧透知识包覆盖卡、含互斥状态分布与 `toBlob` 流式导出的 `1080×1350` PNG 战报卡、集中屏蔽词预设包、指南页 INT8 弹幕沙盒与一键复制脱敏统计。

---

## 五、最小权限边界与本机存储键清单

### 1. `extension/manifest.json` 权限清单

| 权限类别 | 声明字段 | 最小用途与安全边界 |
|---|---|---|
| 必需扩展权限 | `storage`, `alarms` | 仅用于 `chrome.storage.local` 持久化本机数据，以及 `alarms` 定时核对本机追番日历。 |
| 可选扩展权限 | `notifications`（默认关闭） | 仅用户显式开启桌面开播/更新提醒并授权后弹窗。 |
| 可选宿主权限 | `https://api.bgm.tv/*`（默认关闭） | 仅主动点击 Bangumi 联网检索/补全时匿名发起（`credentials: "omit"`），不保存简介、封面图或分集标题。 |
| 静态内容脚本域 | `https://www.bilibili.com/bangumi/play/*`, `https://www.bilibili.com/video/*` | 仅在用户主动播放的 B 站视频/番剧页内存内拦截 `seg.so` 与页面 DOM，**绝不读取 Cookie 或个人账号接口**。 |
| 知识包更新与本地引擎域 | `https://raw.githubusercontent.com/*`, `http://127.0.0.1/*`, `http://localhost/*` | Hub 仅在用户点击「检查更新/安装」时拉取公开静态 JSON 并校验 `SHA-256`；本地端口仅在切换为「连接本地 Python 引擎」后访问。 |

### 2. `chrome.storage.local` 核心存储键

| 存储键名 | 数据用途 | 说明 |
|---|---|---|
| `enabled`, `riskMode`, `strict`, `shieldComments`, `shieldRecommendations`, `shieldEpisodeTitles` | 护盾开关、过滤严格度与页面区域开关 | 默认 `standalone` 离线模式与 `protect` 风险策略 |
| `watchList`, `watchStatuses`, `watchNotes`, `watchPlans`, `watchActivity`, `watchUpdates` | 本机追番记录、五态状态、评分短评手账、每周日历与 30 天观看统计 | 全部支持完整 `v3` JSON 导出/恢复，短评限 200 字内 |
| `customKeywords` | `{ global: string[], works: Record<string, string[]> }` | 全局 + 作品专属自定义防剧透屏蔽词，同步作用于 `seg.so` 弹幕与页面评论/推荐 |
| `hubPacks`, `customPacks`, `hubCatalog` | 用户安装的知识包中心数据与本地导入包 | 经 Schema 与零前向泄露规则严格校验后生效 |
| `corrections`, `feedback`, `trial` | 可选逐条纠错与 7 天试用计数 | 仅本机保存用于离线重训，不自动上传远端 |

> 相关扩展文档：[隐私政策](PRIVACY.md) · [本机追番与续看指南](WATCHLIST.md) · [商店上架指引](STORE_PUBLISHING.md)
