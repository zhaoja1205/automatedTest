# 平台化配置与 Skill 化适配方案

## 文档信息

| 项目 | 内容 |
|---|---|
| 文档名称 | 平台化配置与 Skill 化适配方案 |
| 适用工程 | `test_runner_web` |
| 创建日期 | 2026-12-14 |
| 状态 | 已评审（2026-12-14），待开发 |
| 参考对象 | `/home/tstj/下载/SoftwareTest/convert-testcases`（下称"参考 skill"） |

---

## 评审结论（2026-12-14）

评审已通过，六条结论全部落到本文档：

| # | 评审问题 | 结论 |
|---|---|---|
| 1 | profile 在线编辑是否必要 | **留到以后**。Phase 0 只做列表 + 详情 + 校验 + 草稿生成，不做在线编辑 |
| 2 | 板卡密码怎么处理 | **允许明文**：`board.password` 优先读明文；未配置则回落现有 SSH 配置（§3.2、§5） |
| 3 | 硬件 mismatch 阻断还是警告 | **警告但照跑**：不阻断执行，结果强制带 `HwMismatch` 标记（§3.3、§6.2） |
| 4 | 新状态对下游的影响 | **有影响，需映射层**：内部细粒度状态，Excel 出口映射到模板已有列（新增 §3.5） |
| 5 | Phase 顺序 | **保持 0→5 不变** |
| 6 | 平台差异文件生成还是用 Skill | **都不是全自动**：骨架确定性生成 + 实测字段只能探测回填；Skill 收窄为 check/diff/probe（重写 §3.6、§3.7、Phase 3/4） |

---

## 0. 背景与目标

用户要解决的是同一个问题：**一套软件，怎么适配不同项目、不同板卡、不同厂商的测试用例，而不改代码。**

参考 skill 的答案是"把平台差异外化成配置文件 + 让 AI 按配置执行"。我们的答案是"profile 分层配置"，但只做了一半：配置文件有，加载有，但**配置的存在感太弱**——用户看不见、改不了、生成不了、换板子换项目还是要手改 yaml。

本文档把现状、目标的差距、以及分阶段落地计划写清楚，评审通过后按阶段开发。

---

## 1. 参考 skill 的做法（作为对照基准）

### 1.1 目录结构

```
convert-testcases/
  SKILL.md              agent 行为说明书（何时用、流程、铁律）
  reference.md          领域规则手册（转换判定规则、schema、UNRESOLVED 规则）
  EXECUTORS.md          执行器版本关系说明
  board_profile.yaml    ★ 板卡能力配置（平台差异的唯一载体）
  convert.py            xlsx → agent_plan 的确定性转换器
  run_case_poll.py      单条执行器（状态驱动轮询）
  run_batch_poll.py     批量执行器
  stream_poller.py      轮询模块
  evidence.py           证据截图
  syslog_follower.py    syslog 采集
  fetch_files.py        文件回传
  numeric_eval.py       数值判据
  xlsx_writer.py        报告回填
  examples/             可移植 smoke test
  bundled_context/      历史上下文（PROJECT_STATE.md / AGENTS.md）
```

### 1.2 核心设计思想（值得我们吸收的四条）

**① 平台差异全部收敛到一个 `board_profile.yaml`**

参考 skill 把板子的所有差异——连接方式、工作目录、sensor 型号、加串器/解串器/电源芯片、可用 mask 位——写死在一个 yaml 里。换板子 = 换一个 yaml 文件，代码不动。

```yaml
board:
  name: "新石器 Hirain BowNeo"
  host: "nvidia@192.168.100.30"
  workdir: "~/cbn"
  board_type: "linux"          # qnx | linux，决定 syslog 指令
  platform_config: "MIXGROUP_HIRAINBOWNEO_CPHY"
middle:                        # 跳板机
  use_middle: false
  host: "10.10.134.116"
components:                    # ★ 组件维度，非仅 sensor
  deserializer: "MAX96712"
  serializer: "MAX96717"
  power: "MAX20087"
  sensors_available: ["IMX728"]   # 物理实测可起流
  drv_sos: [...]                  # so 覆盖 ≠ 物理插了
usable_mask_positions: [3]        # 实测哪些掩码位可用
mask_positions:
  3: {usable_links: [0,1,2,3], sensor: "IMX728", ...}
  1: {status: "unavailable", note: "Master start failed. status: 6"}
```

