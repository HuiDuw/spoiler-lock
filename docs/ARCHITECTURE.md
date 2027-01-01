# SpoilerLock 技术架构白皮书

> 扩展在本机记录追番进度，在浏览器内过滤可识别的弹幕分段和页面内容。可选的本地服务提供模型问答和知识包构建。页面结构、播放器加载时序和标注覆盖都会影响保护效果。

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

### 可下载的离线体验

扩展的 `tour.html` 只加载包内资源。`scripts/build_tour.py` 把同一组生产脚本、INT8 权重、原创示例和插图封装进一个 HTML，脚本与样式通过内容摘要匹配，禁止网络连接。页面只在内存中模拟暂停、跳集、回拖和排期调整，不连接运行中的扩展、账号或服务。重建检查与断网交互测试分别防止文件过期和行为分歧。

## 二、B 站 `seg.so` 弹幕拦截机制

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
   - `python eval/spoilerbench.py run --strict` 检查 Python 和扩展是否给出相同判定。`totals` 另按标签计算误拦和漏拦，`python_error_stages` 汇总触发阶段。`eval/precision_metrics.json` 是历史评测，三部作品的 `balanced` 时间轴样本 F1 为 `0.6054`。最新离线回放见[基准报告](BENCHMARKS.md)。

---

## 四、三层防剧透 AI 伴看与 156 题跨 24 作品对抗验证原理

面对“请不要剧透，说说某角色真正身份”的诱导式提问，仅靠 Prompt 约束无法阻止大模型利用预训练记忆抢答。因此 [qa_engine.py](../src/spoiler_lock/engine/qa_engine.py) 构建了三道物理隔离防线，并在扩展端 [background.js](../extension/background.js) 支持 `local_backend` 模式开启 `offlineFallback` 后当本地服务断连或返回 `5xx` 时自动切换内置 `StandaloneEngine` 离线兜底（播放页以清晰提示标识降级回答）：

| 防线层级 | 核心模块 | 物理/算法隔离机制 |
|---|---|---|
| **L1 时间切片检索** | `TemporalStore` + `HybridRetriever` | SQLite 开启 WAL 与复合索引，冷导入批量 `executemany`，热启动按包级 SHA-256 跳过未变更数据并保留向量缓存。先按集号和揭晓时间过滤，再融合词法与语义向量排序。延迟和检索指标由 `spoiler-lock benchmark` 测量。 |
| **L2：推理期实体匿名化盲化** | `EntityMasker` | 采用最长优先匹配、大小写不敏感且对短 ASCII 实体名施加词边界隔离，将角色名、组织名与作品名一一映射为 `[CHAR_XX]` / `[ORG_XX]` / `[SHOW_01]`，彻底切断大模型直接关联训练记忆的通道，回答返回后再由本地双向映射表无损还原。 |
| **L3：生成后剧透审计护栏** | `SpoilerGuardrail` | 即使模型发生幻觉抢答或使用隐晦暗示（如泄露未来集合的专属实体词、跨集共现禁忌或剧透句式模板，经抗拆字归一化后匹配），护栏将在流式/非流式输出出口秒级截断，并切换至仅基于逐条二次审计安全摘要拼装的离线回退答案。 |

`spoiler-lock adversarial --mode mock` 使用固定模拟模型和 24 部作品的 156 道对抗题。未防护组泄露 123 题，完整方案泄露 0 题。结果用于回归测试，线上模型表现需要独立验证。

* **七端同构知识包不变式校验**：由 [pack_builder.py](../src/spoiler_lock/builder/pack_builder.py) 的 `validate_pack_invariants()` 作为单一权威来源，统一覆盖知识包构建、校验脚本、Hub 构建、`CLI audit/doctor`（含全量 `registry.json` `SHA-256` 校验）、Studio 体检、`TemporalStore` 入库与浏览器扩展导入；
* `scripts/build_hub.py` 为 Hub 的 36 个包生成 `registry.json` 和 `pack_coverage.json`。后者仅将包摘要映射到有 `facts` 的集数。目录更新后，摘要不一致就不展示旧计数。安装包和手动包可以从本地内容重新计数。贡献者通过 `spoiler-lock list-packs --gaps` 查看缺集区间。
* `outside_edition` 指当前版本未证实的词条。`revealed_at_ep` 使用总集数加一作为标记，不支持时间码或实体绑定。问答审计和弹幕过滤在全季结束后仍保护该词，提示中不展示原词或虚构集号。详见[分集资料复核](PACK_REVIEW.md)。

### 追番、排期与档案的进度边界

