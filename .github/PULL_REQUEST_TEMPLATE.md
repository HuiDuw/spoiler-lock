## 变更说明
请简要描述本次 PR 的改动内容：

- [ ] 新增 / 完善番剧 `SpoilerPack`（`data/packs/*.json`）
- [ ] 引擎 / 检索 / 端侧模型 / 扩展功能优化
- [ ] 文档 / 测试补充

## 自检清单（提交前请确认）
- [ ] 已运行 `python scripts/validate_packs.py` 确认 **0 前向剧透泄露**
- [ ] 若改动 `data/packs/*.json`，已运行 `python training/export_browser_bundle.py` 同步更新离线扩展包
- [ ] 已运行 `pytest -v` 与 `python eval/run_eval.py` 全部通过