关键细节：**`sensors_available`（插了才算）和 `drv_sos`（有 so ≠ 插了）严格区分**。这是踩过坑之后的经验，不是设计出来的。

**② 硬件不匹配 = 显式标记，不硬跑也不静默跳过**

`check_hardware_match()` 拿用例的 `-m` 掩码位、sensor 型号、解串器型号，去和 `board_profile` 比对，输出三列：

- `hardware_match`: `match` / `mismatch`
- `hardware_reason`: 人看的解释（如"第1位本板不可用，可改为第3位"）
- `automatable`: `false`

历史记录里有一条真实闭环：用例 `-m "0x0001 0 0 0"` 第 1 位不可用 → 标 mismatch → 人工确认后改写为 `"0 0 0x0001 0"`（第 3 位）→ 上板跑通，30fps。

**③ 语义拿不准就标 `UNRESOLVED`，绝不交给运行时猜**

缺起流命令、含 `<待补充>` 占位符、故障用例提取不到故障名、检测机制两可——一律标 `UNRESOLVED` + `automatable=false`，阻断执行。这条铁律比"尽量自动化"更重要。

**④ `agent_plan` 是转换器和执行器之间唯一的契约**

转换器产出 25 列 `agent_plan` 工作表，执行器只读这张表，**不重新靠正则猜 mode、命令或判据**：

```
case_id, sheet, stream_cmd, inject_method, inject_cmd, detect_method,
query_inputs, detect_query, error_flag, syslog_keyword, state_transition,
fault_keyword, criterion_type, keywords, evidence, automatable,
manual_reason, profile, hardware_match, hardware_reason, unresolved_reason,
orig_desc, orig_precondition, orig_steps, orig_expected
```

领域模型上有两个**正交维度**，被严格分开：

- `inject_method`: `script_inject` / `command_inject` / `special_so` / `none`
- `detect_method`: `active_report` / `active_query` / `special_so` / `na` / `unresolved`

参考文档里专门强调："注入是脚本还是 so，和检测是上报还是查询，独立判定"，因为揉成一个 `mode` 字段是早期踩过的错。

### 1.3 参考 skill 的局限

- 完全依赖 agent 读 SKILL.md 行为，没有 Web UI，用户看不见中间状态
- 一个 board_profile，换项目要手动换文件
- 无多会话隔离、无执行历史持久化
- 转换规则是正则，新项目新风格要靠人改 `reference.md` + 改 `convert.py`

---

## 2. 我们这边现状盘点

### 2.1 已有（且质量不差）

