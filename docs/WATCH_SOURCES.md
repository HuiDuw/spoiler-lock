# v0.13 追番数据源选型与验证

调研日期为 2026-12-13，时区为 Asia/Shanghai。基线为 SpoilerLock v0.12.1，提交 `fa6d74d`。以下是接入建议，尚未改变扩展的联网行为。

## 建议先做什么

先解决「是哪一季」「按哪套集号」「这一天是否只知道日期」三个问题。保留现有离线片单和手动排期。用户选择联网补全后，用 Bangumi v0 获取条目与分集日期，用带署名的 bangumi-data 小索引辅助日番别名和 ID 匹配。首次绑定让用户核对季、版本及编号。

B 站时间表和分季详情是判断 B 站排期、发布状态最直接的候选。公开可访问不保证长期兼容或可批量使用。尚未核实可供本项目持续调用和再分发的授权，先不启用后台抓取。未获平台确认时只显示「预计播出」「去 B 站核对」，不能把时间到了、第三方放送或会员正片发布直接写成「你现在可以看」。

## 来源比较

| 来源 | 本次结果 | 适合承担的工作 | 主要限制 |
| --- | --- | --- | --- |
| B 站 PGC 时间表和分季详情 | 2 次时间表、5 次详情均返回业务码 0 | 特定平台的排期、延期、正片发布核对 | Web 接口无已核实的第三方稳定性承诺。详情样本最大约 1.68 MB。先核实授权 |
| Bangumi 番组计划 v0 | 3 个条目和对应分集分页共 8 个请求均成功，另在独立 Chromium MV3 后台复测 2 次成功 | 中日文名称、条目、季内和连续编号、分集放送日期 | 条目粒度、编号和 B 站可能不同。日期可能在未来、缺失或仅有年份 |
| Bangumi 旧版 `/calendar` | 首次 TLS 握手超时，再试返回 7 天、114 个不同条目 | 只作选型对照 | 官方不推荐新项目依赖旧接口。抽样没有 B 站具体更新时刻 |
| bangumi-data | JSON 约 7.96 MB，8,968 个条目中 8,922 个标记为日语，3,207 个带 `bilibili` 站点 | 构建时生成小型日番别名和跨站 ID 索引 | 站点 ID 默认对应 `md`，不是 `ss`。存在旧时间、地区差异和缺项。使用时应标注来源、许可和改动 |
| 番组放送 bgmlist | 当期 113 项，全部为日语，9 项含 `bilibili` 站点，113 项含 Bangumi ID | 日番发现、原始放送周期参考 | 只有 9 项提供该站点映射，无法凭此估算 B 站版权覆盖率。与 bangumi-data 存在重叠，不能算作独立交叉验证 |
| AnimeSchedule | 查阅文档，未申请应用实测 | 国际放送、延期和特殊排期的备用候选 | 需应用注册与令牌管理，公开扩展不能内置共享应用密钥。未验证 B 站特定版本排期 |
| AniList | 公开 GraphQL 单条查询成功 | 本轮不接入 | 条款限制同类竞争性、非互补的追踪服务，产品定位有重合，先核实适用范围 |

### 证据与使用边界

