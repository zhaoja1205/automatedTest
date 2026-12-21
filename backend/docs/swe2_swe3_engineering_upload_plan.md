# 工程代码上传（SWE.2 软件架构 / SWE.3 详细设计共享）状态感知问题与优化方案

## 文档信息

| 项目 | 内容 |
|---|---|
| 文档名称 | 工程代码上传（SWE.2 / SWE.3 共享）状态感知优化方案 |
| 适用工程 | `test_runner_web` |
| 创建日期 | 2026-12-18 |
| 状态 | 待评审 → 交开发实施 |
| 相关代码 | `backend/app/api/aspice_routes.py`、`backend/app/core/engineering_store.py`、`frontend/src/components/aspice/Swe2Step.tsx`、`Swe3Step.tsx`、`swe3/EngineeringScanner.tsx`、`swe3/EngineeringUploadPanel.tsx`、`useAspiceStore.ts`、`ProjectWorkspacePage.tsx` |

---

## 1. 问题现象

1. 工程代码（源码树）在 **SWE.2 软件架构** 与 **SWE.3 详细设计** 两个阶段各有一个上传入口，设计上共用同一棵 `engineering_src/`。
2. 在 **SWE.2 上传成功后**，切到 **SWE.3**：
   - 「详细设计」里的工程代码上传区看不到已上传的状态/内容，仍显示空的上传入口；
   - 下方的依赖区块（**模块代码路径配置**、**关注函数选择**、**函数状态清单**、**共通定义/模块扫描**）一律显示「请先上传工程代码」，感知不到已有工程。
3. 在 SWE.3 里看到的只有 collapse 标题上的一个 Tag（`已上传 N 文件 / 未上传`），而点开后的内容是「重新选目录/重新传 zip」的向导，没有任何“当前工程”的摘要——即使后端有数据也像是空的。

---

## 2. 现状实现梳理

### 2.1 数据落盘结构

```
runtime/creator_projects/<project_id>/
├── project.json                       # aspice.swe3.push_d.engineering  = meta 的一份拷贝
└── swe3/
    ├── engineering_src/               # 真正的工程源码树（唯一实物）
    ├── engineering_meta.json          # 上传后生成的 meta（唯一事实源）
    └── scan_cache/<cid>.json          # 每模块扫描缓存（按 component_id）
```

`project.json` 中与工程代码相关的字段（都在 `aspice.swe3.push_d` 下）：

| 字段 | 含义 | 来源 |
|---|---|---|
| `engineering` | 上传元信息（zip_name / total_files / include_root / code_roots…） | 上传/直传接口写入，也可由 `_heal_engineering` 从 `engineering_meta.json` 恢复 |
| `module_code_sources` | 各模块代码路径 glob 配置 | 路径配置接口 |
| `scan_indices` | 已扫描模块的轻量索引（`stats`、`scanned_at`） | 扫描接口；**只存在 project.json，没有磁盘自愈源** |
| `focus_functions` | 关注函数勾选 | 关注函数接口；只存在 project.json |
| `has_camera_security` | Camera Security 开关 | 设置接口 |

### 2.2 写入路径

- 上传 zip：`POST /aspice/projects/{id}/swe3/engineering/upload` → `engineering_store.receive_upload` → 写 `push_d["engineering"]` → `save_project`
- 目录直传：`tree/start`（**立刻清空** `push_d.engineering=None`、`scan_indices=[]` 并落盘）→ `tree/chunk` → `tree/finish`（写 `engineering_meta.json` + `push_d.engineering`）→ 失败时 `tree/abort`（清盘）
- 清空：`DELETE /aspice/projects/{id}/swe3/engineering`
- 整包保存：`PUT /aspice/projects/{id}`（`save_aspice_project`）→ 对 `swe3` 做**浅合并**：`aspice["swe3"] = {**old_swe3, **update["swe3"]}`
- SWE.3 保存：`PUT /aspice/projects/{id}/swe3`（`save_swe3`）→ 逐 key 覆盖，若请求体带 `push_d` 则**整块替换 `push_d`**
- 读时自愈：只有 `GET /aspice/projects/{id}` 以及 `scan-modules`、`preview-match` 三个入口会调 `_heal_engineering`，且**只补 `engineering` 一个字段**

### 2.3 前端状态流