| 使用位置 | 数据依据 | 约束 |
|---|---|---|
| 弹窗、片单和 `shelf.html#queue` | `WatchUpdates.dashboard` 区分未完分集、下一集快捷链接、待补和排期 | `episode_nav.js` 在隔离环境只提取同组选集里的唯一相邻正片路径。后台核对发送页和集号，超过 30 天不使用。不会据此确认上线或已看 |
| 整季页切换到独立分集 | `WatchShelf.identify` 优先核对已记录的分集路径、集号和有效相邻链接 | 标题或别名只允许 `WatchLink.continuation` 提供唯一的候选。确认后在写锁内重新校验原进度，沿用原作品键，本集曾有整季地址时仅升级路径 |
| 确认关联待看 | `watch_link.js` 按本机番表精确匹配唯一编号，`watch_worker.js` 复核选择 | 只允许播放页主动确认。原子迁移排期、核对记录、资料、笔记、屏蔽词和时长，不推算前集 |
| 追番日历 | `planner.js` 按本地日历日期展开周播、单次和例外，`calendar_page.js` 预览 | 起止限制原排期，跨周改期独立生效。`null` 取消一次。通知按实际放送日分组，`.ics` 保留截止日、例外和移后或提前的单次事件 |
| 片单编辑、看完与撤销 | `watch_worker.js` 持有片单锁后调用 `WatchShelf.editPatch` | 核对旧值后一次写入。`priorDone` 仅保存本人确认、早于最高实播集的缺集集号，不能与跳过或已记录集重合。重看时把已看状态转到真实记录 |
| 批量导入 | `batch_page.js` 预览候选，后台按 Bangumi ID 再次去重 | 外部集数和状态存入 `watchNotes[key].reference`。不写入 `episodes`，不参与完成率或剧情解锁 |
| 新番发现 | `seasons.js` 按开播日分季，根据显式偏好、相似番名、评分、题材和排期排序 | 按条目 ID 去重。周播时刻按设备时区显示。`anime_genres.json` 与 `anime_index.json` 的番表来源摘要不一致时跳过题材。标记不会改变片单、排期或进度 |
| 追番助手 | `assistant.js` 从今日队列选出建议，使用 `WatchShelf.dossierCursor` 和 `dossier_core.js` 计算回顾范围 | AI 请求逐次确认，校验来源事实、审计结果和时间点。播放进度改变时丢弃旧回答，离线查找复用 `answerStandalone` |
| 片单同步 | `transfers.js` 生成与复核差异，`transfer_worker.js` 在片单锁内核对预览 | `watchShelfTransfer` 单项快照，版本 1。最多 100 个 `[编号, 状态, 集号, 总数]` 数组。已有记录只写参考 |
| 完整备份 | `restore_page.js` 在内存中保留文件。后台两次解析并以 `WatchRestore.inspect` 生成逐部摘要 | 仅接受追番中心的请求。在片单锁内复核选择、身份、冲突及容量，必要时再取屏蔽词锁，合成一次存储写入。已有作品只补有独立地址的缺集及其便签，保留本机 `latest` 和所有旧集。新增作品关闭自动记录、提醒和自动刷新 |
| 知识包中心、片单进入剧情档案 | `WatchShelf.dossierProgress` 根据包 ID 或唯一的精确匹配选取单条记录 | 从第 1 集连续核对，遇缺集或跳过即停。未看完和回看按 `at` 限制，不采用 `peak` 或最高集号。无法确认时从第 1 集 0 秒开始 |
| 播放页进入剧情档案 | `WatchShelf.playbackGap` 计算已追作品首个不连续集，`OPEN_DOSSIER` 传入当前集和毫秒位置或已确认的集末 | 存在缺集、未完或跳过时，按前一集末限制新弹幕、问答和选集。0 集也能遮罩。只在本页确认可以放宽边界，切集重置。编辑连续进度时丢弃旧回答和在途结果 |

---

## 五、最小权限边界与本机存储键清单

### 1. `extension/manifest.json` 权限清单

