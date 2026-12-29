# 测试执行管理系统架构说明

## 0. 文档控制信息

| 项目 | 内容 |
|---|---|
| 文档名称 | 测试执行管理系统架构说明 |
| 适用工程 | `test_runner_web` |
| 文档类型 | 软件架构说明书（Architecture Description） |
| 当前状态 | Draft / 内部评审版 |
| 主要读者 | 开发、测试、维护、技术负责人 |
| 关注范围 | 前后端架构、核心流程、模块职责、设计约束、演进方向 |

### 0.0 变更记录

| 版本 | 日期 | 变更说明 |
|---|---|---|
| 初版 | 2026-09 | 架构说明书初稿（执行/判定/AI 链路） |
| v3.8.0 | 2026-09-11 | 新增用例创建模块（A1→A5 问答、拓扑驱动矩阵、用例生成器）、执行记录批量管理 |
| v3.9.0 | 2026-10-09 | 代码分析导航整合（三合一 analysis tab）+ 函数时序图工程化（seqdiag 项目管理、C++ 解析、PlantUML 生成） |
| v4.0.0 | 2026-11-26 | ASPICE 文档生成全链路（SWE.1/SWE.2/SWE.3）、多会话隔离、PlantUML 代理、AI 函数简介补全、SWE.1 需求回灌重构 |
| v4.0.0 | 2026-12-25 | 文档清理：移除已失效的 AI 缓存 / 旧用例创建层 / 全局 app_state / WebSocket 硬编码等描述，同步当前目录结构与会话架构 |

### 0.1 文档目标

本文档面向工程设计与后续治理，目标不是仅做代码目录介绍，而是从**系统视角**说明：

- 系统要解决什么问题
- 当前为什么采用这套架构
- 核心模块如何协作
- 当前设计的边界、约束、风险和后续演进方向是什么

### 0.2 文档范围

本文档覆盖以下内容：

- 逻辑架构
- 模块职责
- 关键业务流程
- 数据流与通信模式
- 关键架构决策
- 质量属性与技术约束
- 风险与演进建议

本文档**不覆盖**以下内容：

- 逐函数级代码说明
- 详细接口字段清单
- 具体测试脚本或设备指令说明
- 部署脚本的逐行解释

## 1. 文档目的

本文档用于说明当前 `test_runner_web` 工程的总体架构、模块职责、关键业务流程、模块关系以及时序交互，帮助后续开发、维护和重构。

该系统是一个基于 Excel 测试用例驱动的 Web 测试执行平台，核心目标是将原有桌面端测试执行能力迁移到 Web 形态，实现：

- Excel 测试用例导入
- SSH 远程执行测试步骤
- WebSocket 实时日志/进度反馈
- 人工确认交互
- 结果回写 Excel 并下载

---

## 2. 总体架构概览

系统采用前后端分离架构：

- **前端**：React + TypeScript + Ant Design + Zustand
- **后端**：FastAPI + WebSocket + Paramiko + openpyxl
- **测试资产载体**：Excel 文件
- **执行环境**：通过 SSH 连接目标设备或远端测试环境

### 2.1 总体分层

```text
┌───────────────────────────────────────────────────────────┐
│                         前端 UI 层                        │
│ Dashboard / Layout / Modal / Table / Log / Progress      │
├───────────────────────────────────────────────────────────┤
│                    前端状态与通信层                       │
│ Zustand Store / Axios API / WebSocket Hook               │
├───────────────────────────────────────────────────────────┤
│                    后端接口与会话层                       │
│ FastAPI REST API / WebSocket ConnectionManager           │
├───────────────────────────────────────────────────────────┤
│                    后端业务编排与领域层                   │
│ Execute Flow / TestCase / TestResult / Config Models     │
├───────────────────────────────────────────────────────────┤
│                    后端基础设施适配层                     │
│ ExcelHandler / SSHManager / File System / Paramiko       │
├───────────────────────────────────────────────────────────┤
│                      外部资源与目标环境                    │
│ Excel 文件 / 日志文件 / 目标设备 / 远程命令执行环境        │
└───────────────────────────────────────────────────────────┘
```

### 2.2 核心设计思想

该系统并不是一个通用自动化测试平台，而是一个**业务导向强、以 Excel 为中心的内部测试执行工作台**。其设计重点不在复杂的平台治理，而在于：

1. 保留并兼容既有 Excel 测试资产
2. 支持远端命令执行
3. 提供实时执行可视化反馈
4. 支持半自动化测试中的人工确认步骤
5. 将执行结果回填到原始测试文档中

### 2.3 架构驱动因素

从当前工程实现反推，系统的主要架构驱动因素如下：

#### 业务驱动

- 复用既有 Excel 用例资产，避免重新建设测试资产体系
- 将原桌面执行能力迁移到 Web，提升共享与可操作性
- 支持测试执行中的“自动步骤 + 人工判断”混合场景
- 让执行过程具备实时可观测能力

#### 技术驱动

- 快速交付内部工具版本
- 尽量减少基础设施依赖，不强制引入数据库
- 兼容 SSH 远程执行场景
- 保持实现复杂度可控，便于后续迭代

#### 质量属性目标

- **可用性**：具备上传、执行、反馈、下载完整闭环
- **可维护性**：前后端模块职责基本清晰，可继续拆分优化
- **可观测性**：支持日志、进度、完成态、人工确认事件反馈
- **兼容性**：兼容现有 Excel 模板及历史测试资产
- **可演进性**：为后续持久化、任务化、多用户化保留空间

#### 关键约束

- 当前版本无数据库支撑
- 当前执行模型以单任务串行为主
- 当前配置与运行态主要保存在内存中
- 当前系统优先满足内部交付与业务闭环，不以平台化为第一目标

---

## 3. 工程结构说明