```
EngineeringUploadPanel / EngineeringScanner
   └─ 上传/直传 finish 成功 → useAspiceStore.setSwe3Engineering(meta)
                                 └─ aspice.swe3.push_d.engineering = meta（仅当前标签页内存）

ProjectWorkspacePage 加载 aspice：
   if (store.projectId === projectId && store.aspice) return   // 有缓存就跳过，不重新拉
   ...
   swe3: { ...base.swe3, ...(aspiceRes.data.swe3 || {}) }      // push_d 整体来自后端快照
```

### 2.4 展示与门控

| 位置 | 文件:行 | 判定条件 |
|---|---|---|
| SWE.2 工程代码 Collapse 标题 | `Swe2Step.tsx:278-299` | **无任何上传状态 Tag**，默认折叠 |
| SWE.3 工程代码 Collapse 标题 | `Swe3Step.tsx:259-266` | `push_d?.engineering ? 已上传 : 未上传` |
| SWE.3 Collapse 内容 | `Swe3Step.tsx:271-280` | 只有 `EngineeringScanner` + 折叠的 zip 退路，**不显示当前工程摘要** |
| SWE.3 模块代码路径配置 | `Swe3Step.tsx:295` | `push_d?.engineering ? 编辑器 : 请先上传工程代码 zip` |
| SWE.3 关注函数选择 | `Swe3Step.tsx:312` | `(push_d?.scan_indices ?? []).length > 0` |
| SWE.3 函数状态清单 | `Swe3Step.tsx:333` | `(push_d?.scan_indices ?? []).length > 0` |
| 共通定义扫描 | `Swe3Step.tsx:423` | `engineeringFiles={push_d?.engineering?.total_files ?? 0}` |
| 模块设计编辑器 源码表 | `ModuleDesignEditor.tsx:477-499` | `push_d?.scan_indices` 里对应 `component_id` |

---

## 3. 根因分析

### R1（主因）同一个共享资源有两套 UI、两套状态，SWE.3 只认内存里的 `push_d` 快照

- `Swe2Step`、`Swe3Step` 各自渲染一份 `EngineeringScanner` + `EngineeringUploadPanel`（`Swe2Step.tsx:297`、`Swe3Step.tsx:277`）。
- 上传成功的回调只更新**当前标签页内存**里的 `useAspiceStore`（`EngineeringScanner.tsx:238`、`EngineeringUploadPanel.tsx:30`、`useAspiceStore.ts:338-346`），不广播、不通知另一阶段/另一标签页。
- 两个阶段互相切换时 `ProjectWorkspacePage.tsx:178-181` 的判断 `if (cur.projectId === projectId && cur.aspice) return` 会**跳过重新拉取**——只要 store 里的快照是旧的，切过去永远是旧的。
- 另一个标签页打开 SWE.3、或者上传前后发生了一次重新加载，内存快照就是「未上传」。当前没有任何在进入阶段/窗口重新聚焦时拉取工程状态的动作。

### R2 整包保存会覆盖掉 `push_d`，把「已上传」打回「未上传」

- `ProjectWorkspacePage.tsx:281-303` 的保存、SWE.2/SWE.3 导出前的 `saveAspiceProject(projectId, store.aspice)`、`AspiceWizardPage` 保存，都是把**整个 `store.aspice`（含 `swe3.push_d`）** PUT 到 `/aspice/projects/{id}`。
- 后端 `save_aspice_project`（`aspice_routes.py:161-180`）对 `swe3` 做**浅合并**：`aspice["swe3"] = {**old_swe3, **update["swe3"]}`。只要客户端提交的 `swe3.push_d` 是上传之前的旧快照，后端就把 `push_d` 整块换成旧的——`engineering`、`scan_indices`、`focus_functions`、`module_code_sources` 一起丢。
- `PUT /swe3`（`save_swe3`，`aspice_routes.py:266-284`）同理：请求里带 `push_d` 时整块覆盖 `swe3["push_d"]`，前端任何一次误传都会清掉共享状态。
- 自愈只在 `GET /aspice/projects/{id}`（`aspice_routes.py:137-158`）做，而且 `_heal_engineering`（`:1539-1553`）**只恢复 `engineering` 一个字段**；`scan_indices` / `focus_functions` 没有磁盘备份，丢了就无法恢复 → 与用户说的「下面的一些功能也是感知不到」完全吻合。

### R3 目录直传是“先清后传”，非原子；中途失败/取消会清空共享工程

- `tree/start`（`aspice_routes.py:1872-1886`）一上来就 `engineering_store.tree_start(project_id)` 删掉旧 `engineering_src/`，并且把 `push_d["engineering"]=None`、`scan_indices=[]` 写回 `project.json`。
- 如果后续某个 chunk 失败、浏览器被关、或用户点了取消，`tree/abort` 只会把目录清掉——**原来已上传的工程（SWE.2 可见）就此丢失**，SWE.3 自然显示未上传。这里也没有“上传中”状态可供界面区分。

