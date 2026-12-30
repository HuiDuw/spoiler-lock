# 贡献新番剧时间切片知识包指南（Contributing SpoilerPacks）

欢迎为 **SpoilerLock** 补全现有作品或贡献新的番剧知识包。

运行 `spoiler-lock list-packs --gaps` 查看缺少剧情事实的作品和集号，也可以加 `--json` 获取闭区间列表 `missing_fact_ranges`。每集至少有一条 `facts` 即计入。优先补有证据的关键事件，避免为提高数字添加空泛内容。补全后请检查揭晓前一刻、揭晓时刻及后续集数的问答和弹幕表现。

运行 `spoiler-lock review-packs --json` 获取[按字段定位的复核清单](docs/PACK_REVIEW.md)。`scripts/build_hub.py` 会同步生成内置包、目录和覆盖率。作品简介仅填写版本、范围和集序。

---

## 一、核心原则：严格按「观众首次得知真相集数」标注

1. **禁止版权原文**：只存结构化剧情摘要、角色阶段档案、关系边与伏笔，**禁止粘贴完整字幕原文**。
2. **`revealed_at_ep` 唯一标准**：以动画正片里**观众首次被告知该事实的集数**为准（回忆杀/倒叙中揭晓的早期事件，必须标在回忆播出的那一集！）。
3. **别名也要带时间锁**：例如某角色在第 14 集才揭晓代号或真实身份，该别名必须标为 `"revealed_at_ep": 14`，绝不可在 `ep < 14` 提前暴露。

---

## 二、3 步快速贡献流程

### 第 1 步：用 CLI 从本地字幕或剧情文本自动生成初稿

```bash
spoiler-lock build-pack \
  --input ./your_subs_dir \
  --pack-id summer_time_render \
  --title "夏日重现" \
  --characters "网代慎平,小舟潮,菱形窗"
```

该命令会自动完成两阶段构建：
1. 按文件名自动提取集数并整理角色首次登场集数；
2. 自动运行 `AntiSpoilerPackAuditor` 扫描早期集数摘要中是否误混入未来词条并脱敏。

### 第 2 步：人工精校关键反转与 `spoiler_lexicon`

打开生成的 `data/packs/<pack_id>.json`，补充：
- 最易被弹幕剧透的高危词条（`spoiler_lexicon`）；
- 随集数演化的关系边（`valid_from_ep` / `valid_to_ep`）；
- 关键伏笔的 `planted_ep` 与 `resolved_ep`。

本版从未确认、只应过滤的词，在 Studio 的「词条」中勾选「本版未揭晓」。手写 JSON 时使用 `category: "outside_edition"`，`revealed_at_ep` 固定为 `total_episodes + 1`，`revealed_at_ms` 与 `entity_id` 省略或填 `null`。这个数字仅用于存储，不对应实际集号。不要重复登记为已登场角色、别名或普通词条，也不要放入面向观众的简介、标题和档案。普通词条仍须在本版集数以内。参见[分集资料复核](docs/PACK_REVIEW.md)。

### 第 3 步　通过 Knowledge Hub 提交可选包

将审核后的文件放入 hub/packs/<pack_id>.json，文件名须与包 ID 一致。如果 CLI 在 data/packs 生成了同一包，请将新文件移动到 hub/packs。data/packs 仅用于扩展默认启用的内置包。

1. 在 hub/catalog.json 的 packs 增加相同 ID 的条目。version 使用三段数字，例如 1.0.0。edition 标明季度和剪辑版本。可选 aliases 仅填写包内已有、不会泄露剧情的搜索别名。不要写剧情摘要、账号或推广链接。
2. 每次改动目录都递增 revision。包文件内容变化同时递增对应 version。文件统一使用 UTF-8 和 LF。维护者应核对作品来源、揭晓时刻、歧义别名和剧透触发条件，确认有权分发后再合并。
3. 运行下列命令。首个可选包 frieren_s1 兼作离线样本，脚本会同步其副本。其余可选包只在用户主动下载安装时获取。

    python scripts/build_hub.py
    python scripts/build_hub.py --check
    python scripts/validate_packs.py
    spoiler-lock audit hub/packs/<pack_id>.json
    spoiler-lock list-packs --gaps
    pytest -q

提交源数据、`hub/catalog.json`、生成的 `extension/assets/registry.json`、`extension/assets/pack_coverage.json` 和有变动的离线样本。覆盖集数按包的 SHA-256 摘要索引，请随目录一起生成。提交 PR 时注明集序依据、时间轴版本和测试结果，剧透内容折叠标记。CI 会运行 Python 与扩展校验器，并与父提交比较版本。合并到 main 后，用户点击「检查更新」即可发现条目，GitHub 缓存可能短暂延迟。修订已发布的错误包时递增版本并重新发布，旧版本不会覆盖已安装的新包。

若专门维护内置包，先同步 extension/assets/packs_bundle.json，再执行上方检查。变更浏览器默认离线包还需要更新扩展发行文件。

---

## 三、复核评测

修改体验页、随附示例、离线模型或共用的追番、排期、弹幕和回顾脚本后，执行 `python scripts/build_tour.py` 重新生成 `docs/spoiler-lock-demo.html`。用 `python scripts/build_tour.py --check` 校验生成结果。`tests/test_tour.py` 在断网浏览器里对照单文件和扩展内的操作结果。

生成完整报告前先运行 `python scripts/build_extension_zip.py`，再运行 `spoiler-lock benchmark --write-doc docs/BENCHMARKS.md`。`--fast` 仅查看已有数据，跳过评测和测速。模拟问答、固定题库回放、历史真实样本应分开解释。`python eval/spoilerbench.py run --strict` 校验双端一致性，另请查看 `totals` 中的误拦和漏拦，并用 `python_error_stages` 定位问题。不要把私有纠错原文加入公共仓库。

构建先检查临时 ZIP，通过后才替换上一次产物。可用 `python scripts/check_extension.py dist/spoiler-lock-extension.zip` 单独复核，检查不会解压或执行脚本。新增页面、动态数据文件、注入范围或权限时，需同步核对 `scripts/check_extension.py`、相关测试和隐私说明。脚本只检查约定的静态引用、文件和权限，动态行为仍需通过浏览器测试。即使打包会排除 `spoilerlock-*` 个人导出，也请把备份和试用数据放在项目之外。

## 四、版本管理与发版节奏

- **日常演进直推 `main`**：日常功能补强、性能优化、边界加固与测试扩展直接合入 `main` 分支，确保通过 CI 全量门禁即可，**不在每次小改动时递增版本号或打 tag**。
- **里程碑聚合发版**：仅在累积一组完整、可独立交付的阶段成果后，统一同步更新 `pyproject.toml`、`src/spoiler_lock/__init__.py`、`extension/manifest.json`、`extension/popup.html`、`README.md` 5 处版本锚点，刷新 `docs/BENCHMARKS.md` 与 `CHANGELOG.md`，并打单个 SemVer `vX.Y.Z` tag 触发带扩展 ZIP 产物的 GitHub Release。
