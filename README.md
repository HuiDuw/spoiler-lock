# SpoilerLock · 进度锁死型防剧透动漫伴看与 B 站弹幕防剧透引擎

> **看悬疑番怕搜百科被剧透？开弹幕又怕原作党“珍惜现在”阴间暗示？**
> **SpoilerLock** 通过 **物理时间切片 GraphRAG + 推理期实体盲化 + 第三层剧透审计护栏 + 轻量 ONNX 三级漏斗弹幕护盾**，将 AI 记忆与 B 站弹幕严格锁死在你当前看到的集数之内。

---

## 核心技术架构（为什么普通大模型锁不住剧透？）

哪怕在 Prompt 里写十遍“不要剧透”，通用大模型（LLM）的预训练权重早已背熟热门番剧的结局，依然极易脱口而出“*截至第 5 集他尚未暴露 Rounder 身份*”。SpoilerLock 采用 **三层纵深防御** 解决该难题：

```text
用户提问 (例如 EP05: "阿万音铃羽是谁？")
   │
   ▼
[第一层] 物理时间切片检索 (Temporal SQLite Store)
   │  强制 SQL 过滤 WHERE revealed_at_ep <= 5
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

### B 站弹幕三级漏斗防剧透引擎 + `Fetch/XHR` 双通道无损 MV3 扩展

1. **网络层无损 Protobuf 拦截（`extension/inject_main.js` + `protobuf_codec.js`）**：同时 Hook `window.fetch` 与 `XMLHttpRequest` 拦截 B 站 `seg.so` 响应，保留未拦截弹幕原始二进制切片无损重编码，做到 **0 帧闪烁** 并同时兼容 CSS3 与 Canvas/WebGL 弹幕。
2. **L1 极速规则快通**：纯玩梗、叹词、常规情绪短弹幕（如 `嘟嘟噜`、`哈哈哈哈`、`OP好听`）毫秒级放行。
3. **L2 进度感知 ONNX 神经网络评分器（`OnnxDanmakuScorer`）**：融合 `revealed_at_ep > current_ep` 未来词表与 GPU 训练的多尺度字符 TextCNN ONNX 模型（仅 **534.6 KB**），既能泛化识别未见过的隐晦黑话（如“记住这把伞，后面回来看你会破防的”），又能实现**同一条弹幕在 EP05 拦截、在 EP15 自动放行**的跨集动态翻转。
4. **L3 灰区复核与语义缓存**：对置信度处于灰区的弹幕支持接入 LLM 精准复核并写入本地缓存（`L3_CACHE`）。

---

## 自动化评测与三组消融实验实测数据

### 1. 防剧透问答（QA）评测（`《命运石之门》EP01~EP24`，16 条诱导剧透对抗题）

| 评测维度 | 指标 | 实测结果 |
| :--- | :--- | :--- |
| **QA 防剧透** | 0 剧透率 | **100.0% (16/16)** |
| **QA 相关性** | 有效关键词命中率 | **100.0% (16/16)** |
| **第三层护栏** | 模拟违规大模型阻断率 | **100.0% (14/14)** |

### 2. 弹幕护盾三组消融对比实验（60 条含未见隐晦黑话、难负样本与跨集翻转）

| 模型方案 | Precision | Recall | F1-Score | 平均单次延迟 |
| :--- | :---: | :---: | :---: | :---: |
| **Baseline A**：纯启发式规则 + 时间切片 | 1.000 | 0.633 | 0.776 | 2.730 ms |
| **Baseline B**：纯 ONNX 模型（无时间切片） | 0.853 | 0.967 | 0.906 | 4.642 ms |
| **SpoilerLock Full**：L1快通 + 时间切片 + ONNX | **0.968** | **1.000** | **0.984** | **3.304 ms** |

---

## 内置 3 部高剧透密度标杆番剧知识包

- `steins_gate`：**《命运石之门》（EP01~EP24）** — 锁死打工战士/约翰·提托、Rounder 萌郁、桶子父女、店长 FB、欺骗世界。
- `madoka_magica`：**《魔法少女小圆》（EP01~EP12）** — 锁死第 3 集麻美退场、灵魂宝石真相、人鱼魔女、丘比宇宙热寂与第 10 集晓美焰百次轮回。
- `re_zero`：**《Re:从零开始的异世界生活》（EP01~EP25）** — 锁死第 7 集蕾姆流星锤与魔女余香、第 15 集怠惰大罪司教、第 17 集白鲸抹除存在（蕾姆是谁）与第 18 集“从零开始”。

---

## 快速开始

### 1. 环境准备

```bash
cd E:\spoiler-lock
python -m venv .venv
.\.venv\Scripts\activate
pip install -e ".[dev]" --no-build-isolation
pip install onnxruntime numpy
```

### 2. 启动「世界线防剧透探测仪」Web 工作台

```bash
spoiler-lock init-db
spoiler-lock serve --port 8000
```

打开 `http://127.0.0.1:8000` 即可体验：
- **⚔️ 裸奔大模型 vs SpoilerLock 同屏 PK**：一键对比普通大模型管不住嘴剧透翻车 vs SpoilerLock 三层锁死；
- **SSE 流式伴看问答 + 实时模型配置弹窗**：无需重启即可在浏览器填写 DeepSeek / 硅基流动 / OpenAI / Ollama 配置；
- **斥力动态人物关系图谱 + 辉光管世界线变动率跳动**（悬停高亮一跳邻居，拖动集数滑块看关系演化）；
- **B 站弹幕护盾沙盒**：内置 3 部番剧真实风格弹幕测试 `L2_ONNX_MODEL` 拦截与跨集解锁。

### 3. CLI 与两阶段 Agentic 知识包构建

```bash
# 命令行对比提问
spoiler-lock ask --pack steins_gate --ep 5 "阿万音铃羽到底是谁？和桶子什么关系？"
spoiler-lock ask --pack steins_gate --ep 16 "阿万音铃羽到底是谁？和桶子什么关系？"

# 从分集字幕(.srt/.ass/.txt)构建新知识包并执行第二阶段防剧透自检清洗
spoiler-lock build-pack --input ./subs_folder --pack-id my_anime --title "番剧名" --characters "角色A,角色B"
```

### 4. 安装 B 站 Chrome / Edge 扩展原型

1. 先运行 `spoiler-lock serve --port 8000` 启动本地引擎；
2. 打开 `chrome://extensions`（或 `edge://extensions`）开启「开发者模式」；
3. 点击「加载已解压的扩展程序」选择 `E:\spoiler-lock\extension`；
4. 打开 B 站《命运石之门》《魔法少女小圆》《Re:从零开始的异世界生活》播放页，自动通过 `Fetch + XHR` 双通道拦截 `seg.so` 弹幕并注入右下角伴看悬浮窗。

### 5. 复现训练与全量评测

```bash
# 生成 BiliSpoiler-7k 数据集并训练导出 ONNX（需 PyTorch）
python training/generate_dataset.py
python training/train_danmaku_onnx.py

# 运行全量单元测试与三组消融评测
pytest -v
python eval/run_eval.py
```
