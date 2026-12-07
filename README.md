# 测试执行管理系统 (Test Runner Web)

基于原 `demo_testcamera` 工程转换的 Web 版测试执行管理系统。当前版本：**v4.0.0**

## 技术栈

- **后端**: Python 3.10+ / FastAPI / WebSocket / Paramiko / openpyxl
- **前端**: React 18 / TypeScript / Vite / Ant Design / Zustand

## 项目结构

```
test_runner_web/
├── backend/
│   ├── app/
│   │   ├── main.py                   # FastAPI 入口 + session 中间件
│   │   ├── api/
│   │   │   ├── routes.py             # 执行管理 REST API
│   │   │   ├── casegen_routes.py     # 生成测试用例 API（平台配置解析）
│   │   │   ├── aspice_routes.py      # ASPICE 文档生成 REST API
│   │   │   ├── classdiag_routes.py   # 类图分析 REST API
│   │   │   ├── seqdiag_routes.py     # 函数时序图 REST API
│   │   │   └── plantuml_routes.py    # PlantUML 代理 API
│   │   ├── core/
│   │   │   ├── test_case.py          # 用例数据模型
│   │   │   ├── ssh_manager.py        # SSH 连接管理（直连/跳板机/sshpass 回退）
│   │   │   ├── executor_adapter.py   # 执行器适配（PTY 交互/故障测试/AI 判定）
│   │   │   ├── excel_handler.py      # Excel 读写
│   │   │   ├── expected_parser.py    # 预期结果解析（关键字/fps/file_check）
│   │   │   ├── session_store.py      # 多会话 session 注册表
│   │   │   ├── config_store.py       # 配置持久化（JSON）
│   │   │   ├── creator_store.py      # 用例创建项目存储
│   │   │   ├── classdiag_store.py    # 类图项目存储（runtime/classdiag_projects/）
│   │   │   ├── seqdiag_store.py      # 时序图项目存储（runtime/seqdiag_projects/）
│   │   │   ├── cpp_class_parser.py   # C++ 类结构解析器
│   │   │   ├── cpp_seq_parser.py     # C++ 函数/调用链解析器
│   │   │   ├── seq_uml_emit.py       # PlantUML 时序图生成器
│   │   │   ├── zip_utils.py          # 安全 zip 解压工具
│   │   │   ├── arch_generator.py     # SWE.2 架构文档生成器（docx 渲染上下文构建）
│   │   │   ├── arch_sections.py      # SWE.2 规则预置层（术语/假设/集成原则/组件模板）
│   │   │   ├── aspice_adapter.py     # ASPICE ↔ skill project.json 适配器
│   │   │   ├── aspice_validate.py    # SWE.1 校验引擎（V01-V19 规则）
│   │   │   ├── template_engine.py    # docxtpl 模板引擎（PlantUML 嵌入/图片降采样）
│   │   │   ├── swe1_ingest.py        # SWE.1 需求回灌解析器（Excel/Word → ParsedRow）
│   │   │   └── mapping_template_store.py  # SWE.1 列映射模板跨项目存盘
│   │   ├── schemas/aspice/           # ASPICE Pydantic 模型（单一来源）
│   │   │   ├── swe1_schema.py        # SWE.1 需求/源文件/列映射/回灌 API 模型
│   │   │   ├── swe2_schema.py        # SWE.2 架构文档渲染上下文模型
│   │   │   └── swe3_schema.py        # SWE.3 详细设计数据模型
│   │   ├── templates/aspice/         # docx 模板文件
│   │   │   ├── swe2_arch.docx        # SWE.2 架构&概要设计书模板
│   │   │   └── swe3_detail.docx      # SWE.3 详细设计书模板
│   │   ├── ai/                       # AI 能力层（判定/分析/报告/步骤解析/函数简介）
│   │   │   ├── service.py
│   │   │   ├── providers/            # anthropic / openai / ollama（按协议区分）
│   │   │   ├── prompts/              # judge / analyze / report / parse_steps / func_brief / swe3_augment
│   │   │   └── cache.py
│   │   └── websocket/
│   │       └── session_ws_manager.py  # per-session WebSocket 管理器
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── App.tsx                   # 路由
│   │   ├── api/                      # axios.ts + 各业务 API 封装
│   │   │   ├── aspiceApi.ts          # ASPICE 文档 API
│   │   │   ├── classDiagApi.ts       # 类图分析 API
│   │   │   └── seqDiagApi.ts         # 时序图 API
│   │   ├── components/
│   │   │   ├── Layout.tsx            # 顶部 Tab + 左侧 Sider 导航布局
│   │   │   ├── aspice/               # ASPICE 文档向导组件
│   │   │   │   ├── Swe1Step.tsx      # SWE.1 需求分析（源管理/回灌/台账）
│   │   │   │   ├── Swe2Step.tsx      # SWE.2 架构设计（9 组件/文档元信息/集成原则）
│   │   │   │   ├── Swe3Step.tsx      # SWE.3 详细设计（工程扫描/函数详情/模块组合）
│   │   │   │   ├── swe1/             # SWE.1 子组件（SourcesPanel/IngestWizard/RequirementsTable/TemplatesPanel）
│   │   │   │   ├── swe2/             # SWE.2 子组件（OverviewEditor/ModuleEditor/SoftwareDesignEditor 等 8 组件）
│   │   │   │   └── swe3/             # SWE.3 子组件（EngineeringScanner/FunctionDetailEditor/ModuleCompositionEditor 等 12 组件）
│   │   │   ├── casegen/              # 生成测试用例向导组件
│   │   │   ├── classdiag/            # 类图分析组件
│   │   │   ├── seqdiag/              # 时序图组件
│   │   │   └── flowchart/            # 流程图组件
│   │   ├── hooks/useWebSocket.ts
│   │   ├── pages/                    # Dashboard / Reports / History / 代码分析等
│   │   ├── stores/                   # useStore.ts + useAspiceStore.ts
│   │   └── types/                    # index.ts + aspice.ts + casegen.ts + classDiag.ts + seqDiag.ts
│   ├── package.json
│   └── vite.config.ts
├── docs/                             # 架构/图示/版本路线/使用说明
├── start.sh                          # 一键启动脚本（含依赖检测）
├── stop.sh
└── VERSION                           # 当前版本号
```