```text
test_runner_web/
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI 入口 + session 中间件
│   │   ├── api/
│   │   │   ├── routes.py            # 执行管理 REST API
│   │   │   ├── aspice_routes.py     # ASPICE 文档生成 REST API（SWE.1/2/3）
│   │   │   ├── casegen_routes.py    # 生成测试用例 API（平台配置解析）
│   │   │   ├── classdiag_routes.py  # 类图分析 REST API
│   │   │   ├── seqdiag_routes.py    # 函数时序图 REST API
│   │   │   └── plantuml_routes.py   # PlantUML 代理 API
│   │   ├── core/
│   │   │   ├── test_case.py         # 用例数据模型
│   │   │   ├── excel_handler.py     # Excel 读写（与执行侧列映射对齐）
│   │   │   ├── ssh_manager.py       # SSH 连接管理（直连/跳板机/sshpass 回退）
│   │   │   ├── executor_adapter.py  # 执行器适配（PTY 交互/故障测试/AI 判定）
│   │   │   ├── expected_parser.py   # 预期结果解析（关键字/fps/file_check）
│   │   │   ├── session_store.py     # 多会话 session 注册表
│   │   │   ├── config_store.py      # 配置持久化（JSON）
│   │   │   ├── creator_store.py     # 项目存储（ASPICE 文档模块使用）
│   │   │   ├── classdiag_store.py   # 类图项目存储
│   │   │   ├── seqdiag_store.py     # 时序图项目存储
│   │   │   ├── cpp_class_parser.py  # C++ 类结构解析器
│   │   │   ├── cpp_seq_parser.py    # C++ 函数/调用链解析器
│   │   │   ├── seq_uml_emit.py      # PlantUML 时序图生成器
│   │   │   ├── zip_utils.py         # 安全 zip 解压工具
│   │   │   ├── unit_modules.py      # 单元测试模块划分
│   │   │   ├── arch_generator.py    # SWE.2 架构文档生成器（docx 渲染上下文构建）
│   │   │   ├── arch_sections.py     # SWE.2 规则预置层（术语/假设/集成原则/组件模板）
│   │   │   ├── aspice_adapter.py    # ASPICE ↔ skill project.json 适配器
│   │   │   ├── aspice_validate.py   # SWE.1 校验引擎（V01-V19 规则）
│   │   │   ├── template_engine.py   # docxtpl 模板引擎（PlantUML 嵌入/图片降采样）
│   │   │   ├── swe1_ingest.py       # SWE.1 需求回灌解析器（Excel/Word → ParsedRow）
│   │   │   └── mapping_template_store.py  # SWE.1 列映射模板跨项目存盘
│   │   ├── ai/                      # AI 能力层（判定/分析/报告/步骤解析/函数简介）
│   │   │   ├── service.py           # AIService 统一入口
│   │   │   ├── model_listing.py     # 模型列表查询
│   │   │   ├── providers/           # anthropic / openai / ollama（按协议区分）
│   │   │   └── prompts/             # judge / analyze / report / step_parse / step_rewrite / func_brief …
│   │   ├── schemas/aspice/          # ASPICE Pydantic 模型（单一来源）
│   │   │   ├── swe1_schema.py       # SWE.1 需求/源文件/列映射/回灌 API 模型
│   │   │   ├── swe2_schema.py       # SWE.2 架构文档渲染上下文模型
│   │   │   └── swe3_schema.py       # SWE.3 详细设计数据模型
│   │   ├── templates/aspice/        # docx 模板文件
│   │   │   ├── swe2_arch.docx       # SWE.2 架构&概要设计书模板
│   │   │   └── swe3_detail.docx     # SWE.3 详细设计书模板
│   │   └── websocket/
│   │       └── session_ws_manager.py  # per-session WebSocket 管理器
│   ├── scripts/                     # test_platform_cli.py 等运维/构建脚本
│   ├── tests/                       # 后端 pytest 测试（100+ 用例文件）
│   ├── docs/                        # 方案与阶段设计文档
│   ├── uploads/  logs/  output/
│   └── runtime/                     # 运行时数据（gitignored）
│       ├── profiles/                # 平台配置（defaults / boards / projects / _drafts）
│       ├── creator_projects/        # 项目持久化目录（每个项目一个独立文件夹，以项目名命名）
│       │   └── <项目名>/            # 同名项目追加 (2)、(3)…
│       │       ├── project.json                 # 项目元数据 / 阶段数据
│       │       ├── output/                      # 导出文档与产物
│       │       ├── swe1_sources/                # SWE.1 需求源文件
│       │       ├── swe3/                        # SWE.3 工程代码 / 扫描缓存
│       │       ├── test_cases/                  # 测试项目用例数据
│       │       ├── test_runs/                   # history.db + <run_id>/<结果 Excel>（执行历史 / 报告）
│       │       ├── case_images/                 # 项目内用例图片（<前端IP>/<测试用例>/<Sheet>/<case_id>/）
│       │       ├── case_logs/                   # 项目内归档日志与过程日志
│       │       └── logs/                        # 项目会话原始用例日志（<session_id>/）
│       ├── history.db               # 旧全局执行历史（legacy 兼容，仅保留无项目归属数据）
│       ├── case_images/             # 旧全局用例图片（legacy 兼容，读取时回退）
│       ├── case_logs/               # 旧全局用例日志（legacy 兼容，读取时回退）
│       ├── classdiag_projects/      # 类图项目持久化
│       ├── seqdiag_projects/        # 时序图项目持久化
│       └── swe1_mapping_templates/  # SWE.1 列映射模板跨项目存盘
├── frontend/
│   ├── src/
│   │   ├── App.tsx                  # 路由
│   │   ├── api/                     # axios.ts + 各业务 API 封装（aspice / casegen / profile / unit / integration …）
│   │   ├── components/
│   │   │   ├── Layout.tsx           # 顶部 Tab + 左侧 Sider 导航布局
│   │   │   ├── aspice/              # ASPICE 文档向导组件
│   │   │   │   ├── Swe1Step.tsx     # SWE.1 需求分析（R1 重构：源管理/回灌/台账）
│   │   │   │   ├── Swe2Step.tsx     # SWE.2 架构设计（9 组件/文档元信息/集成原则）
│   │   │   │   ├── swe1/            # SWE.1 子组件
│   │   │   │   │   ├── SourcesPanel.tsx      # 需求源文件管理
│   │   │   │   │   ├── IngestWizard.tsx      # 回灌向导（A2-A6）
│   │   │   │   │   ├── RequirementsTable.tsx # 需求台账
│   │   │   │   │   └── TemplatesPanel.tsx    # 列映射模板管理
│   │   │   │   └── swe2/            # SWE.2 子组件
│   │   │   │       ├── OverviewEditor.tsx    # 概述元数据编辑
│   │   │   │       ├── ModuleEditor.tsx      # 组件编辑（接口/类/场景/安全模式）
│   │   │   │       ├── SoftwareDesignEditor.tsx  # §3 软件设计编辑
│   │   │   │       ├── ResourcesEditor.tsx   # §5 资源消耗编辑
│   │   │   │       ├── IntegrationEditor.tsx # §7 系统集成编辑
│   │   │   │       ├── DocMetaEditor.tsx     # 文档元信息编辑
│   │   │   │       ├── InterfacePickerFromScan.tsx  # 工程扫描接口选择
│   │   │   │       └── PaginatedTable.tsx    # 分页表格组件
│   │   │   ├── classdiag/           # 类图分析组件
│   │   │   ├── seqdiag/             # 时序图组件
│   │   │   └── flowchart/           # 流程图组件
│   │   ├── hooks/useWebSocket.ts
│   │   ├── pages/                   # Dashboard / Reports / History / 代码分析等
│   │   ├── stores/                  # useStore.ts + useAspiceStore.ts
│   │   └── types/                   # index.ts + aspice.ts + classDiag.ts + seqDiag.ts
│   ├── package.json
│   └── vite.config.ts
├── docs/                            # 架构/图示/版本路线/使用说明
├── start.sh                         # 一键启动脚本（含依赖检测）
├── stop.sh
└── VERSION                          # 当前版本号
```

### 3.1 逻辑边界划分

从架构边界上，可将工程拆解为 8 类职责区域：

1. **交互展示边界**：前端页面、表单、表格、日志面板、确认交互、用例创建向导、ASPICE 文档向导
2. **接口接入边界**：REST API 与 WebSocket 接入端点（执行管理 + 用例创建 + ASPICE 文档 + 代码分析）
3. **业务编排边界**：执行任务组织、状态推进、结果汇总、用例骨架生成、ASPICE 文档生成
4. **AI 能力边界**：步骤解析、结果判定、失败分析、报告生成、用例生成增强、函数简介补全
5. **ASPICE 文档边界**：SWE.1 需求回灌/校验、SWE.2 架构生成、SWE.3 详细设计、docx 模板渲染
6. **代码分析边界**：C++ 类图解析、函数时序图生成、PlantUML 渲染代理
7. **基础设施边界**：Excel 读写、SSH 执行、文件系统、项目存储、多会话管理
8. **外部环境边界**：Excel 文件、远端设备、网络环境、PlantUML 渲染服务

这种划分方式虽然没有引入严格的六边形架构或 DDD 分层，但已经具备较清晰的”接入—编排—适配”结构。