### R4 SWE.3 的「上传位置」本身不展示当前工程状态

- `Swe3Step.tsx:271-280` 的 Collapse 内容只有 `EngineeringScanner` 的上传向导（永远从“选目录/选文件”开始）和一个默认折叠的 zip 退路；即使 `push_d.engineering` 是好的，**点开看到也是一个空向导**，无法看到 zip_name / 文件数 / include 根 / 代码根 / 上传时间 / 覆盖模块数。
- 仅靠标题上的 Tag 表达状态，而 SWE.2 侧甚至连这个 Tag 都没有（`Swe2Step.tsx:278-287`），两处体验不一致。

### R5 状态字段归属含糊，下游门控依赖「派生缓存」而非「事实源」

- `engineering` 语义上是项目级共享资产，却挂在 `aspice.swe3.push_d` 下面，SWE.2 也要读写它 —— 名字叫 `swe3` 让路径配置、保存流程都按“SWE.3 的字段”对待（比如 `saveSwe3` 的入参允许带 `push_d`）。
- 「路径配置」「关注函数」「函数状态清单」「共通定义」全部用 `push_d.engineering` / `push_d.scan_indices` 的**快照布尔值**做门控；快照一旦过期就是整片不可用，且不给“刷新/修复”入口。

---

## 4. 目标设计

### 4.1 单一事实源

- **事实源 = 磁盘**：`engineering_src/` 目录是否存在且有文件 + `engineering_meta.json`。
- `project.json` 里的 `push_d.engineering` 降级为**缓存引用**：后端任何返回 `swe3` / `push_d` 的读接口都先用 `_heal_engineering` 对齐；任何写接口都不允许客户端把 `engineering` 写回空（清空只能走 `DELETE .../engineering` 专用接口）。
- 新增一个轻量状态接口，前端不再靠整包 aspice 去猜：

```
GET /api/aspice/projects/{project_id}/engineering/state
→ {
    "uploaded": true,
    "meta": { zip_name, uploaded_at, include_root, code_roots, total_files, sdk_files, custom_files, file_tree_sample },
    "downstream": {
      "module_code_sources": 3,      # 已配置路径的模块数
      "scan_indices": 2,             # 已扫描模块数
      "focus_functions": 5           # 已选关注函数数
    },
    "scan_ready": true,
    "needs_repair": false            # 磁盘与 project.json 不一致时为 true
  }
```

### 4.2 单一前端组件 & 单一状态槽

- 新建 `frontend/src/components/aspice/swe3/EngineeringSourcePanel.tsx`（或 `components/aspice/EngineeringSourcePanel.tsx`，从 swe3 目录提到公共层），SWE.2、SWE.3 都只渲染这一个组件，**不再各写一套**。
- 组件内容：
  1. 顶部状态条：`已上传 · 445 文件 · include: include · 代码根: src · 2026-12-18 10:00`；未上传时显示上传引导。
  2. 已上传时：展示 meta 摘要（可折叠文件抽样）+「追加 zip / 重新上传 / 清空工程」。
  3. 下方「下游状态」一行：`路径配置 3/9 · 已扫描 2/9 · 关注函数 5`，每个数字是可点的锚点（跳到对应 Collapse）。
  4. 上传向导（目录直传 / zip 退路）默认折叠在「重新上传」里，**不再是空状态的首屏**。
- 状态槽统一：在 `useAspiceStore` 增加顶层 `engineeringState`（或把 `engineering` 提升到 `aspice.engineering`，保留 `swe3.push_d.engineering` 作兼容别名），所有读取方用同一个 selector；`setSwe3Engineering` 同时更新两处。

### 4.3 同步与刷新

| 时机 | 动作 |
|---|---|
| 进入 SWE.2 / SWE.3 阶段（`ProjectWorkspacePage` stage 变化） | 调 `GET .../engineering/state`，如有差异只回填 `push_d.engineering`、`scan_indices` 计数等工程相关字段，**不整体重载 aspice**（避免丢未保存编辑） |
| 上传 / 清空 / 直传 finish 成功 | `setSwe3Engineering` + 广播 `BroadcastChannel('engineering:<projectId>')` / `localStorage` 事件，同源其它标签页收到后重新拉 `engineering/state` |
| 窗口重新获得焦点（`visibilitychange`） | 若当前是 swe2/swe3 阶段，重新拉一次 `engineering/state` |
| 后端任意写接口 | 返回体统一附带最新 `engineering` 摘要（或至少返回 `needs_repair`），前端据此直接回填 |