## 快速启动

```bash
cd test_runner_web
chmod +x start.sh
./start.sh
```

或分别启动：

```bash
# 后端
cd backend
source venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000

# 前端
cd frontend
npm install
npm run dev
```

访问 http://localhost:3000

---

## 功能模块

### 测试执行管理

1. **上传用例**: 上传 Excel 测试用例文件，上传后自动触发 AI 步骤智能解析
2. **配置管理**: SSH 连接配置（直连/跳板机，支持 sshpass 双密码回退）、工作区配置
3. **执行测试**: 通过 SSH 在目标设备上执行测试，支持 PTY 交互式命令和故障测试交错执行
4. **实时日志**: WebSocket 推送执行日志，每个标签页 session 隔离互不干扰；「板端实时日志」页（`/logs/board`）按终端并列实时展示板端原始输出，并展示当前用例信息，执行完成后可按终端回看已保存日志
5. **人工确认**: 需要人工判断的步骤弹窗确认
6. **AI 判定**: 规则引擎 + AI 语义判定（始终/不确定时/关闭三种模式）；AI 返回明确判定时**优先采用 AI 结果**，AI 不可用时回退规则引擎
7. **结果下载**: 下载测试结果 Excel + AI 报告；「备注」列的执行日志按终端分别渲染为图片（每个终端一张，纵向堆叠并标注终端名）
8. **历史记录**: 执行历史 + 报告管理 + 对比分析（支持批量选中/批量删除）

### 代码分析（「代码分析」统一 Tab）

三个子功能通过左侧 Sider 菜单切换，进入时默认落地到「类图分析」项目列表：

#### 类图分析（`/classdiag`）

- **项目管理**: 新建/删除 C++ 代码分析项目，每个项目持久化到 `runtime/classdiag_projects/<id>/`
- **源码上传**: 上传主源码 zip + 追加 include zip（安全解压，zip bomb 检测）
- **类图生成**: 输入类名（支持全限定名），后端扫描 `.h/.cpp` 提取类成员与继承关系，生成 PlantUML 类图 SVG
- **两阶段增强**: 可选 clang 增强模式，提升解析精度

#### 函数时序图（`/seqdiag`）