---

## 4. 后端架构设计

后端以 FastAPI 为入口，围绕“配置、解析、执行、回写、推送”展开。

### 4.1 入口层：`backend/app/main.py`

职责：

- 创建 FastAPI 应用
- 初始化运行目录
- 注册 REST 路由
- 注册 WebSocket 端点
- 通过 session 中间件按 `X-Session-ID` 注入 `request.state.session`（`SessionStore` 维护多会话注册表）
- 每个 session 拥有独立的 WebSocket 管理与执行状态

当前每个 session 的状态主要包括：

- `test_cases`：当前加载的测试用例列表
- `ssh_config`：SSH 连接配置（JSON 持久化到 `backend/runtime/`）
- `workspace`：工作区配置（JSON 持久化到 `backend/runtime/`）
- `executor`：当前执行器实例
- `is_running`：当前是否有执行任务进行中

#### 设计特点

- 使用**单进程、per-session 内存态**保存业务上下文，标签页之间互不干扰
- 结构简单，适合内网测试场景；重启后会话运行态丢失，配置保留
- 不依赖数据库，便于快速交付

#### 局限性

- 状态不可持久化
- 服务重启后数据丢失
- 不适合多实例部署
- 多任务并发能力有限

#### 运行期排障记忆（2026-07）

- 曾出现一次“点击执行后界面一直处于运行中”的阻塞感问题。
- 直接原因不是 WebSocket 本身卡死，而是 **后端执行链路在 SSH 建连前访问了缺失字段**：`SSHManager.connect()` 读取 `SSHConfig.timeout`，但当时后端模型未完整声明该字段，导致运行期异常。
- 该异常发生在后台任务中，接口层虽然已经返回“执行已启动”，但异常路径只写日志、没有广播 `execution_stopped`，于是前端无法收到结束态，表现为“流程卡住”。
- 当前修复策略：
  1. 前后端配置模型字段保持同步；
  2. 后台执行异常或 SSH 建连失败时，必须广播 `execution_stopped`；
  3. 在 `finally` 中统一清理 `executor` / `ssh` 资源，避免残留运行态。

### 4.2 API 层：`backend/app/api/routes.py`

职责：

- 处理 Excel 上传
- 提供用例查询
- 保存/读取 SSH 配置
- 保存/读取工作区配置
- 启动执行任务
- 下载结果文件

#### API 分组

| 接口 | 方法 | 作用 |
|---|---|---|
| `/api/excel/upload` | POST | 上传并解析 Excel |
| `/api/cases` | GET | 获取测试用例 |
| `/api/cases/select` | POST | 批量更新用例选中状态 |
| `/api/ssh/config` | GET/POST | SSH 配置读写 |
| `/api/workspace/config` | GET/POST | 工作区配置读写 |
| `/api/execute/start` | POST | 启动测试执行 |
| `/api/download/results` | GET | 下载结果 Excel（可选 `sheets` 只更新指定用例表，其它工作表保留原样） |

#### 设计特点

- 接口以业务动作组织，适合单页工作台场景
- 启动执行采用 `asyncio.create_task()` 异步触发后台任务
- 实时过程不通过轮询，而通过 WebSocket 推送反馈

### 4.3 领域模型层：`backend/app/core/test_case.py`

职责：

- 定义测试用例 `TestCase`
- 定义执行结果 `TestResult`
- 定义配置对象 `SSHConfig`、`WorkspaceConfig`

#### 建模策略

- `TestCase` / `TestResult` 使用 `dataclass`
- `SSHConfig` / `WorkspaceConfig` 使用 `Pydantic BaseModel`

这种设计体现了当前工程的实用主义：

- 内部业务对象强调字段承载与兼容性
- 对外输入输出对象强调接口校验

### 4.4 Excel 处理层：`backend/app/core/excel_handler.py`

这是系统的核心业务模块之一。

职责：

- 加载 Excel 工作簿
- 识别测试 Sheet（功能/故障/稳定）
- 自动识别表头与数据起始行
- 根据表头或内容特征推断列语义
- 构建 `TestCase` 列表
- 回写执行结果、备注、版本、测试人员、日期
- 按状态着色

#### 设计价值

该模块承载了从原桌面版本继承下来的核心业务规则，是整个系统最具业务沉淀的部分。Web 工程的价值很大程度上依赖于这里的 Excel 兼容能力。

### 4.5 执行编排层：`backend/app/core/executor_adapter.py`

职责：

- 遍历选中的测试用例
- 执行测试步骤
- 记录输出日志
- 执行关键字匹配
- 生成结构化执行结果
- 通过 WebSocket 推送进度与日志

#### 设计特点

- 执行模式是**串行逐条执行**
- 使用异步方法包装整体流程
- 实际 SSH 调用仍是同步阻塞型
- 与 WebSocket 管理器直接协作，实现实时反馈

该模块本质上是后端的**应用服务编排器**。

### 4.6 SSH 适配层：`backend/app/core/ssh_manager.py`

职责：

- 封装 Paramiko SSH 连接
- 执行普通命令
- 提供交互式 PTY 通道

这是一个典型的**基础设施适配器**，将第三方 SSH 能力统一收口给执行层使用。

### 4.7 WebSocket 管理层：`backend/app/websocket/manager.py`

职责：

- 管理客户端连接
- 广播日志与进度消息
- 接收“停止执行”命令
- 实现人工确认请求与响应

#### 关键机制

- 使用 `active_connections` 维护连接集合
- 使用 `asyncio.Event` 管理人工确认等待与唤醒
- 提供统一事件模型：`log`、`progress`、`case_complete`、`execution_finished`、`manual_confirm_request`

这是后端的**异步交互中心**。

### 4.8 用例生成层：`casegen_routes.py` + `utils/casegen/` + `creator_store.py`

职责：

- **`frontend/src/pages/casegen/CaseGenPage.tsx`**：用例生成向导（基本信息 → 平台配置 → Sensors 配置 → 功能测试 → 压力测试 → 稳定性测试 → 故障测试 → 生成与预览 → 导出）
- **`frontend/src/utils/casegen/`**：前端按平台配置与勾选结果生成功能 / 压力 / 稳定性 / 故障测试用例，包含 mask 计算、模板编辑与用例 ID 编排
- **`backend/app/api/casegen_routes.py`**（前缀 `/api/casegen`）：
  - `POST /platform-config/parse`、`POST /sensor-config/parse`：解析平台 JSON / Sensor 配置文件
  - `POST /export-cases`：把生成的用例写入 xlsx 模板并生成下载文件
  - `POST /unit-test/source-scan`、`/unit-test/divide-modules`、`/unit-test/generate-scaffold`：单元测试源码扫描、AI 模块划分、测试目录脚手架
  - `GET /download/{filename}`：下载导出文件
- **`backend/app/core/creator_store.py`**：用例项目 / ASPICE 项目共用存储（每个项目一个目录 `runtime/creator_projects/<项目名>/`，旧 `<project_id>/` 目录兼容读取），另有 `project_schema.py`、`platform_store.py` 统一项目与平台配置结构
- **`backend/app/api/unit_run_routes.py` / `unit_report_routes.py` / `integration_routes.py` / `integration_report_routes.py`**：单元测试与集成测试的扫描、运行、报告

#### 平台配置驱动

