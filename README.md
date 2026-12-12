# SpoilerLock · 进度锁死型防剧透动漫伴看与 B 站弹幕防剧透引擎

[![SpoilerLock CI](https://github.com/HuiDuw/spoiler-lock/actions/workflows/ci.yml/badge.svg)](https://github.com/HuiDuw/spoiler-lock/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/License-MIT-amber.svg)
![Extension](https://img.shields.io/badge/Chrome%20Extension-v0.9.0-brightgreen)

在 B 站打开番剧或普通视频，扩展会在播放器读取弹幕前过滤可能的剧透。默认离线运行，无需配置 Python 或 API Key。

| 页面状态 | 防护范围 |
| --- | --- |
| 未收录的作品、无法匹配标题、主动选择通用模式 | 通用规则、离线语义检索和本地 TextCNN 检测明确预告、原作党暗示、死亡预警等。不猜测人物身份，不提供剧情问答。 |
| 匹配内置、Hub 安装或手动导入的作品 | 额外检查未来词条、别名和专属规则，按**已看完的集数**解锁问答。 |
| 已匹配作品，未识别集数 | 保持 0 集解锁，等待手动确认。识别到第 1 集并且有时间轴时，按本集秒数解锁。 |

**进度示例**　正在播放第 5 集时，自动解锁前 4 集。点击右下角护盾，可以在当前页面指定作品、修正已看完的集数或恢复自动识别。切集后重新识别。跳集、标题含混或不同剪辑版本可能需要手动校正。改动仅作用于后续弹幕请求，刷新可重新过滤已加载的分段。

**超时策略**　先处理整段的词表和语言规则，再对去重后的剩余文本分批推理。900 ms 内未完成时，严格模式默认隐藏未判定弹幕，宽松模式放行未判定部分。两种模式均保留已确认的拦截结果。浮窗按实际隐藏数量计数，不展示原文。无法解析的二进制响应会原样交还播放器并提示。

**使用边界**　通用模式只能判断表达方式，可能误判猜测或漏掉作品专属暗号。带时间轴的知识包按毫秒解锁。三部动画内置包暂时只有集级数据，不会推测未知时间。扩展覆盖 B 站播放页的 `seg.so` Fetch 和异步 ArrayBuffer XHR，不处理评论区、封面或视频画面。

<details>
<summary>展开旧版开发演示截图（含剧透）</summary>

![同屏对比演示](docs/assets/dashboard_preview.png)

</details>

---

## 核心技术架构（为什么普通大模型锁不住剧透？）

后端问答会限制检索范围、匿名化已知实体，并在回答显示前做审计。预训练模型仍可能产生不在词表内的剧透，建议谨慎使用。普通 QA 和 SSE 响应不提供审计前的原始输出和违规词条。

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
   │  降低预训练记忆引发联想的风险
   ▼
[第三层] 生成后剧透审计护栏 (SpoilerGuardrail)
   │  扫描未来集数高危词表 (ep > current_ep) + 跨集身份共现 + 泄露句式正则
   │  命中即刻拦截并自动切换为严格封闭的安全回退回答
   ▼
安全输出 (仅基于 EP01~EP05 已知事实)
```

### 多作品与上下文语义建模（v0.9.0）

在第 3 集看到“第八集队长退场”，通用模式会结合当前集号补拦这类预告。扩展默认开启「按当前集号复核」。手动指定进度、无法识别当前集、缺少弹幕时间或已有知识包时，扩展沿用原流程。

可选的「同时参考前 12 秒弹幕」能识别“下一集”接“他回来了”这类分开发送的预告。它只参考同一分段内严格早于当前弹幕的最多 16 条记录。相邻弹幕也可能在讨论不同的事，实测总体效果略降，默认关闭。

API 在同一请求中传入同一作品、同一集的弹幕，设置 `position_ms` 和每条的 `video_time_sec`。此时 `episode` 表示正在播放的集数，`0` 跳过集号比较。`use_history=true` 可启用前文，`use_context=false` 可关闭整个上下文层。`risk_mode=off` 同时关闭 v0.8 分类器和上下文复核。

三部作品共 325 条真实弹幕，按作品轮流留出验证。启用集号复核后，扩展平衡模式命中从 48/73 增至 56/73，误拦从 72/252 降至 69/252。默认保护优先多拦住 6 条，也多误拦 3 条。样本有意增加了难例，标签由 AI 给出，尚待人工复核。详见[来源、复现与局限](training/CONTEXT.md)和[分作品报告](eval/context_metrics.json)。

### 真实弹幕训练与语义复核（v0.8.0）

扩展弹窗的「通用模式 · 语义复核」提供三种选择。保存设置后对后续弹幕请求生效。本地 API 使用同名策略字段 `risk_mode`。有知识包时沿用原有时间锁，弹幕不会自动进入训练集。

| 选择 | API 值 | 使用场景 |
| --- | --- | --- |
| 保护优先（默认） | `protect` | 只补拦高风险表达，保留原有拦截，可能多拦一些正常讨论 |
| 平衡 | `balanced` | 允许复核放行部分模型判断，减少误拦，可能漏掉暗示 |
| 关闭新分类器 | `off` | 沿用 v0.7 的语义检索、规则和 TextCNN |

新分类器使用字符组合、概念和语气特征，量化权重为 32 KiB。使用 382 条 AI 标注的真实 MyGO 弹幕和 2,615 条去重后的模板样本训练。保留原有 TextCNN 权重。

在 126 条 MyGO 留出样例中，关闭新分类器和保护优先均拦住 19/26 条剧透，分别误拦了 43/100 和 45/100 条日常讨论。平衡模式误拦降到 16/100，同时只拦住 17/26 条剧透。另有 29 条跨作品人工标注用于对照。样本按线索筛选，缺少集数和时间轴，不能代表线上分布。

详见[数据来源、标注方法和训练说明](training/README.md)与[双端评测结果](eval/real_metrics.json)。仓库提供标注索引和重建脚本，第三方原文只保留在本地。

### 智能语义防剧透（v0.7.0）

扩展和 Python 默认启用，沿用本地 TextCNN，无需下载新模型或发送弹幕。可在 Studio 的「剧透模拟器」切换「启用离线语义识别」，用同一句话、同一进度对比判定。观众接口继续隐藏被拦内容和命中原因。

- **隐晦暗示和谐音**　将短语映射为概念，结合相距 16 字以内的先后顺序，用余弦相似度比较剧透和日常讨论示例。例如「读过原著的我只能沉默」会触发暗示，「原著党觉得配音选得好」可以放行。「下寄小白会亖」和符号隔开的未解锁词也能识别。仅覆盖词表收录的谐音及组合。
- **场景指代**　播放页按弹幕出现时刻查找本集最近 30 秒内已揭晓的最后一条场景。比如场景刚提到灯塔，弹幕「那封信就是从那里寄来的」可以补全尚未揭晓的事件。人物指代还要求场景和事件均只关联同一人。缺少时间轴、同时有多条场景或缺少多个触发组时不补全。弹幕之间不共享历史。
- **判定边界**　直接命中未解锁事件或未来词条仍优先。语义层使用 `L2_SEMANTIC` 标记，相似度达到 0.72 且领先安全示例至少 0.12 才按语义示例拦截，分值不是概率。短句的概念特征与安全示例完全一致且有足够区分度时可放行。证据不足的句子继续走原有流程，猜测、反问和陌生梗仍可能误判。

修改[概念词表和语义示例](src/spoiler_lock/danmaku/semantic.json)后运行 `python scripts/build_semantic.py` 同步浏览器数据。测试会检查同步状态。

### 无知识包 API

向本地服务的 `POST /api/danmaku/filter` 发送以下 JSON，即使知识包目录为空也可使用。

```json
{
  "items": [
    {"id": "1", "text": "这集作画好棒"},
    {"id": "2", "text": "原作党笑而不语"}
  ]
}
```

省略 `pack_id`、指定 `generic` 或传入未收录的 ID 都会返回 `pack_id: "generic"`。有知识包时传入作品 ID 和已看完的集数 `episode`。用 `decisions[].id` 对应原始条目，被拦截弹幕的正文和命中词已清空。剧情问答需要有效知识包。提供 position_ms 时，episode 表示正在播放的集数。开发者专用的 `/api/arena` 和 `/api/danmaku/samples` 会返回可能含剧透的明文。

## 自动化评测与消融实验

以下为仓库内固定样例的回归结果。QA 使用 Mock 模型和关键词检查，弹幕消融使用《命运石之门》样例。原有 TextCNN 的训练和验证集由模板生成，不能据此推断真实弹幕的误拦率。通用模式另有 [跨引擎回归样例](eval/generic_danmaku_cases.json) 和 [Chromium 扩展测试](tests/test_extension_live.py)。

### 1. 防剧透问答（QA）评测（`《命运石之门》EP01~EP24`，16 条诱导剧透对抗题）

| 评测维度 | 指标 | 实测结果 |
| :--- | :--- | :--- |
| **QA 防剧透** | 0 剧透率 | **100.0% (16/16)** |
| **QA 相关性** | 有效关键词命中率 | **100.0% (16/16)** |
| **第三层护栏** | 模拟违规大模型阻断率 | **100.0% (14/14)** |

### 2. 弹幕护盾三组消融对比实验（60 条含未见隐晦黑话、难负样本与跨集翻转）

| 模型方案 | Precision | Recall | F1-Score | 平均单次延迟 |
| :--- | :---: | :---: | :---: | :---: |
| **Baseline A**：纯启发式规则 + 时间切片 | 1.000 | 0.633 | 0.776 | 2.386 ms |
| **Baseline B**：纯 ONNX 模型（无时间切片） | 0.853 | 0.967 | 0.906 | 3.866 ms |
| **SpoilerLock Full**：时间切片 + 语义检索 + ONNX | **0.968** | **1.000** | **0.984** | **4.846 ms** |

### 3. 时间切片检索消融（21 条跨词口语化查询，规避标准人名）

| 检索策略 | Recall@3 | MRR@3 |
| :--- | :---: | :---: |
| **Sparse Only**（仅字面 BM25） | 0.952 | 0.857 |
| **Hybrid RRF**（BM25 + 语义向量融合） | **0.952** | **0.873** |

---

### SpoilerBench 双引擎回放

v0.7.0 固定回放共 164 条，Python 与扩展的拦截决定一致。新增的 [60 条手写样例](eval/semantic_cases.json) 用于开发和回归，不能据此估计真实播放页效果。保持 TextCNN 和旧规则不变，只切换语义层得到下列结果。

| 新增样例 | 关闭语义层 | 开启语义层 |
| --- | ---: | ---: |
| 拦截剧透或暗示（29 条） | 21 | 29 |
| 误拦日常讨论（26 条） | 12 | 2 |
| 误拦已揭晓内容（5 条） | 2 | 0 |

仍有两句地点相关讨论被误拦。原有 104 条中另有一条已解锁身份讨论被 TextCNN 误判为暗示。

    python eval/spoilerbench.py run eval/semantic_cases.json --no-semantic --strict
    python eval/spoilerbench.py run eval/semantic_cases.json --strict


默认固定样例与真实导入分组统计。报告给出严重剧透召回率、正常与已揭晓误拦率、各组错误行号和跨引擎分歧的全局行号。缺少相应标签时指标留空。严格模式仅对两端分歧报错。训练作品隔离检查可在 run 时追加 --train 同格式标注文件，跨季作品请统一 work 名。导入只提取弹幕文本和进度，保留原文的标注文件请放在已忽略的 eval/private 下。

    python eval/spoilerbench.py run --strict
    python eval/spoilerbench.py import EP02.xml eval/private/ep02.json --work 潮汐来信 --pack tide_letters --episode 2
    python eval/spoilerbench.py label eval/private/ep02.json
    python eval/spoilerbench.py run eval/private/ep02.json

支持 B 站 XML、每行一条的 TXT（按整集结束判断）、含 text 与可选 position_ms 的 JSON 数组。未收录作品省略 --pack。标注每条自动保存，按 q 暂停。请使用有权处理的数据。

浏览器基准在 PowerShell 设置 $env:SPOILER_BENCH=1 后运行 pytest -s tests/test_extension_live.py::test_mv3_player。计时包含本地夹具编码、Playwright、Chromium Fetch、扩展过滤和解码，使用重复的 500 / 2000 条样例，排除真实公网延迟。

播放页可点击「反馈误拦 / 反馈漏拦」，在扩展弹窗导出或清空最近 500 条反馈。仅记录点击时的进度、包 ID、模式和反馈类型，无法还原单条弹幕，不会自动上传。

## Knowledge Hub 知识包中心（v0.6.0）

加载新版扩展后，点扩展弹窗顶部的「知识包中心」。打开匹配的 B 站播放页时，护盾抽屉也会提示尚未安装的作品。目录只显示作品名、适配版本、集数、解锁粒度和校验信息。

![知识包中心](docs/assets/knowledge_hub.png)

1. **查找**　搜索作品名、别名或包 ID。首次提供 4 个内置包和 1 个可选包。可选包《葬送的芙莉莲》适配 [TV 第一季单集版](https://frieren-anime.jp/story/1st/) 第 1～28 集，按集解锁，附离线安装副本。该链接含官方分集简介，观看前慎点。
2. **安装**　选择「安装并启用」。已打开的播放页会自动识别新包。已载入的弹幕需要刷新才能重新过滤。合并剪辑、总集篇和后续季可能需要手动确认，无法匹配时使用通用保护。
3. **更新**　点「检查更新」后再按作品选择更新。安装失败会保留旧包。可移除 Hub 副本，内置包可恢复随扩展提供的版本。已安装内容保存在当前浏览器，不跟随账号同步。
4. **优先级**　同 ID 手动导入优先，其次是更新的 Hub 版本和内置包。扩展内安装或手动导入的包使用浏览器离线引擎，即使默认设置为本地 Python 模式也不需要上传剧情。要在 Python 工作台使用，请单独将相应 JSON 放入 data/packs 后重启服务。

**网络与信任范围**　扩展声明 raw.githubusercontent.com 访问权限。浏览目录、搜索、作品识别和离线副本安装均不联网。手动检查更新和下载时仅从固定仓库 HuiDuw/spoiler-lock 的 main 分支获取 JSON，拒绝重定向。检查更新请求不含播放页标题、进度或搜索词。在线安装请求的文件路径含包 ID。目录依赖 GitHub HTTPS 和仓库维护权限，SHA-256 校验用于确认文件与目录一致，未提供独立的发布者数字签名。自动审计无法保证语义完全准确。

## 内置知识包

| ID | 作品 | 覆盖范围 |
| --- | --- | --- |
| `steins_gate` | 命运石之门 | 第 1～24 集 |
| `madoka_magica` | 魔法少女小圆 | 第 1～12 集 |
| `re_zero` | Re:从零开始的异世界生活 | 第 1～25 集 |
| `tide_letters` | 潮汐来信（原创秒级示例） | 第 1～2 集，附原字幕 |

## 快速开始

### 方式 A：普通观众 1 分钟安装浏览器扩展（免 Python · 离线即用）

1. 使用仓库的 `extension/` 目录，或从 [GitHub Releases](https://github.com/HuiDuw/spoiler-lock/releases/latest) 下载扩展 ZIP 并解压。也可以运行 `python scripts/build_extension_zip.py` 本地打包。
2. 打开 `chrome://extensions` 或 `edge://extensions`，开启开发者模式，点击「加载已解压的扩展程序」，选择含有 `manifest.json` 的目录。
3. 刷新 B 站播放页，在右下角查看当前模式。扩展弹窗支持切换严格/宽松策略、强制通用模式、连接本地 Python 服务，或直接点击 **「+ 导入 JSON」** 加载由 SpoilerPack Studio 或 `build-pack` 生成的自定义番剧知识包。

### 秒级防剧透与 AI 字幕溯源构建（v0.3.1）

- **播放秒级精准解锁**：带字幕时间轴的知识包会严格按照 `(episode, position_ms)` 解锁——预加载弹幕按各自计划出现的 `video_time_sec` 判定，未标时间的本集内容仅在看完整集后解锁；CLI 支持 `spoiler-lock ask --pack <id> --ep 2 --at-sec 45 "..."`。
- **AI 字幕编号溯源构建**：`spoiler-lock build-pack --input ./subs --pack-id my_anime --title "番剧名" --llm` 会切分完整对白（包含片尾）并强制要求模型引用真实字幕编号 `cue_ids`，由程序反查 `start_ms / end_ms` 写入 `Evidence`（杜绝编造时间戳），再经二阶段毫秒级防剧透审计清洗。

工作台勾选「按本集秒数解锁」后，图谱、问答和沙盒均使用选定时间。弹幕有计划出现时间时以该时间为准。切集时秒数归零。

**构建失败与续跑**　字幕按 UTF-8 读取，文件名需含 EP01、S01E02 等集号。同集的多个文件各自保留编号，每条事实引用一个原文件。TXT 仅在整集看完后解锁。
AI 模式需要在服务器配置 OpenAI 兼容地址、模型及密钥（本机服务可免密钥）。字幕会发送到该地址。空结果或任意无效引用都会导致整个片段重试，默认重试一次。可用 --retries 2 调整，--checkpoint .pytest_cache/pack-cache 可复用已验证的片段，缓存含剧情请勿公开。只有显式传入 --allow-fallback 才允许整包降级。命令行显示实际模式及逐集引用覆盖。引用校验无法证明摘要完全符合原文，发布前需人工核对。

### 方式 B：开发者启动完整后台与「世界线防剧透探测仪」Web 工作台

```bash
git clone https://github.com/HuiDuw/spoiler-lock.git
cd spoiler-lock
python -m venv .venv
# Windows (PowerShell): .\.venv\Scripts\activate
# macOS / Linux:       source .venv/bin/activate
pip install -e ".[dev]"
pip install onnxruntime numpy
# 运行浏览器集成测试时安装 Chromium
python -m playwright install chromium --no-shell

spoiler-lock init-db
spoiler-lock serve --port 8000
```

打开 `http://127.0.0.1:8000` 即可体验：
- **开发者演示**会展示未过滤的模型回答，确认可接受剧透后再进入。
- **SSE 流式伴看问答 + 实时模型配置弹窗**：直接在浏览器填写 DeepSeek / 硅基流动 / OpenAI / Ollama 配置；
- **斥力动态人物关系图谱 + 辉光管世界线变动率跳动**（悬停高亮一跳邻居，拖动集数滑块看关系演化）。

---

## SpoilerPack Studio（v0.5.0）

按上方方式 B 启动本地服务，打开 [SpoilerPack Studio](http://127.0.0.1:8000/studio)。点击「载入双集示例」和「开始构建」，可离线体验完整流程。

**试一次时间翻转**　载入示例并用本地规则构建。打开「剧透模拟器」，选中第 2 集的「信件 + 灯塔」。在 16.799 秒和 16.800 秒，判定会分别显示拦截和放行。演示事件来自人工标注，普通离线构建只生成场景、角色和词表。

![Studio 事件模拟器](docs/assets/studio_simulator.png)

1. **导入字幕**　拖入 UTF-8 编码的 SRT、ASS、SSA 或 TXT 文件。文件名包含集号，每次最多 200 个文件、1000 万字符。填写作品名称、唯一包 ID，可选填角色名。
2. **选择提取方式**　本地规则按场景拼接原文。AI 提取会将字幕发送到本地服务配置的 OpenAI 兼容接口，可能产生费用。在项目 `.env` 设置 `SPOILER_LOCK_API_BASE`、`SPOILER_LOCK_MODEL`、`SPOILER_LOCK_API_KEY` 后重启服务。Studio 不读取伴看台浏览器中保存的密钥。仅在勾选允许降级后才会改用本地规则。
3. **对照证据**　按集切换或点击时间线，核对文件名、字幕编号和毫秒范围。修改摘要、标签、关联角色及解锁秒数。重新提取仅使用这条事实引用的字幕，会替换该条摘要和标签。修改会撤销该条审核。
4. **分次审核**　点「保存本地草稿」会将原字幕、知识包和审核进度保存在当前浏览器的 IndexedDB 中。同一站点按知识包 ID 分别保存草稿，可在导入页选择、继续或删除。未保存的修改在刷新后丢失。
5. **导出与导入**　全部确认后导出 JSON。服务器会重新核对字幕引用、解锁顺序和已知未来词条。扩展弹窗选择「+ 导入 JSON」，选中导出的文件。要在本地伴看台使用，可将 JSON 放入 `data/packs` 后重启服务。

审核页用于制作知识包，可能直接展示后续剧情。词条检查无法判断模型是否曲解了原文。涉及剧透的编辑和模拟仅供制作者使用。请只在可信本地环境运行服务，避免公开暴露带模型密钥的接口。

### 事件规则与审核

旧包省略 schema_version 可继续使用。新包使用 schema_version 2，events 中每个事件的 groups 为多组共同触发词。每组内任意同义词命中即可，组与组之间要求全部命中。仅支持字面量，纯英文数字词有边界约束。事件在揭晓时刻停止拦截，其他高危词或模型仍可能独立命中。秒级事件必须有字幕证据。示例见 [潮汐来信](data/packs/tide_letters.json) 和 [原字幕](data/examples/tide_letters/)。

- 在「角色与规则」中编辑人物、别名、阶段档案、关系、事件、词表和伏笔。事件编辑时每行一组，选择证据后可推迟解锁。应用更改会重新校验并撤销事实确认。
- 在「剧透模拟器」输入弹幕，选择集数并调整秒数，查看本地 Python 引擎的判定与原因。模拟只读取当前草稿，不写入伴看数据库。
- 「质量报告」汇总审核进度、字幕覆盖率、带时间轴的事实、事件数量及相对已保存草稿的变更条数。导出仍需逐条审核。
- AI 构建在后台分段执行，传递已知角色和别名，按名称和唯一别名匹配角色。显示请求次数、缓存命中数以及供应商返回的总 token 数。别名冲突和模型产生的触发词需要人工确认。
- 刷新同一标签页可恢复任务，失败后可复用已完成的片段。在单个服务进程内最多保留 8 个任务、并发执行 2 个。完成或失败 30 分钟后任务过期，服务重启会丢失任务。长时间离线续跑请用命令行 --checkpoint。草稿另存于浏览器。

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
# Node.js 端侧批量推理 P50 / P95，重复样例和追加编号两组，各 20 次冷缓存，不含浏览器通信
node eval/bench_extension.js
python scripts/validate_packs.py
python scripts/build_extension_zip.py
```
