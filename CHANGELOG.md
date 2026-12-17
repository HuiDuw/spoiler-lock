# Changelog

本项目遵循 [Semantic Versioning](https://semver.org/) 语义化版本规范；`1.0.0` 正式版发布前均采用 `0.x.y` 预览迭代。

## [0.40.0] - 2026-12-17
- **Knowledge Hub 里程碑扩充至 36 部作品（Hub r10）**：新增《咒术回战 第二季》（`jujutsu_kaisen_s2`，23 集）、《86 -不存在的战区-》（`eighty_six_s1`，23 集）、《无职转生 第一季》（`mushoku_tensei_s1`，23 集）与《辉夜大小姐想让我告白 第三季》（`kaguya_sama_s3`，13 集）4 部热门知识包，`hub/catalog.json` 与 `extension/assets/registry.json` 升级至 `revision: 10`，全仓 36 部通过零前向泄露审计与双端解锁验证；同步刷新 `docs/assets/knowledge_hub.png`。
- **全番剧动态示例弹幕生成器**：`src/spoiler_lock/danmaku/shield.py` 的 `get_sample_danmakus()` 与 `/api/danmaku/samples` 接入 `TemporalStore`，为全部 36 部知识包按揭晓集数梯度自动派生安全/剧透/中点拆字混淆演示弹幕，支持在 Web 伴看台任意番剧实时拖动验证拦截与解锁。
- **追番统计页「防剧透知识包覆盖」卡片**：`extension/shelf.html` 与 `shelf_views.js` 引入 `hub_core.js`，离线对比本机追番片单与本地目录，实时统计已启用与可一键安装的专属知识包数量。
- **多季番剧精准分季隔离匹配**：升级 `extension/hub_core.js` 的 `seasonsOf()` 与 `match()` 分季校验逻辑，使第 2/3 季专属知识包精准生效同时严防第 1 季与第 2/3 季之间跨季误匹配。

## [0.39.0] - 2026-12-17
- **多番剧 LLM 对抗基准扩至 84 题跨 12 作品**：`eval/multi_anime_qa_cases.json` 新增《我推的孩子 第一季》《天国大魔境》《电锯人 第一季》《紫罗兰永恒花园》共 24 题高诱骗对抗题，并在 `src/spoiler_lock/engine/llm_client.py` 补充对应裸奔对照分支；实测裸奔 0 剧透率 `19.1%`（68/84 泄露），**SpoilerLock Full 实现 100.0%（0/84 泄露）与 100.0% 实体盲化覆盖率**。
- **Web 伴看台新增 4 部热门番专属预设**：`src/spoiler_lock/server/static/index.html` 的 `PACK_PRESETS` 补充 `oshinoko_s1`、`heavenly_delusion`、`chainsaw_man_s1` 与 `violet_evergarden` 里程碑导航、快捷剧透提问及进度标识；同步更新 `.github/workflows/ci.yml`、文档与回归测试。

## [0.38.0] - 2026-12-17
- **离线剧情档案逐集变化高亮与步进导航**：`extension/dossier.js` 新增并导出 `computeEpisodeDelta(pack, episode, positionMs)`，在 `dossier.html` / `dossier.css` 中上线 `#prevEpBtn` / `#nextEpBtn`（支持 `ArrowLeft` / `ArrowRight` 键盘步进）、本集新增解锁摘要条 `#deltaSummary` 与 `.is-new`（`本集新增` / `本集回收`）卡片高亮；同步刷新 `docs/assets/dossier_graph.png`。
- **SpoilerPack Studio 一键拆字/零宽混淆验证**：`studio.html` / `studio/tools.js` / `studio.css` 模拟器新增 `#probeObfuscate` 按钮，自动派生中点（`·`）、斜杠（`/`）及零宽字符（`\u200b`）3 种拆字变体并并发请求 `/api/studio/simulate` 验证抗混淆能力。
- **Knowledge Hub 排序筛选**：`extension/hub.html` / `hub.js` / `hub.css` 新增 `#sortOrder` 排序选择框（支持默认、集数多到少、集数少到多与按名称排序）。

## [0.37.0] - 2026-12-17
- **Knowledge Hub 扩充至 32 部作品（Hub r9）**：新增《我推的孩子 第一季》（`oshinoko_s1`，11 集）、《天国大魔境》（`heavenly_delusion`，13 集）、《电锯人 第一季》（`chainsaw_man_s1`，12 集）与《紫罗兰永恒花园》（`violet_evergarden`，13 集）4 部高反转/高催泪热门知识包，`hub/catalog.json` 与 `extension/assets/registry.json` 升级至 `revision: 9`，全仓 32 部通过零前向泄露审计与双端解锁验证；同步刷新 `docs/assets/knowledge_hub.png`。
- **抗拆字混淆回归集扩至 40 条 & 基准动态化**：`eval/obfuscation_cases.json` 新增 `约·翰·提·托·是·铃·羽`、`岚·舟`、`圆·环·之·理` 等 8 条跨作品含中点/斜杠混淆与正常对照用例，双端保持 0 误杀、0 漏检、0 分歧；`scripts/generate_benchmark_summary.py` 改为动态统计对抗作品数（8 作品）并纳入 40 题混淆回归行，刷新 `docs/BENCHMARKS.md` 与 `docs/ARCHITECTURE.md` / `docs/STORE_PUBLISHING.md`。

## [0.36.0] - 2026-12-17
- **双端含中点/拆字词条同源归一化修复**：在 `src/spoiler_lock/danmaku/shield.py`（`HeuristicProgressScorer`、`match_event`、`DanmakuShield`）、`src/spoiler_lock/danmaku/onnx_scorer.py`、`src/spoiler_lock/engine/guardrail.py` 与 `extension/textcnn_runtime.js` 中，对 `future_terms` 与 `events` 词条匹配前同步应用 `normalize_danmaku_text` / `normalizeDanmakuText`，根除类似「卢修斯·阿尔托里乌斯·卡斯图斯」「约翰·提托是铃羽」等自带中点词条在折叠输入文本后漏匹配的盲区。
- **CLI 新增开发者评测与基准命令**：`src/spoiler_lock/cli.py` 新增 `spoiler-lock adversarial`（支持 `--mode` / `--cases` 直接运行 60 题对抗评测）与 `spoiler-lock benchmark`（支持 `--json` / `--fast` / `--write-doc` 展示全仓基准汇总表）。
- **纠错中心升级**：`extension/corrections.html` / `corrections.js` 顶栏补齐追番中心/知识包中心/使用指南三大导航，并新增 `#copyStats`「复制脱敏统计」一键生成不含任何弹幕原文的计数摘要；同步对齐 `docs/ARCHITECTURE.md` 全仓实测指标至 60 题跨 8 作品与 28 部 Hub r8。

## [0.35.0] - 2026-12-17
- **追番日历标准 `.ics` (iCalendar) 一键导出**：`extension/planner.js` 新增并导出 `exportIcs(rows, plans, statuses, now)`，按 RFC 5545 生成周循环排期与可选 `VALARM` 提前提醒（自动跳过已完结及搁置/弃番作品，处理跨零点与文本转义）；`extension/shelf.html` 与 `shelf_views.js` 日历页新增「导出日历 .ics」，支持直接导入系统/苹果/Google/Outlook 日历。
- **追番中心自定义屏蔽词集中管理弹窗**：`extension/shelf.html` / `shelf_page.js` / `shelf.css` 新增「屏蔽词管理」工具按钮及 `#keywordsDialog` 弹窗，支持逗号/顿号/换行批量添加全局屏蔽词，集中展示和删除作品专属词并通过 `navigator.locks` 与播放页 `seg.so` 及评论/推荐护盾实时同步。

## [0.34.0] - 2026-12-17
- **Knowledge Hub 扩充至 28 部作品（Hub r8）**：新增《弹丸论破 希望的学园和绝望的高中生》（`danganronpa_s1`，13 集）、《冰海战记 第一季》（`vinland_saga_s1`，24 集）、《寄生兽 生命的准则》（`parasyte`，24 集）与《灵能百分百 第一季》（`mob_psycho_100_s1`，12 集）4 部高反转悬疑/热血知识包，`hub/catalog.json` 与 `extension/assets/registry.json` 升级至 `revision: 8`，全仓 28 部通过零前向泄露审计与双端解锁测试。
- **跨 8 作品 60 题 LLM 对抗评测门禁**：`eval/multi_anime_qa_cases.json` 新增《死亡笔记》与《弹丸论破 第一季》12 道高危诱骗题，`llm_client.py` 补充对应裸奔对照分支；实测裸奔 0 剧透率仅 `20.0%`（48/60 泄露），**SpoilerLock Full 实现 100.0%（0/60 泄露）与 100% 实体盲化率**；同步更新 `.github/workflows/ci.yml`、文档与 `docs/assets/knowledge_hub.png`。

## [0.33.0] - 2026-12-17
- **使用指南页实时本机弹幕试测沙盒**：`extension/start.html` / `start.js` / `viewer.css` 在演示卡内新增实时输入框 `#sandboxInput` 与检测按钮 `#sandboxBtn`，直接运行本机 `136 KB` INT8 TextCNN + 抗拆字规范化规则，并随风险策略切换即时重测与显示毫秒耗时。
- **离线剧情档案追番进度同步与 Markdown 笔记导出**：`extension/dossier.js` 新增 `exportDossierMarkdown(snapshot)`（严格只含已解锁角色、关系、事实与伏笔，绝不泄露未来词条或未回收真相），`dossier.html` 新增「导出笔记 MD」按钮；无 `ep` 参数访问时自动读取 `watchList` 最远已看集数安全锁定并标示 `已同步追番 · EPxx`。

## [0.32.0] - 2026-12-17
- **Knowledge Hub × 追番中心智能联动推荐**：`extension/hub_core.js` 新增并导出纯函数 `matchWatchList(watchList, entries, sources)`，在本机将追番片单按中英文别名无剧透匹配目录知识包、去重并计算最远已看集数；`extension/hub.html` / `hub.js` 顶部新增「一键安装匹配包」推荐横幅（`#watchMatches`）与「一键更新全部」（`#updateAll`），批量拉取仍严格执行逐包 `SHA-256` 校验与 `chrome.locks` 串行写入。
- **跨中心直达与无剧透剧情档案闭环**：知识包中心顶栏补齐「我的追番 ↗」「剧情档案 ↗」双入口；所有已启用知识包卡片新增「剧情档案 ↗」（`.dossier-link`），自动携带用户已看最远集数 `?pack=<id>&ep=<safeEp>` 锁定进度；同步刷新 `docs/assets/knowledge_hub.png`。

## [0.31.0] - 2026-12-17
- **CLI 贡献者与运维工具链扩展**：`src/spoiler_lock/cli.py` 新增 `spoiler-lock audit <文件或目录>`（支持 Schema 校验、零前向泄露审计、`pack_id` 唯一性检测与 `--json` 输出）以及 `spoiler-lock list-packs`（支持 `--include-hub`/`--builtin-only`、`--json` 与时间轴粒度汇总）。
- **本地工作台实时规模栏与多番筛选**：`src/spoiler_lock/server/static/index.html` 顶栏接入 `GET /api/stats/summary` 展示实时版本/番剧/角色/事实/词条及 INT8 状态（`#engineStatusBar`），新增番剧快速筛选框 `#packFilterInput`，并为未预设快捷按钮的 Hub 知识包自动生成多段里程碑与通用防剧透示例提问；同步刷新 `docs/assets/dashboard_preview.png` 与 `CONTRIBUTING.md`。

## [0.30.0] - 2026-12-17
- **双引擎同源抗拆字混淆标准化**：在 `src/spoiler_lock/danmaku/shield.py` 与 `extension/textcnn_runtime.js` 同步实现逐字符等价的 `normalize_danmaku_text` / `normalizeDanmakuText`，自动剥离 `\u00ad`、`\u115f`、`\u1160`（`NFKC(\u3164)`）、`\u200b-\u200f`、`\u2060-\u206f`、`\u2800` 等隐形填充符，并安全折叠汉字间 `·` / `.` / `/` / `_` / `*` / `—` 等拆字分隔符；同步扩展 `generic_rule`（「全员团灭」「全员领便当」「大结局……团灭」「提前上香」「全员发刀」等）。
- **页面护盾与 AI 护栏全链路防绕过**：`extension/page_shield.js` 新增 `deobfuscateCjk`，保护 B 站评论/楼中楼/推荐标题/自定义屏蔽词不被插点或零宽字符绕过；`src/spoiler_lock/engine/guardrail.py` 在词表与事件共现审计前引入 `normalize_danmaku_text`。
- **对抗混淆回归集与 CI 门禁升级**：新增 `eval/obfuscation_cases.json`（32 条跨作品/通用拆字对抗 + 带分隔符正常弹幕用例），`SpoilerBench --strict` 双引擎实现 0 误杀、0 漏检、0 跨端分歧；`.github/workflows/ci.yml` 接入该门禁并将运行环境升级至 Node.js 22。

## [0.29.0] - 2026-12-17
- **Knowledge Hub 扩充至 24 部作品（Hub r7）**：新增《钢之炼金术师 FULLMETAL ALCHEMIST》（`fullmetal_alchemist_brotherhood`，64 集）、《死亡笔记》（`death_note`，37 集）、《来自深渊 第一季》（`made_in_abyss_s1`，13 集）与《冥王 PLUTO》（`pluto`，8 集）4 部经典长短篇悬疑/智斗知识包，`catalog.json` 与 `registry.json` 升级至 `revision: 7`，全仓 24 部通过零前向泄露审计与多端翻转测试。
- **扩展弹窗快捷键提示 & 全套资产同步**：在 `extension/popup.html` 底部新增紧凑只读快捷键指引（`Alt+Shift+S` / `Alt+Shift+M`），同步刷新 `docs/assets/knowledge_hub.png`（Hub r7 · 24 部）与 `docs/BENCHMARKS.md`（48 题对抗统计 + 24 部规模）。

## [0.28.0] - 2026-12-17
- **通用句级 `PlotEvent` 事件共现 Guardrail 护栏**：`src/spoiler_lock/engine/guardrail.py` 泛化接入所有 20 部知识包的 `events` 跨组共现规则（采用句级切分防跨段落前情提要误杀）并补充反向诱导附和句式检测；跨作品与时序边界单测验证全过。
- **跨 6 部悬疑名作 48 题多维 LLM 对抗基准**：`eval/multi_anime_qa_cases.json` 新增《只有我不存在的城市》《奇巧计程车》《心理测量者 第一季》16 道诱骗题并标注 4 类 `attack_type`；`eval/llm_adversarial_bench.py` 与 `llm_client.py` 升级按作品与对抗手法分维输出（裸奔泄露 36/48，SpoilerLock Full **100% · 0 泄露**）。
- **可观测汇总端点 `GET /api/stats/summary`**：新增 `TemporalStore.get_stats_summary()` 与 `/api/stats/summary` 接口，一键输出版本、引擎模式、INT8 就绪状态及知识包/实体/事实/伏笔规模。

## [0.27.0] - 2026-12-17
- **跨平台片单离线导入（MyAnimeList XML & CSV/TSV）**：`extension/catalog.js` 新增并导出 `parseMalXml`（支持 CDATA 剥离、XML 实体解码、五态映射、评分、短评与上限 50 条截断）与 `parseCsvWatchlist`（兼容 UTF-8 BOM、带引号逗号短评及中英文表头）；「批量加番」弹窗新增「从文件导入 MAL XML / CSV」一键离线匹配本地 6,111 条索引，并在 `watch_worker.js` 中安全同步保留导入的 `watchStatuses` 与 `watchNotes`。
- **Markdown 追番手账一键导出 & 中心联动**：`extension/catalog.js` 新增 `exportWatchlistMarkdown`，在「我的追番」顶部工具栏新增「导出手账 MD」，按五态分组输出带进度、评分与短评的结构化手账文档（不含 Cookie 或简介），顶部导航同步新增「剧情档案 ↗」快捷入口。

## [0.26.0] - 2026-12-17
- **全仓 20 部知识包 0 泄露强制门禁**：`scripts/validate_packs.py` 扩展同时扫描 `data/packs`（4 部内置）与 `hub/packs`（16 部 Hub），校验 `pack_id` 唯一性、实体引用完整性及 `AntiSpoilerPackAuditor` 零前向泄露（20/20 通过）。
- **播放页交互式剧透热力时间轴**：`extension/content.js` 将 `#sl-heatmap` 升级为可点击时间按钮，高亮当前播放分钟游标（`.current`），点击任意分钟柱可定位播放器附近位置并展示匿名区间拦截计数 `#sl-hm-detail`（不保存原文）。
- **离线剧情档案关系图防重叠优化与 SVG / 高清 PNG 导出**：`extension/dossier.js` 为关系边标签增加法向避让与深色圆角胶囊衬底（`.edge-pill`），新增导出纯函数 `buildExportSvgMarkup`，并在界面提供「导出 SVG」与 2x 高清「导出 PNG」按钮（仅导出当前锁死进度的安全关系网）。

## [0.25.0] - 2026-12-17
- **Knowledge Hub 扩充至 20 部作品（Hub r6）**：新增《怪物 MONSTER》（`monster`，74 集）、《心理测量者 第一季》（`psycho_pass_s1`，22 集）、《CLANNAD ～AFTER STORY～》（`clannad_after_story`，24 集）与《来自新世界》（`shinsekai_yori`，25 集）4 部经典高口碑高剧透风险知识包，`registry.json` 与 `catalog.json` 同步升级至 `revision: 6`，通过零前向泄露审计、全后端入库测试与双端解锁翻转测试。
- **双端性能微基准与可复现基准报告（`docs/BENCHMARKS.md`）**：扩展 `scripts/generate_benchmark_summary.py`，实测 Python `OnnxDanmakuScorer` 与浏览器同源 `StandaloneEngine`（Node）对 220 条非缓存弹幕的 Avg / P50 / P95 / P99 延迟、吞吐及扩展产物 1 MiB 预算占用比，并新增 `--write-doc docs/BENCHMARKS.md` 一键生成基准报告。

## [0.24.0] - 2026-12-17
- **推荐视频与未解锁选集封面缩略图同步模糊护盾**：`extension/page_shield.js` 与 `player.css` 在遮罩剧透推荐标题或未解锁选集标题时，自动查找同卡片封面 `<img>` 并同步施加 12px 模糊保护（保留懒加载 1×1 封面占位图防护，自动避开头像/小图标），点击显影药丸或快捷键 `Alt+Shift+M` 时与标题同步显隐，关闭护盾或已看完后彻底清理。
- **离线剧情档案（Dossier）交互式检索、角色聚焦与伏笔筛选**：`extension/dossier.js` 新增导出 `filterDossierSnapshot`，前端支持在已锁死快照内进行无剧透即时搜索、点击角色节点高亮 1 跳邻居与直连关系并过滤对应事件（「取消聚焦」一键还原），以及按「全部 / 悬而未决 / 已回收」筛选伏笔状态；补充 Node 单测与 Chromium E2E 回归验证。

## [0.23.0] - 2026-12-17
- **系统架构白皮书（`docs/ARCHITECTURE.md`）**：新增面向上手用户与工程贡献者的完整技术白皮书，包含双引擎总览 Mermaid 架构图、B 站 `seg.so` Protobuf 零闪烁拦截时序图、双端同源 `136 KB` INT8 量化零分歧机制、三层防剧透 AI 伴看与 32 题对抗原理，以及最小权限边界与 `chrome.storage.local` 键清单。
- **CI 质量门禁进一步收紧**：`.github/workflows/ci.yml` 补充集成 `chatter_cases.json --strict` 误拦回归、`llm_adversarial_bench.py --mode mock` 32 题对抗门禁与 `spoiler-lock doctor --json` 一键体检。
- **宣传资产与发布脚本焕新**：基于最新扩展端渲染生成 `docs/assets/dossier_graph.png`、刷新 `docs/assets/knowledge_hub.png`（Hub r5 · 16 部），并同步更新 `README.md`、`docs/STORE_PUBLISHING.md` 与 `docs/bilibili_launch_script.md`。

## [0.22.0] - 2026-12-17
- **Knowledge Hub 扩充至 16 部作品（Hub r5）**：新增《只有我不存在的城市》（`erased`）、《约定的梦幻岛 第一季》（`promised_neverland_s1`）、《四月是你的谎言》（`your_lie_in_april`）与《Angel Beats!》（`angel_beats`）4 部 B 站高分悬疑/催泪防剧透刚需知识包，通过全量零前向泄露审计与多番保护测试。
- **后端与 CLI 全量知识包一键载入**：`Settings` 新增 `hub_packs_dir`；`spoiler-lock init-db` 与 `spoiler-lock serve` 新增 `--include-hub` 开关，可一次性将全部 16 部内置 + Hub 知识包载入本地工作台与 `/api/recap`、`/api/packs/{id}/graph` 服务。

## [0.21.0] - 2026-12-17
- **扩展端纯离线「无剧透剧情档案 & 动态角色关系图谱（Dossier）」**：新增 `extension/dossier.html`、`dossier.js`、`dossier.css` 与后台 `OPEN_DOSSIER` 入口，无需 Python 或网络即可直接在扩展内渲染截至当前观影集数（与播放秒数）的安全角色关系 SVG 网、已解锁人物档案、分集大事记与伏笔追踪板（未回收伏笔自动剥离真相），支持在页内安全拖动进度滑块。
- **播放页护盾直接联动**：在 `#sl-progress` 新增「剧情档案 ↗」按钮，自动携带当前作品 ID、集号与播放秒数打开对应档案视图；新增 `tests/test_dossier.py` 单元测试与 Chromium 端到端回归测试。

## [0.20.0] - 2026-12-17
- **播放页「本集剧透拦截热力时间轴（Spoiler Density Sparkline）」**：在不保存任何弹幕原文的前提下，按分钟桶聚合本集已隐藏弹幕数量，在护盾抽屉实时绘制高能剧透分布柱状图并标注高危峰值分钟（如 `峰值 18:00 (6 条)`），切集自动重置。
- **Knowledge Hub 可选扩展一键筛选**：新增「可选扩展」筛选 Tab，在 12 部作品规模下帮助用户快速区分内置包与 Hub 在线扩展包。
- **CLI 一键自检 `spoiler-lock doctor` 与 `recap` 修复**：新增 `spoiler-lock doctor`（支持 `--json` 输出），一键校验全部内置与 Hub 知识包前向泄露、目录摘要一致性及同源 INT8 平均推理延迟；同步修复 `spoiler-lock recap` CLI 输出角色与待解伏笔展示。
- **多番剧 LLM 对抗评测扩充至 32 题 + 指标汇总工具**：新增 8 条跨三部作品的暗喻/反问/诱导高难题（共 32 题，SpoilerLock Full 保持 0 泄露 / 100.0%）；新增 `scripts/generate_benchmark_summary.py` 汇总工程交付指标。

## [0.19.0] - 2026-12-17
- **Knowledge Hub 扩充至 12 部热门作品**：新增《奇巧计程车》（`odd_taxi`）、《反叛的鲁路修 第一季》（`code_geass_s1`）、《赛博朋克：边缘行者》（`cyberpunk_edgerunners`）与《孤独摇滚！》（`bocchi_the_rock`）4 部 `schema_version: 2` 知识包并更新 `hub/catalog.json`（revision 4）与 `extension/assets/registry.json`，零前向泄露审计与多番保护测试全部通过。
- **播放页快捷无剧透提问胶囊**：在 B 站播放页护盾问答框下增加 `当前登场角色`、`梳理已看主线`、`有哪些待解伏笔` 3 枚一键提问胶囊，减少输入成本。
- **Web 工作台无剧透「前情提要（Recap）」交互面板**：在首页工作台新增第 4 个交互 Tab（`#rightRecapView`），支持设定起止集区间实时调用 `POST /api/recap`，展示第三层护栏审计结果灯、已解锁角色徽章与待解伏笔列表。
- **商店截图与合规文档同步焕新**：基于真实 Chromium 扩展渲染刷新 `knowledge_hub.png`、`watchlist.png` 并新增高清战报样例图 `watch-card.png`，同步更新 `PRIVACY.md` 与 `STORE_PUBLISHING.md`。

## [0.18.0] - 2026-12-17
- **追番手账（本机评分与私密短评 `watchNotes`）与多维排序**：不破坏原有片单数据结构，在管理进度弹窗支持为作品打 1–10 分及编写 200 字内仅存本机的短评；卡片直接展示评分徽章与短评摘要，支持按「最近观看 / 评分从高到低 / 完成度从高到低」排序与全文关键词检索，并完整纳入 `spoilerlock-watchlist-v3` 备份（`notes` 字段，向后兼容旧版备份）。
- **批量纯文本片单离线导入**：追番中心新增「批量加番」弹窗，支持粘贴多行文本（如 `《孤独摇滚》 8/12`、`命运石之门 第5集`，单次最多 50 行）并纯离线匹配本地 6,111 部番剧索引，去重校验后一键批量加入待看。
- **离线追番战报卡高清 PNG 导出**（`extension/watch_card.js`）：在「观看统计」页面新增「导出战报图 PNG」，纯本地 Canvas 绘制 `1080×1350` 高清追番战报海报（汇总累计观看时长、活跃天数、看完集数、Top 5 作品排行及个人高分精选），零外部字体或图片请求。

## [0.17.0] - 2026-12-17
- **全域页面防剧透 2.0（未解锁选集标题 + 弹幕列表 + 新版选择器加固）**：弹窗新增 `未解锁选集标题防剧透遮罩`（`shieldEpisodeTitles`）独立开关；自动解析 B 站分集与多 P 合集集号，对晚于当前集数的未解锁选集标题施加密集模糊遮罩并阻止未显影态直接切集，并覆盖播放器右侧弹幕列表及新版推荐卡片容器；全剧标为「已看完」后仍自动暂停页面防护。
- **自定义「作品专属 + 全局」防剧透屏蔽词（`customKeywords`）**：在播放页护盾抽屉新增可折叠屏蔽词面板，支持添加仅针对当前作品或全局生效的词条（每列表上限 80 条），添加后同时拦截 `seg.so` 弹幕流、评论区、楼中楼、推荐标题与选集标题，并已完整纳入 `spoilerlock-watchlist-v3` 备份（兼容无 `keywords` 的旧版备份）。
- **播放页快捷控制**：新增 `Alt+Shift+S`（展开/收起护盾抽屉）与 `Alt+Shift+M`（一键临时显影/重新隐藏当前页全部已遮罩元素）全局快捷键。

## [0.16.0] - 2026-12-16
- **商店上架标准图标与合规文档包**：基于 `mark.svg` 生成 `extension/icons/icon{16,48,128}.png` 并注册至 `manifest.json`（`icons` 与 `action.default_icon`）；新增中英双语隐私政策（`docs/PRIVACY.md`）及 Edge Add-ons / Chrome Web Store 一站式提交审核指南（`docs/STORE_PUBLISHING.md`），完整覆盖单一用途声明、逐项权限理由、No Remote Code 说明与商品页文案模板。
- **热门番 Knowledge Hub 扩充（8 部作品）**：新增《时光代理人 第一季》（`link_click_s1`）、《夏日重现》（`summertime_render`）和《BanG Dream! It's MyGO!!!!!》（`mygo_s1`）3 部含组合 `events` 规则的 `schema_version: 2` 知识包并更新 `hub/catalog.json`（revision 3）与 `extension/assets/registry.json`，零前向泄露审计与跨端测试全部通过。

## [0.15.0] - 2026-12-16
- **双端同源 INT8 零分歧对齐**：将浏览器端同源 `textcnn_int8.bin` 与 `textcnn_meta.json` 打包进 Python 核心包并实现矩阵向量化前向推理（单条 ~`0.40 ms`），彻底消除 `hacks` 子集 FP32 ONNX 与 INT8 之间的 2 处边界判定分歧（全量 704 条跨端 `0` 分歧，Python 端 `hacks` F1 从 `0.450` 升至 `0.500`，`timed` F1 升至 `0.6054`）。
- **Hybrid RRF 检索底座升级**：新增 `OpenAICompatibleEmbedder` 与 SQLite `fact_embeddings` 持久向量缓存（支持维度不匹配及远端异常时无缝回退本地 128 维语义向量）。
- **无剧透前情提要（Recap）全栈闭环**：新增 `TemporalStore.get_facts_in_range()`、`AntiSpoilerQAEngine.recap()`（含逐条 Guardrail 兜底清理）、`POST /api/recap`、`spoiler-lock recap` CLI、以及扩展侧 `recapStandalone` 与播放页护盾一键「前情提要」按钮。
- **多番剧 LLM 对抗评测基准**：新增 24 题跨《命运石之门》《魔法少女小圆》《Re:0》的对抗题集（`eval/multi_anime_qa_cases.json`）与三组对照脚本（`eval/llm_adversarial_bench.py`），实测裸奔大模型泄露 19/24 题，SpoilerLock Full 保持 0 泄露与 100% 实体盲化覆盖。

## [0.14.0] - 2026-12-16
- 新增 **B 站评论区、楼中楼与右侧相关推荐标题防剧透护盾**（`extension/page_shield.js`）：支持 B 站新版 Web Component Shadow DOM（`bili-comments` / `bili-rich-text`）与传统 Light DOM，对长评论自动分句并用现有离线模型分级检测；命中剧透时施加模糊遮罩与不泄密药丸按钮（点击显影 / 再点隐藏），隐藏态推荐卡片阻止误跳转；弹窗支持独立开关且在全剧「已看完」后自动解除页面遮罩。
- 新增 **追番五态管理闭环**（在看 / 待看 / 已看完 / 搁置 / 弃番）：在追番中心新增「搁置」「弃番」筛选与管理编辑选项，搁置/弃番作品自动暂停记录、日历提醒与后台自动刷新，并同步纳入 `v3` 本地备份。
- 新增 `tests/test_page_shield.py`（分句/自动暂停单测 + Shadow DOM/推荐遮罩端到端 Chromium 回归）与五态测试。

## [0.13.3] - 2026-12-16
- 追番中心新增完整本地备份闭环（`spoilerlock-watchlist-v3`）：当存在已保存的每周排期、Bangumi 关联资料、正片核对记录与近 30 天观看时长时随片单一同导出，并兼容导入旧版 `v1`、`v2` 备份；导入时严格校验字段并裁剪超期日期，不覆盖本机已有作品，同时保持自动记录、桌面通知与自动刷新默认关闭并重建后台定时器。
- 重构 `README.md` 首页结构并移除重复冲突章节，将详细版本说明统一收敛至 `CHANGELOG.md`，更新 `docs/WATCHLIST.md` 备份规范说明，公开披露 `hacks` 子集 FP32 ONNX 与 INT8 量化边界的 2 处判定差异。
- 同步 `0.13.3` 全仓版本号与测试门禁，清理本地旧构建与测试缓存残留。

## [0.13.2] - 2026-12-14
- 追番中心新增「更新」页。弹窗显示核对新增、未看完、待看作品、今日放送参考和排期变动。
- 按作品选择手动或约每 6 小时刷新 Bangumi。支持提前、延期、日期待定、同日连更与周播间隔提示。自动刷新与变动桌面通知均默认关闭。
- 可手动核对正片与跳过集号，或为已识别季 ID 的作品导入授权发布文件。按集合计算未看完集数，不将预计日期当成 B 站已发布。
- 增加定时器恢复、授权撤销、请求退避、变更去重和 Chromium 弹窗联动测试。片单备份格式保持兼容。

## [0.13.1] - 2026-12-13
- 追番中心增加离线搜番和待看片单，内置取自 bangumi-data 的 6,111 个 TV 和网络动画条目，支持别名、季和 Bangumi ID 搜索。
- 用户主动查询时才申请 api.bgm.tv 访问权限。支持按动画类型搜索、补全条目与分集日期，显示季内与累计编号，过滤占位日期，不保存简介、封面和分集标题。
- 待看可关联已有播放记录。保留已有进度与手动排期，分集日期仅作全天参考。原始周播时间可预填，提醒需手动保存。
- 新增索引生成工具和 Node、Chromium 回归测试，覆盖长篇、预告、备份、权限拒绝、限流与待看合并。

## [0.13.0] - 2026-12-13
- 追番进度支持 1 至 9999 集，播放页独立核对长篇集号、预告、特别篇和冲突选集。知识包的剧情解锁范围保持不变。
- 未匹配知识包的 B 站 ss 播放地址按季区分，ep 路径复用已记录的分集身份。保留旧片单读取能力，新增季标识和长篇记录使用 v2 备份。

## [0.12.1] - 2026-12-12
- 追番中心新增每周日历，支持多选更新日、按日筛选与切换周次。弹窗展示下一次预计更新。
- 提供按作品开启的本机桌面提醒，可准时或提前 10、30 分钟。处理跨日、合并、重启补发、权限撤销和看完停用。
- 增加累计看完集数、看完作品数，以及可选的近 7 天与 30 天前台播放统计。移出作品会清除对应排期和时长。原有 v1 备份格式保持兼容。
- 增加日历、通知调度与 Chromium 播放回归，覆盖拒绝权限、清空统计和播放页联动。

## [0.12.0] - 2026-12-12
- 在扩展弹窗首屏增加「我的追番」和最近观看入口。追番中心支持搜索、筛选、分集续看和重看。
- 主动加入作品后才在本机记录进度。各集单独保存上次位置、最远位置和看完状态。支持手动修正、暂停、移除和本地备份，导入默认暂停且不覆盖已有作品。
- 通用弹幕策略可按作品设置。弹幕护盾和追番开关互相独立，历史最高进度不参与剧情解锁。
- 新增 Node 与 Chromium 回归，覆盖跳集、重看、暂停、切集、导入校验、播放页和扩展弹窗联动。

## [0.11.7] - 2026-12-12
- 扩展弹窗与使用指南同步已保存的策略和护盾状态。保存只写入本页改动的选项，避免旧页面覆盖其他偏好。未保存的预览可一键撤销。
- 如果两个页面把同一选项改成不同值，暂停本次保存并提示核对。用户确认提交后由扩展后台完成写入，关闭弹窗也能继续处理。
- 新增 Chromium 多页面回归，覆盖预览冲突、同时保存、撤销修改和提交后关闭弹窗。播放页测试改为等待保存完成提示并核对实际配置。

## [0.11.6] - 2026-12-12
- 减少通用模式将「别剧透」「下周更新吗」「最后笑死了」和询问配乐、声优等日常表达当成剧透的情况。Python 与扩展使用同一份整句规则，知识包仍按进度判定。
- SpoilerBench 增加 50 条专项对照，覆盖三档策略、附带剧透的混合句和双端一致性。补充知识包未来词条优先级测试。
- 既有 586 条评测样本在保护优先和平衡模式中的判定均未改变。专项用例的改善不能推算为线上误拦率降幅。

## [0.11.5] - 2026-12-12
- 网页播放器进入全屏时，护盾跟随播放器并为底部控制栏留出空间。退出全屏或移除播放器后恢复页面停靠位置。浏览器原生视频全屏不显示扩展控件。
- 优先读取正片播放器的进度，避免预览视频提前解锁剧情。切换播放器时清空旧回答和临时纠错缓存，播放器恢复后继续跟随进度。
- 减少操作护盾时误触播放器快捷键的情况。中文输入法选词时按回车不会提交提问。
- 新增 Chromium 全屏回归，覆盖窄屏高度、进出全屏、面板交互、多视频进度和播放器替换。

## [0.11.4] - 2026-12-12
- 逐条纠错新增按作品代号和误拦、漏拦筛选。可单独查看已保存的原文，按 Esc 或切换标签页自动收起。
- 导出和批量删除仅处理筛选命中的记录，操作前显示范围和条数。确认后若另一标签页修改了所选记录，操作将中止。导出格式与本地复核工具保持兼容。
- 新增 Chromium 回归，覆盖窄屏布局、单条预览、取消删除、跨页修改、筛选导出和 Python 复核工具读取。

## [0.11.3] - 2026-12-12
- 连接本地 Python 引擎时，可为通用弹幕开启离线备用检测。每段共享 450 ms 服务等待预算，异常后同段后续批次直接在浏览器检测，下一段重试。默认关闭，知识包与问答不受影响。
- 修复后端返回缺失判定或重复编号时可能错误放行的问题。保留明确拦截，未完成的条目继续遵循超时策略。
- 播放页显示本段改用离线检测的条数，后续检测成功时清除旧提示。逐条纠错将备用检测的结果记为离线模型判定。
- Chromium 回归覆盖偏好保存、服务超时、部分结果、跨批次处理、服务恢复与知识包隔离。

## [0.11.2] - 2026-12-12
- 播放页支持中文数字、全角集号、EP. 和 S01E 格式。切集后旧标题未更新、选集冲突或集数区间不明时暂按 0 集保护，面板给出核对提示。
- 进一步限制续季、合辑和不同剪辑版本的自动匹配。修复拖动进度导致在途弹幕检测结果丢失，以及较早的问答覆盖最新回答的问题。
- 新增 Node 和 Chromium 回归，覆盖切集时序、手动确认、相互矛盾的集号和后端响应乱序。

## [0.11.1] - 2026-12-12
- 通用模式和纯集级离线知识包对同段重复弹幕复用判定。保留原始显示顺序、纠错时间和逐条统计，秒级解锁和前文联动仍区分时间。
- 修正浏览器将部分表情和生僻汉字按两个字符计入短句阈值的问题，和 Python 按 Unicode 码点计数的行为对齐。
- 调整 Chromium 基准计时，隔离测试夹具生成和结果校验开销，每次检查完整返回文本和顺序。

## [0.11.0] - 2026-12-12
- 首次使用引导可用三条虚构弹幕对比离线策略，保存时只修改策略偏好。弹窗保留引擎检测、知识包和反馈入口。
- 播放页新增本页策略、左右停靠、紧凑图标、键盘收起和分项统计。浏览器和本地后端都支持临时切换，换集后恢复全局偏好。
- 新增可选的七天本机试用记录、体验评价与离线汇总脚本。默认关闭，不上传，不包含作品、地址或弹幕原文。

## [0.10.0] - 2026-12-12
- 平衡模式新增误拦复核。对 382 条训练样本中的 37 条误拦增加训练权重，保护优先和知识包的判定保持原样。
- 扩展支持自愿开启逐条纠错，按播放时间选择、单条预览、确认保存、删除和独立导出。匿名进度反馈仍可单独使用。
- 新增复核续标、去重、训练隔离、候选模型双端回放和本地扩展打包。三部作品回放中，扩展平衡模式误拦减少 13 条，已命中的风险弹幕没有额外漏拦。详见[评测与使用说明](training/PRECISION.md)。

## [0.9.0] - 2026-12-12
- 新增三部作品、55 个分集的真实弹幕标注索引。支持按校验和本地重建、断点复核、模型训练和整部作品留出评测，原文不进入仓库或扩展。
- 扩展和 Python 在通用模式下默认按当前集号复核，可选参考前 12 秒弹幕。保护优先只补拦，平衡模式也可放行低风险讨论。
- 新增完整链路与纯文本对照、双端一致性检查和 Chromium 回归。325 条 AI 标注样本上，扩展平衡模式 F1 由 0.4974 提升至 0.5657，见[评测说明](training/CONTEXT.md)。

## [0.8.0] - 2026-12-12
- 新增真实弹幕的标注索引、来源校验、本地重建、训练和分组评测。MyGO 共 614 条可用 AI 标注，另用 29 条跨作品人工标注做对照。
- 通用模式新增 32 KiB INT8 语义分类器，Python 和扩展共用离线权重。默认只补拦，弹窗及 API 另支持平衡或关闭。
- 公开三种策略的回放数据和局限。MyGO 留出集上平衡模式减少 27 条误拦，同时多漏掉 2 条暗示。第三方弹幕原文不进入仓库或发行包。

## [0.7.0] - 2026-12-12
- Python 与扩展默认启用离线语义检索，识别隐晦暗示、部分谐音、符号分隔和事件同义表达。继续使用现有 TextCNN 权重。
- 按每条弹幕的计划展示时间读取最近已解锁场景，保守补全地点和单人指代。Studio 模拟器支持切换语义层和查看原因。
- SpoilerBench 新增 60 条手写对照样例和 `--no-semantic` 开关。固定回放共 164 条，两端拦截结果一致，仍有 3 条误拦。

## [0.6.0] - 2026-12-12
- 新增扩展 Knowledge Hub。支持本地搜索、播放页推荐、离线示例安装、手动检查更新、逐包更新和移除。
- 新增《葬送的芙莉莲》TV 第一季可选集级包。目录按版本生成，安装时检查文件长度、SHA-256、结构和元数据。
- Hub 与手动导入分开存储，浏览器自有知识包使用离线引擎。CI 校验目录、版本与源数据同步。

## [0.5.0] - 2026-12-12
- SpoilerPack 2.0 引入可配置的多组事件触发词与毫秒证据。保留旧包读取能力，将作品专属身份关联规则迁入知识包。
- Studio 新增人物、别名、关系、词表、事件、伏笔编辑、剧透模拟器、质量报告和多项目草稿。
- AI 分段构建支持跨集名称与唯一别名匹配、事件抽取、进度展示、用量统计和同一进程内失败续跑。

## [0.4.1] - 2026-12-12
- 增加 SpoilerBench 本地脱敏导入、逐条标注、双引擎回放、作品隔离检查和 Chromium 分段性能测试。
- 增加本地误拦与漏拦反馈、原创双集秒级知识包及回退、倍速、预加载和续集识别回归。

## [0.4.0] - 2026-12-11
- 新增 SpoilerPack Studio。支持多文件导入、离线或 AI 构建、分集时间线、原字幕对照、单条重新提取和本地草稿。
- 编辑事实、关联角色、标签与解锁秒数后需要重新审核。导出时复核引用与风险，生成可直接导入扩展的 JSON。
- 新增 Chromium 端到端测试，覆盖伴看台秒数、草稿恢复、JSON 下载及扩展实际导入。Python 安装包包含工作台静态资源。

## [0.3.1] - 2026-12-11
- 修复 AI 静默降级、空包、混合无效引用与多文件证据错配。提供重试、断点缓存和逐集覆盖统计。
- 加强关系、标签、伏笔和导入校验，修订内置包，工作台支持按秒查看。

## [0.3.0] - 2026-12-10
### Added
- **秒级防剧透解锁（`position_ms` / `video_time_sec`）**：带字幕时间轴的知识包严格按 `(episode, position_ms)` 解锁，同集前段绝不泄露后段才登场的实体、关系、伏笔及弹幕；CLI 新增 `--at-sec` 参数。
- **AI 字幕编号溯源构建器（`PackBuilder`）**：切分完整分集字幕（保留片尾），强制大模型引用真实字幕编号 `cue_ids` 并由程序反查起止毫秒生成 `Evidence`，二阶段 `AntiSpoilerPackAuditor` 升级至毫秒级前向泄露检查。
- **扩展自定义知识包导入管理**：`extension/popup.html` 新增「+ 导入 JSON」与自定义包移除功能，打通离线 `standalone` 模式下的自定义番剧支持。
- **版本一致性门禁**：新增 `tests/test_version_consistency.py` 与 `CHANGELOG.md`，确保代码、扩展、`pyproject.toml` 与 README 版本号严格同步。

## [0.2.0] - 2026-12-10
### Added
- **零知识包通用防护**：未收录作品自动启用通用防剧透模式（支持严格/宽松超时降级策略），并将默认进度修改为“已看完集数”。
- **浏览器端性能与真机测试**：优化 TextCNN 卷积投影与 LRU 批缓存（500 条弹幕推理从 ~1.97s 降至 ~37ms），新增 Playwright Chromium MV3 端到端集成测试。

## [0.1.0] - 2026-12-10
### Added
- **三层纵深防剧透引擎**：时间切片 Hybrid RRF 混合检索 + 推理期实体匿名化盲化 + 生成后剧透审计护栏。
- **纯浏览器 INT8 端侧弹幕护盾**：133KB INT8 TextCNN 神经网络 + B 站 `seg.so` `Fetch/XHR` 双通道无损 Protobuf 拦截。
- **内置 3 部标杆知识包与工作台**：《命运石之门》《魔法少女小圆》《Re:从零开始的异世界生活》，支持同屏 Arena PK 与 SSE 流式问答。