```
平台配置文件（predev_mixgroup_platform.json 等）
  │ POST /api/casegen/platform-config/parse
  ▼
PlatformConfig（camera / 模组 / 通道 / 配置项）
  │ 前端表单选择功能测试 / 压力测试 / 稳定性测试 / 故障测试项
  ▼
utils/casegen/*.ts 生成 GeneratedCase[]（含 -m mask、起流命令、预期结果）
  │ POST /api/casegen/export-cases
  ▼
按模板写入「功能测试 / 压力测试 / 稳定性测试」等 Sheet → xlsx 下载
```

> 用例骨架生成已从后端 `case_generator.py` 迁移为前端 `utils/casegen/` 生成 + 后端模板导出；旧版 A1→A5 问答 / 覆盖矩阵向导已不再使用。

#### 与执行侧规范对齐

生成的用例需要能被执行侧解析出明确判定要素：产物后缀（`.raw`/`.yuv`）、帧率数值、日志关键字、无报错声明等；执行时结果判定统一走 AI（规则引擎判定已弃用）。

---

### 4.9 ASPICE 文档生成层

ASPICE 文档模块是 v4.0.0 新增的核心功能，覆盖 Automotive SPICE SWE.1/SWE.2/SWE.3 三个过程的文档生成。

#### 4.9.1 API 层：`backend/app/api/aspice_routes.py`

职责：

- ASPICE 项目 CRUD（创建/查询/删除）
- SWE.1 需求保存/校验/导出（含 R1 回灌 API：源文件上传/预览/确认/模板管理）
- SWE.2 架构数据保存/生成/导出（含 AI 函数简介补全）
- SWE.3 详细设计数据保存/生成/导出（含工程扫描/聚焦函数/AI 增强）
- 与 creator 模块共享同一项目实体（`runtime/creator_projects/<项目名>/project.json`）

#### 4.9.2 数据模型层：`backend/app/schemas/aspice/`

采用 Pydantic 模型作为"单一来源"，同时服务于后端渲染校验、API 响应模型、前端类型生成：

| 文件 | 核心模型 | 用途 |
|---|---|---|
| swe1_schema.py | Requirement / SourceFile / ColumnMapping / MappingTemplate / ParsedRow | SWE.1 需求/源文件/列映射/回灌 API |
| swe2_schema.py | Swe2Context / Component / InterfaceItem / SoftwareDesign / Integration | SWE.2 模板渲染上下文（1:1 对应 docx 模板变量） |
| swe3_schema.py | Swe3Data / Swe3Module / Swe3Class / Swe3Function | SWE.3 详细设计数据 |

#### 4.9.3 文档生成层

| 模块 | 职责 |
|---|---|
| arch_generator.py | SWE.2 架构文档生成器：把 project dict 规整成 Swe2Context，处理接口分组、文档元信息、集成原则合并、模块图 PlantUML 嵌入 |
| arch_sections.py | SWE.2 规则预置层：术语表/假设/集成原则/组件功能描述模板/模块分流策略（auto_all/modified_only/manual） |
| aspice_adapter.py | ASPICE ↔ skill project.json 适配器：把 creator project 的 aspice 段转为 skill 脚本期望的六块结构 |
| aspice_validate.py | SWE.1 校验引擎：V01-V19 规则（ID 格式/枚举值/SRS 覆盖/模板容量/下游映射覆盖等） |
| template_engine.py | docxtpl 模板引擎：加载模板 → 渲染 context → PlantUML 编码/下载/嵌入 → PNG 降采样（最长边 ≤1600px）→ 返回 BytesIO |
| swe1_ingest.py | SWE.1 需求回灌解析器：解析 Excel/Word 需求表，识别 header/group/main/sub/coverage 五种行类型，输出 ParsedRow 列表 |
| mapping_template_store.py | SWE.1 列映射模板跨项目存盘：header_fingerprint 精确匹配 → 自动套用；未命中走 infer_mapping 推断 |

#### 4.9.4 SWE.1 回灌架构（R1 重构）

核心设计转变：80% 场景为工程师已处理好的需求表 → 结构化回灌；20% 场景为客户原始文档 → AI 解析。

```
上传源文件 → 解析预览（A2）→ 列映射选择/模板套用（A3）→ 行类型确认（A4）→ 冲突处理（A5）→ 入库（A6）
     │              │              │                  │              │            │
     ▼              ▼              ▼                  ▼              ▼            ▼
  file_id      ParsedRow[]   ColumnMapping[]   row_type 规则   conflict_resolution  requirements[]
```

- **四种行类型**：header（列头）、group（分组行，缓存 current_module）、main/sub（OR 列含 PREDEV_ → 入库）、coverage（OR=NA 且含"已覆盖"→ review_status=note）
- **合并单元格处理**：子需求行自动继承父行 col 1-6 字段
- **列映射模板**：header_fingerprint（列头 md5）精确匹配 → 自动套用；未命中走规则推断
- **冲突检测**：与本项目已有 req_id 冲突时标记 conflict_with_existing，支持 overwrite/skip/mark_pending 三种策略

#### 4.9.5 SWE.2 架构文档生成

```
前端编辑（Swe2Step）→ 保存 project.json → 导出时 _build_swe2_context() → Swe2Context → docxtpl 渲染 → docx
```

关键设计决策：

- **接口按 source 文件分组**：`_group_interfaces_by_file()` 将几百行接口按来源文件归拢，模板在每组前输出「── 文件名 (N) ──」小标题
- **文档元信息独立**：doc_meta（版本号/公司/修订人）独立于 project.meta，前端可单独编辑，留空回落 project.meta
- **集成原则按 key 合并**：用户覆盖的 description 优先，未覆盖的回落到 DEFAULT_INTEGRATION_PRINCIPLES
- **模块图保留原图**：用户未填 module_diagram_plantuml 时，模板里的原始架构图 PNG 保留不动
- **组件 enabled 开关**：false 时整个 §4.X（标题+表+时序图）都不渲染
- **Camera Security 三态**：full（全章）/ manual_brief（仅功能描述+安全目标）/ disabled（整章不出）
- **9 组件**：A001~A009（Serializer/Deserializer/EEPROM/CameraModule/nvsipl_camera/nvsipl_multicast/PMIC/CameraSecurity/Campwr）

#### 4.9.6 AI 函数简介补全

`AIService.generate_func_briefs()` 为组件接口函数生成一句话中文功能简介：

- 按 batch_size 切片，防止长回复截断
- 单批失败不影响其他批
- 不做结果缓存：每次调用都真实请求模型
- 新增 `func_brief` prompt 模板

---

## 5. 前端架构设计

前端以单页面工作台为中心，将配置、执行、日志和结果展示集中到一个页面中。

### 5.1 页面入口：`frontend/src/App.tsx`

职责：

- 定义路由
- 将首页路由到 `Dashboard`
- 使用统一布局组件承载内容

当前前端路由非常轻量，说明系统仍处于**单工作台模式**。

### 5.2 布局层：`frontend/src/components/Layout.tsx`

职责：

- 提供顶部导航与统一容器
- 承载主内容页面

当前布局较轻，主要解决页面外壳和导航问题。

### 5.3 API 访问层：`frontend/src/api/axios.ts`

职责：

- 基于 Axios 创建统一请求实例
- 封装上传、查询、执行、下载、配置读写等 REST 调用

这是前端的**同步通信入口**。

### 5.4 WebSocket Hook：`frontend/src/hooks/useWebSocket.ts`

职责：

- 建立 WebSocket 连接
- 监听后端实时事件
- 将事件分发给 store
- 发送停止执行和人工确认响应

#### 设计模式

该模块体现了“**命令走 REST，状态走 WebSocket**”的通信设计：