- **项目管理**: 新建/删除时序图项目，每个项目持久化到 `runtime/seqdiag_projects/<id>/`
- **源码上传**: 上传主源码 zip + 追加 include zip
- **时序图生成**: 输入函数全限定名（`ClassName::methodName`），后端扫描定位函数体、提取变量类型与调用链，生成 PlantUML 时序图 SVG
- **双函数展开**: 可选填函数 B，生成函数 A 调用函数 B 时展开 B 内部调用的详细交互图
- **多匹配处理**: 同名函数多处定义时返回 409 + 候选列表，点选后自动填回输入框重新提交

#### 函数流程图（`/flowchart`）

- 输入 C++ 函数代码，可视化生成函数控制流程图

### ASPICE 文档生成（v4.0.0 新增）

通过「ASPICE 文档」Tab 进入，按 SWE.1 → SWE.2 → SWE.3 顺序推进。三级的 ID 由同一套规则派生，串成一条可追溯链：

```
OR  {项目代号}_{序号:03d}          例 PREDEV_001
SWE.1  {OR}-R{序号:03d}            例 PREDEV_001-R001
SWE.2  {SWE.1}-A{序号:03d}         例 PREDEV_001-R001-A001
SWE.3  {SWE.2}-D{序号:03d}         例 PREDEV_001-R001-A001-D001
```

#### SWE.1 需求分析（`/aspice` → SWE.1）

- **项目代号**: ID 派生根，同一个项目下 SWE.1/2/3 的 ID 全部从它生成
- **需求源管理**: 上传 Excel 需求表（`.xlsx/.xls`，单文件 ≤ 50 MB），按 MD5 检测重复源；支持多源并存
- **需求回灌向导（A1→A6）**: 选出需求所在的 sheet → 列映射（20+ 目标字段，表头自动推断）→ 逐行预览与冲突处理（标待审 / 覆盖 / 跳过）→ 确认入库。分组行、子行、覆盖说明行自动识别，合并单元格自动展开
- **列映射模板**: 按表头指纹保存，相同列头的需求表再次导入时自动套用，省掉列映射步骤
- **需求台账**: 状态（已采纳/待评审/说明/驳回）、来源、模块三维筛选；按行查看 SWE.2 是否已引用（未映射标记）
- **AI 候选**: 直接粘贴客户原文或上传文档，AI 解析出的需求标为「待评审」，必须人工确认才计入台账
- **硬件拓扑 / KPI**: sensor 位置表，以及 KPI 非功能需求
- **校验（V01–V19）**: ID 格式与连续性、来源文档一致性、已删除行话术、分类/ASIL/优先级取值、SRS 章节覆盖、风险引用、日期先后、Excel/Word 导出回读一致性、模板容量上限、SWE.2 覆盖情况等
- **导出**: `{代号}_软件需求说明书.docx` + `{代号}_需求详细表.xlsx`

#### SWE.2 架构&概要设计（`/aspice` → SWE.2）

- **工程代码**: 与 SWE.3 共用 `engineering_src/`，目录直选（推断 SDK 路径）或上传 zip 兜底
- **文档元信息**: 文档版本号 / 归属公司 / 修订人
- **概述元数据**: 1.1 目的、1.2 范围、1.3 术语定义、1.4 参考文档、1.5 假设及依赖
- **SWE.1 → SWE.2 映射表**: 每条需求拆到关联组件行，SWE.2 ID 自动派生；支持导入已有映射表（`xlsx/xls/docx`）
- **§4 模块设计**: 9 个组件逐个编辑，每个组件可单独开关是否入文档；每组件含外部接口、内部接口、类描述、场景（状态迁移/时序）
- **§5 资源消耗**: 内存 / CPU / KPI 明细
- **§6 备选架构**、**§7 系统集成**（集成顺序 + 六原则，空字段回落 PreDev 默认值）
- **配置文件解析**: 从平台 JSON 配置库提取 database_path、platformConfigs、cameraModules、eeproms、cryptoConfig、sensors
- **AI 函数简介补全**: 为返回值为空或无描述的接口函数生成一句话说明
- **docx 导出**: 基于 `swe2_arch.docx` 模板渲染（`ASPICE_TEMPLATE_ENGINE=v2`，默认），产出 docx + 4 sheet 映射 xlsx（需求映射 / 组件属性 / 术语定义 / 参考文档）

#### SWE.3 详细设计（`/aspice` → SWE.3）

第 3 章构成表、第 4 章起的模块章节全部由「扫描 + 关注函数 + AI 补齐」三段数据驱动：