| 能力 | 位置 | 状态 |
|---|---|---|
| profile 三层 YAML + 深合并 | [test_profile.py](../app/core/test_profile.py) | ✅ 完成，8 测试绿 |
| 静默回落（缺失/非法→defaults） | 同上 | ✅ |
| `criterion_mapping` / `oracles` / `semantic_hints` schema | `runtime/profiles/defaults.yaml` | ✅ |
| 执行器接阈值 | [executor_adapter.py:347](../app/core/executor_adapter.py#L347) | ✅ |
| 用例生成接 Oracle 自检 | [case_oracle_check.py](../app/core/case_oracle_check.py) | ✅ |
| `PUT /projects/{id}/profile` | [routes.py:477](../app/api/routes.py#L477) | ✅ |
| 平台 JSON 解析（platformConfigs / UDDF） | [casegen_routes.py:393](../app/api/casegen_routes.py#L393) | ✅ |
| AI 判定 / 失败分析 / 报告 / 步骤解析 | `app/ai/` | ✅ Phase 1-3 |
| 多会话隔离 | `session_store.py` | ✅ |
| 执行历史持久化 | `history_store.py` | ✅ |
| 项目外壳 + 用例版本管理 | `creator_store.py` | ✅ 刚做完 |

### 2.2 缺口（本次要补的）

| # | 缺口 | 影响 | 优先级 |
|---|---|---|---|
| G1 | `PROFILE_OPTIONS` 前端硬编码两项 | 新建 profile 前端看不到 | P0 |
| G2 | 无 profile 列表/详情/编辑接口 | 只能手改磁盘 yaml | P0 |
| G3 | 无 schema 校验 | oracle 名写错静默生效，判定时才出怪结果 | P0 |
| G4 | 无"板卡 profile"一层 | 板子差异无处安放，参考 skill 的 `board_profile.yaml` 我们完全没有对应物 | P0 |
| G5 | `boards/imx728.yaml` 存在但无人读 | 死配置 | P1 |
| G6 | 无硬件匹配校验 | 拿错板子的用例直接跑，跑出无意义的 fail | P1 |
| G7 | `semantic_hints` 无消费方 | 死字段 | P2 |
| G8 | 无 profile 生成工具 | 新项目要人从头写 yaml | P1 |
| G9 | 无 `UNRESOLVED` / 未决语义的统一模型 | 现在的 fail 无法区分"真失败"和"用例本身写不清" | P1 |
| G10 | 无 dry-run / 契约自检 | 改执行器后没轻量回归手段 | P2 |

---

## 3. 目标架构

### 3.1 配置分层（采纳参考 skill 的"组件维度"，扩展为四层）

```
profile（判据/阈值调参）
  defaults.yaml              全局默认
  projects/<name>.yaml       项目差异
  boards/<name>.yaml         ★ 板卡能力（补齐 G4/G5）
  platforms/<name>.yaml      ★ 新增：平台/整机拓扑（从 platform JSON 生成的固化产物）
```

四层加载顺序：`defaults` → `boards/<board>` → `platforms/<platform>` → `projects/<project>`，逐层深合并，项目层最优先。

`project.json` 的 `test` 块扩展为：

```json
"test": {
  "profile": "projects/chery.yaml",
  "board": "boards/hirain_bowneo.yaml",
  "platform": "platforms/mixgroup_hirain_cphy.yaml",
  "active_case_version": "v3",
  "case_versions": ["v1", "v2", "v3"]
}
```

### 3.2 板卡 profile schema（对齐参考 skill 的 `board_profile.yaml`）

```yaml
# boards/hirain_bowneo.yaml
inherit: defaults
name: hirain_bowneo
kind: board                      # board | middle | virtual

connection:
  host: "nvidia@192.168.100.30"
  password: ""                   # ★ 明文优先；留空则回落 SSH 配置页里同 host 的密码
  workdir: "~/cbn"
  board_type: linux              # qnx | linux，决定 syslog 指令
  platform_config: "MIXGROUP_HIRAINBOWNEO_CPHY"

middle:                          # 跳板机（可选）
  use_middle: false
  host: "10.10.134.116"
  port: 10022
  password: ""                   # ★ 同上，明文优先，空则回落 SSH 配置
  txt_dir: "~/test/.../txt"

components:
  deserializer: MAX96712
  serializer: MAX96717
  power: MAX20087
  sensors_available: [IMX728]
  drv_sos:
    - libnvsipl_devblk_drv_imx728.so
    - libnvsipl_devblk_campwr_max20087_fusa.so

mask_positions:
  3: {usable_links: [0,1,2,3], sensor: IMX728, serializer: MAX96717, deserializer: MAX96712}
  1: {status: unavailable, note: "Master start failed. status: 6"}
  4: {status: unavailable, note: "NvSIPLCamera Init failed. status: 10"}

usable_mask_positions: [3]
```

**密码处理（评审结论 #2）**：

1. `connection.password` / `middle.password` 有值 → 直接用明文（对齐参考 skill 的做法，方便现场调试）
2. 留空 → 按 `host` 去现有 SSH 配置存储（`runtime/ssh_configs.json`）里找同名 host 的密码
3. 都没有 → 执行时提示"板卡密码未配置"，不静默失败

优先级写进加载函数 `resolve_board_credentials(board_profile)`，返回 `{host, password, middle: {...}}`。

### 3.3 硬件匹配校验（补齐 G6）

新增 `app/core/hardware_match.py`，接口对齐参考 skill 的 `check_hardware_match`：

```python
def check_hardware_match(case: dict, board_profile: dict, platform_profile: dict) -> dict:
    """返回 {"match": bool, "reason": str, "suggestions": list[str]}

    校验维度：
    1. mask 位：用例 -m 非0位必须在 usable_mask_positions 内
    2. sensor：用例要测的 sensor 必须在 sensors_available 内
    3. 解串器：用例前置条件的 deser 型号须与板子一致（高频错配点）
    4. 加串器 / 电源：同上
    """
```

**评审结论 #3：警告但照跑。** 校验结果落到 `TestResult.hardware_match` / `hardware_reason`，**不阻断执行**：

- 执行页在用例行显示黄色「硬件待确认」标记 + hover 提示原因和改写建议
- 执行照常进行，但结果的 `status` 强制为 `HwMismatch`（而不是 Pass/Fail），因为在这种条件下跑出来的结论没有意义
- 用户可在执行前手动排除这批用例（前端提供「排除硬件不匹配」一键过滤）
- 历史页可单独筛 `HwMismatch`，便于统计"有多少用例根本没法在这个板子上跑"

**为什么强制改状态**：参考 skill 的经验——拿错板子跑出来的"Fail"会污染失败率统计。照跑是为了方便快速看个大概，但结论不能当正式结果。`HwMismatch` 用独立状态，比"跑完标 Fail"更诚实。

### 3.4 未决语义模型（补齐 G9）

新增 `TestResult.status` 的取值约束。现有 `Pass` / `Fail` / `NT` / `Manual`，增加：

| 状态 | 含义 | 触发条件 |
|---|---|---|
| `Unresolved` | 用例本身写不清，无法执行 | stream_cmd 为空 / 含 `<待补充>` / 故障用例无故障名 / 检测机制两可 |
| `HwMismatch` | 硬件不匹配（仍会执行，但结论不算数） | `check_hardware_match` 返回 mismatch |
| `Manual` | 能采证但不能自动判定 | 视觉判图 / 物理操作 |

这四类**不许混成一个 `Fail`**。参考 skill 的做法是对的：`Fail` 是"跑了但没通过"，`Unresolved` 是"没跑，因为用例写不清"，`HwMismatch` 是"跑了，但板子对不上所以不算数"。混在一起以后没法统计。

### 3.5 内部状态与 Excel 出口映射（评审结论 #4）

**影响评估结论：直接在 `TestCase.status` 里加新值会破坏现有链路，必须做映射层。**

具体影响点（已核对代码）：

| 位置 | 现状 | 直接加新值的后果 |
|---|---|---|
| `STATUS_COLORS`（[excel_handler.py:874](../app/core/excel_handler.py#L874)） | 只认 Pass/Fail/NT/BLOCK/NA/Review | 新状态无底色 |
| `get_statistics()`（[excel_handler.py:2456](../app/core/excel_handler.py#L2456)） | 只累加 pass/fail/nt/block/na | 新状态用例从统计里消失，Total ≠ 各项和 |
| Sheet 顶部统计块（[excel_handler.py:281](../app/core/excel_handler.py#L281)） | 模板只有 Total/Pass/Fail/NT/BLOCK/NA 六个格子 | 无处可写；厂商模板表头不统一，不能随便加列 |
| 历史页 / 前端状态标签 | 按状态字符串枚举 | 新值落 default 分支 |

**处理方案：内部细粒度，出口映射到模板已有列。**

```python
STATUS_EXPORT_MAP = {
    "Unresolved": "NT",     # 没跑起来，模板里 NT 本来就表示"未测"
    "HwMismatch": "BLOCK",  # 环境/硬件阻塞，模板里 BLOCK 就是为此存在
}
```

- `TestCase.status` 保持原类型，执行引擎写入的是内部状态
- Excel 回写时经 `STATUS_EXPORT_MAP` 转换，再写入「实际结果」列
- 细粒度信息不丢：写进 `BUG` 列（`[HwMismatch] 第1位不可用，可改为第3位`）和「备注」列（含 `unresolved_reason`）
- 统计、颜色、模板全部不动，`Total == Pass + Fail + NT + BLOCK + NA` 恒成立
- 历史页和前端显示用内部状态，Excel 用映射状态

这样既保住了 `HwMismatch` / `Unresolved` 的可统计性，又不碰任何厂商模板。

### 3.5 Profile 管理 API（补齐 G1/G2/G3）

```
GET    /api/profiles                    列出可用 profile（按层分组）
GET    /api/profiles/{layer}/{name}     读一个 profile 的原始 yaml + 合并后结果
PUT    /api/profiles/{layer}/{name}     写入（带 schema 校验，失败 400 + 逐字段错误）
DELETE /api/profiles/{layer}/{name}     删除（defaults 不可删；被项目引用不可删）
POST   /api/profiles/{layer}/{name}/validate   只校验不写
GET    /api/profiles/resolve?project_id=       返回某项目最终生效的完整 profile
```

`layer` ∈ `defaults` / `projects` / `boards` / `platforms`。

**schema 校验**（补齐 G3）：用 pydantic 定义 profile 模型，校验：

- `criterion_mapping.*.oracle` 必须是已知 oracle 名
- `threshold` / `tolerance` 必须在合法区间
- `oracles.*` 必须是已知 oracle 的已知参数
- 未知顶层键 → warning 不拒绝（向前兼容）
- 未知 oracle 名 → error

前端 profile 下拉改成从 `GET /api/profiles` 拉，删掉 `PROFILE_OPTIONS` 硬编码。

### 3.6 Profile 自动生成（补齐 G8）— 评审后重划

**核心认知**：板卡 profile 里的 `usable_mask_positions` 和每个不可用位的失败原因（"Master start failed. status: 6"）**是上板实测出来的物理事实，任何生成器都写不出来**。凭空生成的只有幻觉。

所以"生成"拆成三类，按确定性划分：

| 类别 | 内容 | 来源 | 是否自动化 |
|---|---|---|---|
| **骨架** | host / workdir / board_type / middle / 目录约定 | 平台 JSON + 模板 | ✅ 确定性生成 |
| **组件型号** | sensor / max_fps / deserializer / serializer | 从 `*_platform.json` 字段提取 | ✅ 确定性提取 |
| **实测字段** | `usable_mask_positions`、每位可用性或失败原因 | **物理实测** | ❌ 只能探测回填，不能生成 |
| **判据映射** | `criterion_mapping` | 用例库 `expected_result` 统计 | ✅ 统计生成草稿 |
| **阈值调优** | `threshold` / `tolerance` 的具体值 | 历史执行记录 | ⚠️ LLM 建议，人工确认 |

**骨架生成**：给定平台 JSON，产出带占位符的 board profile：

```yaml
# 由 platform JSON 自动生成，★ 标记的字段需人工/探测补全
inherit: defaults
name: hirain_bowneo
connection:
  host: ""            # ★ 需填
  workdir: "~/cbn"
  board_type: linux
components:
  deserializer: MAX96712      # 从 JSON 提取
  sensors_available: [IMX728] # 从 JSON 提取
usable_mask_positions: []     # ★ 需上板实测
mask_positions: {}            # ★ 需上板实测
```

**探测回填**（不是生成，是采集）：`probe_board.py` 连上板子跑一次起流，从 log 里抓 `MAX96712: Revision 5 detected`、`IMX728 detected`、`status: 6` 这类实际打印，回填到骨架的 `★` 字段。产出的是**本次实测结果**，附时间戳，不是推演。

**判据草稿**：扫描项目全部用例的 `expected_result`，用现有 `ExpectedResultParser` 解析出判据类型分布，生成 `criterion_mapping` 草稿——只覆盖实际出现的类型，阈值沿用 defaults。

所有产物进 `runtime/profiles/_drafts/`，人工确认后才移入正式层，**自动生成永不覆盖已有 profile**。

### 3.7 Skill 化封装 — 评审后收窄

**评审结论：不建议用 Skill 替代配置管理，也不建议 Skill 做"一键生成"。**

参考 skill 的形态（单目录 + SKILL.md + 脚本）适合"一个开发者本地跑一个项目"。它的 `board_profile.yaml` 只有一份，换项目要手动覆盖——我们要的是 N 份并存 + 界面切换，这必须有后端存储和 API，Skill 替代不了。

因此 Skill 只做**便捷入口**，能力全部下沉到 `app/core/`：

| Skill 子命令 | 做什么 | 底层实现 |
|---|---|---|
| `check` | 校验一份 profile 能否加载、能否被当前项目解析 | `profile_schema.py` |
| `diff` | 两份 profile 差异（含合并后生效值差异） | `test_profile.py` |
| `probe` | 上板探测，回填实测字段到草稿 | `probe_board.py` |
| `gen-criteria` | 从用例统计生成判据草稿 | `profile_gen.py` |

**不做**：`gen-board` 全自动生成完整板卡 profile（实测字段无法生成）。

**关键原则**：Skill 脚本是薄封装，只做参数解析和输出格式化，业务逻辑全在 `app/core/`。参考 skill 里 `run_case.py` 与应用重复实现的教训不重演。

---

## 4. 分阶段计划

### Phase 0：配置可见（P0，约 1-2 天）

目标：让 profile 从"藏在磁盘里"变成"界面上能看能改"。

| 步骤 | 工作 | 产出 |
|---|---|---|
| 0.1 | pydantic profile schema 模型 + 校验器 | `app/core/profile_schema.py` + 测试 |
| 0.2 | `GET /profiles` / `GET /profiles/{layer}/{name}`（详情） / `POST /profiles/{layer}/{name}/validate` | `app/api/profile_routes.py` + 测试 |
| 0.3 | `GET /profiles/resolve?project_id=`（最终生效值 + 每项来源层） | 同上 |
| 0.4 | 前端 profile 下拉从 API 拉，删 `PROFILE_OPTIONS` | `TestProjectsPage.tsx` 改造 |
| 0.5 | 新增「平台配置」页：列出各层 profile、详情查看、校验按钮、合并预览 | 新页面 |

**评审结论 #1：不做在线编辑。** yaml 的写入（`PUT`）留到后续阶段，Phase 0 只读 + 校验。用户改内容仍在编辑器里改磁盘文件，改完在界面上点「校验」看结果。

验收：新建 `runtime/profiles/projects/foo.yaml`，前端下拉立刻出现；点「校验」，写错 oracle 名时逐字段列出错误；「合并预览」能看到 `threshold` 的最终值和它来自哪一层。

### Phase 1：板卡 profile（P0，约 2-3 天）

目标：补齐 G4/G5，让"换板子"真正变成"换一个 yaml"。

| 步骤 | 工作 | 产出 |
|---|---|---|
| 1.1 | `boards/` 层 schema + 加载（扩展现有 `load_profile`） | `test_profile.py` 扩展 |
| 1.2 | `boards/defaults.yaml` + 把参考 skill 的 `hirain_bowneo` 迁成一份示例 | 配置文件 |
| 1.3 | `resolve_board_credentials()`：明文优先，空则回落 SSH 配置存储 | `ssh_manager` 联动 |
| 1.4 | `POST /profiles/{layer}/{name}/import-board-profile` 导入参考格式 yaml | API |
| 1.5 | 项目页增加「板卡」下拉（与 profile 并列） | 前端 |

验收：把参考 skill 的 `board_profile.yaml` 原样导入，能被我们加载，字段映射正确（含 `middle` 跳板机）；`password` 留空时能取到 SSH 配置里的密码。

### Phase 2：硬件匹配与未决语义（P1，约 2-3 天）

目标：补齐 G6/G9，让"拿错板子跑的结论"不污染统计。

| 步骤 | 工作 | 产出 |
|---|---|---|
| 2.1 | `hardware_match.py` + 单测（对齐参考 skill 的校验规则） | 新模块 |
| 2.2 | `TestResult` 增加 `hardware_match` / `hardware_reason` / `unresolved_reason` | 数据模型 |
| 2.3 | 执行前**只警告不阻断**；mismatch 用例照跑，结果状态强制 `HwMismatch` | `executor_adapter.py` |
| 2.4 | 前端执行页显示 `HwMismatch` / `Unresolved` 标记 + 原因 + 「排除硬件不匹配」过滤 | 前端 |
| 2.5 | 执行历史增加按状态筛选（`Fail` / `NT` / `Unresolved` / `HwMismatch` 分开统计） | 历史页 |
| 2.6 | `STATUS_EXPORT_MAP` 映射层：Excel 出口 `Unresolved→NT`、`HwMismatch→BLOCK`，细粒度原因进 BUG/备注列 | `excel_handler.py` |

验收：拿一个 `-m` 第1位的用例在只有第3位可用的板卡 profile 下执行 → 照跑，结果标 `HwMismatch`，原因写"第1位不可用，可改为第3位"；导出的 Excel 里该行「实际结果」是 `BLOCK`，BUG 列带 `[HwMismatch]` 原因，统计 Total 仍等于各项和。

### Phase 3：配置生成与探测回填（P1，约 2-3 天）

目标：补齐 G8。**生成只做确定性的部分**，实测字段靠探测。

| 步骤 | 工作 | 产出 |
|---|---|---|
| 3.1 | `profile_gen.py`：平台 JSON → board profile **骨架**（组件型号确定提取，实测字段留 `★` 占位） | 确定性 |
| 3.2 | `profile_gen.py`：用例库统计 → `criterion_mapping` 草稿 | 确定性 |
| 3.3 | `probe_board.py`：连板上跑一次起流，从 log 抓组件型号和失败状态码，回填骨架的 `★` 字段（带时间戳） | 采集，非生成 |
| 3.4 | `POST /profiles/generate` + `POST /profiles/probe` + 前端「生成草稿」「探测回填」按钮 | API + UI |
| 3.5 | 草稿写 `runtime/profiles/_drafts/`，人工确认后才移入正式层 | 目录约定 |
| 3.6 | 阈值调优（LLM）：分析"原判 Fail 实为环境问题"的样本，给 diff 建议 | AI 路径，可延后 |

验收：拿一个平台 JSON，生成骨架，sensor/deser 型号正确、实测字段是 `★` 占位；上板探测后 `usable_mask_positions` 被真实结果填上；拿一个项目全部用例，生成 `criterion_mapping` 覆盖所有出现的判据类型。

### Phase 4：Skill 封装（P2，约 1-2 天）

目标：给 Claude Code 一个便捷入口，**不做全自动生成**。

| 步骤 | 工作 | 产出 |
|---|---|---|
| 4.1 | `.claude/skills/test-platform/SKILL.md`（check / diff / probe / gen-criteria 四个子命令） | 行为说明 |
| 4.2 | `scripts/*.py` 薄封装，业务逻辑全调 `app/core/` | 脚本 |
| 4.3 | smoke test：`/test-platform check --profile projects/chery.yaml` | 验证脚本 |

验收：在干净目录下，只用 skill 目录能校验一份 profile 并输出逐字段结论。

### Phase 5：dry-run 与契约自检（P2，约 1 天）

目标：补齐 G10，改执行器后有轻量回归手段。

| 步骤 | 工作 | 产出 |
|---|---|---|
| 5.1 | `POST /api/execute/dry-run`：用假 SSH 跑完整链路（读用例 → 匹配硬件 → 解析判据 → 模拟输出 → 判定 → 映射回填） | API |
| 5.2 | 前端「dry-run 验证」按钮 | UI |
| 5.3 | 输出"契约检查报告"：多少条可自动、多少条 unresolved、多少条 hw mismatch | 报告 |

验收：板子不可用时，dry-run 能验证 profile 加载、硬件匹配、判据解析、判定、状态映射、回写全链路不崩。

---

## 5. 关键设计决策

| 决策 | 选择 | 理由 |
|---|---|---|
| profile 在线编辑 | Phase 0 不做，只读 + 校验 | 评审结论 #1：先解决"看不见"，编辑留到以后 |
| 板卡密码 | 明文优先，留空回落 SSH 配置 | 评审结论 #2：现场调试方便，又不强制明文 |
| 硬件 mismatch 行为 | 警告但照跑，结果强制标 `HwMismatch` | 评审结论 #3：不阻断流程，但结论不算数，防止假绿 |
| 未决/失败/硬件三类 | 内部独立状态，Excel 出口映射到 NT/BLOCK | 评审结论 #4：不碰厂商模板，统计恒等式不破 |
| 配置生成 | 只生成骨架和判据草稿；实测字段靠探测回填 | 评审结论 #6：`usable_mask_positions` 是物理事实，生成即幻觉 |
| Skill 定位 | check / diff / probe 便捷入口，不做全自动生成 | 评审结论 #6：多项目多板卡需要后端存储，Skill 替代不了 |
| Skill 与 API 实现 | 共用 `app/core/` 一份代码 | 避免参考 skill 里 `run_case.py` 与应用的重复 |
| 平台 JSON 解析 | 复用现有 `casegen_routes.py` 的归一化逻辑，抽成 `core/` 模块 | 已有实现质量可以，不该重写 |

---

## 6. 不做的事（明确划界）

- **不做**参考 skill 的 `agent_plan` 25 列全量迁移。我们已有 `expected_parser` + `command_parser` 的正则体系，改成 `agent_plan` 是重写不是适配。只在 Phase 2 借它的**语义**（`UNRESOLVED` / `hardware_match`），不借它的**格式**。
- **不做** yaml 在线编辑（含语法高亮/自动补全）。评审结论 #1，留到以后。
- **不做** 全自动生成完整板卡 profile。实测字段（`usable_mask_positions`、失败状态码）只能探测或人工填。
- **不做** 多板卡同时在线的并行执行队列。那是 ARCHITECTURE.md 阶段 4 的范畴，跟 profile 无关。
- **不动** `boards/imx728.yaml` 的结构。它是示例，Phase 1 新增正式 schema 时保留兼容读取。

---

## 7. 风险

| 风险 | 缓解 |
|---|---|
| 四层 profile 合并顺序难理解 | 「合并预览」显示最终生效值 + 每层来源，Phase 0 就做 |
| 明文密码写进 yaml 后被提交 | 加载时检测 `password` 非空且文件在 git 工作区时给 warning；文档注明示例文件用空密码 |
| 硬件匹配规则误判（用例写法千奇百怪） | 只警告不阻断，误判代价是"多一个黄标 + 一条 HwMismatch"，不会卡住执行 |
| `HwMismatch` 照跑导致重复跑无意义用例 | 前端提供「排除硬件不匹配」一键过滤；历史页可统计这类占比 |
| profile 生成草稿质量差，用户不信 | 草稿进 `_drafts/`，必须预览确认；生成报告列出"这一项从哪个文件哪条提取" |
| 前端新增一页导致导航膨胀 | 平台配置挂在「测试项目」页的二级 tab，不新增一级菜单 |

---

## 8. 评审记录（已闭环）

评审于 2026-12-14 完成，五项结论见文首「评审结论」表。原待定问题与答复对照：

| 问题 | 评审答复 | 落地位置 |
|---|---|---|
| profile 在线编辑是否必要 | 留到以后 | Phase 0 步骤 0.2/0.5、§6 |
| 板卡密码 `password_ref` 还是明文 | 允许明文，未配置回落到 SSH 配置 | §3.2、Phase 1 步骤 1.3、§5 |
| 硬件 mismatch 阻断还是照跑 | 警告但照跑 | §3.3、Phase 2 步骤 2.3、§5 |
| 新状态对下游的影响 | 有影响，已设计映射层 | §3.5、Phase 2 步骤 2.6 |
| Phase 顺序是否合理 | 合理，保持 0→5 | §4 |
| 配置生成还是用 Skill | 生成只做骨架+判据，实测靠探测；Skill 收窄为 check/diff/probe | §3.6、§3.7、Phase 3/4 |
