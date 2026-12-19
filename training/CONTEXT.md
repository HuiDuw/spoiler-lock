# v0.9.0 多作品弹幕与上下文模型卡

## 用法

通用模式默认启用集号复核。在第 3 集看到“第八集队长退场”，模型可以用“第八集”与当前集的先后关系补拦。到了第 8 集，同一句话不再因指向未来集而被补拦。同集内是否已经演到该情节仍需知识包提供揭晓时间。

扩展弹窗中的「同时参考前 12 秒弹幕」为实验选项，默认关闭。例如“下一集”后面紧跟“他回来了”，模型可以把两条合起来判断。邻近的观众可能在讨论不同话题，目前开启该项会降低整体效果。

向 `POST /api/danmaku/filter` 提交同一作品、同一集的一个批次。例如可用下面的请求观察实验模式。观众接口会清空被拦截的正文和命中词。

```json
{
  "pack_id": "generic",
  "episode": 3,
  "position_ms": 0,
  "risk_mode": "protect",
  "use_context": true,
  "use_history": true,
  "items": [
    {"id": "a", "text": "他回来了", "video_time_sec": 11},
    {"id": "b", "text": "下一集", "video_time_sec": 12},
    {"id": "c", "text": "他回来了", "video_time_sec": 15}
  ]
}
```

- `position_ms` 非空表示使用时间轴，`episode` 表示当前集，`0` 跳过集号比较。每条弹幕用自己的 `video_time_sec` 确定时间，缺失时跳过新层。扩展只在自动识别出播放集号且未手动覆盖进度时启用。知识包保持原有时间锁。
- `use_context` 默认开启，设为 `false` 可回到 v0.8 的复核流程。`use_history` 默认关闭，依赖 `use_context`。`risk_mode=off` 会同时停用 v0.8 和 v0.9 分类器。
- 实验模式只取同一 6 分钟分段内前 12 秒，包含窗口左端，排除同毫秒和未来记录。按时间排序取最近的 16 条，边界恰好切分同时发送的一组时整组舍弃。重复文本不作为自身前文。扩展在分批送入后台之前做一次判断，跨请求不保留历史。
- 规则和原语义检索优先。上下文层对规范化后 4 至 95 个字符的目标判定，证据不足时交给原链路。`protect` 只补拦，`balanced` 还允许放行低风险内容。新层的判定阶段为 `L2_CONTEXT`。置信度由模型分数换算，未经概率校准。

## 数据与标注