- B 站的[时间表字段说明](https://github.com/realysy/bili-apis/blob/master/docs/bangumi/timeline.md)和[分季资料说明](https://github.com/realysy/bili-apis/blob/master/docs/bangumi/info.md)由社区整理。核查授权应以[用户协议](https://www.bilibili.com/blackboard/protocal/licence.html)和[开放平台开发者协议第五节](https://open.bilibili.com/agreement/developer-service)等适用条款为准。后者对开放平台数据的自动获取有限制，不能据此推定 Web PGC 接口已开放授权。
- Bangumi [接口版本说明](https://github.com/bangumi/dev-docs)、[v0 接口定义](https://github.com/bangumi/server/blob/master/openapi/v0.yaml)、[旧日历接口](https://github.com/bangumi/api/blob/master/open-api/api.yml)及 [User-Agent 规范](https://github.com/bangumi/api/blob/master/docs-raw/user%20agent.md)。如以后需要批处理，可评估[官方 Wiki 定期归档](https://github.com/bangumi/Archive)，重新分发前另核实数据许可。
- [bangumi-data 仓库及 CC BY 4.0 说明](https://github.com/bangumi-data/bangumi-data)、[数据结构](https://github.com/bangumi-data/bangumi-data/blob/master/data.d.ts)和[番组放送当期列表](https://bgmlist.com/api/v1/bangumi/onair)。两者和 Bangumi 番组计划是不同的数据入口。
- [AnimeSchedule 应用要求](https://animeschedule.net/api/v3/documentation)、[时间表与延期字段](https://animeschedule.net/api/v3/documentation/anime)、[AniList 使用条款](https://docs.anilist.co/guide/terms-of-use)。

## 实测记录与回归样本

抽样使用未登录请求，未携带用户片单、Cookie 或账号。时间表查询窗口为 12 月 10 至 17 日，番剧和国创分别为 21 和 10 条事件，覆盖 7 和 8 个不同季 ID。共 18 条标为已发布，13 条未发布。未发布的 13 条也全部有 `episode_id`。以下五个分季样本按边界情况挑选，不能外推整体准确率。

| 样本 | 观察 | 应通过的回归条件 |
| --- | --- | --- |
| [凡人修仙传 ss28747](https://www.bilibili.com/bangumi/play/ss28747) | 325 条分集项，最新正片 204，最后一项 205 是预告，`total=0` | 仅确认 204，未知总数留空，不使用列表长度或末项 |
| [镇魂街 第五季 ss119021](https://www.bilibili.com/bangumi/play/ss119021) | 同次上线第 1 至 2 话，列表还有第 2、3 话预告，正片 2 带会员标记 | 排除预告后按正片 ID 去重，一批发一次。发布和观看资格分开 |
| [牧神记 ss45969](https://www.bilibili.com/bangumi/play/ss45969) 与 [Bangumi 712000](https://bgm.tv/subject/712000) | 抽样时正片到 112。B 站预计周日 11 点更新 113，预告 ID 和未来正片 ID 不同。Bangumi 第五季第 9 集对应 `ep=9`、`sort=113` | 日期相同也不能提前确认发布。保留两套编号，只有已核实映射才能对齐 |
| [名侦探柯南 ss33378](https://www.bilibili.com/bangumi/play/ss33378) 与 [Bangumi 899](https://bgm.tv/subject/899) | 12 月 12 日 B 站标为 1283，Bangumi 为 1223，后者另有仅写 `2099` 的占位日期。B 站为周六 19:30，静态站点周期仍从 2020 年周四 19:00 起算 | 允许四位集号。不能推定固定相差 60 集，不能把占位年份转成日期。不要把旧周期直接设为提醒 |
| [新米奇妙妙屋 第一季 ss374576](https://www.bilibili.com/bangumi/play/ss374576) | 首次四话连更，后续日更，中文配音独立为 `ss374583` | 保留独立版本，使用逐次事件，不能强行外推每周同一时刻 |

当天对照 5 个分季的 `media_id` 与 bangumi-data 中 `site=bilibili` 的站点 ID，仅命中《名侦探柯南》的 `28228775`。对 2026 年 10 至 12 月开始的 84 条静态记录，83 条带 Bangumi ID，未找到 `bilibili` 映射。不能把缺少映射解释为平台未引进。

**验证方式**　B 站样本来自 `/pgc/web/timeline` 的 `types=1,4` 两次查询（`before=3`、`after=4`）和 `/pgc/view/web/season` 的上述五个季 ID。Bangumi 样本为 `/v0/subjects/{id}` 和 `/v0/episodes` 的正片分页（`type=0`，条目 899、712000、400602）。[葬送的芙莉莲](https://bgm.tv/subject/400602)作为完结样本，返回 28 集。独立 Chromium 临时配置仅授予 `api.bgm.tv` 主机访问，在后台以 `credentials: omit` 读取 712000 条目和前十集，用时约 1.87 秒和 0.41 秒。数据源会变化，本次只验证单网络、短时可达性和字段含义，没有测得长期可用率。

## 项目落地顺序

1. **v0.13.0 先修标识和集号。** 将追番的集号解析与知识包解锁逻辑隔离。检查 `extension/hub_core.js` 的三位解析、`extension/shelf.js` 的集号、总集数及数组上限、`extension/shelf.html` 的输入上限和备份校验。旧片单继续可读，保留体积限制。测试 999、1000、1283、预告、SP、总集数未知和分季重置，验证防剧透解锁范围不扩大。
2. **v0.13.1 在日历中提供候选。** 为旧 `watchList.key` 单独保存来源绑定，区分 `season_id`、`media_id`、`episode_id`、Bangumi subject ID、季、语言版本。用户可选择原始播出日期或手动排期。只有日期时显示全天，不自动填午夜。同名、配音、多季或编号不一致时需选择，不能按标题自动合并。普通 BV 视频沿用手动方式。
3. **v0.13.2 再验证平台更新。** 在确认可用的授权渠道后，将逐次事件与现有 `watchPlans` 周期分离，`planner.js` 合并展示，`watch_worker.js` 统一安排下一次唤醒。手动覆盖优先，改档替换旧事件，延期取消待发提醒，过期数据注明最近核对时间。未确认发布时仅发排期提醒，禁止将旧缓存转成「已更新」。首轮同步只建基线，后续按平台、季、正片 ID 和提醒类型去重。同批发布合并通知。
4. **未看统计只比较已对齐的正片集合。** 已发布正片扣除明确看完或标记跳过的正片。不用最新集号减最高观看集号。绑定前历史不完整时只提示「新增 N 集」，不宣称用户欠看全部历史。来源同步不改 `done`、播放位置或剧透防护进度。

联网按需申请单域名权限，默认保留离线模式。优先本地搜索，在线搜索前明确提示会向来源发送查询词或条目 ID。只保留必要的 ID、日期、集号与状态，不展示或落盘分集剧情、缩略图、预告标题。遇到超时、限流或结构变化保留上次有效结果并标注过期，按服务要求退避。停用同步时停止请求和自动提醒，保留手动排期。

**上线前验证建议**　选国创、日番、长篇、不同配音和完结作品各 5 部，连续 14 天以人工核对的平台正片为基准，分开统计可访问率、正确绑定比例、可核实的排期覆盖率、提醒误报与延迟、漏报和重复提醒。在样本内若出现预告当正片、跨季串号、用预计时间冒充发布或重复通知，先关闭相应自动确认规则。