- 上传/启动/保存配置/下载 → REST
- 日志/进度/执行结束/人工确认 → WebSocket

### 5.5 状态管理层：`frontend/src/stores/useStore.ts`

职责：

- 集中管理页面全局状态
- 保存用例列表、Sheet、日志、进度、连接状态、执行状态、配置对象、人工确认请求
- 提供状态更新方法

#### 设计特点

- 使用 Zustand 实现轻量级全局 store
- 将 UI 状态与业务状态统一放入单仓库
- 适合中小型单页工具项目

### 5.6 主工作台：`frontend/src/pages/Dashboard.tsx`

职责：

- Excel 上传
- 启动/停止执行
- SSH / 工作区配置维护
- 用例展示
- 执行统计
- 实时日志显示
- 人工确认交互
- 结果下载

#### 当前特点

- 页面功能完整，具备业务闭环
- 组件职责较重，属于“单页面集中式控制台”
- 适合作为 MVP 或内部工具界面

---

## 6. 关键业务流程

### 6.1 测试用例导入流程

1. 前端上传 Excel 文件
2. 后端保存文件到 `uploads/`
3. `ExcelHandler.load()` 解析工作簿
4. 生成 `TestCase` 列表并存入当前 session（`request.state.session.test_cases`）
5. 前端调用 `/cases` 获取用例并展示

### 6.2 测试执行流程

1. 前端点击“开始执行”
2. 后端校验是否已有任务、是否上传用例、是否配置 SSH
3. 后端创建后台任务 `_run_execution()`
4. 创建 `SSHManager`
5. 创建 `ExecutorAdapter`
6. 逐条执行测试用例
7. 通过 WebSocket 推送进度、日志和结果
8. 执行结束后回写 Excel
9. 前端可下载结果文件

### 6.3 人工确认流程

1. 测试步骤中出现 `MANUAL_CONFIRM ...`
2. 后端通过 WebSocket 广播人工确认请求
3. 前端展示确认提示
4. 用户点击确认/取消
5. 前端通过 WebSocket 发送确认结果
6. 后端唤醒等待事件并继续执行

### 6.4 用例生成流程

```
基本信息 → 平台配置 → Sensors → 功能/压力/稳定性/故障测试配置 → 生成与预览 → 导出 xlsx
   │           │          │                 │                       │            │
   ▼           ▼          ▼                 ▼                       ▼            ▼
BasicInfo   Platform    Sensor        FunctionalGenStep       CasePreview   POST /api/casegen/export-cases
Step        Step        Step          StressGenStep          Step          → download/{filename}
                                      StabilityGenStep
                                      FaultGenStep
```

1. 用户在 `CaseGenPage` 填写基本信息，选择平台配置文件与 Sensor 配置文件（后端 `/api/casegen/platform-config/parse`、`/sensor-config/parse` 解析）
2. 在功能 / 压力 / 稳定性 / 故障测试各步骤中勾选测试项；前端 `utils/casegen/*.ts` 根据平台配置计算 `-m` mask 并生成用例骨架
3. 用户在「生成与预览」步骤检查、编辑生成结果
4. 点击导出，前端调用 `POST /api/casegen/export-cases`，后端按模板写入对应 Sheet 并返回下载文件名
5. 用户也可使用「用例合并」（`/api/merge`）把另一个 `case.xlsx` 的勾选行追加到主用例末尾
6. 导出的 xlsx 可直接上传到执行侧，经 `ExcelHandler.load()` 解析后执行

---

## 7. 模块关系图

以下关系图描述系统主要模块之间的依赖和交互。

### 7.1 系统模块关系图

```mermaid
graph TD
    U[用户] --> Layout[前端 Layout 导航]

    Layout --> Dashboard[执行管理 Dashboard]
    Layout --> CodeAnalysis[代码分析模块]
    Layout --> Creator[用例创建向导]
    Layout --> ASPICE[ASPICE 文档向导]

    Dashboard --> Store[Zustand Store]
    Dashboard --> Api[Axios API]
    Dashboard --> WsHook[useWebSocket Hook]

    CodeAnalysis --> ClassDiag[类图分析页]
    CodeAnalysis --> SeqDiag[函数时序图页]
    CodeAnalysis --> Flowchart[函数流程图页]

    ASPICE --> Swe1[Swe1Step 需求分析]
    ASPICE --> Swe2[Swe2Step 架构设计]
    ASPICE --> Swe3[Swe3Step 详细设计]

    Api --> Rest[FastAPI REST API]
    WsHook --> WsEndpoint[WebSocket /ws]

    Rest --> SessionStore[SessionStore 多会话注册表]
    Rest --> ExcelHandler[ExcelHandler]
    Rest --> Executor[ExecutorAdapter]
    Rest --> ClassDiagRoutes[classdiag_routes.py]
    Rest --> SeqDiagRoutes[seqdiag_routes.py]
    Rest --> AspiceRoutes[aspice_routes.py]
    Rest --> PlantUmlRoutes[plantuml_routes.py]

    WsEndpoint --> WsManager[SessionWSManager per-session]
    Executor --> WsManager
    Executor --> SSH[SSHManager]

    ClassDiagRoutes --> ClassDiagStore[classdiag_store.py]
    ClassDiagRoutes --> CppClassParser[cpp_class_parser.py]

    SeqDiagRoutes --> SeqDiagStore[seqdiag_store.py]
    SeqDiagRoutes --> CppSeqParser[cpp_seq_parser.py]
    SeqDiagRoutes --> SeqUmlEmit[seq_uml_emit.py]

    AspiceRoutes --> Swe1Ingest[swe1_ingest.py]
    AspiceRoutes --> ArchGenerator[arch_generator.py]
    AspiceRoutes --> AspiceAdapter[aspice_adapter.py]
    AspiceRoutes --> TemplateEngine[template_engine.py]

    SSH --> Target[远端目标设备]
    WsManager --> Dashboard
```

### 7.2 后端模块依赖关系图

```mermaid
graph LR
    Main[main.py] --> Routes[routes.py]
    Main --> CasegenRoutes[casegen_routes.py]
    Main --> ClassDiagRoutes[classdiag_routes.py]
    Main --> SeqDiagRoutes[seqdiag_routes.py]
    Main --> AspiceRoutes[aspice_routes.py]
    Main --> PlantUmlRoutes[plantuml_routes.py]
    Main --> SessionStore[session_store.py]
    Main --> WsManager[websocket/session_ws_manager.py]

    Routes --> TestCase[test_case.py]
    Routes --> Excel[excel_handler.py]
    Routes --> Executor[executor_adapter.py]
    Routes --> SSH[ssh_manager.py]

    ClassDiagRoutes --> ClassDiagStore[classdiag_store.py]
    ClassDiagRoutes --> CppClassParser[cpp_class_parser.py]
    ClassDiagRoutes --> ZipUtils[zip_utils.py]

    SeqDiagRoutes --> SeqDiagStore[seqdiag_store.py]
    SeqDiagRoutes --> CppSeqParser[cpp_seq_parser.py]
    SeqDiagRoutes --> SeqUmlEmit[seq_uml_emit.py]

    AspiceRoutes --> Swe1Ingest[swe1_ingest.py]
    AspiceRoutes --> ArchGenerator[arch_generator.py]
    AspiceRoutes --> ArchSections[arch_sections.py]
    AspiceRoutes --> AspiceAdapter[aspice_adapter.py]
    AspiceRoutes --> AspiceValidate[aspice_validate.py]
    AspiceRoutes --> TemplateEngine[template_engine.py]
    AspiceRoutes --> MappingTplStore[mapping_template_store.py]
    AspiceRoutes --> AiService[ai/service.py]

    ArchGenerator --> Swe1Schema[swe1_schema.py]
    ArchGenerator --> Swe2Schema[swe2_schema.py]
    ArchGenerator --> Swe3Schema[swe3_schema.py]

    AiService --> FuncBrief[func_brief.py]
    AiService --> Swe3Augment[swe3_augment.py]

    Executor --> SSH
    Executor --> TestCase
    Executor --> WsManager
    Excel --> TestCase
```

