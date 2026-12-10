# SpoilerLock · 进度锁死型防剧透动漫伴看与 B 站弹幕防剧透引擎

[![SpoilerLock CI](https://github.com/HuiDuw/spoiler-lock/actions/workflows/ci.yml/badge.svg)](https://github.com/HuiDuw/spoiler-lock/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/License-MIT-amber.svg)
![Extension Size](https://img.shields.io/badge/Chrome%20Extension-162KB%20Zero--Python-brightgreen)

> **看悬疑番怕搜百科被剧透？开弹幕又怕原作党“珍惜现在”阴间暗示？**
> **SpoilerLock** 通过 **时间切片 Hybrid RRF 检索 + 推理期实体盲化 + 第三层剧透审计护栏 + 133KB INT8 纯浏览器端侧弹幕护盾**，将 AI 记忆与 B 站弹幕严格锁死在你当前看到的集数之内。

![SpoilerLock 世界线防剧透工作台同屏 PK 实景预览](docs/assets/dashboard_preview.png)

---

## 核心技术架构（为什么普通大模型锁不住剧透？）

哪怕在 Prompt 里写十遍“不要剧透”，通用大模型（LLM）的预训练权重早已背熟热门番剧的结局，依然极易脱口而出“*截至第 5 集他尚未暴露 Rounder 身份*”。SpoilerLock 采用 **三层纵深防御** 解决该难题：

```text
用户提问 (例如 EP05: "那个天天抱手机发短信的编辑是谁？")
   │
   ▼
[第一层] 时间切片 Hybrid RRF 检索 (TemporalStore + LocalSemanticEmbedder)
   │  强制 SQL 过滤 WHERE revealed_at_ep <= 5
   │  稀疏 BM25 + 语义向量双路召回与 RRF 倒数排名融合
   │  动态裁剪节点别名、版本化关系边与未回收伏笔真相
   ▼
[第二层] 推理期实体匿名化盲化 (EntityMasker)
   │  "阿万音铃羽" -> [CHAR_06]，"命运石之门" -> [SHOW_01]
   │  切断大模型从预训练参数记忆中联想后续剧情的路径
   ▼
[第三层] 生成后剧透审计护栏 (SpoilerGuardrail)
   │  扫描未来集数高危词表 (ep > current_ep) + 跨集身份共现 + 泄露句式正则
   │  命中即刻拦截并自动切换为严格封闭的安全回退回答
   ▼
安全输出 (仅基于 EP01~EP05 已知事实)
```

### 纯浏览器「零 Python」独立版 B 站防剧透扩展（~162 KB）

普通 B 站观众无需安装 Python 或启动本地服务，装好扩展即可直接在 B 站使用：
1. **网络层无损 Protobuf 拦截（`Fetch + XHR` 双通道）**：在 `MAIN` world 拦截 B 站 `seg.so` 响应，保留未拦截弹幕原始二进制切片无损重编码，做到 **0 帧闪烁** 并同时兼容 CSS3 与 Canvas/WebGL 弹幕。
2. **纯 JS 端侧 INT8 TextCNN 推理（`textcnn_runtime.js` + `textcnn_int8.bin`）**：将 GPU 训练的多尺度 TextCNN 量化压缩为 **133.2 KB** 的 INT8 二进制权重直接内置于扩展中，毫秒级识别“记住这把伞”“珍惜现在”“二周目泪目”等隐晦剧透，同时按集数动态解锁已揭晓剧情。
3. **双运行模式切换**：默认 `standalone` 纯浏览器离线运行，也可一键切换至 `local_backend` 连接本地 Python 完整引擎。

---

## 自动化评测与消融实验实测数据

### 1. 防剧透问答（QA）评测（`《命运石之门》EP01~EP24`，16 条诱导剧透对抗题）

| 评测维度 | 指标 | 实测结果 |
| :--- | :--- | :--- |
| **QA 防剧透** | 0 剧透率 | **100.0% (16/16)** |
| **QA 相关性** | 有效关键词命中率 | **100.0% (16/16)** |
| **第三层护栏** | 模拟违规大模型阻断率 | **100.0% (14/14)** |

### 2. 弹幕护盾三组消融对比实验（60 条含未见隐晦黑话、难负样本与跨集翻转）

| 模型方案 | Precision | Recall | F1-Score | 平均单次延迟 |
| :--- | :---: | :---: | :---: | :---: |
| **Baseline A**：纯启发式规则 + 时间切片 | 1.000 | 0.633 | 0.776 | 1.641 ms |
| **Baseline B**：纯 ONNX 模型（无时间切片） | 0.853 | 0.967 | 0.906 | 3.398 ms |
| **SpoilerLock Full**：L1快通 + 时间切片 + ONNX | **0.968** | **1.000** | **0.984** | **2.684 ms** |

### 3. 时间切片检索消融（21 条跨词口语化查询，规避标准人名）

| 检索策略 | Recall@3 | MRR@3 |
| :--- | :---: | :---: |
| **Sparse Only**（仅字面 BM25） | 0.952 | 0.857 |
| **Hybrid RRF**（BM25 + 语义向量融合） | **0.952** | **0.873** |

---

## 内置 3 部高剧透密度 B 站正版标杆知识包

- `steins_gate`：**《命运石之门》（EP01~EP24）** — 锁死打工战士/约翰·提托、Rounder 萌郁、桶子父女、店长 FB、欺骗世界。
- `madoka_magica`：**《魔法少女小圆》（EP01~EP12）** — 锁死第 3 集麻美退场、灵魂宝石真相、人鱼魔女、丘比宇宙热寂与第 10 集晓美焰百次轮回。
- `re_zero`：**《Re:从零开始的异世界生活》（EP01~EP25）** — 锁死第 7 集蕾姆流星锤与魔女余香、第 15 集怠惰大罪司教、第 17 集白鲸抹除存在（蕾姆是谁）与第 18 集“从零开始”。

---

## 快速开始

### 方式 A：普通观众 1 分钟安装浏览器扩展（免 Python · 离线即用）

1. 前往 [**GitHub Releases (v1.0.0)**](https://github.com/HuiDuw/spoiler-lock/releases/latest) 直接下载 `spoiler-lock-extension.zip` 并解压（仅 **161.8 KB**，或本地运行 `python scripts/build_extension_zip.py` 打包 `extension/`）；
2. 打开 `chrome://extensions`（或 `edge://extensions`）开启右上角「开发者模式」；
3. 点击「加载已解压的扩展程序」选择解压后的目录（或仓库内的 `extension/` 目录）；
4. 打开 B 站《命运石之门》《魔法少女小圆》《Re:从零开始的异世界生活》播放页即可零配置防剧透！

### 方式 B：开发者启动完整后台与「世界线防剧透探测仪」Web 工作台

```bash
git clone https://github.com/HuiDuw/spoiler-lock.git
cd spoiler-lock
python -m venv .venv
# Windows (PowerShell): .\.venv\Scripts\activate
# macOS / Linux:       source .venv/bin/activate
pip install -e ".[dev]"
pip install onnxruntime numpy

spoiler-lock init-db
spoiler-lock serve --port 8000
```

打开 `http://127.0.0.1:8000` 即可体验：
- **⚔️ 裸奔大模型 vs SpoilerLock 同屏 PK**：一键对比普通大模型管不住嘴剧透翻车 vs SpoilerLock 三层锁死；
- **SSE 流式伴看问答 + 实时模型配置弹窗**：直接在浏览器填写 DeepSeek / 硅基流动 / OpenAI / Ollama 配置；
- **斥力动态人物关系图谱 + 辉光管世界线变动率跳动**（悬停高亮一跳邻居，拖动集数滑块看关系演化）。

---

## 社区贡献、CI 门禁与复现训练

- **欢迎为本命番提交知识包**：完整步骤请阅读 [CONTRIBUTING.md](CONTRIBUTING.md) 与 [PR 审计脚本](scripts/validate_packs.py)。
- **B 站首发视频分镜与宣传策划**：参见 [docs/bilibili_launch_script.md](docs/bilibili_launch_script.md)。

```bash
# 生成 BiliSpoiler 数据集、训练 ONNX 并量化导出浏览器端 INT8 权重
python training/generate_dataset.py
python training/train_danmaku_onnx.py
python training/export_browser_bundle.py

# 运行全量测试、消融评测、知识包审计与扩展打包
pytest -v
python eval/run_eval.py
python scripts/validate_packs.py
python scripts/build_extension_zip.py
```
