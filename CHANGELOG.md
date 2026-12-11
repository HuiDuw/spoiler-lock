# Changelog

本项目遵循 [Semantic Versioning](https://semver.org/) 语义化版本规范；`1.0.0` 正式版发布前均采用 `0.x.y` 预览迭代。

## [0.3.1] - 2026-12-11
- 修复 AI 静默降级、空包、混合无效引用与多文件证据错配。提供重试、断点缓存和逐集覆盖统计。
- 加强关系、标签、伏笔和导入校验，修订内置包，工作台支持按秒查看。

## [0.3.0] - 2026-12-10
### Added
- **秒级防剧透解锁（`position_ms` / `video_time_sec`）**：带字幕时间轴的知识包严格按 `(episode, position_ms)` 解锁，同集前段绝不泄露后段才登场的实体、关系、伏笔及弹幕；CLI 新增 `--at-sec` 参数。
- **AI 字幕编号溯源构建器（`PackBuilder`）**：切分完整分集字幕（保留片尾），强制大模型引用真实字幕编号 `cue_ids` 并由程序反查起止毫秒生成 `Evidence`，二阶段 `AntiSpoilerPackAuditor` 升级至毫秒级前向泄露检查。
- **扩展自定义知识包导入管理**：`extension/popup.html` 新增「+ 导入 JSON」与自定义包移除功能，打通离线 `standalone` 模式下的自定义番剧支持。
- **版本一致性门禁**：新增 `tests/test_version_consistency.py` 与 `CHANGELOG.md`，确保代码、扩展、`pyproject.toml` 与 README 版本号严格同步。

## [0.2.0] - 2026-12-10
### Added
- **零知识包通用防护**：未收录作品自动启用通用防剧透模式（支持严格/宽松超时降级策略），并将默认进度修改为“已看完集数”。
- **浏览器端性能与真机测试**：优化 TextCNN 卷积投影与 LRU 批缓存（500 条弹幕推理从 ~1.97s 降至 ~37ms），新增 Playwright Chromium MV3 端到端集成测试。

## [0.1.0] - 2026-12-10
### Added
- **三层纵深防剧透引擎**：时间切片 Hybrid RRF 混合检索 + 推理期实体匿名化盲化 + 生成后剧透审计护栏。
- **纯浏览器 INT8 端侧弹幕护盾**：133KB INT8 TextCNN 神经网络 + B 站 `seg.so` `Fetch/XHR` 双通道无损 Protobuf 拦截。
- **内置 3 部标杆知识包与工作台**：《命运石之门》《魔法少女小圆》《Re:从零开始的异世界生活》，支持同屏 Arena PK 与 SSE 流式问答。
