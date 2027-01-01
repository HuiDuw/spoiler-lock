# SpoilerLock 隐私政策 (Privacy Policy)

**生效日期**　2026-12-30
**适用产品**　SpoilerLock 浏览器扩展（Chrome / Microsoft Edge）

**开源仓库**：<https://github.com/HuiDuw/spoiler-lock>

---

## 一、核心隐私原则（中文版）

SpoilerLock 默认在本机运行，不设账号体系，不含广告或分析埋点，不出售个人数据。您可以按需启用下列外部服务。

「用一分钟试追」只使用随附的虚构故事和排期。演示页不读取或写入您的片单，不请求网络，刷新即重置。下载版中的项目和安装链接仅在点击时打开 GitHub。

片单格式异常时，「保存原始副本」由您主动下载片单、排期、来源、正片核对、观看时长、状态、笔记和屏蔽词，含未能通过校验的记录。该副本不含下一集快捷链接，不会上传。选择文件核对时只在本机比较，恢复使用浏览器当前记录。请自行保管或删除私人文件。

### 1. 本机存储的数据（`chrome.storage.local`）
以下数据默认保存在当前浏览器。您可在「我的追番」「设置弹窗」或「逐条纠错管理」中查看和管理相应记录。导出文件和浏览器同步快照需单独清除。
1. **追番列表、手账与屏蔽词**（`watchList`, `watchStatuses`, `watchNotes`, `customKeywords`, `watchPlans`, `watchActivity`, `watchUpdates`）包括您主动加入的作品、集号、播放位置、补记已看集号、观看状态、评分、200 字以内的短评、屏蔽词、排期和临时调整、正片核对以及可选的近 30 天播放时长。续看只保留受支持的 B 站播放路径和必要的分 P 参数。不会保存账号信息、剧情简介、封面 URL 或分集标题。
2. **扩展偏好设置（`enabled`, `riskMode`, `shieldComments`, `shieldRecommendations`, `shieldEpisodeTitles` 等）**：护盾界面与过滤策略选项。
3. **可选安装的知识包（`hubPacks`, `customPacks`, `hubCatalog`）**：您从知识包中心或本地 JSON 文件安装的时间切片规则数据。
4. **可选反馈与纠错记录（`feedback`, `corrections`, `trial`）** 由您主动点击「反馈误拦/漏拦」，或开启「通用模式 · 逐条纠错」并在预览确认后保存在本机。另行开启[七天试用记录](TRIAL.md)后，本机会保存开始日、开关、每日弹幕计数及您手动填写的固定选项评价。试用导出仅含日序号、计数和评价，不含起始日期、作品或原文。可在使用指南停止或删除试用记录。以上数据均不会自动上传。

「关联待看并追番」和「接到已有追番」在本机比对标题和离线索引，确认后才接入现有记录。保存进度时，若选集区有可核对的下一集地址，扩展可在 `watchUpdates` 保留一个快捷链接，包含当前与下一集路径、下一集号及识别时间。这些信息用于提供直达入口和在打开该集时匹配已开启记录的作品。不保留链接参数、选集标题或封面。超过 30 天不再使用，移出作品时删除。该链接不进入备份、同步和试用导出。仅在本页确认前集不会修改片单。

为估算单集剩余时间，保存进度时可在本机保留每部最多 12 集的播放器片长、集号和对应播放路径。片长与实际观看时长统计彼此独立。片长不会进入备份、恢复副本、同步和试用导出，移出作品时删除。可用时间筛选不会写入存储。

**前情便签**（`watchMoments`）每部最多 24 条，每条含集号、秒数和最多 120 字的正文。播放页可通过短时一次性标识打开扩展内的编辑器，便签正文不会放进播放页或链接。草稿只在标签页内存中暂存。保存后的正文会进入私人 JSON 备份和恢复副本，包括当前进度下已隐藏的便签。它不会随浏览器同步、精简导出、手账、试用记录或 AI 请求传出。您可逐条删除或移出整部作品。已下载的文件需另行清除。

