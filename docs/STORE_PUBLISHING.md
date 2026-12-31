# SpoilerLock 扩展商店提交准备

这是维护者的草稿，适用于 `main` 预览。提交前按待发布版本复核实际权限、商品页和隐私说明。仓库中的安装包与演示页不代表已经上架。

## 主要用途

> 在 B 站按自己的进度追番。记住主动加入的作品和播放位置，安排下一次观看，用已看范围回顾剧情，减少弹幕和页面内容提前透露剧情的风险。

> SpoilerLock helps viewers follow anime on Bilibili. It remembers positions for shows they choose, organizes upcoming episodes, and uses progress to limit recaps and filter potential spoilers.

## 权限与网络访问

| 声明 | 给用户的说明 | For reviewers |
|---|---|---|
| `storage` | 片单、排期、时长、偏好和知识包存入 `chrome.storage.local`。用户确认后可将快照时间、条目编号、状态和集数写入 `chrome.storage.sync`。 | Stores the watchlist, schedules, activity, preferences and packs locally. On confirmation, saves a timestamp and selected subject IDs, statuses and episode counts to browser sync storage. |
| `alarms` | 用于按用户设置的每周追番日历触发本机定时提醒、跨日自动清理超期 30 天观看时长统计，以及对用户显式启用自动刷新的条目调度低频资料检查。 | Schedules one-shot local alarms for user-configured weekly episode reminders, daily expiration of >30-day local activity stats, and opt-in metadata refreshes. |
| `notifications` *(optional)* | 仅在用户主动为特定番剧开启「桌面提醒」或「排期变动通知」时按需请求，用于弹出开播/改档提醒。 | Requested on-demand only when the user explicitly opts into desktop reminders or schedule-change alerts for tracked anime. |
| `https://api.bgm.tv/*` *(optional_host)* | 按需检索、补全、刷新条目或按用户输入的用户名读取公开动画收藏，不带 Cookie。 | Optional metadata lookup, per-title refresh and public collection previews with the supplied username. Credentials are omitted. |
| `optional_host_permissions` 中 HTTP 和 HTTPS 的 `127.0.0.1`、`localhost`、`[::1]` | 用户保存本机服务连接时只申请一个协议和主机。弹幕、进度和提问会发送到选定的服务。用户可撤销授权。 | The optional Python backend receives comments, playback context and questions. Saving a connection requests only the chosen loopback host and scheme. Users can revoke the grant. |
| `content_scripts` (`bilibili.com/bangumi/play/*`, `/video/*`) | `MAIN` world 在播放器读取前拦截并过滤 `seg.so` 剧透弹幕；`ISOLATED` world 运行端侧推理、评论区与推荐标题防剧透遮罩，以及提供右下角进度核对与追番入口。 | `MAIN` world script filters prefetched `seg.so` protobuf danmaku streams before player rendering; `ISOLATED` world coordinates local classification, comment/recommendation blur masks, and watch-progress controls on Bilibili playback pages. |
| 扩展内置脚本和模型 | 脚本与 INT8 权重随包提供，远端 JSON 只作为数据校验和读取。 | Scripts and model weights ship with the extension. Downloads are parsed as data and never executed. |

`host_permissions` 为空。知识包中心按用户操作从 `raw.githubusercontent.com/HuiDuw/spoiler-lock/main/` 拉取静态 JSON。使用普通跨域请求，不请求 GitHub 站点权限，不带登录凭据。可选包按目录核对摘要和结构。目录来自同一仓库，摘要可校验文件一致性。