### 4.4 上传原子化

- `tree/start` **不动**现有 `engineering_src/` 与 `push_d`，只准备临时目录 `engineering_src.uploading/`（或 `swe3/engineering_staging/`）。
- `tree/chunk` 写临时目录；`tree/finish` 时先校验非空，再原子替换（旧目录挪 `engineering_src.old/` → 临时目录改名 `engineering_src/` → 删旧目录），随后写 meta 与 `push_d.engineering`，并清 `scan_indices`（保留 `module_code_sources` 的 glob 规则，`scan_hit_count` 归零）。
- `tree/abort` 只删临时目录；旧工程与 `push_d` 保持不变。
- 上传接口返回 `upload_state: "idle" | "uploading"`（可选：metas 里加 `uploading: true`）让 SWE.2/SWE.3 在任何标签页都能显示「上传中…」而不是误判未上传。

### 4.5 保存安全

- `save_aspice_project`（`PUT /aspice/projects/{id}`）：对 `swe3` 的合并**跳过 `push_d`**（或对 `push_d` 做逐字段深合并，且 `engineering` 只允许由专用接口修改）；保存前先 `_heal_engineering`。
- `save_swe3`（`PUT /swe3`）：忽略请求里的 `push_d`（或仅允许白名单字段如 `has_camera_security`），`push_d` 的写入口只保留专用接口。
- 前端 `saveAspiceProject` 调用处统一剔除 `swe3.push_d`，从源头杜绝旧快照回写。
- `_heal_engineering` 扩大调用面：所有会返回/使用 `push_d` 的接口（`config-db/candidates` 已有 `engineering_ready` 可统一走它）；`_heal_engineering` 恢复 `engineering` 后，若 `scan_cache/` 有内容，同时按缓存重建 `scan_indices` 轻量索引（补上目前无法自愈的缺口）。

---

## 5. 改造任务清单

### P0：修「架构传了、详设看不到」（必须）

| # | 任务 | 涉及文件 | 验收 |
|---|---|---|---|
| 0-1 | 新增 `GET /aspice/projects/{id}/engineering/state`（以磁盘为准，返回 meta + 下游计数 + `needs_repair`）；现有返回 swe3 的接口在返回前统一 `_heal_engineering` | `backend/app/api/aspice_routes.py`、`backend/app/core/engineering_store.py` | curl：在 SWE.2 上传后，不带 store 直接调该接口 → `uploaded:true`、`total_files>0` |
| 0-2 | 保存防覆盖：`save_aspice_project` 合并 `swe3` 时保留服务端 `push_d`（不接受客户端 `push_d.engineering` 空值回写）；`save_swe3` 忽略 `push_d`；前端 `saveAspiceProject` 调用前删掉 `swe3.push_d` | `aspice_routes.py`、`ProjectWorkspacePage.tsx`、`Swe2Step.tsx`、`Swe3Step.tsx`、`AspiceWizardPage.tsx`、`api/aspiceApi.ts` | 构造旧快照 PUT：上传工程后，用不含 `push_d` 的 aspice 调 PUT，再 GET → `push_d.engineering` 仍存在 |
| 0-3 | 进入 swe2/swe3 阶段时拉一次 `engineering/state` 回填 store（不重载整份 aspice） | `ProjectWorkspacePage.tsx`、`useAspiceStore.ts` | 标签页 A 在 SWE.2 上传 → 标签页 B 停在 SWE.3 并切换焦点/切阶段 → SWE.3 显示已上传 |
| 0-4 | 新建公共 `EngineeringSourcePanel`，SWE.2 / SWE.3 共用：已上传时首屏显示 meta 摘要 + 下游状态计数，上传向导收进「重新上传」；SWE.2 Collapse 标题补「已上传 N 文件 / 未上传」Tag | 新增 `components/aspice/EngineeringSourcePanel.tsx`；改 `Swe2Step.tsx:278-299`、`Swe3Step.tsx:257-306` | 在 SWE.2 上传后切 SWE.3：上传位置显示工程摘要与文件数，不再是空向导；「模块代码路径配置 / 关注函数 / 函数状态清单」不再提示“请先上传” |
| 0-5 | 目录直传原子化：`tree/start` 不清旧工程；写临时目录；`tree/finish` 替换并写 meta；`tree/abort` 只删临时目录 | `backend/app/core/engineering_store.py`、`aspice_routes.py:1872-1975` | 上传中途 abort/断网：SWE.2 与 SWE.3 仍显示上一次工程的 meta，下游计数不丢 |
| 0-6 | `_heal_engineering` 补齐：从 `scan_cache/*.json` 重建 `scan_indices` 轻量索引（当 project.json 丢失时） | `aspice_routes.py:1539` | 手动删 `push_d.engineering` 与 `scan_indices` 后 GET → 两者恢复，SWE.3 下游恢复可用 |

