# 平台模板低门槛配置向导方案（表单化输入 + 工具自动生成配置）

## 文档信息

| 项目 | 内容 |
|---|---|
| 文档名称 | 平台模板低门槛配置向导方案 |
| 适用工程 | `test_runner_web`（FastAPI 后端 + React/AntD 前端） |
| 创建日期 | 2026-12-22 |
| 状态 | 待评审 → 交开发实施 |
| 相关代码 | `backend/app/core/platform_store.py`、`backend/app/api/platform_routes.py`、`backend/app/core/profile_ai_gen.py`、`backend/app/core/profile_gen.py`、`backend/app/core/profile_schema.py`、`backend/app/core/profile_oracle_gate.py`、`frontend/src/pages/PlatformsPage.tsx`、`frontend/src/api/projectApi.ts` |

---

## 1. 背景与目标

现状：平台模板（`/platforms`）编辑弹窗里是 4 个原始 JSON/YAML 文本框（`board.yaml` / `criteria.yaml` / `case_templates` / `defaults`），用户必须理解 `criterion_mapping`、`oracles`、`semantic_hints`、`mask_positions` 等结构才能填。使用方（测试工程师）往往只想表达：

- 板子叫什么、怎么连（host / 用户名 / 工作目录 / 系统类型）；
- 哪些关键字代表“通过”，哪些代表“失败/错误”；
- 预期产物是什么（YUV/PNG 图片、日志文件、返回码 0、FPS 数值等）；
- 测试范围是什么（功能、性能、异常/故障注入、长稳、启动/起流等）；
- 用哪些用例模板参数。

目标：**用户只填自然语言/表单字段，工具生成合法配置，用户确认后保存**。不要求用户写 JSON，不要求看懂 JSON；高级用户仍可切到 JSON 视图微调。

三条底线（沿用 `profile_ai_gen.py` 已有原则）：

1. **AI 只能填已知的键**：不在 `profile_schema.KNOWN_TOP_LEVEL_KEYS / KNOWN_CRITERION_TYPES / KNOWN_ORACLES` 内的内容丢弃，不写进配置；
2. **物理事实不许 AI 编**：mask 位、sensor 实测可用性、板卡 IP/密码/工作目录等一律标 `<★需实测>` 并登记 `pending_fields`，由用户补；
3. **落盘前必须过校验**：生成结果先走 `profile_schema` 校验与 `profile_oracle_gate`，有 error 不保存，返回问题清单。

---

## 2. 目标体验（向导 4 步 + 1 步确认）

入口：平台模板页「新建平台模板」改为打开**向导弹窗（或抽屉）**；编辑已有模板时向导预填当前值。

```
第1步 基本信息        第2步 测试范围          第3步 关键字与判定        第4步 预期产物        第5步 生成预览
┌──────────────┐   ┌──────────────┐    ┌────────────────────┐   ┌──────────────┐   ┌──────────────────┐
│ 平台名称*     │   │ ☑ 功能测试     │    │ 通过关键字（标签输入）  │   │ 产物类型      │   │ [生成配置]        │
│ 描述         │   │ ☑ 性能测试     │    │  例如：stream ok、    │   │ ☑ YUV/PNG 图  │   │ 配置摘要（人话）   │
│ 板卡名称     │   │ ☑ 异常/故障注入 │    │  fps、version…        │   │ ☑ 日志文件     │   │ 生成的 board/     │
│ 板卡类型     │   │ ☑ 长稳测试     │    │ 失败关键字（标签输入）  │   │ ☑ 返回码=0     │   │ criteria/模板     │
│ SSH host/端口 │   │ ☑ 启动/起流    │    │  例如：error、timeout、 │   │ ☑ 数值(FPS)    │   │ [查看/编辑 JSON]  │
│ 用户名/工作目录│   │ ☑ 其他: ____   │    │  fail…                │   │ 最小数量/目录   │   │ 待实测字段提醒     │
│ 系统 linux/qnx│   │ 用例分类模板勾选 │    │ 判定方式：关键字/返回码/ │   │ 超时/时长      │   │ [上一步] [保存模板]│
│ 连接方式      │   │ 说明：____     │    │ 文件/时长/循环/数值     │   │               │   │                  │
└──────────────┘   └──────────────┘    └────────────────────┘   └──────────────┘   └──────────────────┘
```

