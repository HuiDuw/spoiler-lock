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

### 第 3 步：运行自动化防剧透审计与同步浏览器离线包

```bash
# 1. 运行 Schema 与 0 前向泄露校验门禁
python scripts/validate_packs.py

# 2. 同步更新浏览器独立版扩展内置知识包
python training/export_browser_bundle.py

# 3. 运行全量单元测试
pytest -v
```

确认全部通过后提交 PR，GitHub Actions CI 将自动执行防剧透门禁校验。
