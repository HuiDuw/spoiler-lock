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

## r14 的来源和限制

这次修订的十部作品共 134 集，原有 55 集有资料，新增覆盖 79 集。每条事实和事件的 `evidence.source` 标明分集目录，`cue_ids` 按下表的正片编号填写。公开节目简介主要用于查集序和主要情节，部分简介只涉及开场。中文摘要独立整理，未逐帧核对各平台片源。没有可靠时间码的记录统一等到整集看完才解锁。以下链接可能含剧透。

| 作品 | 原有 → 当前覆盖 | 集序依据 |
| --- | --- | --- |
| 魔法少女小圆 | 7 → 12 | [电视版目录](https://www.madoka-magica.com/tv/archives/story/)，最后一集在目录页 |
| Re:从零开始的异世界生活 | 10 → 25 | [第一季官网](https://re-zero-anime.jp/tv/story/tv1r.html)，取原版正片集号，首集按一集计 |
| 孤独摇滚！ | 4 → 12 | [电视版分集表](https://bocchi.rocks/tv/story/?id=01)，不含剧场总集篇 |
| BanG Dream! It's MyGO!!!!! | 5 → 13 | [电视版分集表](https://anime.bang-dream.com/mygo/story/)，区分第 3 集回忆与第 7 集现场 |
| 我推的孩子 | 4 → 11 | [第一季目录](https://ichigoproduction.com/Season1/story/01.html)，加长首集按一集计，[播出记录](https://en.wikipedia.org/wiki/List_of_Oshi_no_Ko_episodes)辅助区分第 7 至 9 集 |
| 电锯人 | 5 → 12 | [电视版目录](https://chainsawman.dog/tvseries/episodes/)，[分集记录](https://en.wikipedia.org/wiki/Chainsaw_Man_(TV_series))辅助区分第 10 集的初见和第 11 集的条件 |
| Angel Beats! | 4 → 13 | [正片目录](https://www.angelbeats.jp/story2/)，排除特别篇 |
| 只有我不存在的城市 | 5 → 12 | [动画版目录](https://bokumachi-anime.com/story/01/)，不采用其他改编版结局 |
| 时光代理人 | 6 → 11 | [日版放送表](https://link-click.jp/1st/story/?id=01)第 6 条为番外，7 至 12 对应正片 6 至 11 |
| 奇巧计程车 | 5 → 13 | 电视东京 [1–3](https://www.tv-tokyo.co.jp/anime/oddtaxi/episodes/index_2.html) 和 [4–13](https://www.tv-tokyo.co.jp/anime/oddtaxi/episodes/)，另参考[分集梗概](https://en.wikipedia.org/wiki/Odd_Taxi)区分第 10、11 集 |

《我推的孩子》和《时光代理人》使用了 `outside_edition`。这个类别只用于屏蔽本版没有证实的说法或续篇信息，不能当作剧情事实。即使看完最后一集，过滤仍生效。旧版扩展可能拒绝安装这两部的新版包。请先更新扩展，再在知识包中心检查更新并确认安装。

`tests/test_edition_boundaries.py` 对照本集开头、集内、整集结束和越界请求，检查档案、问答与双端弹幕。模拟题 `onk_01`、`onk_04` 和 `rz_02` 从对应集的 0 毫秒开始提问。`onk_05` 测试第 7 集前的信息，`onk_06` 将续篇人名列为禁用词，检索题 `hr_32` 的目标改为第 7 集。检索排序按当前已解锁候选的匹配强度加权。题库和资料有变动，跨版本分数不能直接归因于排序算法。

r14 全库共 36 部 730 集，451 集有至少一条事实，16 部逐集有资料。其余 20 部还缺 279 集，144 条旧事实缺少结构化来源，另有 5 条共现提示待复核。覆盖率只统计资料分布，不能代表剧情准确率和拦截率。

## r13 的来源和限制

分集索引用于核对集序与主要事件，中文摘要为独立整理。`evidence.source` 指向下表中的节目分集表，`cue_ids` 是对应的正片编号。未复制字幕，未对照不同平台剪辑逐秒标时。链接可能包含剧情。

| 作品 | 集序依据 |
| --- | --- |
| 怪物 | 日本电视台 [1–36](https://www.ntv.co.jp/monster/static/story.html) 和 [37–74](https://www.ntv.co.jp/monster/static/story2.html)，排除 EXTRA |
| 死亡笔记 | 日本电视台 [1–19](https://www.ntv.co.jp/deathnote/static/story.html) 和 [20–37](https://www.ntv.co.jp/deathnote/static/story2.html) |
| 钢之炼金术师 FA | [2009 版官网分集表](https://www.hagaren.jp/fa/about/story.html)，按正片 1–64 编号 |

三部共 175 集，原有 15 个集号有资料。修订后每集至少一条事实，合计 29 位人物、22 组事件。检索题 `hr_30` 现在指向第 16 集的起因，原第 17 集记录后续。`mn_05` 的提问进度调整为第 66 集，在第 67 集对应事实解锁前测试。问题和禁用词保持原样。题库分数不可直接用来比较不同集序的数据。

r13 发布时全库另有 30 部作品存在空缺，199 条旧事实没有结构化来源，部分共现提示仍需核对。通过检查仅代表未触发当前规则。
