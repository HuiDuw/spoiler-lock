# Changelog

本项目遵循 [Semantic Versioning](https://semver.org/) 语义化版本规范；`1.0.0` 正式版发布前均采用 `0.x.y` 预览迭代。

> **版本管理与发版节奏**：日常功能优化、性能重构与测试加固持续合入 `main` 分支并通过全量 CI 门禁，仅在累积重大阶段成果时打单个 SemVer tag 并发布带扩展产物的 GitHub Release，避免产生碎片化版本号。历史中间版本已归并至对应核心里程碑。

---

## [Unreleased · 追番日历、续看与跳集保护]（基于 `v0.51.0`）

### 追番体验

- 换设备时可在空片单或「片单同步」预览完整备份，搜索后逐部恢复。已有作品可以单独勾选补回漏掉的分集和对应便签。本机播放位置、笔记与排期保留。提交前复核其他标签页的改动。
- 修复从旧版本升级时断开本机服务偶尔未切回离线的问题。后台同时核对运行方式与授权结果，弹窗保留其他未保存的设置。

- 整季页换到分集页，或中途安装知识包时，可核对并接到已有追番。保留原片单的进度、排期和便签。对已保存整季地址的同一集只更新链接。识别到有效的下一集地址时，可接续同一条记录。

- 追番助手的「今天看什么」最多推荐三部不同作品。同一部的续看、待补和今日排期可一起查看，点击待补或排期会在今日追番定位相应条目。

- 新增「追番自检」。可在播放页检查保存冲突、跳集保护、弹幕和下一集直达，在本机检查片单、存储、提醒、刷新和离线引擎。缺失的定时任务可以按原设置重排。分享前可预览固定状态，扩展不会自动提交反馈。
- 修复键盘加入待看后焦点丢失。保存期间可以切换到搜索框，已保存的卡片保留时可直接查看资料。
- 发布包排除日历、手账、反馈、剧情档案等私人导出。构建会检查实际 ZIP 的文件引用、权限范围、模型尺寸与完整性。失败时保留上一份产物。

- 修复本机服务显示正常、真实扩展请求却返回 403 的问题。弹窗可复制带当前扩展 ID 的启动命令，连接前用空请求核对来源，失败保留原设置。
- 新装扩展不再申请 GitHub 和本机服务的常驻站点访问。开启 Python 引擎时只申请所选回环地址，支持断开并撤销授权。旧版用户需要更新本机服务，并用新的启动命令允许当前扩展。
- 不装知识包也能在「追番助手」回看上一段，给自己留带时间的前情便签。播放中点「暂停并写便签」，确认保存进度后会打开扩展编辑器。回拖、跳集和切换作品会收起超出范围的正文。
- 便签只存在本机。私人备份会包含已隐藏的便签，精简同步、手账、试用记录和 AI 请求都不带正文。
- 播放器从开头启动时可跳回上次位置或明确重新记录。旧标签页的暂停和关页动作不会覆盖较新的进度。
- 可读到分集片长时显示剩余时间。「今日追番」支持按 10、15 或 30 分钟筛选能看完的分集。未知时长不估算，片长仅保存在本机。

- 片单损坏或编号重复时暂停覆盖写入、自动解锁、后台刷新与提醒。支持导出可读记录，核对本机原始副本后再恢复。跨标签数据变化会使旧副本失效。

- 增加可单文件下载的离线体验。用原创短篇试跳集保护、逐秒回顾和临时改期，扩展内可从使用指南或空片单进入。演示不改动本机记录。
- 片单首页和弹窗突出续看、下次排期及跨年改期。首页可直达当前作品的回顾，播放器更新进度时保留队列选集和键盘焦点。

- 从新番加入待看后可设置有起止日期的周播或单次排期。支持调整一次、临时停播、恢复原排期和核对 Bangumi 改期。日历、弹窗、通知和 `.ics` 共用同一份排期。
- 更新离线番表至 6,150 部，校对 6 条首播、周播或特番时间。18 类题材覆盖 1,841 部，包括此快照中的 2026 年秋季 88 部和 2027 年冬季 63 部。
- 正片页可确认关联唯一匹配的待看。保存播放位置时，若当前选集同时列出可信的下一集链接，看完后可从弹窗、片单或今日追番直达。没有可靠链接时保留手动选集入口。
- 已追作品按连续进度保护播放页问答、弹幕与选集。遇到漏看集可返回原位置、仅本页确认，或在片单补记在别处看完的集。补记支持撤销，不生成观看时长。
- 含便签的完整备份使用 `v5`，其余仍按需导出 `v1` 至 `v4`，兼容旧备份。恢复前会提示手动补记和便签数量，下一集快捷链接不进入备份。未添加扩展权限。

### 此前的两轮加固

### 第一轮（14 名蜂群 · `918fe84`）
- **扩展核心与体验加固**：新番发现修复 V8 非法日期静默滚动（如 `2026-02-30`）、高分+感兴趣权重优先级、撤销偏好焦点恢复与 320px 窄屏排版；离线伴看助手修复空词条误杀、拦截控制/双向覆盖字符、增加 512KB 响应上限、confirm 竞态与 IME 防误触；剧情档案非法时间戳 fail-closed、SVG 弧线/自环/标签避让、纯 DOM 搜索高亮、热修复监听与 PNG 错误兜底；片单迁移增加键序无关对比、`Object.hasOwn` 校验、BOM/超大文件拦截与防重复提交；每日队列/批量加番/更新中心/绑定弹窗全链路并发锁加固；书架/日历/战报升级 RFC 5545 75 UTF-8 字节折行、`clipText` 二分码点截断与 Canvas 严格边距；知识包中心/纠错/指南沙盒强化 PII 遮罩、白名单导出与加载失败重试。
- **全页护盾、编解码与后端 QA 加固**：`protobuf_codec.js` 修复 10/11 字节 varint 溢出与非零 `byteOffset`；`inject_main.js` 补齐 `AbortSignal` 取消清理、WBI 重定向与同源校验；`page_shield.js` 修复短暂失败/超时 fail-open 缓存污染、嵌套推荐双药丸与 `MutationObserver` 自触发循环；`TemporalStore` 修复 `:memory:` 连接丢失并增补复合索引；`EntityMasker` / `SpoilerGuardrail` 强化全角/隐形字符/同形字与空格拆字防绕过；`compare_arena` 脱敏违规明细；`LLMClient` 修复跨源密钥泄露、补全 HTTP-date `Retry-After`；Studio 新增 `_require_same_origin()`、2MB 模拟包上限与构建取消端点 `POST /api/studio/jobs/{key}/cancel`。
- **红队安全审计闭环**：收紧 `background.js` / `popup.js` 后端基址为回环地址；补全消息来源与 `LOCAL_FEEDBACK`/`FILTER_DANMAKU` 载荷白名单、`content.js` 跨 world `postMessage` 校验、`app.py` 安全响应头与 404/500 脱敏、`cli.py` `--host` 无鉴权警告与 `doctor` `valid_pack_id`。

### 第二轮（10 名深水区蜂群）
- **目录解析与书架状态机**：`catalog.js` 闭环 XML 注释剥离、单次 `decodeXml`、O(n) 引号恢复防吞行及 `Content-Type`/`json.limit` 校验；`shelf.js` 修复 `cleanNote(null)` 与 `9999` 集扩散风险，强化 `v3` 备份损坏容错；`preferences.js` 防重复监听器泄漏；`trial.js` 防大整数溢出与损坏日记录。
- **后台同步、更新与包校验**：`updates.js` 修复 `now === NaN` 误放行未来未播集漏洞；`updates_worker.js` 防 `watchRetryAt: Infinity` 永久冻结退避与旧任务误删新控制器；`watch_worker.js` 存储损坏防御与闹钟抖动节流；`pack_validation.js` 全面对齐控制字符/双向覆写/`undefined` vs `null`/`events[].entity_ids` 登场时序校验。
- **双端同源弹幕 AI 引擎**：`onnx_scorer.py` 用 BLAS GEMM 替代 `np.einsum`（600 次无缓存前向 **1.78x 加速**，误差 `< 1e-10`）；修复孤立代理对 500 崩溃、`ep = -1` 误标全集未来集、土耳其语变长小写窗口失配及 UTF-16 `.length` 跨端分歧；三条 `spoilerbench.py --strict` 维持 **0 分歧、0 误杀、0 漏检**。
- **字幕、构建器与打包脚本**：`subtitles.py` / `pack_builder.py` 强化 O(n) 嵌套 ASS `{}` 剥离、`\p1` vs `\pos`、`.vtt` 标识符保护、零宽/全角前向剧透词脱敏与不变量加固；`build_extension_zip.py` 升级确定性归档、路径穿越/符号链接拦截、1 MiB 原子预算校验与 SHA-256 清单；`validate_packs.py` / `generate_benchmark_summary.py` 强化容错与指标汇总。
- **伴看台 UI/无障碍与红队二轮零残余**：`index.html` 新增 SSE「停止生成」（`AbortController`）、全量 `aria-live`、`prefers-reduced-motion` 与 360px 窄屏适配；修复 `player.css` 选择器优先级 bug；`sec-polish` 抽离统一 `check_llm_host_policy()` 无条件拦截链路本地/云元数据/非规范 IPv4 字面量，补全 `/api/*` 跨站写防护、`page_shield.js` 严格布尔判定与 `background.js` `ASK_QA`/`GET_RECAP` 载荷校验。

## [0.51.0] · main 预览

### v0.51 · 从选番到回顾

- 空片单和弹窗增加新番入口。加入待看后可直接找到条目，关联窗口自动接收新播放记录。追番助手可引导关联、排期、安装知识包和回顾。
- 七天试用新增六项自愿评价，支持修改和撤销。只有填写过追番评价的导出才使用 v2，汇总工具可一起处理 v1 和 v2。
- Knowledge Hub r14 补全 10 部作品的 134 集资料，全库按集覆盖从 372 提高至 451。Studio 支持「本版未揭晓」词条，整季看完后仍保护跨季信息。请先更新扩展再安装新版包。
- 修订集序和题库，按已解锁候选的匹配强度调整混合检索权重。弹幕引擎对只讨论已知角色和已解锁内容的日常句式做双端复核。
- 新番发现支持常看星期、17 类题材和可撤销的作品标记。只在本机保存偏好。日期和名称排序不受个性化影响。
- 1,703 部 Wikidata 题材记录之外，按节目和出版方等公开资料补录 101 部，全库共 1,804/6,111 部带标签。推荐偏好显示当前季度各题材的作品数。
- 修复凌晨首播显示为前一天的问题。番表保留季度归属，按设备时区显示首播日期和常规周播时段，开播排序与卡片一致。旧版番表、手动排期和全天日期保持原样。

### v0.50 · 追番助手

- 在弹窗中打开「追番助手」，或从「今日追番」直接回顾一部作品。展示续看、待补和排期建议，按本机可用的观看时长记录调整回顾长度。
- 从剧情档案提取共享的时间切片逻辑。展示已解锁时间线、人物与待解疑问，按连续进度限制离线问答，缺集、跳集与回拖均保持保护。
- 可逐次确认使用本机 Python 服务完成 AI 问答和回顾。检查返回内容的集号、位置、引用事实和剧透审计结果。进度改变时取消旧请求，服务失败时保留离线功能。

### v0.45 · 片单同步

- 可手动写入和清除浏览器快照，或通过精简文件传递片单。只记录快照时间、已选条目编号、状态和集数。完整迁移仍使用本机备份。
- 支持分页读取 Bangumi 公开动画收藏，按编号预览差异。已有作品需逐条确认，只更新导入参考。新增作品无播放记录，搁置与弃番静音。后台拒绝已过期的预览。

### v0.44 · 新番发现

- 基于随包提供的 6,111 条离线索引生成季度番表，支持星期、名称、别名和 Bangumi 编号筛选。显示原始放送参考与已追状态，能查看资料和一键加入待看。
- 推荐在本机计算，卡片显示相似番名、高分作品和追番日等理由。可改按日期或番名排序。不同季按条目编号区分。

### v0.43 · 分集资料与复核

- Knowledge Hub r13 补全《怪物》《钢之炼金术师 FA》《死亡笔记》正片的 175 集资料，增加 160 个原先没有事实的集号。三部均按看完整集解锁。
- 修正旧包中的前向集号引用，移除简介内的剧情信息。新增 `review-packs` 清单，按字段定位证据、时序和重复内容问题。
- 按新的分集依据调整检索用例 `hr_30` 的目标事实及模拟问答 `mn_05` 的揭晓前进度。详见[复核说明](docs/PACK_REVIEW.md)。

### v0.42 · 误拦复核

- 增加两轮独立盲审、撤销、续标、一致率和分歧裁决。新增人工标注仍待完成。
- 三部作品 325 条 AI 粗标难例双端配对回放，平衡模式误拦由 56 降至 50，风险命中保持 57/73。修复已知事件复述与场景提问误拦，收紧固定题库门禁。
- Knowledge Hub r11 更新《命运石之门》身份事件，构建目录时同步生成并校验内置包。

### 今日追番与进度保护

- 弹窗、片单和「今日追番」按未看完的分集推荐续看。可切换分集、标记看完和撤销。已核对待补与今日排期分栏展示，连更按作品合并，搁置和弃番静音。
- 待看作品可编辑。进度、状态、评分和短评通过校验后一次写入，拒绝过期操作。片单、手账、统计与 PNG 战报统一为五种状态。
- TXT、MAL XML、CSV 和 TSV 离线导入支持分季核对和已绑定条目去重。外部集数和状态保留为可清除的导入参考，不生成本机观看记录。完整备份下载前会做还原校验。
- 剧情档案从连续已看记录同步，遇缺集或跳过时停止。回看和未看完的集按上次位置限制。主动查看后续内容需要确认，搜索和导出使用同一份快照。播放页入口保留播放器时间点。
- 知识包中心展示剧情事实覆盖集数，贡献者可用 `spoiler-lock list-packs --gaps` 查看缺集。`benchmark` 重跑离线评测并区分误拦、漏拦、双端分歧和历史指标。`--fast` 显式标明未运行的项目。

### 评测与基础设施

- 扩展 ZIP 固定归档时间和文件权限，排除误放的个人片单、纠错与试用导出文件，方便逐文件核对本地和 CI 产物。
- `eval/multi_anime_qa_cases.json` 扩充至 **24 作品 / 156 题**，模拟对抗中完整方案泄露 0 题。`eval/hybrid_retrieval_cases.json` 扩至 **16 作品 / 42 题**，`Recall@3 = 0.976`，`MRR@3 = 0.925`（纯 BM25 为 `0.893`），纳入 `eval/run_eval.py` 与 `pytest` 检查。
- **三端装饰符反混淆对齐与 64 题回归**：`shield.py`、`textcnn_runtime.js`、`page_shield.js`、`eval/obfuscation_cases.json`（扩至 **64 题 6 组**）与 Studio 工具台同步新增 B 站装饰符 `★/♡/#/@/\` 夹心剥离（4/4 演示样本全一致）与 0 分歧门禁；`subtitles.py` 补充标签清洗后 `html.unescape()` 实体解码。
- 播放页在跨集、切换作品或回拖时清除过期回答，支持问答和前情提要一键复制。开启 `offlineFallback` 后，本地服务断开或返回 5xx 时自动切换离线引擎。档案支持 Markdown 复制。片单增加 3 套屏蔽词预设、JSON 导出和 `canvas.toBlob` PNG 战报导出。
- **CLI 体检与基准报告补全**：`spoiler-lock doctor` 新增全部 Hub/内置知识包 `registry.json` `SHA-256` 逐项完整性比对；`scripts/generate_benchmark_summary.py` 与 `spoiler-lock benchmark` 同步输出 42 题 Hybrid RRF 与 64 题抗拆字回归核心指标。

## [0.41.0] - 2026-12-17（里程碑：架构加固 · 120 题对抗 · 56 题反混淆 · 七端同构校验）
- **版本与工程底座治理**：精简 25 个历史碎片预发布 Releases/tags，确立单里程碑统一发版规范；消除全仓测试 warnings 并为 CI 增加 pip 缓存；跨平台扩展打包器 `scripts/build_extension_zip.py` 过滤系统临时文件并强制输出 POSIX `/` 归档路径。
- **存储、检索与 LLM 基础设施加固**：`TemporalStore` 开启 SQLite WAL 模式、复合索引、批量 `executemany` 及包级 `SHA-256` 增量热启动跳过（保留 `fact_embeddings` 向量缓存）；`HybridRetriever` 扩展热门 Hub 概念簇并预编译单次联合 ASCII 边界正则；`LLMClient` 启用持久化连接池、瞬态重试与 429 `Retry-After` 退避，流式 SSE 错误输出脱敏且 CLI/Studio/评测/API 全链路显式 `aclose()` 清理。
- **跨端反混淆与端侧推理增强**：`shield.py`、`textcnn_runtime.js` 与 `page_shield.js` 同步升级至 **56 题反混淆回归集**（清理 `\u034f`/`\u061c`/`\ufe00-\ufe0f` 等隐形/变体符、支持汉字 1~3 连拆字与隔离 ASCII 字母拆字折叠，保护小数/版本号/称谓与纯 ASCII 词边界）；`OnnxDanmakuScorer` 配备 2048 容量有界 LRU 预测缓存（基准脚本关闭缓存公平测速）；L3 灰区复核接入 JSON 严格解析与零缓存污染策略，Recap 远端泄密回退输出逐条审计的安全摘要。
- **七端同构知识包校验与 120 题多番对抗基准**：`pack_builder.validate_pack_invariants()` 统一覆盖包构建、校验脚本、Hub 构建、CLI `audit/doctor`、Studio 体检、`TemporalStore` 入库与浏览器扩展；`eval/multi_anime_qa_cases.json` 扩容至 **18 作品 / 120 题**（裸奔 0 剧透率 `20.8%`，SpoilerLock Full 实现 **100.0% 0 泄露**、**100.0% 相关性命中** 与 **99.2% 实体盲化覆盖**）；字幕解析支持 `.vtt`、ASS 动态 `Format:` 列与矢量绘图净化；Studio `DraftStore` 对齐同集秒级时间切片。
- **全链路前端与扩展可靠性修复**：`page_shield.js` 采用有界 LRU(2048)、`TreeWalker` 与离线 `ShadowRoot` 断连回收；`inject_main.js` 兼容 `/x/v2/dm/wbi/web/seg.so` 并及时清理 `open`/`abort` 请求；`protobuf_codec.js` 增加边界越界与嵌套深度防护；`popup.js`/`watch_worker.js`/`content.js` 建立 `navigator.locks` 互斥锁闭环与协议白名单；`dossier.js` 补全秒级关系边过滤、PNG 导出局部快照锁、Emoji 码点安全截断与键盘修饰键防护；`planner.js` 采用 64-bit FNV-1a 确定性 ICS UID；`catalog.js` 遵循 RFC 4180 引号解析并过滤 UTF-16 代理区码点；Web 工作台补全请求 `AbortController` 竞态隔离与回拖集数清理残留 Recap。

## [0.40.0] - 2026-12-17（里程碑：36 部知识包生态 · 84 题对抗 · 全链路工作台）
- **Knowledge Hub 扩充至 36 部作品（Hub r10）**：覆盖《命运石之门》《魔法少女小圆》《Re:0》《葬送的芙莉莲》《奇巧计程车》《电锯人》《我推的孩子》《天国大魔境》《紫罗兰永恒花园》《咒术回战 第二季》《86 -不存在的战区-》《无职转生 第一季》《辉夜大小姐 第三季》等 36 部热门作品；`hub/catalog.json` 与 `extension/assets/registry.json` 同步 `revision: 10`，全仓通过 `SHA-256` 校验与零前向泄露审计。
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