- 所有步骤字段均为**中文标签 + 普通输入控件**（Input / Select / Checkbox / Tag 输入 / InputNumber / 文本域），不需要用户接触 JSON；
- 第 5 步「生成预览」展示两块：**人话摘要**（“通过 = 日志出现 stream ok 或 fps ≥ 25；失败 = 出现 error/timeout；预期产物 = YUV 图 + 返回码 0”）和折叠的 JSON 预览（只读，可切换编辑模式微调）；
- 任何字段都可选/可留空：留空的物理字段显示 `<★需实测>` 提示，不阻塞保存（与现状一致）。

---

## 3. 表单字段 → 配置字段映射

### 3.1 基本信息 → `board` / `defaults`

| 表单字段 | 控件 | 映射 |
|---|---|---|
| 平台名称* | Input（校验 `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`） | 模板目录名 `runtime/platforms/<name>/` |
| 描述 | Input | `platform.yaml.description` |
| 板卡名称 | Input | `board.name` |
| 板卡类型 | Select（linux / qnx） | `board.board_type` |
| 连接方式 / SSH host | Input + InputNumber 端口 | `board.connection = { host, port }`；同时 `defaults.ssh_host` 预填 |
| 用户名 | Input | `board.user`（或 `connection.user`） |
| 工作目录 | Input | `board.workdir` |
| 密码 | Input.Password（可选） | `board.password`（留空则回落全局 SSH 配置） |
| 组件（解串器/加串器/电源/sensor） | 4 个 Input | `board.components = { deserializer, serializer, power, sensors_available: [...] }` |
| mask 位 / sensor 实测 | 不填，默认占位 | `board.usable_mask_positions = "<★需实测>"`、`board.mask_positions` 留空，生成后在待实测列表提示 |

> 字段名以实现时 `platform_store` / `profile_schema` 的 board schema 为准（当前 `PlatformsPage.openNew` 的默认结构是 `{ name, connection, components, usable_mask_positions }`）。

### 3.2 测试范围 → `case_templates` 勾选与生成

| 表单字段 | 映射 |
|---|---|
| 测试范围多选：功能 / 性能 / 异常（故障注入） / 长稳 / 启动起流 / 其他 | 勾选后按 `case_templates` 中的 `category` 生成/匹配模板项 |
| 每个范围可填“关注点”文本（如“起流 30fps、mask 位 3”） | 写入对应模板的 `params`（AI 整理为键值，未知键丢弃）或 `requirement_tags` |
| 用例分类模板 | 生成 `case_templates: [{ id, category, name, generator, params, requirement_tags, version }]` |

### 3.3 关键字与判定 → `criteria.criterion_mapping / oracles / semantic_hints`

| 表单字段 | 映射 |
|---|---|
| 通过关键字（Tag 列表） | 生成 `oracles.keyword`（`keywords` + 默认 `threshold`，阈值可在高级区调）及 `criterion_mapping.log_keyword_present` |
| 失败关键字（Tag 列表） | 生成 `oracles.absent.keywords` / 失败模式，对应 `criterion_mapping.log_keyword_absent` 与 `semantic_hints` |
| 判定方式多选：关键字出现 / 关键字不出现 / 返回码=0 / 文件存在 / 时长 / 循环 / 数值（如 FPS） | 只生成勾选的 oracle 项；未勾选不生成，避免“写了但执行器不用” |
| 关键字阈值（高级，可折叠） | `oracles.keyword.threshold`（默认沿用 defaults） |
| 自定义判据类型（高级） | 只允许 `profile_schema.KNOWN_CRITERION_TYPES` 中的值，否则丢弃并提示 |

### 3.4 预期产物 → `criteria.oracles.file` / `numeric` / `criterion_mapping`

| 表单字段 | 控件 | 映射 |
|---|---|---|
| 产物类型：YUV/PNG 图片、日志文件、返回码、FPS/数值 | Checkbox | 生成 `oracles.file`（`ext`、`min_count`）、`oracles.return_code`（`expected: 0`）、`oracles.numeric` / `criterion_mapping.numeric_fps`、`criterion_mapping.file_exists_yuv` |
| 产物目录/文件名模式 | Input（可选） | `oracles.file.path` / `board.paths`（物理路径，标 `<★需实测>` 若未确认） |
| 最小数量 | InputNumber | `oracles.file.min_count` |
| 超时/最短时长 | InputNumber（秒） | `oracles.duration.min_seconds` / 用例超时 |
| 数值范围（如 fps ≥ 25、容差） | InputNumber | `oracles.numeric = { stable_min, tolerance }` |

### 3.5 `defaults`

