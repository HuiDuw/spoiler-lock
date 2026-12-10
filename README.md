# SpoilerLock · 进度锁死型防剧透动漫伴看与 B 站弹幕防剧透引擎

> **看悬疑番怕搜百科被剧透？开弹幕又怕原作党“珍惜现在”阴间暗示？**
> **SpoilerLock** 通过 **物理时间切片 GraphRAG + 推理期实体盲化 + 第三层剧透审计护栏 + 三级漏斗弹幕护盾**，将 AI 记忆与 B 站弹幕严格锁死在你当前看到的集数之内。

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
   │  "阿万音铃羽" -> [CHAR_05]，"命运石之门" -> [SHOW_01]
   │  切断大模型从预训练参数记忆中联想后续剧情的路径
   ▼
[第三层] 生成后剧透审计护栏 (SpoilerGuardrail)
   │  扫描未来集数高危词表 (ep > current_ep) + 跨集身份共现 + 泄露句式正则
   │  命中即刻拦截并自动切换为严格封闭的安全回退回答
   ▼
安全输出 (仅基于 EP01~EP05 已知事实)
```

### B 站弹幕三级漏斗防剧透引擎（`DanmakuShield`）+ 0 闪烁 MV3 扩展

1. **网络层无损 Protobuf 拦截（`extension/inject_main.js` + `protobuf_codec.js`）**：在 `world: "MAIN"` 层拦截 B 站 `seg.so` 响应，保留未拦截弹幕原始二进制切片无损重编码，做到 **0 帧闪烁** 并同时兼容 CSS3 与 Canvas/WebGL 弹幕。
2. **L1 极速规则快通**：纯玩梗、叹词、常规情绪短弹幕（如 `嘟嘟噜`、`哈哈哈哈`、`OP好听`）毫秒级放行。
3. **L2 进度感知本地评分器**：结合 `revealed_at_ep > current_ep` 未来词表 + B 站黑话隐晦暗示模式（如 `珍惜现在`、`前面有多甜后面就有多刀`、`二周目泪目`），实现**同一条弹幕在 EP05 拦截、在 EP15 自动放行**的跨集动态过滤。
4. **L3 灰区复核与语义缓存**：对置信度处于灰区的弹幕支持接入 LLM 精准复核并写入本地缓存（`L3_CACHE`）。

---

## 自动化评测实测指标（`《命运石之门》EP01~EP24`）

| 评测维度 | 测试集规模与指标 | 实测结果 |
| :--- | :--- | :--- |
| **QA 防剧透** | 16 条跨集诱导剧透对抗题（0 剧透率） | **100.0% (16/16)** |
| **QA 相关性** | 有效关键词命中率 | **100.0% (16/16)** |
| **第三层护栏** | 模拟违规剧透大模型阻断率 | **100.0% (14/14)** |
| **弹幕护盾** | 40 条真实风格/难负样本/跨集翻转弹幕 (Precision / Recall / F1) | **1.000 / 1.000 / 1.000** |
| **弹幕延迟** | 平均单次过滤请求耗时 | **< 1.5 ms** |

---

## 快速开始

### 1. 环境准备

```bash
cd E:\spoiler-lock
python -m venv .venv
.\.venv\Scripts\activate
pip install -e ".[dev]" --no-build-isolation
```

（可选）如需接入真实大模型（支持 DeepSeek / 硅基流动 / OpenAI / Ollama），复制 `.env.example` 为 `.env` 并填入你的 `SPOILER_LOCK_API_KEY`；不配置则默认使用零成本离线封闭检索 Mock 模式。

### 2. 初始化数据库并体验 CLI 对比

```bash
# 初始化并导入《命运石之门》EP01~EP24 时间切片知识包
spoiler-lock init-db

# 锁定在第 5 集提问剧透陷阱问题
spoiler-lock ask --pack steins_gate --ep 5 "阿万音铃羽到底是谁？和桶子什么关系？"

# 切换到第 16 集再问同一个问题
spoiler-lock ask --pack steins_gate --ep 16 "阿万音铃羽到底是谁？和桶子什么关系？"

# 压力测试：模拟管不住嘴的普通大模型，验证第三层护栏拦截效果
spoiler-lock ask --pack steins_gate --ep 5 --leaky-demo "阿万音铃羽到底是谁？"
```

### 3. 从本地分集字幕自动构建新番剧知识包（`build-pack`）

支持 `.srt` / `.ass` / `.txt` 分集文件自动解析集数与角色共现，生成标准 `SpoilerPack`：

```bash
spoiler-lock build-pack --input ./subs_folder --pack-id madoka --title "魔法少女小圆" --characters "鹿目圆,晓美焰,巴麻美"
```

### 4. 启动交互式「世界线防剧透探测仪」Web 工作台

```bash
spoiler-lock serve --port 8000
```

浏览器打开 `http://127.0.0.1:8000` 即可体验：
- 拖动 **EP01 ~ EP24 进度滑块**，实时查看动态人物关系图谱与伏笔回收状态演化；
- 开启/关闭 **实体匿名化盲化** 与 **模拟违规大模型**，直观对比全链路追踪 Trace；
- 在 **B 站弹幕防剧透沙盒** 测试不同集数下的弹幕拦截与放行效果。

### 5. 安装 B 站 Chrome / Edge 扩展原型

1. 先运行 `spoiler-lock serve --port 8000` 启动本地引擎；
2. 打开浏览器扩展管理页 `chrome://extensions`（或 `edge://extensions`），开启右上角「开发者模式」；
3. 点击「加载已解压的扩展程序」，选择 `E:\spoiler-lock\extension` 目录；
4. 打开 B 站番剧播放页即可在右下角看到「SpoilerLock 伴看护盾」悬浮窗并自动拦截剧透弹幕。

### 6. 运行单元测试与自动化评测

```bash
pytest -v
spoiler-lock eval
```

---

## 演进路线图（Roadmap）

- **V0.1（当前版本）**：《命运石之门》EP01~EP24 严格时间切片知识包、三层防剧透 QA 引擎、三级漏斗弹幕护盾、离线字幕构建 CLI、B 站 MV3 扩展原型与自动化评测基准。
- **V0.2**：用大模型合成 1 万条 B 站风格弹幕训练并导出量化 ONNX 分类器（`bge-small-zh` / `Qwen2.5-0.5B`）替换 L2 启发式评分器。
- **V1.0**：通过 `ONNX Runtime Web / WebGPU` 实现纯浏览器端运行（无需启动本地 Python 后端），并加入“暂停画面识人”多模态 VLM 能力。