### 7.3 前端模块依赖关系图

```mermaid
graph LR
    App[App.tsx] --> Layout[Layout.tsx]

    Layout --> Dashboard[Dashboard.tsx]
    Layout --> ClassDiagProjects[classdiag/ProjectsPage]
    Layout --> ClassDiagWorkspace[classdiag/WorkspacePage]
    Layout --> SeqDiagProjects[seqdiag/ProjectsPage]
    Layout --> SeqDiagWorkspace[seqdiag/WorkspacePage]
    Layout --> Flowchart[flowchart/FlowchartPage]
    Layout --> CaseGen[casegen/CaseGenPage.tsx]
    Layout --> ASPICE[aspice/ASPICEWizard]

    Dashboard --> Store[useStore.ts]
    Dashboard --> Axios[api/axios.ts]
    Dashboard --> WsHook[hooks/useWebSocket.ts]

    ClassDiagWorkspace --> ClassDiagApi[api/classDiagApi.ts]
    SeqDiagWorkspace --> SeqDiagApi[api/seqDiagApi.ts]
    ASPICE --> AspiceApi[api/aspiceApi.ts]

    ClassDiagApi --> ClassDiagTypes[types/classDiag.ts]
    SeqDiagApi --> SeqDiagTypes[types/seqDiag.ts]
    AspiceApi --> AspiceTypes[types/aspice.ts]

    ASPICE --> Swe1Step[Swe1Step.tsx]
    ASPICE --> Swe2Step[Swe2Step.tsx]
    ASPICE --> Swe3Step[Swe3Step.tsx]

    Swe1Step --> Swe1Sub[swe1/子组件]
    Swe2Step --> Swe2Sub[swe2/子组件]
    Swe3Step --> Swe3Sub[swe3/子组件]

    WsHook --> Store
    Axios --> Store
```

---

## 8. 时序图说明

### 8.1 上传 Excel 时序图

```mermaid
sequenceDiagram
    participant User as 用户
    participant FE as 前端 Dashboard
    participant API as FastAPI Routes
    participant EH as ExcelHandler
    participant STATE as SessionState

    User->>FE: 选择并上传 Excel
    FE->>API: POST /api/excel/upload
    API->>API: 保存文件到 uploads/
    API->>EH: load(file_path)
    EH-->>API: 返回 TestCase 列表
    API->>STATE: 保存 test_cases / excel_path
    API-->>FE: 上传成功 + sheets + case_count
    FE->>API: GET /api/cases
    API-->>FE: 返回用例列表
    FE->>FE: 展示表格与统计
```

### 8.2 执行测试时序图

```mermaid
sequenceDiagram
    participant User as 用户
    participant FE as 前端 Dashboard
    participant API as FastAPI Routes
    participant STATE as SessionState
    participant EXEC as ExecutorAdapter
    participant SSH as SSHManager
    participant WS as ConnectionManager
    participant Target as 目标设备
    participant EH as ExcelHandler

    User->>FE: 点击开始执行
    FE->>API: POST /api/execute/start
    API->>STATE: 校验 test_cases / ssh_config / is_running
    API->>API: asyncio.create_task(_run_execution)
    API-->>FE: 返回“执行已启动”

    API->>SSH: connect()
    SSH->>Target: 建立 SSH 连接
    Target-->>SSH: 连接结果

    API->>EXEC: 创建执行器并执行 execute_all()
    loop 对每条已选用例
        EXEC->>WS: send_progress()
        EXEC->>SSH: execute(test_steps)
        SSH->>Target: 执行远程命令
        Target-->>SSH: stdout / stderr / exit_code
        EXEC->>WS: send_log() / send_case_complete()
    end

    API->>EH: load(excel_path)
    API->>EH: save_results(cases, excel_path)
    API->>WS: send_execution_finished(results)
    WS-->>FE: 推送执行完成事件
    FE->>FE: 刷新运行状态与进度显示
```

### 8.3 人工确认时序图

```mermaid
sequenceDiagram
    participant EXEC as ExecutorAdapter
    participant WS as ConnectionManager
    participant FE as 前端 Dashboard
    participant User as 用户

    EXEC->>WS: request_manual_confirm(step_desc)
    WS-->>FE: manual_confirm_request
    FE-->>User: 展示确认提示
    User->>FE: 点击确认/取消
    FE->>WS: confirm_response(confirm_id, result)
    WS-->>EXEC: asyncio.Event.set()
    EXEC->>EXEC: 继续/终止当前用例执行
```

### 8.4 SWE.1 需求回灌时序图

```mermaid
sequenceDiagram
    participant User as 用户
    participant FE as Swe1Step
    participant API as aspice_routes.py
    participant Ingest as swe1_ingest.py
    participant MapStore as mapping_template_store.py
    participant Validate as aspice_validate.py
    participant Store as creator_store.py

    User->>FE: 上传需求源文件（Excel/Word）
    FE->>API: POST /api/aspice/swe1/ingest/upload
    API->>Ingest: parse_source_file(file_path)
    Ingest-->>API: ParsedRow[]（header/group/main/sub/coverage）
    API-->>FE: 返回预览数据

    User->>FE: 选择列映射模板 / 新建映射
    FE->>API: POST /api/aspice/swe1/ingest/preview
    API->>MapStore: 按 header_fingerprint 匹配模板
    alt 模板命中
        MapStore-->>API: 自动套用 ColumnMapping
    else 模板未命中
        API->>API: infer_mapping() 规则推断
    end
    API-->>FE: 返回映射后预览

    User->>FE: 确认行类型与冲突处理策略
    FE->>API: POST /api/aspice/swe1/ingest/confirm
    API->>Validate: validate_requirements(rows)
    Validate-->>API: V01-V19 校验结果
    API->>Store: save_requirements(project_id, rows)
    Store-->>API: success
    API-->>FE: 返回回灌结果
    FE->>FE: 刷新需求台账
```

### 8.5 SWE.2 架构文档生成时序图

```mermaid
sequenceDiagram
    participant User as 用户
    participant FE as Swe2Step
    participant API as aspice_routes.py
    participant Store as creator_store.py
    participant Generator as arch_generator.py
    participant Sections as arch_sections.py
    participant AI as ai/service.py
    participant Template as template_engine.py
    participant PlantUML as PlantUML 服务

    User->>FE: 填写架构信息（组件/接口/场景/集成原则）
    FE->>API: POST /api/aspice/swe2/save
    API->>Store: save_project(project_id, data)

    User->>FE: 点击"AI 补全函数简介"
    FE->>API: POST /api/aspice/swe2/func-briefs
    API->>AI: generate_func_briefs(components)
    AI->>AI: 按 batch_size 切片调用
    AI-->>API: 函数简介结果
    API-->>FE: 返回补全后的组件数据

    User->>FE: 点击"导出架构设计书"
    FE->>API: POST /api/aspice/swe2/generate
    API->>Store: load_project(project_id)
    API->>Generator: _build_swe2_context(project)
    Generator->>Sections: 加载术语/假设/集成原则
    Generator->>Generator: _group_interfaces_by_file()
    Generator->>PlantUML: 编码模块图 → PNG
    Generator->>Template: render_docx(Swe2Context)
    Template->>Template: PlantUML 嵌入 + PNG 降采样
    Template-->>API: docx BytesIO
    API-->>FE: 下载架构设计书 docx
```