| 表单字段 | 映射 |
|---|---|
| SSH host（来自第 1 步） | `defaults.ssh_host` |
| 高级区其他默认值 | 原样透传到 `defaults` |

---

## 4. 生成机制（两条路径，确定性优先）

新增后端模块 `backend/app/core/platform_template_gen.py`：

### 4.1 路径 A：规则生成（确定性，不依赖 AI，必须可用）

输入：表单结构 `PlatformWizardInput { name, description, board, scope: { categories, focus }, keywords: { pass: [], fail: [] }, criteria_methods: [], artifacts: {...}, advanced }`。

输出：`{ board, criteria, defaults, case_templates, pending_fields, issues }`。

- 表单字段到配置字段按 §3 直接映射；
- `case_templates` 按勾选范围生成标准模板（每 category 一项，`params` 来自“关注点”）；
- 全部结果过 `profile_schema.validate`（KNOWN_* 白名单）；未知键丢弃并记入 `issues(warning)`；
- 未提供的物理字段填 `<★需实测>` 并列入 `pending_fields`。

### 4.2 路径 B：AI 辅助生成（用户只写一段自然语言）

当用户不想逐项填，可点「用文字描述生成」：输入一段描述（例如“海康板子，linux，ssh 到 192.168.1.10，功能测试为主，日志出现 stream ok 或 fps 大于 25 算通过，出现 error 或 timeout 算失败，预期产生 YUV 图”），调用：

`POST /api/platforms/generate-draft` body `{ description, name?, files? }`

内部复用 `profile_ai_gen.build_prompt` / `parse_response` / `sanitize` / `merge_with_skeleton` 的原则：

1. AI 返回 JSON 草稿；
2. `sanitize`：只保留已知键，物理事实（`usable_mask_positions`、`mask_positions`、`sensors`、`board.host/password/workdir` 等）替换为 `<★需实测>`；
3. 与规则骨架 `merge_with_skeleton` 合并；
4. `validate_draft_payload` 校验，返回 `{ draft, pending_fields, issues, ai_meta, ai_error? }`；
5. **AI 不可用/输出非法 → 退化为只返回骨架 + 规则解析出的关键字/产物**，前端照常进入预览步骤，不阻塞；
6. AI 生成结果**只作为向导预填**，用户可在向导各步修改后再保存，绝不直接落盘。

### 4.3 保存

向导确认后仍走现有 `POST /api/platforms/{name}`（`platform_store.save_platform`），数据形状不变；另增加可选 `source: "wizard"` 元信息记录在 `platform.yaml`。

---

## 5. 接口设计

新增（`backend/app/api/platform_routes.py`）：

| 方法 | 路径 | 请求 | 响应 |
|---|---|---|---|
| POST | `/api/platforms/generate` | `PlatformWizardInput`（§4.1） | `{ platform: { board, criteria, defaults, case_templates }, pending_fields, issues, summary }` |
| POST | `/api/platforms/generate-draft` | `{ description, name?, files? }` | `{ platform: {...}, pending_fields, issues, ai_meta, ai_error? }` |
| GET | `/api/platforms/schema` | — | 表单选项元数据：`criteria_methods`（对应 KNOWN_CRITERION_TYPES）、`oracles`（KNOWN_ORACLES）、`case_categories`、`board_types`（linux/qnx）、`artifact_types`，供前端渲染选项，避免硬编码 |

现有接口不变：`GET/POST/DELETE /api/platforms[/{name}]`、`POST /api/projects/from-platform`。

`summary` 为“人话摘要”结构：

```json
{
  "lines": [
    "通过判定：日志出现 stream ok / fps ≥ 25",
    "失败判定：出现 error、timeout",
    "预期产物：YUV 图（至少 1 个）、返回码 0",
    "测试范围：功能、性能"
  ]
}
```

---

## 6. 前端改造（`PlatformsPage.tsx` + 新 `PlatformWizard.tsx`）

1. 新建/编辑弹窗改为「向导模式 / JSON 模式」切换，默认向导；JSON 模式保留现有 4 Tab 文本编辑（高级用户、兼容旧习惯）。
2. 新增 `frontend/src/components/PlatformWizard.tsx`：
   - `Steps`（基本信息 → 测试范围 → 关键字与判定 → 预期产物 → 生成预览）；
   - 第 3 步「关键字」用 AntD `Select mode="tags"`，输入即标签，支持“回车添加”；提供“常见关键字”快捷标签（stream ok、fps、version、error、timeout、fail 等）；
   - 第 5 步调 `POST /api/platforms/generate` 得到 `platform/summary/pending_fields/issues`，展示摘要 + 待实测字段警告 + 只读 JSON 折叠；用户可点“返回修改”；
   - 顶部提供「用文字描述生成」按钮 → 文本域 → 调 `generate-draft` → 把返回的 platform 回填到各步表单（若字段不完整，未填项留空）；
   - 保存调现有 `savePlatform`；
