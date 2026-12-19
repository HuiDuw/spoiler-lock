# SpoilerLock 性能与防剧透基准报告

> **版本** `v0.41.0` · **Knowledge Hub** `r13 (36 部作品)` · **扩展包** 701.9 KiB / 1024 KiB (68.5%)

---

## 一、核心交付指标一览

| 维度 | 指标项 | 实测结果 |
|---|---|---|
| **`eval/run_eval.py` 综合检查** | 基础问答、弹幕消融、检索 | 通过 |
| **防剧透 QA（模拟模型）** | 156 题 · 24 作品 | 未防护泄露 122 题，完整方案泄露 **0 题** |
| **Hybrid RRF 时间切片检索** | 42 题 · 16 作品 | Recall@3 **0.976** / MRR@3 **0.925**（BM25 为 0.893） |
| **弹幕消融实验** | 完整方案 · 60 条 | Precision **1.000** / Recall **1.000** / F1 **1.000** |
| **综合弹幕回放** | `protect` · 214 条（正常 117，风险 97） | Python 误拦 0 条、漏拦 0 条，扩展误拦 0 条、漏拦 0 条，双端分歧 0 条 |
| **日常讨论误拦回归** | `balanced` · 50 条（正常 32，风险 18） | Python 误拦 0 条、漏拦 0 条，扩展误拦 0 条、漏拦 0 条，双端分歧 0 条 |
| **抗拆字混淆回归** | `protect` · 64 条（正常 18，风险 46） | Python 误拦 0 条、漏拦 0 条，扩展误拦 0 条、漏拦 0 条，双端分歧 0 条 |
| **真实时间轴弹幕（私有语料回放）** | `eval/discourse_metrics.json` · 扩展 `balanced` | 误拦 50/252，风险命中 57/73，F1 **0.6333** |
| **MyGO 留出集（私有语料回放）** | `eval/real_metrics.json` 与 `discourse_metrics.json` | 基线 F1 `0.5763`，优化后 `0.6296` |
| **Knowledge Hub 规模** | `extension/assets/registry.json` | **Hub r13 · 36 部** |
| **剧情事实分布** | 按作品和 `revealed_at_ep` 去重 | **372/730 集（51.0%）** 有事实记录，其中 6 部逐集都有记录 |

模拟问答用固定模型和题库检查防护流程。线上模型的表现需要单独评测。历史数据沿用仓库中的两份 JSON，未在本次运行中重训或回放。三部时间轴作品使用 AI 标注的难例，误拦复核模型使用的人工纠错数为 0。详见[样本组成与局限](../training/PRECISION.md)。

`--strict` 检查两端的判定是否一致。误拦和漏拦分别对照样本标签计算，已揭晓的内容按安全样本计。综合回放包含日常讨论题，不能把两行样本数相加。

有事实记录仅表示该集至少收录一条 `facts`，无法衡量剧情完整度、问答准确率或弹幕保护效果。运行 `spoiler-lock list-packs --gaps` 查看各作品缺少事实的集号。

---

## 二、双端同源 INT8 推理延迟与吞吐实测

使用相同的 220 条基准输入逐条推理。输入来自弹幕消融和日常讨论题集，循环时添加编号。关闭行级缓存，预热 10 条。

| 运行引擎 | 模型权重 | 样本数 | Avg (ms) | P50 (ms) | P95 (ms) | P99 (ms) | 吞吐 (条/秒) |
|---|---|---|---|---|---|---|---|
| Python `OnnxDanmakuScorer` | `textcnn_int8.bin` (矩阵向量化) | 220 | 0.2637 | 0.2535 | 0.3826 | 0.4589 | 3788.9 |
| 浏览器 `StandaloneEngine` (Node JS) | 同源 `textcnn_int8.bin` | 220 | 0.2222 | 0.0544 | 1.0223 | 1.4243 | 4491.8 |

### SQLite `TemporalStore` 冷启动与增量导入（WAL + SHA-256 指纹跳过）

| 导入阶段 | 知识包数量 | 实测耗时 (ms) | 相对加速比 |
|---|---|---|---|
| 首次冷导入 (`executemany` 批量入库) | 36 | 1199.22 | 1.0x |
| 二次热启动 (SHA-256 指纹跳过，保留向量缓存) | 36 | 165.81 | 7.23x |

---

## 三、浏览器扩展包体积与资源预算明细（目标 `< 1 MiB`）

| 产物 / 内置资产路径 | 实测大小 (KiB) | 说明 |
|---|---|---|
| `dist/spoiler-lock-extension.zip` | **701.9** | 扩展分发包，占 1 MiB 预算 **68.5%** |
| `extension/assets/textcnn_int8.bin` | 133.2 | 端侧离线 INT8 TextCNN 量化权重 |
| `extension/assets/packs_bundle.json` | 62.1 | 默认离线内置知识包 |
| `extension/assets/registry.json` | 16.3 | Hub r13 全量 36 部目录元数据与校验和 |
| `extension/assets/pack_coverage.json` | 2.6 | 按包摘要索引的剧情事实集数 |
| `extension/assets/anime_index.json` | 886.7 | 离线番剧检索索引 |

---

## 四、一键复现命令

完整模式重新运行离线问答、检索、弹幕消融、综合回放和两组专项回放。`--fast` 仅读取已有资产和历史指标。ZIP 大小来自 `dist` 目录，请先构建最新产物。

```bash
pytest -v
python eval/run_eval.py
python eval/llm_adversarial_bench.py --mode mock
python eval/spoilerbench.py run --strict
python eval/spoilerbench.py run eval/chatter_cases.json --risk-mode balanced --strict
python eval/spoilerbench.py run eval/obfuscation_cases.json --strict
python scripts/build_extension_zip.py
python scripts/generate_benchmark_summary.py --write-doc docs/BENCHMARKS.md
```
