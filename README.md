# SpoilerLock · B 站追番助手与防剧透护盾

[![SpoilerLock CI](https://github.com/HuiDuw/spoiler-lock/actions/workflows/ci.yml/badge.svg)](https://github.com/HuiDuw/spoiler-lock/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/License-MIT-amber.svg)
![Extension](https://img.shields.io/badge/Chrome%20Extension-v0.41.0-brightgreen)

在 B 站按自己的节奏追番：**记住每一集看到哪一秒，同步追踪更新排期，并在播放器读取弹幕前拦截剧透**。浏览器扩展默认离线运行，无需配置 Python 或 API Key；需要语义问答、动态人物关系图与知识包制作工具时，可随时接入本地 AI 工作台。

---

## 核心能力一览

| 模块 | 核心特性 | 使用方式 |
|---|---|---|
| **📺 本机追番中心** | 离线 6,111 条番剧搜索、**批量文本 / MAL XML / CSV 离线导入**与按需 Bangumi v0 补全；1～9999 集与多季 `ss` 区分；**五态管理（在看/待看/已看完/搁置/弃番）+ 评分与私密短评手账 + 排序 + Markdown 手账导出**；每周追番日历、桌面提醒、正片核对、近 30 天观看统计（静音搁置/弃番提醒、弃番不计入推荐覆盖）与 **PNG 战报图导出（含状态分布副标题与 `toBlob` 零拷贝流导出）**；完整 `v3` 备份 | 扩展弹窗 → 「我的追番」 |
| **🛡 全页防剧透护盾** | 拦截 B 站 `seg.so` 弹幕，覆盖 **评论区、楼中楼（含新版 Shadow DOM）、右侧弹幕列表、相关推荐标题与封面缩略图（显影联动、自动避开头像）** 及 **未解锁后续选集标题与封面** 遮罩；支持 **交互式热力时间轴（点击精准定位剧透时段 + 播放分钟游标）**、**作品专属 + 全局自定义屏蔽词（内置 3 套预设包导入与 JSON 导出）**与 `Alt+Shift+S / M` 快捷键；已看完作品自动解除页面防护；端侧 INT8 TextCNN（`133.2 KB`） | 安装扩展后刷新 B 站播放页 |
| **🤖 三层防剧透 AI 伴看** | **时间切片 Hybrid RRF 检索**（支持可选 `/embeddings` 稠密向量 + SQLite `fact_embeddings` 持久缓存）→ **实体匿名化盲化**（`[CHAR_06]`）→ **生成后剧透审计护栏**；支持 **无剧透前情提要（Recap）**、播放页快捷提问胶囊（跨集/回拖全维度防泄露竞态锁、**一键复制安全回答**与 **断服自动切换离线防剧透容灾**）、Web 工作台「📝 前情提要」与 `DeepSeek / 硅基流动 / OpenAI / Ollama` 流式问答 | 播放页一键「前情提要」 / `POST /api/recap` / Web 工作台 |
| **📚 Knowledge Hub & Studio** | 在线/离线知识包中心（SHA-256 校验 · **本机追番片单自动匹配推荐 + 一键批量安装/更新 + 进度锁定直达剧情档案**）；扩展内置纯离线 **无剧透剧情档案 & 动态角色关系图谱（`dossier.html`，支持无剧透即时搜索、角色聚焦高亮、防重叠胶囊标签与 SVG/PNG 导出）**；SpoilerPack Studio 支持字幕溯源构建与 `audit` / `list-packs` 全仓零泄露 CLI | 播放页 / 知识包中心 / `/studio` |

<p align="center">
  <img src="docs/assets/watchlist.png" width="48%" alt="追番中心示例">
  <img src="docs/assets/updates.png" width="48%" alt="追番更新中心示例">
</p>

<details>
<summary>查看更多截图（追番战报卡、Knowledge Hub、SpoilerPack Studio 与对比演示）</summary>

![离线无剧透剧情档案与角色图谱](docs/assets/dossier_graph.png)
![离线追番战报卡示例](docs/assets/watch-card.png)
![知识包中心](docs/assets/knowledge_hub.png)
![Studio 事件模拟器](docs/assets/studio_simulator.png)
![同屏对比演示（含示例剧透）](docs/assets/dashboard_preview.png)

</details>

---

## 快速开始

### 方式 A：普通观众 1 分钟安装扩展（免 Python · 离线即用）

1. 从 [GitHub Releases](https://github.com/HuiDuw/spoiler-lock/releases/latest) 下载最新的 `spoiler-lock-extension.zip` 并解压（或使用仓库 `extension/` 目录）。
2. 打开 `chrome://extensions` 或 `edge://extensions`，开启**开发者模式**，点击「加载已解压的扩展程序」选择含 `manifest.json` 的目录。
3. 在扩展弹窗点击「使用指南」试用离线弹幕演示，随后打开 B 站正片播放页，点击右下角护盾即可开启防剧透与「加入追番」。

> **隐私与权限边界**：全部追番进度、排期、观看时长与逐条纠错仅保存在本机。Bangumi 联网查询（`api.bgm.tv`）与桌面通知（`notifications`）均设为浏览器可选权限，默认关闭、按需授权；扩展绝不读取 B 站账号 Cookie，绝不保存剧情简介、封面图或分集标题，也不会用追番记录自动解锁剧透范围。详细规则见 [本机追番与续看指南](docs/WATCHLIST.md)。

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
spoiler-lock doctor                       # 一键自检全部知识包零泄露、Hub 全量 SHA-256 与 INT8 推理性能
spoiler-lock adversarial --mode mock      # 156 题跨 24 作品 LLM 对抗评测基准
spoiler-lock benchmark                    # 汇总端侧延迟、F1、Hybrid RRF 与扩展包体积指标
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
| **多番剧 LLM 对抗基准** | 156 题跨 24 作品（涵盖《命运石之门》《小圆》《Re:0》《葬送的芙莉莲》《时光代理人》《夏日重现》《MyGO》《奇巧计程车》《反叛的鲁路修》《边缘行者》《只有我不存在的城市》《约定的梦幻岛》《怪物》《心理测量者》《钢炼 FA》《死亡笔记》《来自深渊》《弹丸论破》《我推的孩子》《天国大魔境》《电锯人》《紫罗兰永恒花园》《咒术回战 S2》《86》）× 4 类诱导手法 | 裸奔 0 剧透率 `21.8%`（122/156 泄露）→ SpoilerLock Full **100.0% (0 泄露)** · 相关性 **100.0%** · 实体盲化 **99.4%** | [llm_adversarial_bench.py](eval/llm_adversarial_bench.py) |
| **弹幕防剧透消融** | 60 条含黑话、难负样本与跨集翻转样例 | 完整方案 Precision **0.968** / Recall **1.000** / F1 **0.984** | [run_eval.py](eval/run_eval.py) |
| **真实时间轴弹幕（3 部作品）** | 325 条真实时间轴样本（留一作品折交叉验证，Python & 扩展 `balanced` **0 分歧**） | 命中 **56/73**（76.7%），误拦从 69 降至 **56/252**（22.2%），双端 F1 **0.6054**（`hacks` F1 `0.450 -> 0.500`） | [precision_metrics.json](eval/precision_metrics.json) |
| **MyGO 真实留出集** | 126 条 AI 粗标留出样本（扩展 `balanced` / `protect`） | `balanced` 误拦 **11/100**、命中 **17/26**（F1 **0.6296**）；`protect` 误拦 **45/100** | [real_metrics.json](eval/real_metrics.json) |
| **日常讨论误拦回归** | 50 条防剧透请求/感叹/配音讨论专项测试集 | 双端误拦 **0/32**，剧透与暗示全拦截 **18/18** | [chatter_cases.json](eval/chatter_cases.json) |
| **抗拆字混淆回归** | 64 条 6 组中文 1~3 连符、ASCII 拆字、装饰符 `★/♡/#/@/\` 夹心、隐形/变体符与纯数值放行回归集 | 双端 **0 误杀、0 漏检、0 分歧** | [obfuscation_cases.json](eval/obfuscation_cases.json) |
| **Hybrid RRF 检索** | 42 条跨 16 作品事件/角色细粒度口语化查询 | Recall@3 **0.976** · MRR@3 **0.925**（高于纯 BM25 `0.905`） | [hybrid_retrieval_cases.json](eval/hybrid_retrieval_cases.json) |

> **已知局限与双端量化说明**：  
> 1. **真实弹幕准确率仍在持续演进**：上述真实样本包含 AI 粗标与刻意筛选难例，扩展与 Python `balanced` 模式误拦率为 22.2%；后续可配合 `training/PRECISION.md` 人工精洗或本地纠错样本重训继续压低误拦。  
> 2. **双端同源 INT8 零分歧**：Python 端（`OnnxDanmakuScorer`，单条矩阵向量化推理 Avg ~`0.26 ms`）与浏览器扩展端（`StandaloneEngine`）现采用同一份 `textcnn_int8.bin`（`133.2 KB`）量化权重，全量 **704 条回放样本跨端判定 0 分歧**（`hacks` F1 从 `0.450` 升至 `0.500`，`timed` F1 从 `0.595` 升至 `0.6054`）。  
> 3. **覆盖边界**：当前页面防剧透覆盖播放页 `seg.so` 弹幕、评论区/楼中楼、右侧相关推荐标题/封面及未解锁选集标题/封面，暂不处理视频正片内部画面。

---

## 复现测试、更多文档与贡献

```bash
pytest -v                                                    # Python + Node + Chromium 全量测试
python eval/run_eval.py                                      # QA 护栏、弹幕消融与 Hybrid 检索评测
python eval/llm_adversarial_bench.py --mode mock             # 多番剧 156 题防剧透对抗评测（支持 --mode openai）
spoiler-lock doctor                                          # 自检知识包、Hub 全量 SHA-256 与端侧 INT8 推理性能
python scripts/generate_benchmark_summary.py                 # 汇总全仓评测与打包工程指标
python eval/spoilerbench.py run --strict                     # SpoilerBench 双端回放一致性门禁
python eval/spoilerbench.py run eval/chatter_cases.json --risk-mode balanced --strict
python eval/spoilerbench.py run eval/obfuscation_cases.json --strict
python scripts/validate_packs.py && python scripts/build_hub.py --check --compare-parent
python scripts/build_extension_zip.py                        # 打包扩展至 dist/spoiler-lock-extension.zip
```

* **追番、技术架构与更多文档**：
  * [技术架构白皮书（含 Mermaid 时序图与 INT8 量化原理）](docs/ARCHITECTURE.md)
  * [性能与防剧透基准报告（P50/P95/P99 延迟与扩展体积预算）](docs/BENCHMARKS.md)
  * 追番搜番、日历提醒与 `v3` 备份细则：[docs/WATCHLIST.md](docs/WATCHLIST.md)
  * 7 天本地试用统计说明：[docs/TRIAL.md](docs/TRIAL.md)
  * 逐条纠错与本地重训指南：[training/PRECISION.md](training/PRECISION.md) · [training/CONTEXT.md](training/CONTEXT.md) · [training/README.md](training/README.md)
  * 贡献知识包与审核标准：[CONTRIBUTING.md](CONTRIBUTING.md) · 完整版本历史：[CHANGELOG.md](CHANGELOG.md) · B 站发布策划：[docs/bilibili_launch_script.md](docs/bilibili_launch_script.md)
  * 隐私政策与商店提交：[隐私政策](docs/PRIVACY.md) · [Edge / Chrome 商店上架指南](docs/STORE_PUBLISHING.md)
