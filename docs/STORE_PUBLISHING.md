# SpoilerLock 浏览器扩展商店上架审核清单（Edge Add-ons & Chrome Web Store）

本清单汇总提交 **Microsoft Edge Add-ons**（免费开发者注册、国内审核友好）与 **Chrome Web Store** 所需的全部官方申报文本、权限审核理由、商品页素材与上线前自检步骤。

---

## 一、单一用途声明（Single Purpose Description）

* **中文版**：
  > SpoilerLock 为 B 站观影提供基于观看进度的防剧透保护与本机追番进度管理：在浏览器端侧自动过滤剧透弹幕、遮罩剧透评论与相关推荐标题，并支持本机追番续看、每周追番日历及知识包按进度解锁。
* **English (Copy-Paste for Store Form)**:
  > SpoilerLock provides local-first anime watch tracking and progress-aware anti-spoiler protection on Bilibili by filtering spoiler danmaku, masking spoiler comments/recommendation titles on-device, and tracking episode resume positions without uploading user data.

---

## 二、逐项权限审核说明（Permission Justifications）

| Manifest 字段 / 权限 | 用途说明（中文） | English Justification (For Reviewer) |
|---|---|---|
| `storage` | 片单、排期、时长、偏好和知识包存入 `chrome.storage.local`。用户确认后可将快照时间、条目编号、状态和集数写入 `chrome.storage.sync`。 | Stores the watchlist, schedules, activity, preferences and packs locally. On confirmation, saves a timestamp and selected subject IDs, statuses and episode counts to browser sync storage. |
| `alarms` | 用于按用户设置的每周追番日历触发本机定时提醒、跨日自动清理超期 30 天观看时长统计，以及对用户显式启用自动刷新的条目调度低频资料检查。 | Schedules one-shot local alarms for user-configured weekly episode reminders, daily expiration of >30-day local activity stats, and opt-in metadata refreshes. |
| `notifications` *(optional)* | 仅在用户主动为特定番剧开启「桌面提醒」或「排期变动通知」时按需请求，用于弹出开播/改档提醒。 | Requested on-demand only when the user explicitly opts into desktop reminders or schedule-change alerts for tracked anime. |
| `https://api.bgm.tv/*` *(optional_host)* | 按需检索、补全、刷新条目或按用户输入的用户名读取公开动画收藏，不带 Cookie。 | Optional metadata lookup, per-title refresh and public collection previews with the supplied username. Credentials are omitted. |
| `https://raw.githubusercontent.com/*` | 仅当用户在「知识包中心」主动点击「检查更新」或安装在线知识包时，从固定仓库 `HuiDuw/spoiler-lock` 拉取经 SHA-256 校验的纯 JSON 知识包数据。 | Accessed only when the user clicks "Check for updates" or "Install" in Knowledge Hub to fetch static, SHA-256-verified JSON spoiler packs from the fixed `HuiDuw/spoiler-lock` repository. |
| `http://127.0.0.1/*`, `http://localhost/*` | 可选供开发者连接自部署本地 Python 伴看引擎（扩展默认运行于纯浏览器离线模式，不发本机请求）。 | Optional host access strictly for developers who manually switch from the default offline mode to a self-hosted local SpoilerLock backend on loopback addresses. |
| `content_scripts` (`bilibili.com/bangumi/play/*`, `/video/*`) | `MAIN` world 在播放器读取前拦截并过滤 `seg.so` 剧透弹幕；`ISOLATED` world 运行端侧推理、评论区与推荐标题防剧透遮罩，以及提供右下角进度核对与追番入口。 | `MAIN` world script filters prefetched `seg.so` protobuf danmaku streams before player rendering; `ISOLATED` world coordinates local classification, comment/recommendation blur masks, and watch-progress controls on Bilibili playback pages. |
| **No Remote Code** | 扩展包内完整内置 `textcnn_int8.bin` 模型权重、推理引擎与页面防护逻辑；Knowledge Hub 在线拉取的仅为纯 JSON 词表/剧情时间切片数据，绝不执行任何远程代码。 | All inference code and INT8 model weights (`textcnn_int8.bin`) are bundled inside the extension package. Remote updates via Knowledge Hub consist solely of static JSON data verified via strict schema validation and SHA-256 checksums; zero remote code is fetched or executed. |

---

## 三、商店商品页文案（Store Listing Copy）

### 扩展名称 & 简短描述（Short Description，≤ 132 字符）
* **中文名**：`SpoilerLock · B站追番助手与防剧透护盾`
* **中文简介（65 字）**：`记住每一集看到哪一秒，端侧 AI 过滤 B 站剧透弹幕、评论区与推荐标题。默认纯离线运行，追番五态与日历提醒全部保存在本机。`
* **English Name**：`SpoilerLock - Anime Tracker & Anti-Spoiler Shield`
* **English Short Description (127 chars)**：`Track Bilibili episode progress locally & block spoiler danmaku, comments, and titles offline with on-device INT8 AI protection.`