| 权限类别 | 声明字段 | 最小用途与安全边界 |
|---|---|---|
| 必需扩展权限 | `storage`, `alarms` | `chrome.storage.local` 保存本机数据，`alarms` 定时核对日历。手动快照使用限制在扩展可信上下文的 `chrome.storage.sync` |
| 可选扩展权限 | `notifications`（默认关闭） | 仅用户显式开启桌面开播/更新提醒并授权后弹窗。 |
| 可选宿主权限 | `https://api.bgm.tv/*`（默认关闭） | 按需检索、补全、按作品刷新，或手动按用户名读取公开动画收藏。省略凭据，不保存用户名、简介、封面图或分集标题 |
| 静态内容脚本域 | `https://www.bilibili.com/bangumi/play/*`, `https://www.bilibili.com/video/*` | 仅在用户主动播放的 B 站视频/番剧页内存内拦截 `seg.so` 与页面 DOM，**绝不读取 Cookie 或个人账号接口**。 |
| 可选回环地址 | HTTP 或 HTTPS 的 `127.0.0.1`、`localhost`、`[::1]` | 保存 Python 模式时按协议和主机申请一个地址。访问限已选端口，撤销当前地址后切回离线 |
| 公开 JSON | `host_permissions` 为空 | Knowledge Hub 按需用普通跨域请求读取固定 GitHub 仓库，拒绝重定向和凭据，核对安装包大小、摘要和结构 |

本机连接使用 `POST /api/extension/check` 发送空对象。服务只在回环连接上接受配置的 `chrome-extension://<id>`，仅开放该检查、弹幕过滤、问答和回顾四个 JSON POST。工作台的 Studio、对照测试和流式接口保持原有来源限制。健康检查成功在当前执行上下文最多复用 30 秒。每个实际请求仍核对回环权限、模式和地址。服务器在每次请求时独立核对来源。扩展 ID 不是密钥，服务不应暴露到公网。

### 追番自检的消息边界

弹窗或顶层播放页可请求 `OPEN_SUPPORT`。后台通过 `openerTabId` 指定来源标签，链接不传作品或进度。自检页只向该标签的顶层内容脚本请求 `CHECK_PLAYBACK`，对方校验扩展页面来源后返回四个枚举。播放页超时、关闭或没有可用脚本时，设备检查仍可独立完成。

`LOCAL_CHECKS` 和 `REPAIR_SCHEDULES` 只接受自检页请求。后台读取本机状态，用固定样例检查 INT8 推理和弹幕过滤。界面和复制预览都只使用已知枚举对应的文案，未知字段、原始异常和设备地址不参与拼接。重排在片单写锁内重新读取设置，跳过损坏片单和未授权任务，不主动发起联网查询或测试通知。

### 2. `chrome.storage.local` 核心存储键

| 存储键名 | 数据用途 | 说明 |
|---|---|---|
| `enabled`, `riskMode`, `strict`, `shieldComments`, `shieldRecommendations`, `shieldEpisodeTitles` | 护盾开关、过滤严格度与页面区域开关 | 默认 `standalone` 离线模式与 `protect` 风险策略 |
| `watchList`, `watchStatuses`, `watchNotes`, `watchSources`, `watchPlans`, `watchActivity`, `watchUpdates` | 本机追番、补记、五种状态、评分短评、导入参考、资料、日历与 30 天统计 | 按需导出 `v1` 至 `v5` JSON，短评最多 200 字。下一集链接和片长不导出。恢复时暂停记录，提醒和自动刷新关闭 |
| `watchMoments` | 每部最多 24 条前情便签，由集号、秒数和最多 120 字的正文组成 | 通过 `WatchShelf.continuousPoint` 判断显示范围。写入时在片单锁中校验播放位置与旧正文。扩展编辑器用限时一次性标识接收播放页定位。仅私人备份和恢复副本包含正文 |
| `watchNoticePrefs` | 隐藏片名、免打扰时段及其生效时间 | 仅本机。按原提醒时刻计算延后时间。变动通知只在 `watchUpdates` 暂存 `quietChangeAt`，醒来后重新核对未读变动。共用日历定时任务，发送前先记录已处理状态。两项都不进入同步、备份或恢复副本 |
| `seasonPreferences` | 常看星期、题材、以 Bangumi 编号为键的 `like` 和 `avoid` 标记 | `watch_worker.js` 持有片单锁后核对旧值。清空时核对整份偏好。排除在同步和导出之外 |
| `customKeywords` | `{ global: string[], works: Record<string, string[]> }` | 全局 + 作品专属自定义防剧透屏蔽词，同步作用于 `seg.so` 弹幕与页面评论/推荐 |
| `hubPacks`, `customPacks`, `hubCatalog` | 用户安装的知识包中心数据与本地导入包 | 经 Schema 与零前向泄露规则严格校验后生效 |
| `corrections`, `feedback`, `trial` | 可选逐条纠错、反馈和七天试用记录 | 三者单独导出。只有逐条纠错含弹幕原文。试用记录仅导出相对日、计数和固定选项自评，兼容 v1、v2 |

> 相关扩展文档：[隐私政策](PRIVACY.md) · [本机追番与续看指南](WATCHLIST.md) · [商店上架指引](STORE_PUBLISHING.md)