### 8.6 SWE.3 详细设计生成时序图

```mermaid
sequenceDiagram
    participant User as 用户
    participant FE as Swe3Step
    participant API as aspice_routes.py
    participant Store as creator_store.py
    participant AI as ai/service.py
    participant Template as template_engine.py

    User->>FE: 上传工程源码 zip
    FE->>API: POST /api/aspice/swe3/scan
    API->>API: 解析模块/类/函数/类型
    API->>Store: save_scan_result(project_id, scan_data)
    API-->>FE: 返回扫描结果

    User->>FE: 选择聚焦函数 + 编辑模块信息
    FE->>API: POST /api/aspice/swe3/save
    API->>Store: save_project(project_id, data)

    User->>FE: 点击"AI 增强"
    FE->>API: POST /api/aspice/swe3/augment
    API->>AI: augment_function_details(focus_functions)
    AI-->>API: 增强后的函数描述
    API-->>FE: 返回增强数据

    User->>FE: 点击"导出详细设计书"
    FE->>API: POST /api/aspice/swe3/generate
    API->>Store: load_project(project_id)
    API->>Template: render_docx(Swe3Data)
    Template-->>API: docx BytesIO
    API-->>FE: 下载详细设计书 docx
```

### 8.7 类图分析时序图

```mermaid
sequenceDiagram
    participant User as 用户
    participant FE as classdiag/WorkspacePage
    participant API as classdiag_routes.py
    participant Store as classdiag_store.py
    participant Parser as cpp_class_parser.py

    User->>FE: 上传 C++ 工程 zip
    FE->>API: POST /api/classdiag/upload
    API->>Parser: parse(zip_path)
    Parser-->>API: 类结构列表
    API->>Store: save_project(project_id, data)
    API-->>FE: 返回解析结果
    FE->>FE: 展示类关系图与导航
```

### 8.8 函数时序图生成时序图

```mermaid
sequenceDiagram
    participant User as 用户
    participant FE as seqdiag/WorkspacePage
    participant API as seqdiag_routes.py
    participant Store as seqdiag_store.py
    participant Parser as cpp_seq_parser.py
    participant Emitter as seq_uml_emit.py
    participant PlantUML as PlantUML 服务

    User->>FE: 上传 C++ 工程 zip
    FE->>API: POST /api/seqdiag/upload
    API->>Parser: parse(zip_path)
    Parser-->>API: 函数/调用链数据
    API->>Store: save_project(project_id, data)

    User->>FE: 选择目标函数
    FE->>API: POST /api/seqdiag/generate
    API->>Emitter: emit_plantuml(call_chain)
    Emitter-->>API: PlantUML 编码
    API->>PlantUML: 渲染 PNG
    PlantUML-->>API: PNG 图片
    API-->>FE: 返回时序图
```

---

## 9. 数据流说明

### 9.1 静态配置数据

- SSH 配置：前端填写后通过 REST 发给后端，按 session 持久化到 `config_store.py`（JSON 文件）
- 工作区配置：前端填写后通过 REST 发给后端，按 session 持久化
- ASPICE / 用例创建项目数据：持久化到 `runtime/creator_projects/<项目名>/`（同名项目追加 ` (2)` 等序号，项目改名保存时目录随之重命名；旧 `<project_id>/` 目录仍兼容读取）（每个项目独立文件夹；`project.json` 存项目本体，`output/`、`swe1_sources/`、`swe3/`、`test_cases/`、`test_runs/`、`case_images/`、`case_logs/`、`logs/` 存该项目全部分析与执行数据；旧全局 `runtime/history.db`、`runtime/case_images`、`runtime/case_logs` 仅作 legacy 兼容读取）
- 代码分析项目数据：持久化到 `runtime/classdiag_projects/` 和 `runtime/seqdiag_projects/`
- SWE.1 列映射模板：持久化到 `runtime/swe1_mapping_templates/`

### 9.2 动态执行数据

- 测试用例：由 Excel 解析而来，存储在 per-session 的 `SessionStore` 中
- 执行日志：执行期间写入 `logs/` 文件（绑定项目时写入 `<项目目录>/logs/<session_id>/`，归档 / 过程日志与图片同样落入项目目录），并通过 per-session WebSocket 推送到前端
- 执行历史 / 报告：绑定项目时写入 `<项目目录>/test_runs/history.db`，结果 Excel 留存到 `<项目目录>/test_runs/<run_id>/`；无项目归属的历史仍写全局 `runtime/history.db`
- 执行进度：由执行器逐条推送
- 执行结果：保存在 session 状态中，并最终写回 Excel

### 9.3 通信模式

| 类型 | 通道 | 用途 |
|---|---|---|
| 请求/响应 | REST | 上传、配置、启动、下载、查询 |
| 实时事件 | WebSocket | 日志、进度、执行完成、人工确认 |

---

## 10. 横切关注点

本节用于补充那些不属于单一模块、但会贯穿系统整体设计的关键问题。

### 10.1 配置管理

当前系统配置主要包括两类：

- **SSHConfig**：用于连接目标设备
- **WorkspaceConfig**：用于控制测试执行上下文

现状：

- 前端通过表单采集配置，后端通过 REST 接收
- 配置由 `config_store.py` 以 JSON 文件持久化到 `backend/runtime/`（SSH / 工作区配置按 session 存放，AI 配置全局存放），重启后不会丢失
- 多会话之间由 `SessionStore` 按 session 隔离

影响：

- 前后端字段需要强约束同步
- 运行时数据目录（`backend/runtime/`）已加入 `.gitignore`，包含密码类配置，不能提交到仓库

### 10.2 日志与可观测性

系统当前具备基础可观测性：

- 后端执行过程产生日志文件
- WebSocket 将关键日志推送到前端
- 前端可观察执行进度、当前用例、连接状态、完成结果

后续若进一步正式化，建议补充：

- 统一日志级别与格式
- 为执行任务引入唯一标识
- 将 API 错误、连接异常与执行异常做结构化输出

### 10.3 异常处理

当前异常处理以“请求时报错 + 前端 message 提示 + 执行中日志反馈”为主，属于内部工具常见做法。其特点是简单直接，但正式化后建议增加：

- 明确的错误码模型
- 配置错误 / 执行错误 / 系统错误分层
- WebSocket 断连重试与恢复策略说明

### 10.4 安全性

当前系统主要服务于内网或受控环境，安全设计相对轻量。现阶段关注点包括：

- SSH 密码类敏感信息的保存方式
- WebSocket 与 REST 的访问控制
- 上传文件类型与内容校验
- 日志中敏感输出的脱敏处理

当前实现更偏“内部可信环境”假设，若外部化部署，需要补充认证、鉴权与安全审计。

### 10.5 并发与状态一致性

v4.0.0 引入多会话隔离机制：

- **SessionStore**：每个浏览器标签页通过 `X-Session-ID` 请求头标识，拥有独立的 SSH 配置、用例列表、执行状态
- **SessionWSManager**：每个 session 拥有独立的 WebSocket 连接管理器，事件广播按 session 隔离
- **per-session 状态**：每个 session 持有独立的 `SessionState`，不同标签页的执行任务互不干扰

当前限制：

