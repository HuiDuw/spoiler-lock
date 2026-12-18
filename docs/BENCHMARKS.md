# SpoilerLock 性能与防剧透基准报告

> **版本**：`v0.41.0` · **Knowledge Hub**：`r10 (36 部作品)` · **扩展包预算**：`688.3 KB / 1024 KB (67.2%)`

---

## 一、核心交付指标一览

| 维度 | 指标项 | 实测结果 |
|---|---|---|
| **防剧透 QA（多番对抗）** | `eval/multi_anime_qa_cases.json`（156 题 · 24 作品） | 裸奔高频泄密 → SpoilerLock Full **100.0% (0 泄露)** |
| **Hybrid RRF 时间切片检索** | `eval/hybrid_retrieval_cases.json`（42 题 · 16 作品） | Recall@3 **0.976** / MRR@3 **0.925**（优于纯 BM25 `0.905`） |
| **弹幕消融实验（60 题）** | `eval/run_eval.py` Full 方案 | Precision **0.968** / Recall **1.000** / **F1 0.984** |
| **真实时间轴弹幕（3 作品）** | Python & 扩展 `balanced` 跨端一致性 | 跨端 **0 分歧**（704 条回放全一致），`timed` F1 **0.6054** |
| **MyGO 真实留出集** | `eval/real_metrics.json` vs `precision_metrics.json` | Base F1 `0.5763` → 优化后 `0.6296` |
| **日常讨论误拦回归** | `eval/chatter_cases.json`（50 题） | 双端误拦 **0/32**，剧透拦截 **18/18** |
| **抗拆字混淆回归** | `eval/obfuscation_cases.json`（64 题） | 双端 **0 误杀、0 漏检、0 分歧**（含中文 1~3 连符、ASCII 拆字、装饰符 ★/♡/#/@/\ 夹心、隐形/变体符同源归一化与纯数值放行） |
| **Knowledge Hub 规模** | `hub/catalog.json` & 静态包校验 | **Hub r10 · 36 部**（全量 `SHA-256` 校验 + 0 前向泄露） |

---

## 二、双端同源 INT8 推理延迟与吞吐实测

对相同 `220` 条非缓存真实弹幕样本执行逐条前向推理（跳过行级缓存以还原首次见词开销，预热 10 条）：

| 运行引擎 | 模型权重 | 样本数 | Avg (ms) | P50 (ms) | P95 (ms) | P99 (ms) | 吞吐 (条/秒) |
|---|---|---|---|---|---|---|---|
| Python `OnnxDanmakuScorer` | `textcnn_int8.bin` (矩阵向量化) | 220 | 0.262 | 0.2516 | 0.381 | 0.5004 | 3813.2 |
| 浏览器 `StandaloneEngine` (Node JS) | 同源 `textcnn_int8.bin` | 220 | 0.2257 | 0.0561 | 1.0519 | 1.4239 | 4422 |

### SQLite `TemporalStore` 36 包冷/热增量导入实测（WAL + SHA-256 指纹跳过）

| 导入阶段 | 知识包数量 | 实测耗时 (ms) | 相对加速比 |
|---|---|---|---|
| 首次冷导入 (`executemany` 批量入库) | 36 | 200.63 | 1.0x |
| 二次热启动 (SHA-256 指纹跳过，保留向量缓存) | 36 | 43.88 | **4.57x** |

---

## 三、浏览器扩展包体积与资源预算明细（目标 `< 1 MiB`）

| 产物 / 内置资产路径 | 实测大小 (KB) | 说明 |
|---|---|---|
| `dist/spoiler-lock-extension.zip` | **688.3 KB** | 商店可上传分发包（占 1 MiB 预算 **67.2%**） |
| `extension/assets/textcnn_int8.bin` | 133.2 KB | 端侧离线 INT8 TextCNN 量化权重 |
| `extension/assets/packs_bundle.json` | 62.1 KB | 默认离线内置知识包（4 部） |
| `extension/assets/registry.json` | 16.3 KB | Hub r10 全量 36 部目录元数据与校验和 |
| `extension/assets/anime_index.json` | 886.7 KB | 6,111 条离线番剧检索索引 |

---

## 四、一键复现命令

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
