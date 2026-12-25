# 版本管理规范

## 版本号格式

```
X.Y.Z
│ │ └── 修订号 (Patch): Bug 修复，+1
│ └──── 次版本号 (Minor): 新增需求/功能发布，+1
└────── 主版本号 (Major): 架构升级/里程碑版本
```

## 版本号规则

| 变更类型 | 版本号变化 | 示例 |
|---|---|---|
| 修复 Bug | Z + 1 | 1.0.0 → 1.0.1 → 1.0.2 |
| 新增功能/需求 | Y + 1, Z 归零 | 1.0.2 → 1.1.0 |
| 架构升级 (AI 引入等) | X + 1, Y.Z 归零 | 1.x.x → 2.0.0 |

## 版本演进（实际）

```
V1.0.0  初始发布（规则引擎版）                  — 2026-08-13
V1.1.0  新增: PTY 交互式 nvsipl 执行            — 2026-08-17
V1.2.0  新增: 跳板机模式 + 配置持久化            — 2026-08-23
V2.0.0  新增: Web UI 前端 + 文件推送             — 2026-08-28
V2.1.0  新增: 摄像头旋转配置                     — 2026-08-30
V2.2.0  新增: 多拍照命名 + 持久化 Shell          — 2026-08-31
──── Phase 2: AI 辅助判定版 ────
  AI Service 框架 + Provider 抽象
  AI 结果判定（三种模式）
  AI 失败分析（根因/证据/建议）
  AI 报告生成
  中智网关适配
V3.0.0  架构升级: 多会话隔离                     — 2026-09-01
V3.1.0  新增: 故障测试交错执行                   — 2026-09-02
V3.2.0  改进: 前端 UI 重构（Jira 风格）          — 2026-09-01
V3.3.0  新增: 执行历史 + 报告管理                — 2026-09-02
──── Phase 3: 全智能版 ────
V3.4.0  修复: 跳板机 SSH sshpass 回退 + 轮询修复 — 2026-09-05
V3.5.0  新增: AI 步骤智能识别 + 自动解析开关     — 2026-09-07
V3.9.0  新增: 代码分析导航整合 + 函数时序图工程化 — 2026-10-09
V4.0.0  里程碑: ASPICE 全链路 + 配置方案化 + 用例生成全自动化 — 2026-12-23
```

## 分支策略

### 当前模型（v4.0.0 起）

| 分支 | 角色 | 说明 |
|---|---|---|
| `master` | 发布主线 | 当前代码基线，所有功能最终合并到这里并打 tag |
| 功能分支（如 `feat/xxx`、`fix/xxx`） | 开发分支 | 从 `master` 切出，开发/自测完成后合并回 `master` |
| `phase2-dev` ~ `phase5-dev`、`mdev`、`ut-dev`、`feature/*`、`测试用例生成` 等 | 历史分支 | 阶段性开发分支，已完成或归档，仅作历史参照，不再作为活跃开发分支 |

### 分支间同步规则

- 新功能 / 修复一律从最新的 `master` 切功能分支开发
- 功能分支完成后 `--no-ff` 合并回 `master`，并在合并提交或 PR 中说明改动
- 合并后删除功能分支；历史 `phase*-dev` 不再接收新提交
- 发布前更新 `VERSION` 与 `CHANGELOG.md`，再打 tag

## Git 操作规范

### Commit 前缀

| 前缀 | 用途 | 版本影响 |
|---|---|---|
| `fix:` | Bug 修复 | patch +1 |
| `feat:` | 新功能/需求 | minor +1 |
| `perf:` | 性能优化 | patch +1 |
| `docs:` | 文档更新 | 不影响版本 |
| `refactor:` | 重构（不影响功能） | 不影响版本 |
| `style:` | 代码格式 | 不影响版本 |
| `chore:` | 构建/配置/依赖 | 不影响版本 |

### 日常工作流

```bash
# 从 master 切功能分支
git checkout master
git pull
git checkout -b feat/xxx

# 开发并提交
git add -A
git commit -m "fix: 修复XXX问题"

# 回到 master 合并
git checkout master
git merge --no-ff feat/xxx
git branch -d feat/xxx
```

### 版本发布工作流

```bash
# 1. 合并功能分支
git checkout master
git merge --no-ff feat/xxx -m "feat: 新增XXX功能"

# 2. 更新 VERSION 与 CHANGELOG.md
#    VERSION 写入新版本号；CHANGELOG.md 顶部补版本条目

# 3. 发布提交与 tag
git commit -am "chore(release): v4.0.1"
git tag -a v4.0.1 -m "v4.0.1 - 修复XXX"
git push origin master --tags
```

### 推送到 GitHub

```bash
# 推送主分支
git push origin master

# 推送所有 tag
git push origin --tags

# 按需推送功能分支（协作时）
git push origin feat/xxx
```

### 查看版本历史

```bash
git log --oneline --graph --decorate
git tag -l                    # 列出所有版本标签
git show v4.0.0               # 查看某版本详情
git diff v3.1.0..v4.0.0       # 对比两个版本差异
```