### P1：状态语义与体验优化

| # | 任务 | 说明 |
|---|---|---|
| 1-1 | 字段归属整理：`engineering` 提升为项目级字段 `aspice.engineering`（或在 store 顶层 `engineeringState`），`swe3.push_d.engineering` 保留为兼容别名；`creator_store._migrate_project_inplace` 做读时迁移 | 后端保持兼容读取，前端公共 selector 统一取值 |
| 1-2 | 跨标签页同步：上传/清空/finish 成功后写 `BroadcastChannel('engineering:<projectId>')`；同源监听后刷新 `engineering/state`；`visibilitychange` 时也刷新一次 | 解决多标签页 / 长时间停留的快照过期 |
| 1-3 | 上传中状态：`state.upload_state = 'uploading'`；SWE.2/SWE.3 顶部显示「上传中…」而非「未上传」 | 避免直传过程中切阶段误判 |
| 1-4 | `needs_repair` 提示条：「检测到工程代码状态不一致，点击修复」→ 调 `POST /engineering/repair`（重新对齐 meta 与 scan_cache） | 极端异常下的兜底入口 |
| 1-5 | SWE.3 下游空态文案细分：已上传但未配置路径 → 「已上传工程代码，请先配置模块代码路径并扫描源码」；未上传 → 「请先上传工程代码」；扫描后无关注函数 → 「请勾选关注函数」 | 消除“一律说请先上传”的误导 |

### P2：测试与收尾

| # | 任务 | 验收 |
|---|---|---|
| 2-1 | 后端 pytest：新增 `tests/test_engineering_shared_state.py`，覆盖 `state` 接口、PUT 不覆盖 `push_d`、`save_swe3` 忽略 `push_d`、tree start/finish/abort 原子性（中途 abort 后旧 meta 仍在）、`_heal_engineering` 重建 `scan_indices` | `cd backend && ./venv/bin/python -m pytest -q tests/test_engineering_shared_state.py` 全过 |
| 2-2 | 回归：`./venv/bin/python -m pytest -q`（基线 1021 passed + 1 个既有失败 `test_class_uml_emit.py::test_placeholder_when_parent_missing`）+ 契约快照 `python scripts/snapshot_api_contract.py --check tests/fixtures/contract_baseline.json`（新增接口/字段只能加，不允许删改已有响应） | 无新增失败 |
| 2-3 | 前端 `cd frontend && npm run build` | 通过 |

---

## 6. 验收清单（用户视角）

1. 打开项目 → **SWE.2 软件架构** → 上传工程代码（目录直传或 zip），成功提示 `已解析 N 文件`。
2. 顶部进入 **SWE.3 详细设计** → 点开「工程代码」：
   - 标题 Tag 显示 `已上传 N 文件`；
   - 内容区直接显示当前工程摘要（文件名/文件数/include 根/代码根/上传时间），**不是**空的拖拽/选目录向导；
   - 「模块代码路径配置」可直接配置，「关注函数选择」「函数状态清单」不再提示“请先上传”，可正常扫描与勾选；
   - 页面顶部「下游状态」显示路径配置、已扫描模块、关注函数计数。
3. 在 SWE.3 重新上传/清空工程后切回 SWE.2，SWE.2 同样能看到最新状态（两处永远一致）。
4. 上传完成后在两个标签页分别开 SWE.2 / SWE.3：任一标签页上传/清空，另一标签页切回窗口即可看到最新状态。
5. 目录直传过程中取消或断网：两处仍显示**上一次**成功的工程，`module_code_sources` 配置不丢；重传成功后更新为新工程。
6. 在 SWE.2 修改文档后点「保存」（整包保存），以及导出前自动保存：SWE.3 中工程代码状态、路径配置、关注函数均不受影响。
7. 刷新浏览器后状态保持（事实源在磁盘，不依赖内存快照）。
8. 后端新增测试通过；既有 pytest 基线、契约快照、前端 build 无新增失败。