核对 [Chrome 可选权限](https://developer.chrome.com/docs/extensions/reference/api/permissions)、[跨域请求](https://developer.chrome.com/docs/extensions/develop/concepts/network-requests)与[远程托管代码说明](https://developer.chrome.com/docs/extensions/develop/migrate/remote-hosted-code)。提交表单应列明所有可选数据流，包括浏览器同步、Bangumi、GitHub 及用户配置的 Python 服务。

## 商品页草稿

**SpoilerLock · B站追番助手与弹幕护盾**

> 发现新番、按集续看、查看今日排期，按连续观看进度回顾剧情。支持手动片单同步与离线弹幕防剧透。

> Track anime on Bilibili, resume episodes, plan your week and filter potential spoilers based on your progress.

隔了两周，忘了上次看到哪一幕？在 B 站正片页点击「加入追番」，下次就能从扩展打开上次的位置。只剩十几分钟时，可以找出按已知片长能看完的分集。

- **发现新番**　按季度、星期和题材筛选，标记想追的作品。偏好留在本机。
- **跟上更新**　给喜欢的作品排期，遇到改档可以只改这一周。排期供参考，实际播出与观看资格以平台为准。
- **找回上一段**　留下带时间的便签，回到对应片段。有配套剧情资料时，还能回顾已看内容、查找人物和线索。
- **减少剧透**　按进度过滤可识别的弹幕，遮罩评论、推荐和后续选集内容。页面改版、集序差异与资料缺失都可能导致误拦或漏拦。
- **掌控数据**　默认在浏览器运行，无需注册或安装 Python。可备份片单、导入已有收藏、手动同步精简片单，按需连接外部资料源和本机服务。

## 实际界面截图

以下截图来自离线 Chromium 加载的扩展 ZIP，使用虚构片单和固定的示例日期。新番发现展示随包提供的番表，不表示 B 站已上线。截图只作提交候选。

| 想了解的场景 | 1280 × 800 实机图 |
| --- | --- |
| 打开扩展，回到上次看的那一刻 | [继续观看](assets/store/01-resume.png) |
| 同一部的待补、改期和续看放在一起 | [追番助手与前情便签](assets/store/02-assistant.png) |
| 临时改到这周三，下周恢复原定时间 | [追番日历](assets/store/03-calendar.png) |
| 按常看的星期和题材发现新番 | [新番发现](assets/store/04-season.png) |
| 跳到下一集，回顾仍守住上一集进度 | [免安装演示里的跳集保护](assets/store/05-tour.png) |
| 只有 15 分钟，优先找来得及看完的分集 | [今日追番](assets/store/06-queue.png) |

使用开发依赖和 Playwright Chromium，先运行 `python scripts/build_extension_zip.py`，再运行 `python scripts/capture_store.py --output .pytest_cache/store`。脚本在临时配置中载入 ZIP，遇到外部请求、页面错误或横向溢出时中止。逐张核对后再替换 `docs/assets/store/`。不同系统的字体排版可能略有差异。

## 提交前核对

1. 阅读[隐私说明](PRIVACY.md)、[安装步骤](../README.md#install)和[试用清单](TRIAL.md)。检查[公开的隐私页面](https://github.com/HuiDuw/spoiler-lock/blob/main/docs/PRIVACY.md)及[问题反馈入口](https://github.com/HuiDuw/spoiler-lock/issues)能否使用。
2. 运行 `python -m pytest`、`python scripts/validate_packs.py`、`python scripts/build_hub.py --check --compare-parent` 与 `python scripts/build_extension_zip.py`。构建会核对静态资源、权限范围、模型尺寸和 ZIP 完整性。对下载的构建产物，可用 `python scripts/check_extension.py <ZIP路径>` 再检查一次。核对版本、文件清单和摘要。1 MiB 是本项目的体积预算。
3. 用全新配置加载解压后的 ZIP，再从旧版升级。检查播放页权限、首次加番、回看、跳集保护、备份、拒绝授权、撤销权限与离线使用。演示片单应使用虚构内容，不展示本人历史或第三方账号。
4. 图标在 `extension/icons/`。准备 1280 × 800 的实际扩展界面截图，逐张确认没有私人数据，依据 [Chrome 图片指南](https://developer.chrome.com/docs/webstore/images) 与 [Edge 发布指南](https://learn.microsoft.com/en-us/microsoft-edge/extensions/publish/publish-extension)复核。
5. 维护者确认版本和披露内容后，再按 [Chrome 发布流程](https://developer.chrome.com/docs/webstore/publish/) 或 [Edge 发布流程](https://learn.microsoft.com/en-us/microsoft-edge/extensions/publish/publish-extension)提交。记录送审的 Git 提交与 ZIP 摘要，便于定位用户反馈。