「批量加番」在本机解析 TXT、MAL XML、CSV 和 TSV，使用随扩展提供的索引预览。确认添加后会保留选中的条目信息（`watchSources`）、评分、短评和外部状态及进度参考（`watchNotes.reference`）。原文件不会写入扩展存储。可在「管理」中清除参考或移出作品。「今日追番」和剧情档案直接读取本机记录，不会为生成列表或同步进度额外请求网络。

「新番发现」在本机结合离线番表、题材、片单、评分、状态和手动排期排序。`seasonPreferences` 只保存您选择的星期、题材，以及标为感兴趣或不感兴趣的 Bangumi 编号和标记。不会保存搜索、筛选或点击历史，不会上传偏好或请求远程封面。您可以在「新番发现 → 推荐偏好」中单独移除标记或清空全部推荐偏好。这些偏好不进入片单备份、浏览器同步、精简文件、手账或试用导出。

完整 JSON 备份可含手动补记与排期变更。备份和 Markdown 手账可能含观看历史、短评与导入参考。导出的 `.ics` 包含作品名、排期时间和已设提醒。外部日历按自身设置保存或同步。删除本机记录或卸载扩展不会删除已下载的文件或已导入的日历事件。

您选择完整备份后，扩展在本机内存中读取文件，预览列出片名、编号、集数、便签数量和处理方式。便签正文、评分笔记、屏蔽词内容和播放路径不会出现在预览中。确认后仅写入所选记录。补入已有作品的分集和合并全局屏蔽词都需单独勾选。关闭预览时清除对文件内容的引用，不会上传原文件或将它留在浏览器存储中。

**追番自检** 只向打开它的播放标签询问固定状态，同时在本机核对片单、存储、引擎、通知权限与任务。结果只在自检页显示，报告包含扩展版本、功能开关和状态，不含作品名、播放地址、进度数值、账号或个人正文。点击复制才会写入系统剪贴板。GitHub 反馈链接不附带报告，提交内容公开可见。手动重排仅恢复已经启用的缺失任务，运行时沿用原有的通知和联网设置。

### 2. 网络请求与权限边界（最小权限与按需授权）
* **B 站页面** 默认在浏览器内存中读取并过滤当前播放分段的 `seg.so` 弹幕、评论区及推荐标题。扩展不读取 B 站登录 Cookie，不查询 B 站个人追番或历史接口。连接本机 Python 引擎后的数据流见下文。
* **浏览器同步存储** `chrome.storage.sync` 仅在您主动确认写入快照后保存快照时间、所选 Bangumi 编号、状态、上次集号及总集数。这些数据可反映个人观看偏好。浏览器同步服务可能将其传送到同一账号和扩展 ID 的其他设备，取决于浏览器设置，包括日后开启同步。移除本机作品不会清除已有快照。请在「片单同步」中单独清除。精简文件包含相同字段，文件传递不使用浏览器同步服务。
* **Bangumi 番组计划** `https://api.bgm.tv/*` 为可选权限。联网检索、补全和刷新发送搜索词或条目 ID 与分页参数。按作品开启自动刷新后约每 6 小时检查一次。手动预览公开收藏时会向 Bangumi 发送所填用户名或数字 UID、筛选和分页参数。扩展不保存用户名、收藏评论、评分或标签，只保存您确认的条目资料和状态、集数参考。请求使用 `credentials: "omit"` 和 `redirect: "error"`，不提交登录凭据或本机片单。
* **桌面通知（`notifications`，可选，默认关闭）** 仅在您开启某部作品的开播提醒或排期变动通知并授权后触发。系统可能在锁屏显示作品名。您可在「提醒设置」中隐藏片名或设置免打扰时段。`watchNoticePrefs` 只在本机保存这些开关、时段和生效时间。免打扰期间出现排期变化时，`watchUpdates` 临时保留变动时间用于汇总。处理后清除，设置和该时间不进入导出或同步。外部日历仍含作品名。
* **知识包中心** 收到手动检查、更新或安装操作后，扩展从固定仓库 `https://raw.githubusercontent.com/HuiDuw/spoiler-lock/main/` 获取公开 JSON，无须授予 GitHub 站点权限。包文件会核对大小、摘要和结构。请求不带登录凭据、搜索词、片单或播放进度。下载服务可看到网络地址和所请求的文件名。
* **本机 Python 引擎** 默认关闭。保存连接设置时只申请所选 HTTP 或 HTTPS 回环地址（`127.0.0.1`、`localhost`、`[::1]`）的站点访问权限。浏览器授权范围包括相同协议和主机的多个端口，扩展只连接您指定的地址。服务会收到浏览器发送的扩展来源 ID。连接检查只发送空对象，拒绝重定向，不带登录凭据。在引擎设置中可断开并撤销本机授权。旧版本升级后浏览器可能保留先前的回环授权。
* **连接后的处理** 播放页可向本机服务发送弹幕文本和时间、知识包编号、策略、集号、播放位置以及您提出的问题或回顾范围。「追番助手」中的观看建议、时间线和离线查找仍在浏览器中运行。单独确认「问 AI」或「AI 回顾」后，才向配置的回环服务发送知识包编号、集号、播放毫秒位置及当前问题或回顾范围。助手不发送整份片单、评分、笔记、观看时长或播放地址。服务可根据您的配置调用外部模型或向量服务，可能传递问题、已解锁事实等上下文并产生费用。取消请求无法撤回已经发出的内容。