### 详细描述（Detailed Description）
```text
在 B 站按自己的节奏追番，不再被弹幕、评论区热评和右侧“接下来播放”推荐标题提前剧透结局！

【为什么选择 SpoilerLock？】
1. 📺 本机智能追番中心（五态管理 + 精确到秒续看）
   - 自动记住你在 B 站每部作品、每一季看到第几集第几秒，支持五态管理（在看 / 待看 / 已看完 / 搁置 / 弃番）。
   - 内置 6,150 条离线番剧索引，可按需向 Bangumi 补全资料。支持单次与每周排期、临时改期、停播、桌面提醒和近 30 天观看统计。
   - 可确认关联待看，手动补记在其他设备上看过的前集，按连续进度保护剧情。可识别下一集时提供选集直达，实际播放权限以 B 站为准。
   - 不装知识包也能回看上一段、留下带时间的私人便签。JSON 备份支持 v1 至 v5。可离线导入 MAL XML、CSV 和 TSV，导出 Markdown 手账及日历文件。
   - 可按季度发现新番、手动读取 Bangumi 公开动画收藏。追番助手按连续进度生成回顾，支持离线查找和可选本机服务问答。

2. 🛡 B 站全页面防剧透护盾（弹幕 + 评论区 + 推荐标题 + 未解锁选集 + 自定义屏蔽词）
   - 弹幕拦截：在播放器加载 seg.so 弹幕前完成端侧过滤，内嵌 136 KB INT8 量化 TextCNN 与规则/语义/集号上下文多层防线。
   - 全页遮罩：支持新版 Shadow DOM 评论区、楼中楼长评、弹幕列表、右侧相关推荐标题与封面缩略图、未解锁后续选集标题与封面模糊遮罩（支持 Alt+Shift+S / M 快捷键及作品/全局自定义屏蔽词）。
   - 全剧「已看完」后自动暂停评论、推荐与选集遮罩，不打扰通关观影体验。

3. 📚 知识包按集与秒级解锁（Knowledge Hub）
   - 内置《命运石之门》《魔法少女小圆》《Re:从零开始的异世界生活》《潮汐来信》，Knowledge Hub 可一键校验安装《葬送的芙莉莲》《时光代理人》《夏日重现》《BanG Dream! It's MyGO!!!!!》《奇巧计程车》《反叛的鲁路修 第一季》《赛博朋克：边缘行者》《孤独摇滚！》《只有我不存在的城市》《约定的梦幻岛 第一季》《四月是你的谎言》《Angel Beats!》《怪物 MONSTER》《心理测量者 第一季》《CLANNAD ～AFTER STORY～》《来自新世界》《钢之炼金术师 FA》《死亡笔记》《来自深渊 第一季》《冥王 PLUTO》《弹丸论破 第一季》《冰海战记 第一季》《寄生兽》《灵能百分百 第一季》《我推的孩子 第一季》《天国大魔境》《电锯人 第一季》《紫罗兰永恒花园》《咒术回战 第二季》《86 -不存在的战区-》《无职转生 第一季》《辉夜大小姐想让我告白 第三季》共 36 部热门作品。
   - 播放页一键查看截至当前进度的「无剧透前情提要（Recap）」与快捷提问胶囊，追番统计页支持导出 1080×1350 高清追番战报图 PNG。

4. 🔒 隐私与本地优先承诺
   - 默认纯离线运行，无需 Python、无需 API Key、零遥测埋点。
   - 不读取 B 站账号 Cookie。片单默认保存在本机，可手动确认将条目编号、状态和集数写入浏览器同步存储，或只导出精简文件。
```

### 建议类目与隐私政策链接
* **类目**：Edge Add-ons 选 `娱乐 (Entertainment)` 或 `效率工具 (Productivity)`；Chrome Web Store 选 `Productivity` 或 `Fun`。
* **隐私政策公开 URL（推送到 GitHub 后生效）**：`https://github.com/HuiDuw/spoiler-lock/blob/main/docs/PRIVACY.md`
* **官方主页 / 支持 URL**：`https://github.com/HuiDuw/spoiler-lock`

---

## 四、商店图标与宣传截图素材清单

| 素材类型 | 仓库路径 | 尺寸 / 说明 |
|---|---|---|
| 小图标（16×16） | `extension/icons/icon16.png` | 工具栏与列表小图标 |
| 管理页图标（48×48） | `extension/icons/icon48.png` | 扩展管理页展示图标 |
| 商店主图标（128×128） | `extension/icons/icon128.png` | Edge / Chrome 商店商店卡主图标 |
| 宣传图 1（追番中心） | `docs/assets/watchlist.png` | 展示五态管理、续看卡片与进度条 |
| 宣传图 2（追番更新） | `docs/assets/updates.png` | 展示新增正片、延期/连更排期检测 |
| 宣传图 3（追番日历） | `docs/assets/calendar.png` | 展示每周日历视图与本地提醒 |
| 宣传图 4（知识包中心） | `docs/assets/knowledge_hub.png` | 展示 Knowledge Hub 36 部作品清单（Hub r10）、追番联动横幅与排序筛选 |
| 宣传图 5（追番战报卡） | `docs/assets/watch-card.png` | 展示 1080×1350 离线追番战报图导出效果 |
| 宣传图 6（无剧透剧情档案） | `docs/assets/dossier_graph.png` | 展示纯离线进度锁角色关系图谱（胶囊防重叠）、交互检索与 SVG/PNG 导出 |

---

## 五、打包与提交流程 Checklist

1. 运行 `python scripts/build_extension_zip.py` 生成干净的发布包：`dist/spoiler-lock-extension.zip`（须确保 `< 1 MiB`）。
2. 提交前本地全量门禁：`pytest -v`、`python scripts/build_hub.py --check --compare-parent`、`python scripts/validate_packs.py`。
3. **Edge Add-ons 提交**（免费）：
   - 访问 [Microsoft Partner Center](https://partner.microsoft.com/dashboard/microsoftedge/public/login) 注册开发者账号；
   - 新建扩展 → 上传 `dist/spoiler-lock-extension.zip` → 填入上方商店文案、隐私政策 URL、权限说明及 `docs/assets/` 截图 → 提交认证（通常 1~5 个工作日）。
4. **Chrome Web Store 提交**：
   - 访问 [Chrome Web Store Developer Dashboard](https://chrome.google.com/webstore/devconsole) 上传同一份 `dist/spoiler-lock-extension.zip` → 在「Privacy Practices」标签填入隐私政策 URL 与逐项权限理由及 No Remote Code 声明 → 提交审核。
