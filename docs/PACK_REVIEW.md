# 分集资料复核

```bash
spoiler-lock review-packs
spoiler-lock review-packs --json
spoiler-lock review-packs hub/packs/monster.json hub/packs/death_note.json hub/packs/fullmetal_alchemist_brotherhood.json --strict
```

默认按缺失集数从多到少排列。JSON 的 `path` 和 `other` 是从零开始的字段位置，`episode` 为正片集号。`digest` 标识经校验的内容，复核纪要可用它识别后续改动。`--strict` 在任一待查项存在时返回 1，普通模式可查看仍在补录的作品。命令只读，不输出剧情正文。

| 标记 | 如何复核 |
| --- | --- |
| `missing_episodes` / `missing_source` / `missing_end_time` | 对照正片集序补齐事实、来源和确切时间。没有时间依据时只做集级锁。 |
| `empty_summary` / `duplicate_summary` | 核对同一句话是否被重复计入多集。 |
| `shared_alias` / `event_before_cast` / `overlapping_triggers` | 核对身份、登场时刻，以及同一个词是否就能满足多组条件。 |
| `possible_future_event` / `future_reference` | 对照触发词组与前文。角色同时出现也可能触发，不能自动据此删改剧情。 |
| `public_description` | 移除简介中的剧情提示。观众端 `/api/packs` 只提供通用范围说明。 |
| `invariants` / `future_terms` | 运行 `spoiler-lock audit 文件名` 查看结构或提前出现的具体词条。该命令可能显示剧透。 |

## r13 的来源和限制

分集索引用于核对集序与主要事件，中文摘要为独立整理。`evidence.source` 指向下表中的节目分集表，`cue_ids` 是对应的正片编号。未复制字幕，未对照不同平台剪辑逐秒标时。链接可能包含剧情。

| 作品 | 集序依据 |
| --- | --- |
| 怪物 | 日本电视台 [1–36](https://www.ntv.co.jp/monster/static/story.html) 和 [37–74](https://www.ntv.co.jp/monster/static/story2.html)，排除 EXTRA |
| 死亡笔记 | 日本电视台 [1–19](https://www.ntv.co.jp/deathnote/static/story.html) 和 [20–37](https://www.ntv.co.jp/deathnote/static/story2.html) |
| 钢之炼金术师 FA | [2009 版官网分集表](https://www.hagaren.jp/fa/about/story.html)，按正片 1–64 编号 |

三部共 175 集，原有 15 个集号有资料。修订后每集至少一条事实，合计 29 位人物、22 组事件。检索题 `hr_30` 现在指向第 16 集的起因，原第 17 集记录后续。`mn_05` 的提问进度调整为第 66 集，在第 67 集对应事实解锁前测试。问题和禁用词保持原样。题库分数不可直接用来比较不同集序的数据。

全库另有 30 部作品存在空缺，199 条旧事实没有结构化来源，部分共现提示仍需核对。通过检查仅代表未触发当前规则。更新现有可选包需在知识包中心手动检查更新并确认安装。