### 3. 无远程执行代码承诺
SpoilerLock 不加载也不执行任何远程 JavaScript 或远程 WebAssembly；全部弹幕神经网络推理（`textcnn_int8.bin`）、规则引擎与界面脚本均随扩展安装包完整分发。从 Knowledge Hub 下载的知识包仅作为经严格 Schema 校验的纯 JSON 词表数据。

### 4. 联系方式与变更通知
如对本隐私政策有任何疑问、数据删除协助需求或安全反馈，请通过 GitHub Issues 联系我们：  
<https://github.com/HuiDuw/spoiler-lock/issues>

---

## 二、Privacy Policy (English Summary for Store Review)

**Effective date**　December 30, 2026
**Extension**: SpoilerLock (`https://github.com/HuiDuw/spoiler-lock`)

1. **Local storage**. SpoilerLock stores watchlists, episode positions, ratings, notes, keywords, schedules, optional 30-day viewing totals, preferences, and installed packs in `chrome.storage.local` by default. Optional transfers are described below. The extension collects no telemetry.
   Matching a pending item or reconnecting a different player URL uses on-device records and the local catalog. You must confirm name-based suggestions. Explicitly marked earlier episodes and schedule changes are stored locally and included in full backups. An override in the player lasts only for the current episode page. When saving progress, the extension may retain one adjacent Bilibili shortcut per show in `watchUpdates`, including two episode paths, the next number and observation time. The shortcut supports navigation and helps identify the next episode of a tracked show on the device. It drops query parameters, episode titles and covers. The shortcut expires after 30 days, deleted on removal of the show, and excluded from exports and sync. Calendar files contain series names, times and any configured reminders. Imported events follow the calendar provider’s own sync settings and remain after uninstall.
   TXT, MAL XML, CSV, and TSV imports are previewed on device using the bundled index. Only confirmed entries are saved, including selected catalog metadata (`watchSources`), ratings, notes and imported progress or status (`watchNotes.reference`). The original file is not stored. You can clear the reference or remove the entry. The daily queue and dossier use local records. Exported JSON and Markdown files may contain private notes and viewing history and remain on disk after removal.

   Full backups are read in memory on the device. The preview shows titles, identifiers, episode numbers, note counts and proposed actions. It omits note contents, blocked terms and playback paths. Restoring missing episodes for existing titles and merging global blocklists each require an explicit selection. Closing the preview releases references to the file contents. The extension does not upload the file or store a copy in browser storage.
   Seasonal discovery uses the bundled catalog and genres, watchlist, ratings, statuses and schedules on device. `seasonPreferences` stores only chosen weekdays and genres, plus the Bangumi IDs and interest choices you mark. The extension keeps no search, filter or click history for recommendations. You can remove individual marks or clear all recommendation preferences in Seasonal Discovery. These preferences are excluded from watchlist backups, browser sync, portable files, journals and trial exports.
   The interactive tour uses a bundled fictional story and schedules. It does not read or write your watchlist or make network requests. Reloading resets it. Links in the standalone HTML open GitHub only when clicked.
   Diagnostics ask only the originating player tab for predefined states and check local records, permissions, timers and the offline model. Reports contain the extension version and fixed status labels, including feature settings. They omit titles, URLs, positions, accounts and personal text. They stay on the page unless you click Copy. The GitHub link includes no report. Issues submitted there are public. Manual rescheduling restores missing timers for existing opt-ins, which may later send notifications or request Bangumi data as configured.
   To display remaining time, saving a position may cache the player's duration, episode number and associated path for up to 12 episodes per show. These on-device hints are separate from viewing activity, excluded from sync, recovery copies and exports, and removed with the show. Time filters are not saved.
   Personal scene notes (`watchMoments`) store the episode, second and up to 120 characters per note, limited to 24 notes per show. A short-lived single-use token can open the editor. The note text stays out of the player and URL. Drafts stay in tab memory. Private JSON backups and recovery copies include saved text even when hidden by playback progress. Browser sync, lightweight exports, journals, trial exports and AI requests omit scene notes. You can delete individual notes or remove the show. Downloaded copies must be removed separately.
   If a watchlist is unreadable, you can download a private recovery copy with watch records, plans, sources, release checks, activity, statuses, notes and keywords, including damaged records. The copy omits adjacent episode shortcuts and is checked locally. Recovery only uses records already on the device. Manage the downloaded files separately.
   The optional seven-day trial stores a local start day, switch, daily comment counts and voluntary fixed-choice ratings of watch tasks and filtering. Manual exports omit calendar dates, titles, free text and identifiers. Users can stop or delete the trial from the guide. Nothing is submitted automatically.
