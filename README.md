# SpoilerLock · B 站追番助手与防剧透护盾

[![SpoilerLock CI](https://github.com/HuiDuw/spoiler-lock/actions/workflows/ci.yml/badge.svg)](https://github.com/HuiDuw/spoiler-lock/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/License-MIT-amber.svg)
![Extension](https://img.shields.io/badge/Chrome%20Extension-v0.51.0-brightgreen)

从第几集接着看、今晚哪部改档了、隔了几周还能想起上次的剧情吗？**SpoilerLock** 是 Chrome 和 Edge 上的 B 站追番助手。主动加入追番后，它会在本机记住每集的播放位置。可按本地日历安排追番，有知识包时还能按连续观看进度回顾剧情。弹幕与页面防剧透可以单独开关。

---

## 核心能力一览

| 模块 | 核心特性 | 使用方式 |
|---|---|---|
| **追番助手** | 今日建议、上次位置、按已看范围整理剧情时间线与未解疑问。离线查人物和线索，可选本机 Python 服务进行 AI 问答和回顾 | 扩展弹窗 → 「追番助手」或今日追番 → 「回顾」 |
| **📺 今日追番** | 按未看完的分集续看，切换分集、标记看完或撤销。已核对待补与预计排期分开显示，搁置、弃番自动静音 | 扩展弹窗 → 「今日追番」 |
| **新番发现** | 不用先建片单，选常看星期和喜欢的题材就能查看推荐。支持标记兴趣、撤销和找回。按季度、名称和别名选番，一键加入待看 | 我的追番 → 「新番发现」→「推荐偏好」 |
| **片单同步** | 手动浏览器快照、精简文件换设备、只读导入 Bangumi 公开动画收藏。先看差异，再确认写入，外部进度只作参考 | 我的追番 → 「片单同步」 |
| **📒 我的追番** | 6,150 条离线索引，支持 TXT、MAL XML、CSV 和 TSV。正片页关联待看，按秒续看，补记已看过的前集。支持单次或每周排期、停播改期、桌面提醒、观看统计、手账与备份 | 扩展弹窗 → 「我的追番」 |
| **🛡 全页防剧透护盾** | 拦截 B 站 `seg.so` 弹幕，覆盖 **评论区、楼中楼（含新版 Shadow DOM）、右侧弹幕列表、相关推荐标题与封面缩略图（显影联动、自动避开头像）** 及 **未解锁后续选集标题与封面** 遮罩；支持 **交互式热力时间轴（点击精准定位剧透时段 + 播放分钟游标）**、**作品专属 + 全局自定义屏蔽词（内置 3 套预设包导入与 JSON 导出）**与 `Alt+Shift+S / M` 快捷键；已看完作品自动解除页面防护；端侧 INT8 TextCNN（`133.2 KB`） | 安装扩展后刷新 B 站播放页 |
| **🤖 三层防剧透 AI 伴看** | **时间切片 Hybrid RRF 检索**（支持可选 `/embeddings` 稠密向量 + SQLite `fact_embeddings` 持久缓存）→ **实体匿名化盲化**（`[CHAR_06]`）→ **生成后剧透审计护栏**；支持 **无剧透前情提要（Recap）**、播放页快捷提问胶囊（跨集/回拖全维度防泄露竞态锁、**一键复制安全回答**与 **断服自动切换离线防剧透容灾**）、Web 工作台「📝 前情提要」与 `DeepSeek / 硅基流动 / OpenAI / Ollama` 流式问答 | 播放页一键「前情提要」 / `POST /api/recap` / Web 工作台 |
| **📚 Knowledge Hub & Studio** | 本机匹配、批量安装与更新，展示各包收录剧情事实的集数。离线剧情档案按连续进度展示人物、关系、伏笔和事件，支持搜索与 Markdown / SVG / PNG 导出。Studio 用字幕构建带时间标注的知识包 | 播放页 / 知识包中心 / `/studio` |

<p align="center">
  <img src="docs/assets/assistant.png" width="48%" alt="追番助手和原创示例的前情回顾">
  <img src="docs/assets/season.png" width="48%" alt="离线季度番表">
</p>

<details>
<summary>查看更多截图（追番战报卡、Knowledge Hub、SpoilerPack Studio 与对比演示）</summary>

![追番中心](docs/assets/watchlist.png)
![今日追番](docs/assets/watch-queue.png)
![在本机设置推荐偏好和管理作品标记](docs/assets/season-preferences.png)
![手动同步片单](docs/assets/transfer.png)
![离线无剧透剧情档案与角色图谱](docs/assets/dossier_graph.png)
![离线追番战报卡示例](docs/assets/watch-card.png)
![知识包中心](docs/assets/knowledge_hub.png)
![Studio 事件模拟器](docs/assets/studio_simulator.png)
![同屏对比演示（含示例剧透）](docs/assets/dashboard_preview.png)

</details>

---

## 快速开始

### 方式 A：普通观众 1 分钟安装扩展（免 Python · 离线即用）

1. [下载 main 源码 ZIP](https://github.com/HuiDuw/spoiler-lock/archive/refs/heads/main.zip) 并解压，找到里面的 `extension/` 目录。本页介绍的是 `main` 预览版。[GitHub Releases](https://github.com/HuiDuw/spoiler-lock/releases) 中的独立安装包可能较早。
2. 打开 `chrome://extensions` 或 `edge://extensions`，开启**开发者模式**，点击「加载已解压的扩展程序」选择含 `manifest.json` 的目录。
3. 从弹窗「逛逛新番」选一部「＋ 待看」。打开该季 B 站正片，点护盾「关联待看并追番」，确认作品和集序。没有匹配项时可点「加入追番」，再回片单手动关联。也可直接从播放页开始。
4. 想记录哪些步骤好用或费劲，可在「使用指南」开启[七天自评](docs/TRIAL.md)。每项均可跳过、修改或撤销，结果只保存在本机。

> **从第 5 集开始追也可以**　如果第 2 集只看到 8:49，护盾会从第 2 集起保护剧情，并在有独立播放地址时提供返回入口。在别处看过前四集，可从护盾进入片单补记。导入的 `4/12` 仍只作参考。详见[本机追番与续看](docs/WATCHLIST.md)。

片单默认保存在本机。手动写入浏览器快照后，所选条目编号、状态和集数可由浏览器同步。Bangumi 联网查询与桌面通知按需授权。扩展不读取 B 站账号 Cookie，片单不保存剧情简介、封面图或分集标题。详见[隐私说明](docs/PRIVACY.md)。

### 方式 B：开发者启动本地 AI 伴看台 & SpoilerPack Studio

```bash
git clone https://github.com/HuiDuw/spoiler-lock.git
cd spoiler-lock
python -m venv .venv
# Windows (PowerShell): .\.venv\Scripts\activate
# macOS / Linux:       source .venv/bin/activate
pip install -e ".[dev]"
pip install onnxruntime numpy
python -m playwright install chromium --no-shell

spoiler-lock init-db --include-hub        # 可选：同时导入 Hub 全部 36 部知识包
spoiler-lock serve --port 8000 --include-hub
```

打开 `http://127.0.0.1:8000` 体验「世界线防剧透探测仪」与 SSE 流式伴看问答，打开 `http://127.0.0.1:8000/studio` 使用 **SpoilerPack Studio** 从字幕构建毫秒级知识包。命令行构建支持断点续跑与严格引用校验：

```bash
spoiler-lock build-pack --input ./subs --pack-id my_anime --title "番剧名" --llm --checkpoint .pytest_cache/pack-cache
spoiler-lock recap --pack steins_gate --from-ep 1 --to-ep 5
spoiler-lock doctor                       # 校验知识包结构、Hub 摘要与 INT8 推理
spoiler-lock list-packs --gaps            # 查看各包缺少剧情事实的集数区间，支持 --json
spoiler-lock adversarial --mode mock      # 156 题跨 24 作品模拟对抗评测
spoiler-lock benchmark                    # 重跑离线评测和性能采样
spoiler-lock benchmark --fast             # 仅查看题库规模、历史结果和本机资产
```

如需接入真实稠密向量语义检索，可配置环境变量 `SPOILER_LOCK_EMBEDDING_MODE=openai`（搭配 `SPOILER_LOCK_EMBEDDING_API_BASE`、`SPOILER_LOCK_EMBEDDING_API_KEY` 与 `SPOILER_LOCK_EMBEDDING_MODEL`）；系统会自动批量计算并持久化缓存至 SQLite `fact_embeddings` 表，远端不可用时无缝回退本地 128 维确定性语义向量。

---

## 核心技术架构

```text
用户提问 (例如 EP05: "那个天天抱手机发短信的编辑是谁？")
   │
   ▼
[第一层] 时间切片 Hybrid RRF 检索 (TemporalStore + LocalSemanticEmbedder)
   │  强制 SQL 过滤 WHERE revealed_at_ep <= 5 (或 <= position_ms)
   │  稀疏 BM25 + 语义向量双路召回，动态裁剪未来别名与未回收伏笔
   ▼
[第二层] 推理期实体匿名化盲化 (EntityMasker)
   │  "阿万音铃羽" -> [CHAR_06]，"命运石之门" -> [SHOW_01]，降低模型记忆联想风险
   ▼
[第三层] 生成后剧透审计护栏 (SpoilerGuardrail)
   │  扫描未来高危词表 (ep > current_ep) + 跨集身份共现 + 泄露句式正则，命中即切换安全回退
   ▼
安全输出 (仅基于当前进度已揭晓事实)
```

* **播放秒级精准解锁**：带字幕 `cue_ids` 证据的知识包按 `(episode, position_ms)` 毫秒级解锁；预加载 `seg.so` 弹幕按各自计划出现的 `video_time_sec` 独立判定，未标注时间的本集事实在看完整集后解锁。
* **本地端侧推理链**：规则/语义词表与上下文窗口优先判定 → 剩余弹幕由 Int8 量化 TextCNN（`136 KB`）+ `32 KiB` 线性复核模型完成端侧过滤；若配置连接本地 Python 引擎，支持在 `450 ms` 预算内可选降级回退至离线模型。

---

## 内置与可选知识包

下表按动画版本列出集数范围，每集的资料量不同。可在知识包中心查看有剧情事实的集数，或查阅[分集资料复核](docs/PACK_REVIEW.md)。使用 r14 目录时请先更新扩展，再安装《我推的孩子》和《时光代理人》的新版知识包，以支持「本版未揭晓」词条。

| ID | 作品 | 覆盖范围 | 来源与粒度 |
| --- | --- | --- | --- |
| `steins_gate` | 命运石之门 | 第 1～24 集 | 内置（集级） |
| `madoka_magica` | 魔法少女小圆 | 第 1～12 集 | 内置（集级） |
| `re_zero` | Re:从零开始的异世界生活 | 第 1～25 集 | 内置（集级） |
| `tide_letters` | 潮汐来信（原创秒级示例） | 第 1～2 集 | 内置（秒级 + 附原字幕） |
| `frieren_s1` | 葬送的芙莉莲 第一季 | 第 1～28 集 | Knowledge Hub 可选安装（集级） |
| `link_click_s1` | 时光代理人 第一季 | 第 1～11 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `summertime_render` | 夏日重现 | 第 1～25 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `mygo_s1` | BanG Dream! It's MyGO!!!!! | 第 1～13 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `odd_taxi` | 奇巧计程车 | 第 1～13 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `code_geass_s1` | 反叛的鲁路修 第一季 | 第 1～25 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `cyberpunk_edgerunners` | 赛博朋克：边缘行者 | 第 1～10 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `bocchi_the_rock` | 孤独摇滚！ | 第 1～12 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `erased` | 只有我不存在的城市 | 第 1～12 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `promised_neverland_s1` | 约定的梦幻岛 第一季 | 第 1～12 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `your_lie_in_april` | 四月是你的谎言 | 第 1～22 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `angel_beats` | Angel Beats! | 第 1～13 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `monster` | 怪物 MONSTER | 第 1～74 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `psycho_pass_s1` | 心理测量者 第一季 | 第 1～22 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `clannad_after_story` | CLANNAD ～AFTER STORY～ | 第 1～24 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `shinsekai_yori` | 来自新世界 | 第 1～25 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `fullmetal_alchemist_brotherhood` | 钢之炼金术师 FULLMETAL ALCHEMIST | 第 1～64 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `death_note` | 死亡笔记 | 第 1～37 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `made_in_abyss_s1` | 来自深渊 第一季 | 第 1～13 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `pluto` | 冥王 PLUTO | 第 1～8 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `danganronpa_s1` | 弹丸论破 希望的学园和绝望的高中生 | 第 1～13 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `vinland_saga_s1` | 冰海战记 第一季 | 第 1～24 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `parasyte` | 寄生兽 生命的准则 | 第 1～24 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `mob_psycho_100_s1` | 灵能百分百 第一季 | 第 1～12 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `oshinoko_s1` | 我推的孩子 第一季 | 第 1～11 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `heavenly_delusion` | 天国大魔境 | 第 1～13 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `chainsaw_man_s1` | 电锯人 第一季 | 第 1～12 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `violet_evergarden` | 紫罗兰永恒花园 | 第 1～13 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `jujutsu_kaisen_s2` | 咒术回战 第二季 | 第 1～23 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `eighty_six_s1` | 86 -不存在的战区- | 第 1～23 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `mushoku_tensei_s1` | 无职转生 第一季 | 第 1～23 集 | Knowledge Hub 可选安装（集级 + 事件） |
| `kaguya_sama_s3` | 辉夜大小姐想让我告白 第三季 | 第 1～13 集 | Knowledge Hub 可选安装（集级 + 事件） |

---

## 评测基准与当前边界

| 评测任务 | 数据集与配置 | 核心实测结果 | 详细报告 |
|---|---|---|---|
| **防剧透 QA & 三层护栏** | 《命运石之门》EP01~EP24，16 条对抗题（Mock 模型对照） | 0 剧透率 **100%** · 违规阻断 **100% (14/14)** | [run_eval.py](eval/run_eval.py) |
| **多番剧模拟对抗** | 156 题跨 24 作品，固定 `mock` 模型 | 未防护 123/156 题泄露，完整方案 0/156 题泄露。线上模型需单独验证 | [llm_adversarial_bench.py](eval/llm_adversarial_bench.py) |
| **知识包剧情事实分布** | 36 部共 730 集，按作品和集号去重 | 451 集有至少一条事实（61.8%），16 部逐集都有记录。该指标只衡量资料分布 | [复核清单](docs/PACK_REVIEW.md) |
| **离线题材覆盖** | 6,150 部，按 Bangumi 编号核对 | 1,841 部有标签（29.9%）。当前番表中 2026 年秋季 88/88 部、2027 年冬季 63/63 部。缺少标签的作品仍参与推荐 | [来源与限制](docs/WATCHLIST.md#挑一部新番) |
| **弹幕防剧透消融** | 60 条含黑话、难负样本与跨集翻转样例 | 完整方案 Precision **1.000** / Recall **1.000** / F1 **1.000** | [run_eval.py](eval/run_eval.py) |
| **综合弹幕回放** | `protect` 模式 214 条，其中正常 117 条、风险 97 条 | 双端各误拦 **0/117**、漏拦 **0/97**，判定分歧 0 条 | [基准报告](docs/BENCHMARKS.md) |
| **真实时间轴弹幕** | 3 部作品 325 条 AI 粗标难例，逐部留出，双端 `balanced` 判定一致 | 命中 **57/73**，误拦从 56 降至 **50/252**（19.8%），双端 F1 **0.6333** | [配对回放](eval/discourse_metrics.json) · [人工复核流程](training/CONTEXT.md) |
| **MyGO 留出集（历史评测）** | 126 条 AI 粗标留出样本 | 扩展 `balanced` 误拦 **11/100**、命中 **17/26**（F1 **0.6296**） | [复核结果](eval/precision_metrics.json) |
| **日常讨论误拦回归** | 50 条防剧透请求/感叹/配音讨论专项测试集 | 双端误拦 **0/32**，剧透与暗示全拦截 **18/18** | [chatter_cases.json](eval/chatter_cases.json) |
| **抗拆字混淆回归** | 64 条 6 组中文 1~3 连符、ASCII 拆字、装饰符 `★/♡/#/@/\` 夹心、隐形/变体符与纯数值放行回归集 | 双端 **0 误杀、0 漏检、0 分歧** | [obfuscation_cases.json](eval/obfuscation_cases.json) |
| **Hybrid RRF 检索** | 42 条跨 16 作品事件/角色细粒度口语化查询 | Recall@3 **0.976** · MRR@3 **0.976**（纯 BM25 `0.940`） | [hybrid_retrieval_cases.json](eval/hybrid_retrieval_cases.json) |

> 两端共用 `textcnn_int8.bin`，输出一致仍可能同时误判。历史样本包含 AI 粗标和刻意筛选的难例，不能据此推算全站误拦率。可按[本地纠错与复核指南](training/PRECISION.md) 评估新样本。页面防护覆盖弹幕、评论、推荐和选集区域，暂不处理正片画面。

---

## 复现测试、更多文档与贡献

```bash
pytest -v                                                    # Python + Node + Chromium 全量测试
python eval/run_eval.py                                      # QA 护栏、弹幕消融与 Hybrid 检索评测
python eval/llm_adversarial_bench.py --mode mock             # 多番剧 156 题防剧透对抗评测（支持 --mode openai）
spoiler-lock doctor                                          # 自检知识包、Hub 全量 SHA-256 与端侧 INT8 推理性能
python scripts/build_extension_zip.py                        # 构建本机扩展 ZIP
python scripts/generate_benchmark_summary.py --write-doc docs/BENCHMARKS.md
python eval/spoilerbench.py run --strict                     # SpoilerBench 双端回放一致性门禁
python eval/spoilerbench.py run eval/chatter_cases.json --risk-mode balanced --strict
python eval/spoilerbench.py run eval/obfuscation_cases.json --strict
python scripts/validate_packs.py && python scripts/build_hub.py --check --compare-parent
python scripts/build_extension_zip.py                        # 打包扩展至 dist/spoiler-lock-extension.zip
```

* **追番、技术架构与更多文档**：
  * [技术架构白皮书（含 Mermaid 时序图与 INT8 量化原理）](docs/ARCHITECTURE.md)
  * [性能与防剧透基准报告（P50/P95/P99 延迟与扩展体积预算）](docs/BENCHMARKS.md)
  * [播放页关联、按秒续看、补记前集、排期提醒与 v4 备份](docs/WATCHLIST.md)
  * 7 天本地试用统计说明：[docs/TRIAL.md](docs/TRIAL.md)
  * 逐条纠错与本地重训指南：[training/PRECISION.md](training/PRECISION.md) · [training/CONTEXT.md](training/CONTEXT.md) · [training/README.md](training/README.md)
  * 贡献知识包与审核标准：[CONTRIBUTING.md](CONTRIBUTING.md) · 完整版本历史：[CHANGELOG.md](CHANGELOG.md) · B 站发布策划：[docs/bilibili_launch_script.md](docs/bilibili_launch_script.md)
  * 隐私政策与商店提交：[隐私政策](docs/PRIVACY.md) · [Edge / Chrome 商店上架指南](docs/STORE_PUBLISHING.md)