| 来源 | 覆盖分集 | 正常 s | 暗示 h | 明示 c | 排除 x | 可用 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [红楼梦](https://github.com/mzjj-coder/The-Story-of-the-Stone) | 31 | 78 | 11 | 29 | 11 | 118 |
| [凡人修仙传](https://github.com/WK-Zhang886/fanren-data-analysis) | 14 | 82 | 12 | 9 | 17 | 103 |
| [绝望写手](https://github.com/vosmokesaji/newsub-hacks-bili-danmaku-archive) | 10 | 92 | 9 | 3 | 13 | 104 |
| 合计 | 55 | 252 | 32 | 41 | 41 | 325 |

[下载器](timed_data.py)固定上游提交和路径。[索引](../data/datasets/timed_annotations.json)记录各文件 SHA-256、从 0 开始的记录序号、标签串与选中记录校验和。XML 按集号顺序拼接。第三方语料的使用与再分发须遵守上游条款，仅在有权使用时下载。仓库不附带这些弹幕原文。脚本只提取分集、时间和正文，过滤部分疑似联系方式，无法保证正文中没有个人信息。请勿公开本地数据目录。

- 《红楼梦》从前 32 集取样，将每集重新起算的“发布时间”按秒处理，未核实逐帧精度。《凡人修仙传》按篇章标题隔离，篇章内集号无法直接跨篇比较，故用 `episode=0`。《绝望写手》采用上游对齐时间，部分为估算。
- 候选按集数引用、未来时间词、伏笔、结果和普通讨论分组，按文本哈希抽样，并补充 9 条明确提及集号的样本。规范化去重并排除已有训练及回归集中的相同目标。相近改写仍可能存在。
- AI 标注 366 条。日常反应、提问和开放猜测归为正常，暗示后续走向归为暗示，直接预告未来事件或结果归为明示。含义不清或缺乏判断依据的 41 条排除。训练把暗示与明示合并。未经独立人工复核，未逐条对照视频确认剧情。
- 候选刻意富集高风险表达，集号题材集中在《红楼梦》。开发中查看过结果并据此选择特征与默认设置。这里衡量开发集内的跨作品迁移，不能据此推断真实播放页误拦率或未见作品效果。

## 训练与对照

用 NumPy 拟合带正则的二分类逻辑回归，训练 500 步，权重按 64 倍量化为整数。特征包括相对集号、事件、猜测、反应、相邻文本重合和后续短句。每次训练加入 52 条成对构造的样本，分别改变当前集和前文。它们不计入评测。发行权重使用全部 325 条真实目标训练，原有 TextCNN 和 v0.8 分类器保持不变。

三折评测每次留出一整部作品，用另两部重新训练新层。每条目标只计分一次，合并三折混淆矩阵计算 F1。通过 Python ONNX 和扩展 INT8 完整过滤链路回放。下表为扩展结果，单元格依次为 **命中 / 误拦 / F1**，共 73 条风险、252 条正常。

| 方案 | 保护优先 | 平衡 |
| --- | --- | --- |
| 关闭新层 `off`，保留 v0.8 | 52 / 126 / 0.4143 | 48 / 72 / 0.4974 |
| 只用文本特征重新训练 `text` | 53 / 127 / 0.4190 | 49 / 68 / 0.5158 |
| 当前文本与集号 `episode`，默认 | 58 / 129 / 0.4462 | 56 / 69 / 0.5657 |
| 再加前 12 秒 `context`，实验 | 56 / 130 / 0.4324 | 54 / 70 / 0.5482 |

最后两行使用同一折的同一套权重，只切换推理时是否读取前文。平衡模式从 v0.8 到集号复核新增的 8 次命中，7 次来自《红楼梦》，1 次来自《凡人修仙传》，《绝望写手》不变。保护优先保留了所有原先的拦截，也保留了原有的误拦。

[完整统计](../eval/context_metrics.json)含每部作品和两端的结果。Python 在集号复核下保护优先 F1 为 0.4385，平衡模式为 0.5556。新层判定在两端一致。完整链路仍有 2 条《绝望写手》分歧，在关闭新层时也存在，涉及 ONNX 与 INT8 在分类边界附近的差异。

## 复现和本地复核

在仓库根目录使用 Python 3.11+ 和 Node.js 20+。下载步骤会读取固定版本的 CSV 和 XML，在内存中校验并生成 `eval/private/context/timed.json`。训练和评测不需要再次下载。

```bash
python -m pip install -e ".[dev]" onnxruntime
python training/timed_data.py --download
python training/train_context.py
python scripts/build_semantic.py --check
python eval/context_report.py
```

训练脚本打印单层结果，评测脚本检查重新训练的权重、逐条比对两端新层判定、检查保护优先是否撤销原有拦截，并生成完整链路报告。新权重和报告均写入 `eval/private/context/`，不会覆盖发行文件。通用 SpoilerBench 支持 `--no-context` 和 `--with-history`，按来源、作品、包和集隔离。

人工复核时只显示作品、分集、时间、前文和目标。输入 `s/h/c/x` 后逐条保存，`q` 可退出续标。数据校验和变化时拒绝沿用旧进度。全部完成后再训练和评测，至少保留两部作品。

```bash
python training/review_context.py
python training/train_context.py --reviewed
python eval/context_report.py --reviewed
```

人工复核结果、权重和报告分别保存为 `reviewed.json`、`reviewed_model.json` 和 `reviewed_metrics.json`。CI 只运行离线测试，不下载第三方弹幕。

### 两人独立复核与分歧裁决

由两位复核者在同一份 `timed.json` 上分别选择 `a` 和 `b`。两个文件只含数据摘要和选择序列。独立复核时请勿打开另一人的进度文件。用 `--limit` 分批处理，`u` 可撤销上一条。对无法确定信息是否已公开的条目选 `x`，不依据模型结果猜测。

```bash
python training/review_context.py --reviewer a --limit 25
python training/review_context.py --reviewer b --limit 25
python training/review_context.py --reviewer status
python training/review_context.py --reviewer resolve
python eval/precision_report.py --adjudicated
```

重复各自的命令到两轮全部完成。`status` 报告四类标签的一致率、Cohen's κ 和待裁决数量。`resolve` 只显示分歧样本，隐藏双方选择。数据或任一轮选择变化后旧裁决不可复用。`--adjudicated` 从进度文件重新合并，排除 `x`，按整部留出重训上下文模型并做双端回放。`adjudicated.json`、`adjudicated_metrics.json` 与全部进度均保留在 `eval/private/`，不会改写公共模型。工具无法验证操作者身份，发布结果时需另行说明复核者与样本来源。