- 同一 session 内仍然串行执行（同一时刻只有一个主要执行任务）
- 未引入数据库，状态持久化依赖 JSON 文件
- 横向扩展仍受限（多实例部署需要共享状态方案）

---

## 11. 当前设计优点

1. **业务闭环完整**：从用例导入到结果导出已形成闭环
2. **技术路径合理**：FastAPI + WebSocket 适配实时任务场景
3. **Excel 兼容能力强**：适合承接已有测试资产
4. **支持半自动流程**：人工确认机制符合真实测试场景
5. **实现简单直接**：便于快速落地和内部使用

---

## 12. 当前设计风险与改进方向

### 12.1 前后端模型不一致

当前前后端在 `SSHConfig`、`WorkspaceConfig` 字段上存在不一致，属于接口契约漂移问题，可能导致：

- 表单字段无法完整生效
- 运行时属性缺失
- 配置含义不统一

### 12.2 运行态无数据库

多会话隔离已由 `SessionStore` 解决，但运行态仍以「内存 + JSON 文件」为主，存在限制：

- 用例列表等会话运行态只保存在内存中，重启即丢失（配置已持久化到 `backend/runtime/`）
- 未引入数据库，横向扩展（多实例部署）需要共享状态方案

### 12.3 执行状态命名不统一

状态值存在 `PASS/FAIL`、`Pass/Fail`、`NT` 混用现象，会影响：

- 前端统计
- 标签展示
- Excel 着色

### 12.4 前端页面职责过重

`Dashboard.tsx` 集中了过多职责，建议后续拆分为：

- Toolbar
- CaseTable
- LogPanel
- ProgressPanel
- ConfirmPanel
- ConfigModal

> 已解决的历史问题：WebSocket 地址已改为跟随 `window.location`（自动适配 HTTPS / wss / 反向代理）；全局 `app_state` 已由 per-session `SessionStore` 取代。

---

## 13. 关键架构决策记录（ADR 摘要）

本节以摘要形式记录当前架构中的关键决策，便于后续维护时理解“为什么这样设计”。

### ADR-001：采用前后端分离 Web 架构承载测试执行平台

- **决策**：前端使用 React，后端使用 FastAPI
- **原因**：便于将桌面执行能力迁移到 Web，降低客户端安装依赖
- **代价**：前后端契约、状态同步与实时通信复杂度上升

### ADR-002：保留 Excel 作为测试资产主载体

- **决策**：不引入测试用例数据库建模，继续围绕 Excel 导入/导出展开
- **原因**：兼容现有资产、降低迁移成本、符合实际测试团队习惯
- **代价**：模型规范性、数据一致性和检索能力弱于数据库方案

### ADR-003：执行过程采用 REST + WebSocket 双通道设计

- **决策**：命令与查询走 REST，运行态反馈走 WebSocket
- **原因**：兼顾接口清晰度与实时性
- **代价**：需要维护两套通信边界与前端状态同步逻辑

### ADR-004：执行链路以串行单任务为主

- **决策**：当前版本优先支持单任务、逐条执行
- **原因**：逻辑简单、易控、与人工确认模式兼容
- **代价**：吞吐受限，不适合大规模并发执行

### ADR-005：运行态按 session 暂存于内存，配置落 JSON 文件

- **决策**：使用 `SessionStore` 的 `SessionState` 作为 per-session 状态容器；SSH / 工作区 / AI 配置以 JSON 文件持久化到 `backend/runtime/`
- **原因**：快速实现、降低外部依赖、适合内网多标签页并行测试
- **代价**：用例列表等运行态重启即失效；无数据库，不适合多实例横向扩展

---

## 14. 建议的演进路径

建议按以下优先级演进：

### P1：统一接口契约

- 对齐前后端 `SSHConfig`
- 对齐前后端 `WorkspaceConfig`
- 统一状态值枚举

### P2：增强运行态管理

- 将配置持久化到 JSON 或 SQLite
- 为执行任务引入 `task_id`
- 支持更明确的任务生命周期管理

### P3：优化前端结构

- 拆分 Dashboard
- 优化表格选择与筛选能力
- 支持按 Sheet / 类别过滤执行

### P4：提升部署适配性

- WebSocket 地址动态推导
- 更清晰的前后端环境配置
- 完善日志和异常处理

---

## 15. 分阶段落地建议

为便于从“可用版本”平滑升级到“可维护版本”，建议按阶段推进：

### 阶段 1：契约治理

目标：解决最容易导致运行问题的结构性风险。

- 统一前后端配置模型
- 统一状态枚举和事件命名
- 补充接口字段说明
- 统一错误提示格式

### 阶段 2：结构治理

目标：降低代码耦合和维护成本。

- 拆分 Dashboard 页面组件
- 为执行器引入更清晰的任务上下文对象
- 收敛日志、状态、配置更新入口

### 阶段 3：运行治理

目标：增强系统可靠性与可运维性。

- 引入持久化配置存储
- 引入 `task_id` 与任务生命周期管理
- 强化异常恢复、断连处理、日志追踪能力

### 阶段 4：平台化扩展

目标：为多用户、多任务、多环境场景做准备。

- 多用户会话隔离
- 多任务执行队列
- 更细粒度权限控制
- 更标准化结果存储与报表输出

---

## 16. 术语表

| 术语 | 说明 |
|---|---|
| TestCase | 从 Excel 中解析出的测试用例对象 |
| WorkspaceConfig | 测试执行上下文配置 |
| SSHConfig | 目标设备连接配置 |
| ExecutorAdapter | 用例执行编排器 |
| ExcelHandler | Excel 读取、解析与结果回写组件 |
| ConnectionManager | WebSocket 连接与实时事件管理器（已升级为 per-session） |
| SessionState | 单个 session 的完整状态容器（用例/配置/执行器/WebSocket 管理） |
| SessionStore | 多会话注册表，管理各标签页独立的 SSH/用例/配置状态 |
| SessionWSManager | 按 session 隔离的 WebSocket 管理器 |
| ASPICE | Automotive SPICE，汽车软件过程改进及能力评定标准 |
| SWE.1 | 软件需求分析过程（需求回灌/解析/校验/导出） |
| SWE.2 | 软件架构设计过程（架构文档生成/docx 渲染） |
| SWE.3 | 软件详细设计过程（类/函数级设计文档） |
| arch_generator | SWE.2 架构文档生成器，构建 docxtpl 渲染上下文 |
| arch_sections | SWE.2 规则预置层（术语/假设/集成原则/组件模板） |
| aspice_adapter | ASPICE ↔ skill project.json 结构适配器 |
| aspice_validate | SWE.1 校验引擎（V01-V19 规则，含下游覆盖检查） |
| template_engine | docxtpl 模板引擎（PlantUML 嵌入/图片降采样） |
| swe1_ingest | SWE.1 需求回灌解析器（Excel/Word → ParsedRow） |
| mapping_template_store | SWE.1 列映射模板跨项目存盘 |
| func_brief | AI 函数一句话功能简介补全 prompt |
| PlantUML | 文本描述的 UML 图渲染服务（本地/云端） |

---

## 17. 总结

当前工程是一套典型的**内部工具型 Web 测试执行系统**，核心竞争力并不在复杂平台化能力，而在于：

- 保留 Excel 测试资产
- 打通远程执行链路
- 提供实时可视化执行反馈
- 兼顾自动化与人工确认

从架构成熟度上看，它已经具备可用的业务闭环；从工程演进角度看，下一阶段最值得做的是：**统一模型契约、提升状态管理能力、降低页面耦合度。**
