误拦复核与本地纠错训练见 [v0.10.0 模型卡](PRECISION.md)。

新版的多作品数据、上下文模型与人工复核流程见 [v0.9.0 模型卡](CONTEXT.md)。

# v0.8.0 真实弹幕数据与模型卡

新分类器在通用模式下复核短文本。带有知识包的弹幕继续使用时间锁、事件、语义检索和原有模型。没有上传训练或自动采集播放页弹幕的功能。

## 数据从哪里来

[wybxc/mygo-danmaku](https://huggingface.co/datasets/wybxc/mygo-danmaku/tree/873d023060f46a6c835c66e2d6dac72e6c807020/data) 提供两个只有文本列的 Parquet 文件。上游共 109,198 行，没有集数、时间轴或剧透标注，不能还原观众看到了哪一幕。这里只评估表达本身是否有预告风险。

[标注索引](../data/datasets/real_annotations.json) 固定了文件内从 0 开始的行号、对应标签串以及选中行的整体校验和。上游页面未列出明确的再分发许可，仓库和扩展均不打包这些原文。仅在有权使用相应语料时下载。原始文件、还原文本和试验权重位于 Git 忽略的 `eval/private/real/`。请勿将该目录推送或打包公开。

| 分区 | 上游分区 | 候选 | 日常 s | 暗示 h | 明示 c | 排除 x | 可用 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| train | train | 440 | 265 | 90 | 27 | 58 | 382 |
| dev | test | 120 | 88 | 15 | 3 | 14 | 106 |
| held | test | 140 | 100 | 20 | 6 | 14 | 126 |

- 按上游顺序抽取含时间词、重看、伏笔等线索的候选，以及不含这些线索的普通候选。train 先取 200 + 100 条，又补充 140 条未来走向相关候选。dev 取 80 + 40 条，held 取 70 + 70 条。样本有意增加了难例，不代表真实比例。
- 过滤疑似联系方式、链接、过长和过短文本。用 NFKC、小写、去标点和空白后的键去重，防止同一句进入多个分区。没有彻底消除近义改写或相似梗。训练和同作品验证仍共享角色和用语。
- 由 AI 逐条标注，未经独立人工复核。s 表示当前反应、日常或开放式猜测，h 表示暗示后续变化或提醒关注伏笔，c 表示直接预告结果或未来事件。缺少上下文、含义不清或不适合使用的条目标为 x 并排除。训练合并 h 和 c。
- dev 用于比较方案和调整特征。held 在权重与阈值冻结后抽取，用来观察同作品泛化，结果也影响了默认模式的选择。另用 [meetchen/jev-danmaku-filter 的人工标注](https://github.com/meetchen/jev-danmaku-filter/blob/7ac0e31861d8f65ebb90902f5dfc0d829ab1bc20/scripts/verify-labeled.mjs) 做跨作品对照。29 条中 12 条标为剧透、17 条正常。该组未进入模型训练，开发中查看过回放结果，不宜视作盲测。下载器仅解析数据，不执行远端脚本。

## 复现

在仓库根目录使用 Python 3.11+、Node.js 20+。首条命令安装开发和训练依赖，DuckDB 只用于读 Parquet。运行时不需要 DuckDB。

```bash
python -m pip install -e ".[dev,training]" onnxruntime
python training/real_data.py --download
python training/train_risk.py
python scripts/build_semantic.py --check
python eval/real_report.py
```

`--download` 只拉取缺失文件，校验固定版本的 SHA-256。之后运行 `python training/real_data.py` 可以离线重建，注意会重新生成四个分区的 JSON。训练默认将结果写入本地试验目录。报告脚本要求试验权重与仓库权重逐字节一致，分别回放三个策略并验证两端判定，输出 `eval/private/real/report.json`。可与[已提交的统计](../eval/real_metrics.json)比较。CI 只校验索引、模型和扩展同步、训练与推理测试，不联网获取原文。

```bash
# 仅用真实数据做消融，单独保存试验结果
python training/train_risk.py --real-only --output eval/private/real/real_only.json
# 用自己已经标注的 SpoilerBench 文件训练，保留现有发行模型
python training/train_risk.py --train eval/private/my_train.json --dev eval/private/my_dev.json --output eval/private/trial.json
# 分别查看某个分区的错误行号
python eval/spoilerbench.py run eval/private/real/held.json --risk-mode balanced --strict
```

自行训练时，建议按作品隔离开发和测试集。仅接受 safe、hint、critical、blocked。不应将仅在特定进度安全的 revealed 当作通用安全样本。发布新权重前先检查数据使用范围和回归指标，再更新 `src/spoiler_lock/danmaku/risk_model.json`，执行 `python scripts/build_semantic.py` 同步浏览器资产，重新生成统计并跑测试。

## 模型与判定

采用二分类逻辑回归。将字符 1 至 3 元组、概念及其顺序、时态和语气特征映射到 32,768 个哈希桶，特征值分别为 1、3、4。使用 NumPy 全批次梯度下降和 L2 正则，固定 220 步。以 382 条真实训练样本为主，真实风险样本权重为 1.6，另混入去重和排除评测文本后的 2,615 条模板样本，其总权重为真实训练条数的 35%。训练集中的近似表达仍可能重复。

真实样本单独训练在 dev 上的独立分类 F1 为 0.6512，混合训练为 0.6809。这里按零分界测试分类器本身。线上使用量化整数分数和双阈值，叠加旧规则、TextCNN、否定词和上下文保护，完整系统的指标见下表。

- 权重按 32 倍缩放，四舍五入后存为 32 KiB 有符号 INT8。模型只存参数和统计，哈希特征可能碰撞，不保证训练数据无法被推断。
- protect 仅允许在分数至少 32 时补拦。balanced 还允许在分数至多 −14、有额外安全证据且没有明显风险指针时放行模型误判。off 沿用旧流程。超过 96 个字符时复核层不介入，分数和 confidence 未做概率校准。
- 模型无法验证剧情真假、推断具体揭晓时间，可能把普通提醒当成伏笔，也可能漏掉没有显式未来用词的剧透。

| 分区 | 模式 | 命中剧透 | 误拦正常 | F1 |
| --- | --- | ---: | ---: | ---: |
| MyGO dev | off | 13/18 | 47/88 | 0.3333 |
| MyGO dev | protect | 15/18 | 47/88 | 0.3750 |
| MyGO dev | balanced | 15/18 | 21/88 | 0.5556 |
| MyGO held | off | 19/26 | 43/100 | 0.4318 |
| MyGO held | protect | 19/26 | 45/100 | 0.4222 |
| MyGO held | balanced | 17/26 | 16/100 | 0.5763 |
| 白色巨塔 | off | 6/12 | 4/17 | 0.5455 |
| 白色巨塔 | protect | 7/12 | 4/17 | 0.6087 |
| 白色巨塔 | balanced | 7/12 | 1/17 | 0.7000 |

MyGO 留出集的 6 条明示剧透三种策略全部命中，开发集 3 条明示只命中 1 条。跨作品样本没有细分类别。样本量和作品覆盖都有限，不应据此承诺线上识别率。
