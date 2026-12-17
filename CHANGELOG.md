# Changelog

本项目遵循 [Semantic Versioning](https://semver.org/) 语义化版本规范；`1.0.0` 正式版发布前均采用 `0.x.y` 预览迭代。

> **版本管理与发版节奏**：日常功能优化、性能重构与测试加固持续合入 `main` 分支并通过全量 CI 门禁，仅在累积重大阶段成果时打单个 SemVer tag 并发布带扩展产物的 GitHub Release，避免产生碎片化版本号。历史中间版本已归并至对应核心里程碑。

---

## [0.40.0] - 2026-12-17（里程碑：36 部知识包生态 · 84 题对抗 · 全链路工作台）
- **Knowledge Hub 扩充至 36 部作品（Hub r10）**：覆盖《命运石之门》《魔法少女小圆》《Re:0》《葬送的芙莉莲》《巨人》《电锯人》《我推的孩子》《天国大魔境》《紫罗兰永恒花园》《咒术回战 第二季》《86 -不存在的战区-》《无职转生 第一季》《辉夜大小姐 第三季》等 36 部热门作品；`hub/catalog.json` 与 `extension/assets/registry.json` 同步 `revision: 10`，全仓通过 `SHA-256` 校验与零前向泄露审计。
- **多季番剧精准分季隔离匹配**：升级 `extension/hub_core.js` 的 `seasonsOf()` 与 `match()` 分季校验逻辑，及 `matchWatchList()` 智能联动推荐与「一键安装匹配包 / 一键更新全部」，确保 S2/S3 专包精准生效并严防跨季误匹配。
- **全番剧动态示例弹幕与对抗评测升级**：`eval/multi_anime_qa_cases.json` 扩至 **84 题跨 12 作品**，SpoilerLock Full 实测保持 **100.0%（0 泄露）**与 **100.0% 实体盲化覆盖**；`get_sample_danmakus()` 接入 `TemporalStore` 为全仓 36 部动态生成安全/剧透/拆字演示弹幕；Web 伴看台新增实时规模状态栏与快速筛选。
- **离线剧情档案与追番生产力增强**：`extension/dossier.js` 新增逐集变化计算 `computeEpisodeDelta()`（支持 `ArrowLeft`/`ArrowRight` 步进与 `.is-new` 高亮）、追番进度自动同步及无剧透 Markdown 笔记导出；追番中心上线 RFC 5545 日历 `.ics` 导出、防剧透知识包覆盖卡片及集中屏蔽词管理弹窗。
- **开发者与运维 CLI 闭环**：`src/spoiler_lock/cli.py` 新增 `audit`、`list-packs`、`adversarial` 与 `benchmark` 命令；`extension/corrections.html` 支持一键复制脱敏统计；`extension/start.html` 内置实时 INT8 弹幕试测沙盒；`eval/obfuscation_cases.json` 扩至 40 条且双端保持 **0 误杀、0 漏检、0 分歧**。

## [0.30.0] - 2026-12-17（里程碑：抗拆字混淆双端同源 · 离线剧情档案 · 热力时间轴）
- **双端同源抗拆字混淆体系**：在 `src/spoiler_lock/danmaku/shield.py`、`onnx_scorer.py`、`guardrail.py`、`extension/textcnn_runtime.js` 与 `page_shield.js` 中统一实现 `normalize_danmaku_text` / `normalizeDanmakuText` / `deobfuscateCjk`，自动剥离隐形填充符并安全折叠汉字间 `· / . / _ / *` 等拆字分隔符，全链路防止拆字绕过。
- **离线「无剧透剧情档案 & 动态关系网」（Dossier）**：新增纯离线 `extension/dossier.html`、`dossier.js`、`dossier.css`，支持按集数与秒数锁死渲染角色 SVG 关系网、1 跳邻居聚焦、伏笔追踪筛选、法向避让标签与 SVG / 2x 高清 PNG 导出。
- **推荐封面护盾与交互式剧透热力时间轴**：`extension/page_shield.js` 自动同步模糊剧透推荐卡片与未解锁选集封面；`extension/content.js` 的 `#sl-heatmap` 支持按分钟桶查看剧透分布并点击跳转。
- **跨平台导入导出与工程文档**：`extension/catalog.js` 新增 MyAnimeList XML、CSV/TSV 离线导入与 Markdown 手账导出；新增 `docs/ARCHITECTURE.md` 系统架构白皮书、`docs/BENCHMARKS.md` 可复现基准报告，并通过全仓知识包 `validate_packs.py` 强制门禁。

## [0.20.0] - 2026-12-17（里程碑：全域页面防剧透 · 追番中心五态 · 双端同源 INT8）
- **B 站全域页面防剧透护盾（`extension/page_shield.js`）**：支持 B 站新版 Shadow DOM 评论区（`bili-comments`）、楼中楼、右侧相关推荐、右侧弹幕列表与未解锁选集标题遮罩，并接入全球/作品自定义屏蔽词（`customKeywords`）与快捷键 `Alt+Shift+S` / `Alt+Shift+M`。
- **双端同源 INT8 零分歧与 Hybrid RRF 底座**：Python 端直接载入浏览器同源 `textcnn_int8.bin` 实现向量化推理（单条 ~`0.29 ms`，跨端 704 条回放 **0 分歧**）；新增 `OpenAICompatibleEmbedder` 与 SQLite `fact_embeddings` 持久化向量缓存。
- **无剧透前情提要（Recap）全栈闭环**：新增 `AntiSpoilerQAEngine.recap()`、`POST /api/recap`、Web 工作台 Recap 面板及扩展端纯离线 `recapStandalone`。
- **追番五态管理、战报海报与商店合规**：上线「在看 / 待看 / 已看完 / 搁置 / 弃番」五态管理、本机评分短评（`watchNotes`）、Canvas `1080×1350` 离线战报卡 PNG 导出、商店图标（`icons/icon{16,48,128}.png`）、中英隐私政策（`docs/PRIVACY.md`）与 `spoiler-lock doctor` 自检工具。

## [0.13.x] - 2026-12-12 ~ 2026-12-16（里程碑：离线追番中心 · 语义分类器与误拦治理）
- **离线追番中心与生态能力**：Built-in 6,111 部 `bangumi-data` 离线番剧索引与 1-9999 集进度核对；支持每周更新日历、桌面开播提醒、Bangumi 变更比对及 `spoilerlock-watchlist-v3` 本地备份。
- **SpoilerPack Studio & Knowledge Hub**：支持在 Web 端可视化导入 `.srt`/`.ass`/`.txt` 构建知识包、核对字幕编号证据与在线浏览安装 Hub 可选扩展包。
- **播放器全屏自适应与服务超时降级**：支持网页全屏/多视频隔离、本页策略覆盖、自愿逐条纠错导出与 450 ms 本地服务超时平滑回退浏览器端模型。
- **32 KiB 离线语义层与平衡模式误拦治理**：上线 32 KiB INT8 语义分类器、12 秒前文窗（`useContext`）、`SpoilerBench` 双端自动化评测基准与 `balanced` 误拦复核模型。

## [0.3.0] - 2026-12-10（早期基础里程碑：三层防剧透引擎 · 端侧弹幕护盾 · 秒级解锁）
- **三层纵深防剧透问答引擎**：物理时间切片 Hybrid RRF 检索 + 推理期实体匿名化盲化（`[CHAR_XX]`）+ 生成后剧透审计护栏，配合同屏裸奔对照（Arena PK）与 SSE 流式工作台。
- **零依赖纯浏览器端侧弹幕护盾**：133 KB INT8 TextCNN 神经网络结合 B 站 `seg.so` `Fetch/XHR` 双通道拦截，支持零知识包通用防护与 `spoiler-lock` 秒级时间轴（`position_ms` / `video_time_sec`）解锁。
- **AI 字幕编号溯源构建器**：`PackBuilder` 自动解析分集字幕、锁定出场毫秒时间戳、强制绑定 `cue_ids` 证据并由 `AntiSpoilerPackAuditor` 清洗前向泄密词条。
