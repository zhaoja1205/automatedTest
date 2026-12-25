# 历史文档归档

本目录保存已完成使命、已被取代或仅作一次性记录的历史文档。归档文档**只保留原文供追溯，不再维护，内容可能与当前代码不一致**。

当前有效文档见 [docs/](../)。

| 文件 | 原日期 | 归档日期 | 归档原因 | 当前替代 |
|---|---|---|---|---|
| [AI_UPGRADE_PLAN.md](AI_UPGRADE_PLAN.md) | 2026-09-07 | 2026-12-25 | 状态与文件清单已过期（文中 `claude.py`、`cache.py` 等文件已不存在；AI 判定已改为始终走 AI） | [README.md](../../README.md)「AI 配置」、[ARCHITECTURE.md](../ARCHITECTURE.md)、[VERSION_ROADMAP.md](../VERSION_ROADMAP.md) |
| [CHANGELOG_PARALLEL_NVSIPL.md](CHANGELOG_PARALLEL_NVSIPL.md) | 2026-08-14 | 2026-12-25 | nvsipl_camera 并行交互执行的一次性调试记录 | [CHANGELOG.md](../../CHANGELOG.md) |
| [phase2-plan.html](phase2-plan.html) | 2026-09-02 | 2026-12-25 | Phase 2 计划，已全部完成 | [VERSION_ROADMAP.md](../VERSION_ROADMAP.md) |
| [PATENT_ANALYSIS.md](PATENT_ANALYSIS.md) | 2026-08-18 | 2026-12-25 | 基于早期版本的一次性专利方向分析报告 | — |
| [swe3-push-d-plan.md](swe3-push-d-plan.md) | 2026-11-17 | 2026-12-25 | 推送 D 方案文档；其中「后端真实实现」已完成（commit `7f2828d`） | [ARCHITECTURE.md](../ARCHITECTURE.md)、[README.md](../../README.md)「SWE.3 详细设计」 |
| [user-guide.html](user-guide.html) | 2026-12-22 | 2026-12-25 | 旧版静态使用说明；「生成测试用例」等章节仍描述已下线的 A1–A5 问答 / 覆盖矩阵向导 | [测试执行管理系统_使用说明.docx](../测试执行管理系统_使用说明.docx)（由 `scripts/gen_user_manual.py` 生成） |

## 归档约定

- 活跃文档过时或完成使命后，用 `git mv` 移入本目录，并在上表登记原因与替代文档
- 归档文档不删除、不修改正文；如需继续使用，按当前代码重写一份放回 `docs/`
