# 贡献新番剧时间切片知识包指南（Contributing SpoilerPacks）

欢迎为 **SpoilerLock** 贡献新的番剧时间切片防剧透知识包！只需几分钟即可让所有 B 站与二次元观众零剧透追番。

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

### 第 3 步　通过 Knowledge Hub 提交可选包

将审核后的文件放入 hub/packs/<pack_id>.json，文件名须与包 ID 一致。如果 CLI 在 data/packs 生成了同一包，请将新文件移动到 hub/packs。data/packs 仅用于扩展默认启用的内置包。

1. 在 hub/catalog.json 的 packs 增加相同 ID 的条目。version 使用三段数字，例如 1.0.0。edition 标明季度和剪辑版本。可选 aliases 仅填写包内已有、不会泄露剧情的搜索别名。不要写剧情摘要、账号或推广链接。
2. 每次改动目录都递增 revision。包文件内容变化同时递增对应 version。文件统一使用 UTF-8 和 LF。维护者应核对作品来源、揭晓时刻、歧义别名和剧透触发条件，确认有权分发后再合并。
3. 运行下列命令。首个可选包 frieren_s1 兼作离线样本，脚本会同步其副本。其余可选包只在用户主动下载安装时获取。

    python scripts/build_hub.py
    python scripts/build_hub.py --check
    python scripts/validate_packs.py
    spoiler-lock audit hub/packs/<pack_id>.json
    spoiler-lock list-packs
    pytest -q

提交源数据、hub/catalog.json、生成的 extension/assets/registry.json 和有变动的离线样本。提交 PR 时注明集序依据、时间轴版本和测试结果，剧透内容折叠标记。CI 会运行 Python 与扩展校验器，并与父提交比较版本。合并到 main 后，用户点击「检查更新」即可发现条目，GitHub 缓存可能短暂延迟。修订已发布的错误包时递增版本并重新发布，旧版本不会覆盖已安装的新包。

若专门维护内置包，先同步 extension/assets/packs_bundle.json，再执行上方检查。变更浏览器默认离线包还需要更新扩展发行文件。

---

## 四、版本管理与发版节奏

- **日常演进直推 `main`**：日常功能补强、性能优化、边界加固与测试扩展直接合入 `main` 分支，确保通过 CI 全量门禁即可，**不在每次小改动时递增版本号或打 tag**。
- **里程碑聚合发版**：仅在累积一组完整、可独立交付的阶段成果后，统一同步更新 `pyproject.toml`、`src/spoiler_lock/__init__.py`、`extension/manifest.json`、`extension/popup.html`、`README.md` 5 处版本锚点，刷新 `docs/BENCHMARKS.md` 与 `CHANGELOG.md`，并打单个 SemVer `vX.Y.Z` tag 触发带扩展 ZIP 产物的 GitHub Release。