2. **Bilibili page processing**. By default, content scripts process danmaku, comments and recommendation titles in the browser using bundled rules and the INT8 TextCNN model. The extension does not access Bilibili cookies or personal history APIs.
3. **Optional Network Permissions (Opt-In Only)**:
   * Browser sync is optional. Confirming a snapshot stores its timestamp and selected Bangumi IDs, statuses, episode numbers and totals in `chrome.storage.sync`. The browser may transfer this viewing information to other devices when sync is enabled, even later. Remove the snapshot separately in the sync view. A portable file with the same fields is available without browser sync.
   * `https://api.bgm.tv/*` is optional. Search and per-title refresh send queries, IDs and pagination parameters. Public collection previews send the entered username or UID, filters and pagination parameters on request. Requests omit credentials. The extension keeps only confirmed metadata and status or progress references. Usernames, collection comments, ratings and tags are discarded.
   * `notifications` is optional and requested only when enabling calendar or schedule-change reminders. Desktop notifications may show titles on the lock screen. You can hide titles and set quiet hours. The device stores the settings and their effective time in `watchNoticePrefs`. Pending schedule changes use a temporary timestamp in `watchUpdates` until processed. Neither the settings nor the timestamp is exported or synced. Calendar exports still include titles.
   * Knowledge Hub retrieves public JSON from the fixed repository at `https://raw.githubusercontent.com/HuiDuw/spoiler-lock/main/` on explicit action without a GitHub host grant or login credentials. The download host can see the requester's network address and the requested filenames. Packs are validated against the catalog digest and schema.
   * Connecting the optional Python backend requests access to one HTTP or HTTPS loopback host (127.0.0.1, localhost or [::1]). Browser grants may cover multiple ports on that host. Only the configured address is used. The service sees the extension origin ID. Connection probes send an empty object. Requests omit credentials and reject redirects. Revoke loopback grants in engine settings, including grants retained after an upgrade.
   * The connected backend can process player comment text and timestamps, filtering settings, pack IDs, episode numbers, positions, questions and recap ranges. In the watch assistant, only explicit confirmation sends the selected pack ID, episode, playback position and question or recap range to the configured loopback service. Depending on your server configuration, context and questions may reach external model or embedding providers and incur charges. Cancellation cannot recall data already sent.
4. **Contact**: Open an issue at <https://github.com/HuiDuw/spoiler-lock/issues>.