- **工程代码上传（推送 D）**: 浏览器直选目录上传源码，保留镜像 `.git`，选定 baseline 后只对增量做分类；不支持目录直选时用 zip 兜底（单次 ≤ 300 MB / 200,000 文件）
- **模块代码路径配置（推送 D）**: 每个模块一组包含/排除 glob 规则，支持自动推测、重扫、命中预览
- **关注函数选择（推送 D）**: 按模块树勾选，可过滤 SDK / 项目新增 / 改动；支持手工补录未扫到的函数；「批量加入 L5 展开」一次注册
- **函数状态清单（推送 G）**: 每个函数标 新增 / 改动 / 未改 / SDK / AI 成功 / AI 失败 / 异常 / 已豁免；可按模块一键生成该模块全部改动函数的流程图
- **第 3 章 软件功能概述**: 模块构成追溯表（SWE.1 需求 → SWE.2 组件 → 类 → SWE.3 ID），一键「从 SWE.2 派生」，也可手工编辑后保存
- **第 4~10 章 模块详细设计**: 每模块可切换是否入文档；类列表/函数列表支持从扫描结果一键填充（父类追溯可选一层/两层）；类图与时序图 PlantUML 可视化编辑
- **A008 Camera Security**: 安全目标章节，仅手工填写，不参与自动扫描
- **AI 批量补齐**: 对关注函数批量生成函数简介与流程图，带重试（最多 3 次，指数退避）；**不再限制函数体行数**，任何规模的函数都会生成并插入文档
- **第 13 章 共通定义**: 扫描常量 / 变量 / 枚举 / 结构体 / 配置文件
- **docx 导出**: 默认引擎 v3（骨架拼装），输出 `{代号}_详细设计.docx`；切到 `v2` 时走 docxtpl 模板，额外产出 6 sheet xlsx（模块构成追溯 / 类列表 / 函数列表 / 枚举 / 结构体 / 边界值分析）

> SWE.3 文档未启用的模块章节会被整章删除，章号自动重排；A009 Campwr 由 PMIC 章节克隆后插入。

### PlantUML 渲染后端

类图、时序图、流程图、架构图共用一套 PlantUML 渲染代理（`/api/plantuml`），页头下拉可切：

| 选项 | 说明 |
|---|---|
| 默认（跟随服务端） | 由环境变量 `PLANTUML_BACKEND` 决定，默认 `cloud` |
| 本地内网 server | 自建服务，实测中位延迟 0.2s；URL 由 `PLANTUML_LOCAL_URL` 配置 |
| plantuml.com | 公网兜底 |

选择结果存在浏览器 `localStorage`，全站生效。渲染接口 `GET /api/plantuml/render?fmt=svg|png&encoded=...&backend=local|cloud`，请求级参数优先于环境变量。为防 SSRF，本地后端主机限制在 `10.10.134.116 / localhost / 127.0.0.1` 白名单内，且默认 `ALLOW_PLANTUML_INCLUDE=false` 禁止 `!includeurl` 外链。

---

## AI 配置

AI 功能通过侧边导航的「AI 配置」页面统一管理：

| 配置项 | 默认值 | 说明 |
|---|---|---|
| AI 协议 | anthropic | anthropic / openai / ollama |
| API Key | — | Anthropic、OpenAI 兼容协议需要；Ollama 不需要 |
| 模型 | ts-pri-auto | 默认中智网关自动路由 |
| 接入地址 | llm.thundersoft.com | 与协议、模型共同决定实际供应商；留空用协议默认地址 |
| AI 判定模式 | always | off / uncertain / always（AI 有结果时优先采用） |
| AI 自动解析步骤 | 开 | 上传 Excel 后自动触发 |
| AI 自动分析失败 | 关 | 失败用例自动根因分析 |

---

## 多会话隔离

每个浏览器标签页自动分配独立 session，各自拥有独立的 SSH 连接、用例列表、配置和执行状态。会话 ID 存储在 `localStorage`，通过 `X-Session-ID` HTTP Header 传递给后端。服务端每 5 分钟清理 1 小时无活动的过期 session。

---

## 设计文档

- [架构说明文档](docs/ARCHITECTURE.md)
- [模块关系图与时序图说明](docs/DIAGRAMS.md)
- [版本规划路线图](docs/VERSION_ROADMAP.md)