3. 列表页「新建平台模板」按钮打开向导；「编辑」也打开向导并预填（由 `getPlatform` 响应反填表单：board 字段、criteria.oracles.keyword 等反向读取，缺失字段留空）。
4. 校验：保存前前端检查平台名格式；后端返回 400 时在对应步骤顶部显示错误。

---

## 7. 任务清单

### P0：向导 + 规则生成（不依赖 AI 即可用）

| # | 任务 | 文件 |
|---|---|---|
| 0-1 | 新增 `platform_template_gen.py`：`PlatformWizardInput` 校验、表单→`board/criteria/defaults/case_templates` 映射、`summary` 人话摘要、`pending_fields`、`issues`；复用 `profile_schema` 校验 | 新文件 |
| 0-2 | `platform_routes.py` 新增 `POST /api/platforms/generate`、`GET /api/platforms/schema` | `platform_routes.py` |
| 0-3 | 新增 `PlatformWizard.tsx`（5 步 Steps + Tag 输入 + 摘要/JSON 预览）；`PlatformsPage.tsx` 接入向导/JSON 切换，编辑时反填 | 新组件、`PlatformsPage.tsx`、`api/projectApi.ts` |
| 0-4 | 保存仍走 `POST /api/platforms/{name}`；保存后刷新列表 | 同上 |

### P1：AI 文字描述生成 + 体验完善

| # | 任务 | 说明 |
|---|---|---|
| 1-1 | `POST /api/platforms/generate-draft`：复用 `profile_ai_gen` 的 prompt/parse/sanitize/merge/validate 流程；AI 不可用降级为规则骨架 | `platform_template_gen.py`、`platform_routes.py` |
| 1-2 | 向导「用文字描述生成」入口与结果回填 | `PlatformWizard.tsx` |
| 1-3 | 编辑反填完善（从已有 platform 结构反推表单字段）；「从已有项目另存为平台模板」按钮（读项目 `test.criteria` 转 platform 结构） | `PlatformsPage.tsx`、`platform_template_gen.py` |
| 1-4 | 常见关键字/产物预设、每步字段说明 Tooltip | `PlatformWizard.tsx` |

### P2：测试与收尾

| # | 任务 | 验收 |
|---|---|---|
| 2-1 | `backend/tests/test_platform_template_gen.py`：① 表单全填 → 生成合法 board/criteria/templates 且通过 `profile_schema` 校验；② 仅填通过关键字 → 只生成 keyword oracle，不生成未勾选的；③ 未填物理字段 → 出现在 `pending_fields` 且值为 `<★需实测>`；④ 非法/未知判据类型被丢弃并有 issue；⑤ AI 返回非法 JSON → 降级为规则骨架且 `ai_error` 有值；⑥ 空表单（只有名称）→ 可生成最小模板且 `issues` 提示；⑦ 生成结果再走 `POST /api/platforms/{name}` 保存可读回 | pytest 全过 |
| 2-2 | 回归：`./venv/bin/python -m pytest -q` 无新增失败；前端 `npm run build` | 通过 |
| 2-3 | 手工验收（见 §8） | 通过 |

---

## 8. 验收清单（用户视角）

1. 打开「平台模板 → 新建」，看到的是分步表单（中文标签、勾选、标签输入），不是 JSON 文本框；
2. 填“通过关键字：stream ok、fps”“失败关键字：error、timeout”“预期产物：YUV 图、返回码 0”“范围：功能、性能”后点生成，看到人话摘要和生成的配置预览，无 JSON 报错；
3. 没填的物理字段（mask 位、sensor 等）显示「待实测」提醒而不是报错；保存成功；
4. 保存后的模板在新建项目时选中，项目 `test.criteria` 里能看到对应的 board 与 oracles；
5. 高级用户切到 JSON 模式仍可编辑；
6. 用文字描述生成时，AI 不可用也能得到规则生成的草稿，不白屏不报错；
7. 原有 JSON 模式创建/编辑/删除模板、按平台建项目的行为不变。
