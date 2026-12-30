# 变更日志 (CHANGELOG)

本文件记录 `test_runner_web` 项目每个版本的功能变更、修复和改进。

格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.0.0/)，
版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/) `MAJOR.MINOR.PATCH`。

---

## [未发布] — 2026-12-30 — 集成测试新增头文件复制开关

### 变更 — 可选择是否扫描并复制头文件到 mirror/

- **`backend/app/api/integration_routes.py`** — `GenerateIntegrationScaffoldRequest` / `_plan_integration_suite` 新增 `copy_headers`（默认 `true`）；关闭后不扫描、不校验额外扫描路径，`mirror/` 只复制所选源文件，`header_count` / `extra_header_count` 为 0，生成结果返回 `copy_headers` 字段；`AI_PROMPT.md` 在关闭时明确说明未复制任何头文件，要求 AI 在 `stubs/` 中为全部依赖建立同名 shadow 头文件
- **`backend/tests/test_integration_test_scaffold.py`** — 新增关闭头文件复制测试：同主文件名与 `#include` 头文件不复制、额外扫描路径不校验且不生效、Makefile 不生成头文件 `-I`、AI 提示词给出 stubs 补齐要求
- **`frontend/src/pages/casegen/IntegrationTestGenPage.tsx`** / **`frontend/src/api/integrationApi.ts`** / **`frontend/src/types/casegen.ts`** — 生成页第 3 步新增「头文件处理」开关（默认开启，关闭后隐藏并停用额外扫描路径输入）；生成请求携带 `copy_headers`，生成计划与结果展示复制开关状态，关闭时提示未复制头文件
- **`frontend/src/utils/casegen/integrationStorage.ts`** / **`frontend/src/components/casegen/IntegrationDraftBox.tsx`** — 自动保存 / 草稿箱保存开关状态（兼容旧快照默认开启），草稿摘要显示「不复制头文件」
- **`scripts/user_manual_content.py`** / **`docs/测试执行管理系统_使用说明.docx`** — 更新头文件复制开关说明与接口参数说明，重新生成使用说明文档

---

## [未发布] — 2026-12-30 — 集成测试支持手动添加额外头文件扫描路径

### 变更 — 头文件与源码不在同一仓库时可手动添加扫描路径

- **`backend/app/api/integration_routes.py`** — `GenerateIntegrationScaffoldRequest` 新增 `header_scan_paths`（最多 20 个，后端解析为绝对路径、校验存在 / 可读、去重并忽略源码目录本身）；新增 `POST /api/casegen/integration-test/header-scan` 接口校验手动添加的路径并返回每个路径识别到的头文件数量；头文件解析改为「源码根优先，再按添加顺序扫描额外路径」，额外路径命中的头文件保留各自根内相对路径复制到 `mirror/extra_headers/<序号_目录名>/`，递归解析头文件之间的 `#include`；生成结果新增 `extra_header_count` 与规范化后的 `header_scan_paths`；Makefile 自动把复制头文件所在目录及其祖先目录（额外路径只追溯到各自的 `mirror_root`）加入 `-I`，AI 提示词列出额外路径来源的头文件且不暴露本地绝对路径
- **`backend/app/main.py`** — `/api/casegen/integration-test/header-scan` 与 `generate-scaffold` 一样无需 session，供脚本 / 外部工具直接调用
- **`backend/tests/test_integration_test_scaffold.py`** — 新增测试：额外扫描路径中的头文件递归解析与复制、`extra_headers` 目录与 Makefile `-I` / `AI_PROMPT.md` 内容、源码目录同名头文件优先、重复路径与源码目录去重、路径不存在 / 数量上限校验、`header-scan` 与生成接口的 HTTP 调用
- **`frontend/src/pages/casegen/IntegrationTestGenPage.tsx`** / **`frontend/src/api/integrationApi.ts`** / **`frontend/src/types/casegen.ts`** — 生成页第 3 步新增「额外头文件扫描路径（可选）」输入、添加 / 删除标签与后端校验；生成请求携带 `header_scan_paths`，生成计划与结果展示额外扫描路径与命中头文件数量；自动保存与草稿同步保存额外扫描路径；草稿摘要显示额外扫描路径数量
- **`frontend/src/utils/casegen/integrationStorage.ts`** — 自动保存 / 草稿快照新增可选 `headerScanPaths` 字段（兼容旧快照）
- **`scripts/user_manual_content.py`** / **`docs/测试执行管理系统_使用说明.docx`** — 更新集成测试额外头文件扫描路径说明与接口列表，重新生成使用说明文档

---

## [未发布] — 2026-12-30 — 集成测试提示词限定用例字段与用例数量

### 变更 — 每个接口只需一条正常用例与一条异常用例，Test Class 填类名或按文件名推测的 model 名

- **`backend/app/api/integration_routes.py`** — 集成测试 AI 提示词要求每个对外接口只需要一条正常用例（`功能/Function`）和一条异常用例（`异常/Exception`），不额外增加同类用例；`Test Class` 填被测代码的类名，没有类时填 model 名（被测模块名），且 model 名必须根据被测源文件名和所属路径推测，不得根据接口 / 函数名称推测，不再填 gtest 测试套件名；`Test Case Types` 只能填写 `功能/Function` 或 `异常/Exception`；`Test method` 统一填写 `Interface test/接口测试`；`Test case design method` 按用例类型填写（功能测试填 `Requirements-based test/基于需求的测试`，异常测试填 `Analysis of boundary values/边界值分析`）；`Test Module` 必须根据被测源文件名和所属路径推测（不得根据接口 / 函数名称推测），且只能从 `Serializer`、`Deserializer`、`EEPROM`、`Camera Module`、`PMIC`、`LED`、`nvsipl_camera`、`Camera Security` 中选择
- **`backend/tests/test_integration_test_scaffold.py`** — 增加提示词断言：每个接口一条正常用例与一条异常用例，`Test Class` 填类名或按源文件名推测的 model 名（不得按接口名称推测），用例类型、测试方法、设计方法与被测模块均按固定选项填写

---

## [未发布] — 2026-12-30 — 集成测试套件自动扫描并复制 #include 头文件

### 变更 — 生成集成测试目录时递归收集源码目录内头文件

- **`backend/app/api/integration_routes.py`** — 新增 `#include` 扫描与头文件解析：生成计划阶段解析所选源文件（含复制的头文件）中的 `#include "..."` / `#include <...>`，按「相对当前文件目录 → 相对源码根目录 → 路径后缀匹配 → 文件名匹配」在源码目录内定位头文件（同主文件名头文件仍始终复制），递归扫描头文件之间的引用；跳过注释、字面量与 `build/` 等扫描忽略目录，源码目录中不存在的系统 / SDK 头文件不加入（由 AI 在 `stubs/` 补齐）；命中的头文件保留源码相对路径复制到 `mirror/`
- **`backend/app/api/integration_routes.py`** / **`backend/app/templates/integration_test/Makefile.template`** — 生成结果新增 `header_count`，`AI_PROMPT.md` 列出已复制头文件并说明 `mirror/` 已包含 `#include` 命中的源码头文件，仅缺失的外部头文件在 `stubs/` 建 shadow 头文件；Makefile 自动把复制头文件所在目录加入 `-I` 搜索路径（`MIRROR_INCLUDE_FLAGS`）
- **`backend/tests/test_integration_test_scaffold.py`** — 新增测试：递归扫描 `#include`、相对路径 / 后缀 / 文件名解析、同目录优先、忽略注释与跳过目录、`mirror/` 实际复制与提示词内容
- **`frontend/src/pages/casegen/IntegrationTestGenPage.tsx`** / **`frontend/src/types/casegen.ts`** — 生成页说明与生成结果展示「复制头文件」数量
- **`scripts/user_manual_content.py`** / **`docs/测试执行管理系统_使用说明.docx`** — 更新集成测试头文件扫描说明并重新生成使用说明文档

---

## [未发布] — 2026-12-30 — 集成测试套件移除 coverage 与未覆盖报告

### 变更 — 集成测试只保留 build + gtest

- **`backend/app/templates/integration_test/Makefile.template`** — 移除 lcov / genhtml 变量、`--coverage` 编译与链接参数、`coverage` / `html` 目标及相关注释，只保留 build / test / clean / clean-doc
- **`backend/app/templates/integration_test/run.sh.template`** — 移除 coverage 步骤、coverage 摘要与 HTML 报告输出，改为两步 `[1/2] build`、`[2/2] gtest`
- **`backend/app/api/integration_routes.py`** — 生成套件时只复制 `tools/gtest`，不再复制 `tools/lcov`；AI 提示词移除覆盖率分析、LCOV 排除标记与 coverage 成功要求；集成扫描 / 运行 / 报告接口不再解析覆盖率与未覆盖报告，忽略残留的覆盖率产物
- **`backend/app/api/unit_run_routes.py`** — `_parse_case_report` / `_doc_summary` / `_build_case_info` / `_list_artifacts` 增加 `include_coverage` 开关（默认开启，单元测试行为不变），集成测试关闭覆盖率与未覆盖报告解析及产物列出
- **`backend/app/api/integration_report_routes.py`** — 报告构建不再解析 `coverage_summary.txt` / `coverage_uut.info`，返回数据移除 `coverage` 字段（`1-Test Summary` 的 API 覆盖统计仍按用例表计算）
- **`backend/tests/test_integration_test_scaffold.py`** / **`backend/tests/test_integration_test_report.py`** — 更新断言：不复制 lcov、Makefile / run.sh / AI 提示词不含 coverage 与未覆盖关键字、集成报告忽略覆盖率产物且不返回 `coverage`

### 变更 — 集成测试页面与文档同步

- **`frontend/src/components/unittest/UnitCaseReport.tsx`** — 新增 `showCoverage` / `showUncovered` 开关（默认开启）；集成测试传入 false 隐藏覆盖率卡片、覆盖率明细与未覆盖报告标签页
- **`frontend/src/components/unittest/UnitCaseTree.tsx`** — 新增 `runHint` 参数，集成测试运行提示改为 build + gtest
- **`frontend/src/components/integration/IntegrationCaseDetail.tsx`** — 移除 HTML 覆盖率报告按钮与覆盖率 / 未覆盖提示，集成详情只展示 gtest 结果与日志产物
- **`frontend/src/pages/integrationtest/IntegrationTestRunPage.tsx`** / **`IntegrationTestReportPage.tsx`** / **`frontend/src/pages/casegen/IntegrationTestGenPage.tsx`** / **`frontend/src/api/integrationApi.ts`** / **`frontend/src/types/integrationReport.ts`** — 移除未覆盖数量 Tag、报告页覆盖率显示与 coverage 类型字段，更新生成目录 / 工具链 / 运行说明为仅 gtest
- **`scripts/user_manual_content.py`** / **`docs/测试执行管理系统_使用说明.docx`** — 更新集成测试说明并重新生成使用说明文档

---

## [未发布] — 2026-12-30 — 集成测试报告模板更新为 V2.1 并适配导出结构

### 变更 — 集成测试模板替换为《Wukong_Software Integration&Test Report 软件集成测试报告 V2.1》

- **`backend/app/templates/integration_test/软件集成测试用例模板.xlsx`** — 替换为 V2.1 报告模板：页签变为 `Cover文件封面` / `File Change Control文件修改控制` / `Introduction 简介` / `1-Test Summary` / `2.1-Test Results` / `3-Bug List` / `模板修改控制`（封面版本号在 A17、日期在 A18）
- **`backend/app/api/integration_report_routes.py`** — 适配 V2.1 模板导出：`2.1-Test Results` 第 11 行起写入 B~T 列（新增 Status / Tester / Testing Time，Status 按 `Pass→PASS`、`Fail→FAIL`、`Skip/Not Run→N/A` 填写，Testing Time 写日期值），按用例数扩展 / 裁剪 11~18 行模板数据行并更新右上角 N2:O7 统计公式引用范围；`1-Test Summary` 第 9 行起按模块写入 Total / Pass / Fail / NT / Pass Rate / Run Rate / Bug Summary（0）/ API Total / Coveraged / Coverage Rate，扩展 / 裁剪 9~16 行数据行并同步 R 列合并单元格，C2 写入软件版本；`Introduction 简介` 测试对象起始行由 29 调整为 30；封面日期写 A18
- **`backend/tests/test_integration_test_report.py`** — 更新导出测试断言：新页签名称、封面 A18 日期、`2.1-Test Results` B~T 列与状态映射 / 日期值 / 动态统计公式、`1-Test Summary` 9~18 行统计与行扩展裁剪、`Introduction 简介` 第 30 行起测试对象
- **`frontend/src/pages/integrationtest/IntegrationTestReportPage.tsx`** / **`scripts/user_manual_content.py`** / **`docs/测试执行管理系统_使用说明.docx`** — 更新导出说明中的页签名称并重新生成使用说明文档

---

## [未发布] — 2026-12-30 — 完整测试报告封面标题改为「软件单元测试报告」

### 变更 — 封面 A15 标题按导出类型区分

- **`backend/app/api/unit_report_routes.py`** — 新增 `_fill_cover_sheet()`：完整测试报告（导出 Excel / 产物压缩包中的测试报告）封面 A15 填写 `Software Unit Test Report软件单元测试报告`；「下载用例」保持模板原有 `Software Unit Test Case软件单元测试用例`
- **`backend/tests/test_unit_test_report.py`** — 完整报告断言封面为测试报告标题，`cases_only` 断言封面仍为测试用例标题

---

## [未发布] — 2026-12-30 — 仅「下载用例」留空实测列，完整测试报告保持填写

### 修复 — 实际输出 / 判定结论 / 备注 / 测试人员 / 测试日期与覆盖率列只在下载用例时留空

- **`backend/app/api/unit_report_routes.py`** — `_fill_module_sheet()` / `_fill_coverage_sheet()` 新增 `cases_only` 参数：只有「下载用例」模式跳过 O~S 列（实际输出 / 判定结论 / 备注 / 测试人员 / 测试日期）并只填覆盖率统计的序号与文件名称；完整测试报告（导出 Excel / 产物压缩包中的测试报告）仍填写全部字段与覆盖率 / 命中数
- **`backend/tests/test_unit_test_report.py`** — 区分完整报告与 `cases_only` 断言：完整报告保留 P/R/S 列、备注与覆盖率数值，`cases_only` 模式 O~S 列与覆盖率列留空

---

## [未发布] — 2026-12-30 — 产物压缩包附带 gtest / lcov 工具链，解压即可运行

### 变更 — `04_测试代码/tools/` 内置 gtest 与 lcov

- **`backend/app/api/unit_report_routes.py`** — 新增 `_write_toolchain()`：把模板目录下的 `gtest/`、`lcov/` 一并写入 `04_测试代码/tools/`（与测试目录根 `tools/` 结构一致，`Makefile` 的 `UT_ROOT := ../../..` 可直接解析），跳过符号链接；解压压缩包后进入任意单元目录执行 `bash run.sh` 即可完成 build / gtest / coverage
- **`backend/tests/test_unit_test_report.py`** — 产物压缩包测试补充断言：`04_测试代码/tools/gtest/` 与 `tools/lcov/` 存在且包含 `gtest.h`、`libgtest.a`、`lcov`
- **`backend/app/templates/unit_test/README.md`** — 补充工具链随压缩包分发说明

---

## [未发布] — 2026-12-30 — 「下载产物」压缩包新增测试代码部分

### 变更 — 产物压缩包增加 `04_测试代码/`

- **`backend/app/api/unit_report_routes.py`** — `_write_artifact_archive()` 新增第四部分 `04_测试代码/<单元相对目录>/`（`_write_test_code()`）：打包各单元的测试代码（`test_*.cpp`、`stubs/`、`mirror/` 等）以及 `Makefile` 与 `run.sh`，保留测试目录内的相对结构；跳过 `doc/`、`build/` 等运行产物目录与 `AI_PROMPT.md`，并跳过符号链接
- **`frontend/src/pages/unittest/UnitTestReportPage.tsx`** — 「下载产物」按钮提示补充测试代码（代码 + Makefile + run.sh）
- **`backend/tests/test_unit_test_report.py`** — 产物压缩包测试补充断言：顶层共四个目录；`04_测试代码/...` 包含 test 源码、`mirror/`、`stubs/`、`Makefile`、`run.sh`，不包含 `doc/` 与 `build/`
- **`backend/app/templates/unit_test/README.md`** — 补充 `04_测试代码/` 说明

---

## [未发布] — 2026-12-30 — 新增「下载产物」压缩包（用例/报告文档 + coverage HTML + 未覆盖报告）

### 新增 — 单元测试报告页面一键下载产物压缩包

- **`backend/app/api/unit_report_routes.py`** — 新增 `POST /api/casegen/unit-report/export-artifacts`（及 `_write_artifact_archive()` / `_write_coverage_html()` / `_artifact_unit_relative()`）：产物压缩包 `单元测试产物_<时间>.zip` 只包含三部分——`01_测试用例与测试报告/`（`单元测试用例_<时间>.xlsx` 与 `单元测试报告_<时间>.xlsx`）、`02_coverage_html/<单元相对目录>/...`（各单元 `doc/coverage/html` 下的全部覆盖率文件，跳过符号链接，无覆盖率报告的单元不生成目录）、`03_未覆盖报告/未覆盖报告.md`（所有单元整合后的未覆盖说明）；压缩包写入临时文件，超过 64MB 自动落盘
- **`backend/app/main.py`** — 将 `/api/casegen/unit-report/export-artifacts` 加入免 `X-Session-ID` 放行列表
- **`frontend/src/api/casegenApi.ts` / `frontend/src/pages/unittest/UnitTestReportPage.tsx`** — 新增 `exportUnitTestArtifacts()` 与「下载产物」按钮（提示：测试用例文档 + 测试报告文档、coverage HTML 覆盖率文件、未覆盖报告说明文档），下载 `单元测试产物_<时间>.zip`
- **`backend/tests/test_unit_test_report.py`** — 新增产物压缩包内容测试（仅三个顶层目录、两个 xlsx 可解析且汇总 sheet 正确、coverage HTML 保留单元相对路径、未覆盖报告为整合版）与接口测试（返回 zip 附件）
- **`backend/app/templates/unit_test/README.md`** — 补充产物压缩包说明

---

## [未发布] — 2026-12-30 — 新增「下载未覆盖报告」整合所有单元未覆盖报告

### 新增 — 单元测试报告页面可下载合并后的未覆盖报告

- **`backend/app/api/unit_report_routes.py`** — 新增 `POST /api/casegen/unit-report/export-uncovered`（及 `_build_uncovered_report()` / `_demote_markdown_headings()` / `_uncovered_valid_count()`）：读取报告涉及的每个单元目录下的 `doc/UNCOVERED_REPORT.md`，合并为一份 Markdown（`未覆盖报告_<时间>.md`）；包含总览概要、所有单元的覆盖率与有效未覆盖条目数 / 报告状态表（未生成的单元标「未生成」）、以及各单元原始报告（标题自动降级，缺失报告的单元给出提示）。有效未覆盖条目统计会排除 100% 覆盖时 AI 写入的 `N/A` 占位行
- **`backend/app/main.py`** — 将 `/api/casegen/unit-report/export-uncovered` 加入免 `X-Session-ID` 放行列表（与 `/export` 一致）
- **`frontend/src/api/casegenApi.ts` / `frontend/src/pages/unittest/UnitTestReportPage.tsx`** — 新增 `exportUncoveredReport()` 与「下载未覆盖报告」按钮（带提示：整合所有单元的 doc/UNCOVERED_REPORT.md 为一份 Markdown 报告），下载 `未覆盖报告_<时间>.md`
- **`backend/tests/test_unit_test_report.py`** — 新增合并内容测试（总览、覆盖率、有效条目数、占位行不计入、缺失报告提示、标题降级）与接口测试（返回 `text/markdown` 附件）
- **`backend/app/templates/unit_test/README.md`** — 补充未覆盖报告下载说明

---

## [未发布] — 2026-12-30 — 「模板修改版本」sheet 移到最后

### 变更 — 用例下载与完整报告都把「模板修改版本」放在工作簿末尾

- **`backend/app/api/unit_report_routes.py`** — 新增 `_move_sheet_to_end()`：导出复制 Module 表（`M01_...`）后把 `模板修改版本` 移到工作簿最后，`cases_only` 用例下载与完整报告导出顺序一致
- **`backend/tests/test_unit_test_report.py`** — 更新 sheet 顺序断言：完整报告前 7 个模板页后接 `M01_...` 用例表，`模板修改版本` 为最后一个；`cases_only` 导出同样以 `模板修改版本` 结尾

---

## [未发布] — 2026-12-30 — 文件修改控制表第一行按实际填写

### 变更 — Document Change Control 首行写 V0.1 / 草稿/Draft / 实际日期 / 修改人

- **`backend/app/api/unit_report_routes.py`** — 新增 `_fill_change_control_sheet()`（及 `_report_revision_date()`）：导出时向 `文件修改控制Document Change Control` 第一行（第 4 行）写入 `V0.1`、`草稿/Draft`、报告日期（`test_date`，无法解析时取今天）与测试人员（作为修改者）；正常导出与 `cases_only` 导出都会填写
- **`backend/tests/test_unit_test_report.py`** — 新增断言：修改控制表第 4 行 B~E 列分别为 `V0.1`、`草稿/Draft`、`2024-05-01`、`张三`，F~H 列保持为空；`cases_only` 导出同样填写

---

## [未发布] — 2026-12-30 — 单元测试导出留空实测列、覆盖率统计只填文件名称

### 变更 — 用例表的实测填写列留空，覆盖率统计表只写文件名称

- **`backend/app/api/unit_report_routes.py`** — `_fill_module_sheet()` 导出时跳过 `actual_output / conclusion / remark / tester / test_date` 五个字段，即「实际输出/Actual output」「判定结论/Test conclusion」「备注/Remark」「测试人员/Tester」「测试日期/Test date」（O~S 列）留空，由测试人员手工填写；`_fill_coverage_sheet()` 在 `覆盖率结果统计Coverage Statistics` 填写 Number（A 列序号）与 B 列文件名称，C~H 列覆盖率 / 命中数留空
- **`backend/tests/test_unit_test_report.py`** — 更新导出断言：Module 表 O~S 列为空、覆盖率统计表填 Number 与文件名称

---

## [未发布] — 2026-12-30 — 单元测试报告页面新增「下载用例」按钮

### 新增 — 只下载用例表格的 Excel（去掉 Summary / Verification 两个 sheet）

- **`backend/app/api/unit_report_routes.py`** — `UnitReportRequest` 新增 `cases_only` 字段；`_export_workbook(report, cases_only=True)` 仍填写用例表 / Outline / 覆盖率统计，但移除 `Summary results of software` 与 `Software Unit Verfication A` 两个 sheet；`POST /export` 传入 `cases_only: true` 时按此模式导出，附件名改为 `单元测试用例_<时间>.xlsx`
- **`frontend/src/api/casegenApi.ts` / `frontend/src/types/unitReport.ts`** — `UnitReportRequest` 新增可选 `cases_only`
- **`frontend/src/pages/unittest/UnitTestReportPage.tsx`** — 新增「下载用例」按钮（带提示：不含 Summary results of software、Software Unit Verfication A），下载 `单元测试用例_<时间>.xlsx`
- **`backend/tests/test_unit_test_report.py`** — 新增 `cases_only` 导出与接口测试：两个汇总 sheet 被移除、用例表 / Outline / 覆盖率统计仍正确

---

## [未发布] — 2026-12-30 — Software Unit Verfication A 单元数按实际填写

### 变更 — Test result statistics 表的 Number of units 不再保留模板示例值 40

- **`backend/app/api/unit_report_routes.py`** — 新增 `_unit_count()` 与 `_fill_verification_sheet()`：导出时统计报告中的实际源文件数（同一源文件只计一次，空测试文件也计入），写入 `Software Unit Verfication A` 的 `Number of units/单元数`（E4~E8，走查 / 检查 / 静态代码分析 / 基于需求的测试 / 接口测试）
- **`backend/tests/test_unit_test_report.py`** — 导出测试新增断言：3 个源文件时 E4~E8 均为 3，41 个源文件时均为 41

---

## [未发布] — 2026-12-30 — Summary 表填写函数名 / 评审结论 / 验证结论并补齐 "-"

### 变更 — Summary results of software 按参考报告格式填写

- **`backend/app/api/unit_report_routes.py`** — 新增 `_source_function_names()` / `_source_functions()`：从每个测试目录的 `mirror/<被测源文件>` 提取全部函数定义名（类成员带 `Class::` 作用域，含构造函数与析构函数），写入 Summary results of software 的 `Function name/函数名`（G 列，多个以 `, ` 分隔；无源文件时回退用例 `Function` 列，仍无则填 `-`）
- **`backend/app/api/unit_report_routes.py`** — Summary results of software 的 `Review Conclusion/评审结论`（E 列）与 `Verification Conclusion/验证结论`（L 列）固定填 `Pass`；`is it related to a specific function/是否与特定功能相关`（T 列）固定填 `No`；`Test conclusion/测试结论`（X 列）按单元测试用例执行结果填写（全部通过 `Pass`、存在失败 `Fail`、存在未执行 `Not Run`、存在跳过 `Skip`、无用例 `-`）；`Comprehensive conclusion/综合结论`（Y 列）综合评审 / 验证 / 测试结论（全部通过 `Pass`、任一失败 `Fail`、否则取未通过项）；`Unit/单元`（C 列）填对应 Module sheet 名（如 `M01_xxx.cpp`），`File/文件`（D 列）填被测源文件名；其余未填写的单元格（B、F、H~K、S、U~W）仅在有数据的行统一填 `-`；无内容的保留行（最少 5 行中的空行）清空不补 `-`
- **`backend/tests/test_unit_test_report.py`** — 新增源文件函数名提取测试与测试结论 / 综合结论测试，并更新 Summary 表断言（C/D/E/G/L/T/X/Y 列与未填列 `-`、空行保持为空）

---

## [未发布] — 2026-12-29 — 单元测试报告备注仅保留 Fail / N/A 有效内容

### 修复 — 备注列不再写入「gtest 耗时」等无效备注

- **`backend/app/api/unit_report_routes.py`** — `_conclusion_of()` 与新增的 `_row_remark()` 约定备注只在 `Fail` / `Skip` / `Not Run`（N/A）时填写；`Pass` 行备注留空，不再写入 `gtest 耗时 X ms` 等无效备注；`Fail` 仍取 gtest `failure_type`（无则「gtest 断言失败」），`Skip` 为「gtest 跳过」，`Not Run` 为「尚未运行」或「请检查用例代码」
- **`backend/tests/test_unit_test_report.py`** — 新增备注断言：解析结果中 Pass 备注为空、Fail 为 `Assertion`、Skip 为 `gtest 跳过`、Not Run 为 `尚未运行`；导出 Module 表 Q 列同样只保留 Fail / N/A 备注

---

## [未发布] — 2026-12-29 — Module 表统计区改为动态公式

### 修复 — 下载结果中判定结论列上方的统计区随实际数据动态刷新

- **`backend/app/api/unit_report_routes.py`** — `_fill_module_sheet()` 不再把统计区写成静态数字，改为沿用模板的 `COUNTA` / `COUNTIF` / 占比公式，并将引用范围按实际保留的数据行动态调整为 `12~last_row`：`Pass` 计入通过数、`Fail` 计入失败数、`N/A` / `Skip` / `Not Run` 计入未测试数、`Block` 计入阻碍数；修改「判定结论」列内容或增删行时统计结果和占比会自动重算
- **`backend/tests/test_unit_test_report.py`** — 更新 Module 表统计区断言为公式及实际行范围

---

## [未发布] — 2026-12-29 — 判定结论改为英文 Pass / Fail

### 变更 — 单元测试与集成测试报告判定结论统一使用英文状态值

- **`backend/app/api/unit_report_routes.py`** — `_conclusion_of()` 的判定结论由中文改为 `Pass` / `Fail` / `Skip` / `Not Run`，`_count_rows()` 同步按新值统计
- **`backend/app/api/integration_report_routes.py`** — 统计逻辑同步适配 `Pass` / `Fail` / `Skip` / `Not Run`
- **`frontend/src/pages/unittest/UnitTestReportPage.tsx`、`frontend/src/pages/integrationtest/IntegrationTestReportPage.tsx`** — 判定结论标签颜色与筛选选项改为 `Pass` / `Fail` / `Skip` / `Not Run`
- **`backend/tests/test_unit_test_report.py`、`backend/tests/test_integration_test_report.py`** — 同步更新判定结论断言

---

## [未发布] — 2026-12-29 — 修正单元测试提示词 Unit 与 Test Suite 字段含义

### 修复 — Unit 列、Test Suite 列与测试方法列取值修正

- **`backend/app/api/casegen_routes.py`** — 单文件单元测试提示词（`AI_PROMPT.md`）中 `CASE_BEGIN` 示例的 `// Unit:` 改为当前 Module 类别 `{plan['category']}`（如 `CameraModule`、`Serializer`、`PMIC`），并明确说明 `Unit` 填该源文件所属类别 / 分区名称，不要填写器件型号（如 `imx623`）、测试文件名或被测源文件名
- **`backend/app/api/casegen_routes.py`** — `CASE_BEGIN` 示例的 `// Test Suite:` 改为被测源文件名 `{source_name}`，并明确 `Test Suite` 固定填写被测源文件名，不要填写由函数名关键词拼接出的描述；`Test Case` 与实际的 `TEST` / `TEST_F` 第二个参数保持一致
- **`backend/app/api/casegen_routes.py`** — `CASE_BEGIN` 示例的 `// 测试方法:` 固定为 `接口测试`，并明确该字段只能填写 `接口测试`；`// 测试用例设计方法:` 可选值改为 `需求分析`、`边界值分析`、`错误推测`、`等价类划分`，并要求该字段只能从这四项中取值；`// 测试先决条件:` 固定为 `系统正常运行`；`// Case Type:` 改为填写 `有效输入`、`无效输入` 等输入类型描述，不再填写 `正常`、`异常`、`错误处理` 等；`// Priority:` 改为填写 `1`、`2`、`3` 等数字序号；`// ID:` 改为按 `D004-F086.001` 格式填写（Module Number + Function Number + Case Number），字段名由 `详细设计ID` 改为 `ID`，报告解析、页面列名与导出同步改为 `ID`
- **`backend/tests/test_unit_test_scaffold.py`** — 断言生成的提示词包含 `// Unit: Serializer`（类别名）、`// Test Suite: cdi_imx728.c`（被测源文件名）、`// 测试方法: 接口测试` 及对应说明
- **`backend/app/api/unit_report_routes.py`** — 同步适配当前模板的汇总表行数（改为从模板实际行数动态计算）并在增删行时保留 / 清理行内合并单元格

---

## [未发布] — 2026-12-29 — 单元测试导出表格按内容自动增删行

### 新增 — 覆盖率统计与软件汇总表按内容行数自动增删模板行

- **`backend/app/api/unit_report_routes.py`** — 新增 `_resize_template_rows()`：数据行多于模板预留行时从首行复制整行样式插入，少于预留行时删除多余空行；各数据表统一设置最少保留 5 行（`_MIN_TABLE_ROWS = 5`，没有数据也保留 5 行带边框的空白行）；覆盖率统计表按实际有覆盖率数据的文件数在 3~42 行模板基础上自动增删，`Summary results of software` 按源文件数在 4~43 行基础上自动增删，并同步更新 `Software Unit Verfication A` 的 `B13/C13/D13` 合计公式范围（如 `N4:N8`、`N4:N44`）；Module 表（M 表）与 Outline 2.2 表格同样最少保留 5 行
- **`backend/tests/test_unit_test_report.py`** — 更新/新增导出断言：覆盖率表 2 个文件保留第 3~7 行、3 个文件同样保留 5 行、空数据保留 5 行；汇总表 3 个源文件保留第 4~8 行且合计公式同步为 `N4:N8`、空文件保留 5 行；Module 表与 Outline 2.2 表格不足 5 行时补齐到 5 行，说明行随之下移到第 15/16 行；超过 40 个文件时覆盖率扩到第 43 行、汇总扩到第 44 行并保持新增行边框与公式范围 `N4:N44`

---

## [未发布] — 2026-12-29 — 单元测试报告模板更新为 V1.1 版

### 变更 — 切换单元测试报告导出模板并适配新工作簿结构

- **`backend/app/templates/unit_test/单元测试用例模板.xlsx`** — 替换为 `/home/tstj/桌面/单元测试用例模板.xlsx`（V1.1）：新增 `Summary results of software`、`Software Unit Verfication A` 两张汇总表，Module 表由 `Module1.1.1` 改为 `M01`（表头位于第 11 行、预留 12~33 行共 22 行数据行，统计区位于 O2:Q8），覆盖率统计表为 40 行、8 列且无脚注行，Outline 2.4 说明 I 列为单元测试 sheet 名
- **`backend/app/api/unit_report_routes.py`** — 适配新模板：Module 表页签命名为 `M01_<源文件名>`、数据从第 12 行开始、按 22 行模板扩容/清理并在 P3~P8 / Q4~Q7 写入统计结果；Outline 按 C=类别、D:G=器件、H=源文件名、I=单元测试 sheet 名、J:R=被测函数（每行 9 个）填写，说明行样式与行高随模板（2.3 / 2.4 位于 50/51 行）自动移动；覆盖率统计改为 A~H 共 8 列、按 40 行模板扩容；新增 `Summary results of software` 填写（单元、文件、分支覆盖率、用例总数 / 执行数 / 通过数 / 执行率 / 通过率）并在超过 40 行时同步 `Software Unit Verfication A` 合计公式
- **`backend/tests/test_unit_test_report.py`** — 更新导出断言以匹配新模板：页面保留、`M01_...` 页签、第 11 行表头、第 12 行起数据、统计区数值、Summary 表、Outline I 列 sheet 名与 J 列函数、覆盖率 8 列与 40 行模板、超过 22 行扩行边框

---

## [未发布] — 2026-12-29 — 集成测试套件生成接口放行 X-Session-ID 校验

### 变更 — `POST /api/casegen/integration-test/generate-scaffold` 调用无需 `X-Session-ID`

- **`backend/app/main.py`** — session 中间件对 `/api/casegen/integration-test/generate-scaffold` 放行，脚本 / 外部工具可直接调用生成集成测试套件
- **`backend/tests/test_integration_test_scaffold.py`** — 新增 `test_generate_endpoint_works_without_session_header`：无 `X-Session-ID` 调用返回 200 并生成 `test_directory` 下的镜像用例与 `AI_PROMPT.md`

---

## [未发布] — 2026-12-29 — 新增集成测试套件压缩包下载接口

### 新增 — `POST /api/casegen/integration-test/archive`：传入目录路径，返回整个集成测试套件的 zip

- **`backend/app/api/integration_routes.py`** — 新增 `ArchiveIntegrationTestRequest` 与 `archive_integration_test_directory`：复用单元测试的 `_write_directory_archive` / `_archive_root_name`，接收 `{"directory": "路径"}`，返回 `application/zip` 流式响应（附件名 `<目录名>.zip`，`filename` 回退 `integration_test_suite.zip`），zip 内带顶层目录名、保留相对目录与空目录、跳过符号链接；传入套件内部 `doc/`、`build/`、`mirror/`、`stubs/` 时自动回到所属套件目录；目录不存在或未传路径返回 400
- **`backend/app/main.py`** — session 中间件对该接口放行，调用时无需 `X-Session-ID`
- **`backend/tests/test_integration_test_scaffold.py`** — 新增 `test_archive_endpoint_returns_zip_without_session_header`：无 session 头下载 zip、内容与空目录、符号链接跳过、内部目录回退、缺失目录 400

---

## [未发布] — 2026-12-29 — 新增单元测试套件压缩包下载接口

### 新增 — `POST /api/casegen/unit-test/archive`：传入目录路径，返回整个测试套件的 zip

- **`backend/app/api/unit_run_routes.py`** — 新增 `ArchiveUnitTestRequest` 与 `archive_unit_test_directory`：接收 `{"directory": "路径"}`，把该目录下全部文件（含空目录）打包为 `application/zip` 流式返回（`Content-Disposition` 附件名 `<目录名>.zip`，`Cache-Control: no-store`）；zip 内带顶层目录名并保留相对目录结构，跳过符号链接，大包用 `SpooledTemporaryFile` 自动落临时文件；传入用例内部 `doc/`、`build/`、`mirror/`、`stubs/` 时自动回到所属用例目录；目录不存在或未传路径返回 400；`backend/app/main.py` 的 session 中间件对该接口放行，调用时无需 `X-Session-ID`
- **`backend/tests/test_unit_test_run.py`** — 新增 `test_archive_endpoint_returns_zip_and_skips_symlinks`：校验 zip 内容与顶层目录名、保留空目录、跳过符号链接、用例内部目录回退、缺失目录 / 空路径 400、无 `X-Session-ID` 也可下载

---

## [未发布] — 2026-12-29 — 单元 / 集成测试报告导出接口放行 X-Session-ID 校验

### 变更 — 报告导出（返回 xlsx 二进制流）不再要求请求头，便于脚本 / 外部工具直接下载

- **`backend/app/main.py`** — session 中间件对 `POST /api/casegen/unit-report/export` 与 `POST /api/casegen/integration-report/export` 放行（精确匹配路径），不带 `X-Session-ID` 也可调用；同组的 `/unit-report/build`、`/integration-report/build` 仍要求 session 头
- **`backend/tests/test_unit_test_report.py` / `test_integration_test_report.py`** — 新增 `test_export_endpoint_is_exempt_from_session_header`：无 `X-Session-ID` 调用 `export` 返回 200 xlsx 附件，调用 `build` 仍返回 400 缺少 session 头
- **`.claude/skills/unit-test-gen/SKILL.md`** — 更新放行路径说明与报告导出调用说明

---

## [未发布] — 2026-12-28 — 项目文件夹改用项目名命名，兼容旧 project_id 目录

### 变更 — `runtime/creator_projects/` 下每个项目目录从 `<project_id>/` 改为 `<项目名>/`

- **`backend/app/core/creator_store.py`** — 新建项目时目录按项目名分配：`<项目名>`，同名项目追加 ` (2)`、` (3)` …，名称中的 `/ \ : * ? " < > |` 等非法文件名字符替换为 `_`、超长截断、空名回退「未命名项目」；按 `project_id` 解析实际目录（含旧 `<project_id>/` 目录兼容，读时无需迁移）；`save_project()` 在项目改名时自动重命名项目目录（保留目录内全部数据，旧 `<project_id>/` 目录在保存时迁移为项目名）；新增 `iter_project_dirs()` 供其他模块扫描项目目录
- **`backend/app/core/history_store.py`** — `_project_ids_with_history()` 改用 `creator_store.iter_project_dirs()` 读取真实 `project_id`，项目历史库继续按项目目录定位
- **`backend/app/core/log_store.py`** — `allowed_log_roots()` 改用 `creator_store.iter_project_dirs()` 扫描各项目 `case_logs/` 与 `logs/`
- **`docs/ARCHITECTURE.md` / `docs/DETAILED_DESIGN.md`** — 项目目录结构示意与存储路径说明改为 `<项目名>/`，补充重名序号、非法字符处理与旧目录兼容说明
- **`backend/tests/test_project_storage.py` / `test_unified_project.py` / `test_swe3_common_defs_api.py`** — 新增项目名目录、同名序号、非法字符处理、旧 `<project_id>/` 目录兼容与保存迁移、项目改名重命名目录等测试；适配既有测试中的项目目录路径

---

## [未发布] — 2026-12-28 — 后端为每个项目建立独立文件夹，集中存储单项目全部数据

### 变更 — 项目执行历史 / 报告 / 图片 / 日志 / 结果 Excel / 工程数据统一落项目目录，旧全局数据只读兼容

- **`backend/app/core/creator_store.py`** — 新增项目内路径辅助函数：`project_exists()`、`project_dir()`、`output_dir()`、`swe1_sources_dir()`、`swe3_dir()`、`test_cases_dir()`、`test_runs_dir()`、`history_db_path()`（`test_runs/history.db`）、`case_images_dir()`、`case_logs_dir()`、`project_logs_dir()`、`ensure_project_dirs()`；`create_project()` 创建项目目录时自动建立 `output/`、`swe1_sources/`、`swe3/`、`case_images/`、`case_logs/`、`logs/`（test / unified 另建 `test_cases/`、`test_runs/`）；修复旧的 `_output_dir` 引用
- **`backend/app/core/history_store.py`** — 新增 `ProjectHistoryRouter` 并按 `get_history_store()` 默认启用：`save_run` 按 `project_id` 写入 `<项目目录>/test_runs/history.db`（无项目归属仍写旧全局 `runtime/history.db`）；报告随对应 run 落同一库，无 `run_id` 的合并 / 摘要报告按 `project_id` 落项目库；`list_runs` / `list_reports` 跨项目库与旧全局库聚合、过滤、分页；按 run_id / report_id 自动定位库并支持删除、批量删除、对比、耗时回填；`HistoryStore` 单库行为与旧全局数据读取保持兼容
- **`backend/app/core/image_store.py` / `log_store.py`** — `image_storage_root(project_id)`、`log_storage_root(project_id)` 按项目返回 `<项目目录>/case_images`、`<项目目录>/case_logs`（未绑定项目 / 旧数据沿用全局 `runtime/case_images`、`runtime/case_logs`）；日志 `allowed_log_roots()` 纳入各项目 `case_logs/` 与 `logs/`
- **`backend/app/core/engineering_store.py` / `backend/app/api/aspice_routes.py`** — SWE.3 工程目录、SWE.1 源文件目录、项目导出目录统一走 `creator_store` 项目路径 helper，移除路由内 `runtime/creator_projects/...` 硬编码
- **`backend/app/api/routes.py`** — 图片 / 日志 / 执行日志相关端点新增 `project_id` 查询参数并优先解析项目目录，项目目录找不到时回退旧全局目录（`download-all` 的 `scope=client` 同样优先项目内目录）；项目会话执行器的原始用例日志写 `<项目目录>/logs/<session_id>/`，归档日志与过程日志写项目 `case_logs/`；`_save_run_to_history` 写项目库并把结果 Excel 复制留存到 `<项目目录>/test_runs/<run_id>/` 并更新 `excel_path`；各报告生成入口写入 `project_id` 以便归属项目库
- **`frontend/src/api/axios.ts` / `useCaseImageAvailability.ts` / `CaseImagesModal.tsx` / `CaseDetailPage.tsx` / `Dashboard.tsx` / `RunDetailPage.tsx` / `LogViewer.tsx`** — 图片 / 日志 / 过程日志接口统一透传当前 `project_id`，读取优先项目目录
- **`docs/ARCHITECTURE.md` / `docs/DETAILED_DESIGN.md`** — 更新运行时目录结构与存储设计：说明每个项目一个文件夹的子目录布局、执行历史路由、旧全局数据兼容策略
- **`backend/tests/test_project_storage.py`（新增）/ `test_swe3_common_defs_api.py`** — 新增项目目录创建、项目历史路由与 legacy 兼容、报告归属、图片 / 日志项目目录与回退、会话路径 helper、执行记录写项目库并留存结果 Excel 等测试；适配 SWE.3 目录统一由 `creator_store` 派生

---

## [未发布] — 2026-12-28 — 项目页侧边栏标题改为项目名称，点击进入项目列表切换 / 新建项目

### 变更 — 项目模块侧栏标题显示当前项目名称，并可直接进入项目列表；恢复当前项目六阶段入口

- **`frontend/src/components/Layout.tsx`** — 项目模块（顶栏「项目」Tab）左侧栏标题由固定文案「项目」改为当前项目名称（未打开过项目时回退为「项目」），标题可点击 / 键盘回车进入 `/projects` 项目列表；侧栏在「项目列表」「新建项目」上方恢复当前项目的阶段入口分组「项目阶段」（SWE.1 需求 ~ SWE.6 软测 + 追溯，直接跳 `/projects/:id/:stage`），侧栏选中态对 `/projects/:id/:stage` 高亮对应阶段项；移除原「当前项目」菜单项及 `openLastProject` 逻辑
- **`frontend/src/index.css`** — 新增 `.sider-logo .logo-text.sider-title-link` 可点击样式（悬停高亮、键盘焦点框）
- **`frontend/src/pages/projects/ProjectListPage.tsx`** — 当前项目行在名称旁显示「当前项目」标签；操作列「继续」改为「切换」，点击即切换到该项目并进入上次停留的阶段（沿用 `getLastStage` / 默认首个启用阶段），顶部「新建项目」按钮保持不变

---

## [未发布] — 2026-12-28 — 修复旧 ASPICE 项目在 SWE.6 上传 Excel 提示「项目不是测试类型」

### 修复 — 能力判定与项目工作台展示的 SWE.6 入口保持一致

- **`backend/app/core/project_schema.py`** — `project_capabilities()` 的 `test` 能力条件新增「`scope.swe6.enabled` 为真」。旧 aspice 项目没有 `test` 块，但自 `33283c2` 起读时 scope 默认六阶段全开、工作台可进入 SWE.6 并显示上传 Excel 入口；此前能力判定只看 `test` 块 / `project_type == "test"`，导致上传、设置 profile、读写判据、加载项目用例等操作统一返回 400「项目不是测试类型」。新增 `_scope_enables()` 解析显式 scope（缺失按未启用处理）
- **`backend/app/core/creator_store.py`** — `list_all_projects()` 的能力摘要改用解析后的 scope 参与判定，与前端看到的阶段启用状态一致（旧项目文件未写 scope 时也正确返回 `test` 能力）
- **`backend/docs/swe1_6_contracts.md`** — §6 能力判定表更新 `test` 条件
- **`backend/tests/test_project_schema.py` / `test_unified_project.py` / `test_case_version_management.py` / `test_project_cases.py` / `test_case_oracle_check.py` / `test_swe6_standalone.py`** — 更新「非测试项目拒绝」用例：显式关闭 `scope.swe6` 且无 `test` 块的项目仍被拒绝；新增旧 aspice 项目具备 `test` 能力、可上传/加载用例的回归测试

---

## [未发布] — 2026-12-28 — 修复工作区配置页展开日志备注配置后布局被撑开

### 修复 — 右侧配置卡片不再因长路径/长说明文字换行到下一行

- **`frontend/src/pages/WorkspaceConfigPage.tsx`** — 右侧列由 `<Col flex="auto">` 改为 `style={{ flex: '1 1 0%', minWidth: 0 }}`。antd 会把 `flex="auto"` 解析为 `flex: 1 1 auto`，`flex-basis: auto` 仍按内容最大宽度占位；展开「日志备注配置」后其中 `<日志根目录>/<前端IP>/...` 等长路径与长说明不换行，内容最大宽度超过行宽，导致右侧卡片被挤到左侧卡片下一行、占满整行而变形。基准改为 0 后只按剩余空间伸缩，长文本在卡片内部换行

---

## [未发布] — 2026-12-28 — 日志存放改由后端按前端 IP + 测试用例名管理

### 变更 — 前端只保留日志归档开关，后端自动创建日志目录并提供日志下载接口

- **`backend/app/core/log_store.py`** — 新增后端日志目录约定：默认根目录 `backend/runtime/case_logs`（可用 `CASE_LOG_STORAGE_ROOT` 覆盖），结构为 `<日志根目录>/<前端IP>/<测试用例名>/<Sheet>/<用例编号>/<执行时间 YYYYMMDD_HHMMSS>/`，过程日志写入同一日志基目录的 `执行日志/`；提供 `log_storage_root()`、`log_base_dir()`、`execution_log_dir()`、`log_case_dir()`、`resolve_case_log_dir()`、`allowed_log_roots()`，与图片目录同一套「前端 IP + 测试用例名称」逻辑
- **`backend/app/core/log_archive.py` / `execution_log.py` / `executor_adapter.py`** — 移除前端配置的归档路径；`archive_base_dir(log_base)`、`case_archive_dir(..., log_base)`、`archive_case_logs(..., log_base)`、`archive_execution_log_dir(workspace, log_base)`、`execution_log_roots(workspace, log_base)` 改由路由层计算日志基目录；`ExecutorAdapter` 新增 `log_base` 参数并透传给归档
- **`backend/app/core/test_case.py`** — `WorkspaceConfig` 移除 `log_archive_path`（旧配置 JSON 中的该字段加载时忽略），仅保留 `log_archive_enabled`
- **`backend/app/core/terminal_log.py`** — `read_terminal_logs` / `_is_within` 支持多根目录安全校验（后端日志根目录 + 历史 `logs/`）
- **`backend/app/api/routes.py`** — 新增 `_session_log_base` / `_resolve_case_log_dir` / `_find_case_dir_by_log_file`，`/logs/content`、`/logs/terminals`、`/logs/execution`、`/logs/execution/content`、`/cases/remark` 改按日志根目录 + `logs/` 校验并按 `workbook` 定位；移除 `GET /api/workspace/log-archive/check`；新增 `GET /api/cases/logs/availability`、`GET /api/cases/logs/{case_id}/download`（zip，含该用例各次执行日志与终端日志）、`GET /api/cases/logs/download-all`（zip，按当前前端 + 测试用例或 `scope=client` 打包全部用例日志与过程日志，保留相对目录结构）
- **`frontend/src/pages/WorkspaceConfigPage.tsx` / `frontend/src/types/index.ts` / `frontend/src/api/axios.ts`** — 移除 `log_archive_path` 输入框、检查目录按钮与 `checkLogArchivePath` 接口，只保留启用开关并说明后端自动建目录规则；新增日志可用性查询与单用例 / 全部日志 zip 下载封装
- **`frontend/src/pages/Dashboard.tsx` / `CaseDetailPage.tsx`** — 「结果」菜单新增「下载全部日志」一键下载；用例详情页日志区新增「下载日志」按用例下载 zip
- **`frontend/src/components/manual/WorkspaceConfigManual.tsx` / `scripts/user_manual_content.py` / `docs/DETAILED_DESIGN.md`** — 同步日志目录与下载接口说明
- **`backend/tests/test_log_store.py` / `test_log_archive.py` / `test_execution_log.py`** — 新增后端日志目录与下载接口测试（IP / 测试用例隔离、zip 内容、过程日志、`scope=client`、可用性查询）；归档与执行日志测试改为传入 `log_base`

---

## [未发布] — 2026-12-28 — 日志归档在单条用例文件夹内增加时间子文件夹

### 变更 — 单条用例归档目录内部按执行时间建子目录

- **`backend/app/core/log_archive.py`** — `archive_case_dir()` 保持 `<归档根>/<Sheet>/<用例编号>`；`archive_case_logs()` 在用例文件夹内部按执行时间建子文件夹 `<归档根>/<Sheet>/<用例编号>/<YYYYMMDD_HHMMSS>/`，该次执行的 `.log` / `.term.log` / `.terminals.json` 都放在时间文件夹内；同秒重名追加序号，`reuse_stem` 复用同一时间文件夹
- **`backend/app/core/execution_log.py`** — `archive_execution_log_dir()` 保持 `<归档根>/执行日志`（过程日志与板端原始日志同一归档根，不再按日期分层）
- **`backend/tests/test_log_archive.py` / `backend/tests/test_execution_log.py`** — 更新归档路径断言，覆盖用例文件夹内时间子目录、同秒重名、重跑各占一个时间文件夹
- **配置页 / 说明书 / 设计文档 / 注释** — 同步归档结构说明为 `<归档目录>/<Sheet>/<用例编号>/<执行时间>/`

---

## [未发布] — 2026-12-28 — 执行过程日志写入配置的日志归档路径

### 变更 — 日志归档开启时，每次执行的过程日志与板端原始日志放在同一归档根下

- **`backend/app/core/execution_log.py`** — 新增 `archive_execution_log_dir(workspace)`（工作区开启日志归档且配置了 `log_archive_path` 时返回 `<归档目录>/执行日志`，否则回退 `logs/execution`）与 `execution_log_roots(workspace)`（归档目录 + `logs/execution`，兼容历史日志）；`list_execution_logs` / `find_execution_log` 支持 `root_dirs` 合并多目录检索
- **`backend/app/websocket/session_ws_manager.py`** — `start_execution_log` 增加可选 `root_dir` 参数并透传给 `ExecutionLogRecorder`
- **`backend/app/api/routes.py`** — `_run_execution` 启动执行日志时传入 `archive_execution_log_dir(session.workspace)`；`GET /logs/execution` 与 `GET /logs/execution/content` 改为按会话工作区的 `execution_log_roots` 列出/校验日志路径，归档目录与旧 `logs/execution` 中的日志都能查看
- **`backend/tests/test_execution_log.py`** — 新增用例：归档目录/回退目录解析、归档目录与旧目录合并列出及按 run_id 查找
- **`frontend/src/pages/WorkspaceConfigPage.tsx` / `WorkspaceConfigManual.tsx` / `docs/DETAILED_DESIGN.md` / `backend/app/core/log_archive.py`** — 补充说明过程日志写入 `<归档目录>/执行日志/` 及归档目录结构

---

## [未发布] — 2026-12-28 — 图片下载目录改由后端按前端 IP + 测试用例名管理

### 变更 — 前端只保留图片下载开关，后端自动创建图片目录并提供下载接口

- **`backend/app/core/image_store.py`** — 新增后端图片目录约定：`<backend>/runtime/case_images/<前端IP>/<测试用例文件名(去扩展名)>/<Sheet>/<case_id>/*.png`（支持 `CASE_IMAGE_STORAGE_ROOT` 覆盖根目录）；新增 `image_storage_root()`、`client_ip_dir_name()`、`test_case_dir_name()`、`image_base_dir()`、`resolve_client_ip()`（优先 `X-Forwarded-For` / `X-Real-IP`），清理 IP / 用例名中的非法路径字符；保留原 Sheet 布局与旧布局兜底
- **`backend/app/core/session_store.py` / `backend/app/main.py`** — `SessionState` 增加 `client_ip`；HTTP 中间件与 WebSocket 入口记录前端 IP
- **`backend/app/api/routes.py`** — 图片列表、可用性查询、单图读取接口改按「前端 IP + 测试用例名称（请求参数 `workbook`，缺省取当前会话上传的 Excel 文件名）+ Sheet + case_id」定位后端目录；新增 `GET /api/cases/images/{case_id}/download` 将某用例 PNG 打包为 zip 下载；新增 `GET /api/cases/images/download-all` 一键下载（把当前前端+当前测试用例下所有 png / yuv / raw 打包为 zip，保留 `<Sheet>/<case_id>/<文件名>` 目录结构，`scope=client` 时打包该前端 IP 下全部用例文件）；结果 Excel 导出改从该后端目录嵌入用例截图
- **`backend/app/core/executor_adapter.py`** — `ExecutorAdapter` 新增 `image_base` 参数，板端图片下载与 YUV→PNG 转换改为写入后端自动生成的目录，日志文案由“下载到 PC/本机”改为“下载到后端服务器”
- **`backend/app/core/test_case.py`** — `WorkspaceConfig` 移除 `image_download_path`（旧配置 JSON 里的该字段加载时忽略），仅保留 `image_download_enabled`
- **`frontend/src/pages/WorkspaceConfigPage.tsx` / `frontend/src/types/index.ts`** — 移除「PC 本地保存路径」输入框及 `image_download_path` 类型，只保留下载开关并说明后端自动建目录规则
- **`frontend/src/api/axios.ts` / `frontend/src/hooks/useCaseImageAvailability.ts` / `frontend/src/components/CaseImagesModal.tsx`** — 图片查询/读取/打包下载接口支持 `workbook` 参数；图片弹窗支持单张下载与「下载全部图片」（zip）；执行页工具栏「结果」菜单新增「下载全部图片」一键打包 png / yuv / raw；执行页、用例详情页、执行记录详情页传入对应的测试用例文件名
- **`frontend/vite.config.ts`（及生成的 `vite.config.js`）** — `/api`、`/ws` 代理开启 `xfwd: true`，透传 `X-Forwarded-For` 供后端识别真实前端 IP
- **`backend/tests/test_case_image_cache.py`** — 更新缓存语义用例并新增：按 IP / 测试用例名隔离目录、不同前端读不到彼此的图片、打包下载 zip 内容校验；同步清理 `test_buglist_parser.py`、`test_statistics_summary.py` 中的旧字段引用
- **`frontend/src/components/manual/WorkspaceConfigManual.tsx` / `YuvCaptureManual.tsx` / `docs/DETAILED_DESIGN.md`** — 同步说明书与设计文档中的图片目录说明

---

## [未发布] — 2026-12-22 — SWE.2 预设值在前端输入框回显

### 变更 — 架构设计文档的规则层默认值直接落进项目数据，前端输入框可见

- **`backend/app/core/creator_store.py`** — 新增 `_fill_swe2_presets()` / `_default_swe2_software_design()`：`_migrate_swe2()`（读项目时迁移，传入项目上下文）与 `_default_aspice()` 把有预设值的 SWE.2 字段补成规则层默认值，供前端输入框回显：§1.1 目的（按项目代号派生）、§1.2 范围、§1.4 参考文档（按项目 meta / 代号派生）、§1.3/1.5 术语/假设、§3 简介 + 3.3.1/3.3.2 概念说明、§5 内存/CPU 总述、§6 备选架构、§7 集成顺序与六原则描述、`doc_meta`（版本/公司/修订人按项目 meta 回落）。只填空缺/空串/空列表，不覆盖用户已有值；§3.2 模块图源码保持空以沿用模板自带架构图，不改变导出结果
- **`backend/tests/test_swe2_preset_echo.py`** — 新增用例：空项目补齐全部预设、已有值不被覆盖且空串仍补预设、新项目默认结构带预设

---

## [未发布] — 2026-12-22 — 相同步骤编号只识别第一次出现（跳过英文翻译列表）

### 修复 — 中英对照用例的英文翻译步骤不再被重复解析

- **`backend/app/core/command_parser.py`** — `parse_steps_numbered()` 对相同编号只保留第一次出现的步骤：中英对照用例常在中文章节后再附一份从 1 重新编号的英文翻译，重复编号的内容（含英文翻译里的命令）直接忽略；内容为空的不占用编号，整份步骤全为英文时行为不变
- **`backend/tests/test_duplicate_step_numbers.py`** — 新增用例：中英两份编号列表只解析中文部分、纯英文步骤保持解析、首次出现内容为空时保留后续同编号步骤
- **`backend/app/core/command_parser.py`** — `is_wait_only_step()` 支持等待时长后跟标点分隔的补充说明（如「等待8小时，ss」「等待8小时，观察日志」）：补充说明不含可执行命令、也不是显式命令引导语时仍识别为纯等待步骤；「等待30秒后查看输出」这类直接跟动作的写法仍不视为纯等待；「等待2秒，执行命令：ls」照常解析命令并挂接等待时长
- **`backend/tests/test_step_wait.py`** — 新增用例：等待时长后跟标点分隔补充说明仍为纯等待步骤、补充说明含命令时照常解析命令并挂等待
- **`backend/app/core/command_parser.py`** — 取消步骤等待时长上限：`MAX_WAIT_SECONDS` 置为 `None`，`extract_wait_seconds()` 不再把等待时长截断到 24 小时（如「等待100小时」按 360000 秒执行）
- **`backend/tests/test_step_wait.py`** — 上限断言改为校验不设上限（100 小时 / 100 小时 30 分钟）

---

## [未发布] — 2026-12-21 — 跳板机模式推送失败不再误报缺少 sshpass

### 修复 — SFTP 写入失败被 scp 回退掩盖成「请安装 sshpass」

- **`backend/app/core/ssh_manager.py`** — `upload_file()` / `download_file()` 区分 SFTP 失败类型：只有 `open_sftp()` 失败（板端未启用 sftp-server、通道异常等）才回退 scp；SFTP 已建立但 `put` / `mkdir` / `get` 返回远端错误时直接抛出真实原因（含失败的板端路径与 SFTP 详情），不再走 scp 回退。此前跳板机模式下任何 SFTP 异常都会回退 scp，而 scp 回退依赖 sshpass，最终报错变成「跳板机模式的文件传输需要 sshpass」，把「目标路径无写权限，SFTP 返回 Failure」这一真实原因掩盖掉；勾选「sudo 中转」后可成功也印证了这一点（先写 /tmp 再 sudo cp）。新增 `_SftpOpError` 保存远端路径与原始异常，`_sftp_failure_message()` 按权限 / 不存在 / 其他分类给出可操作提示（如「可勾选『sudo 中转』后重试」）
- **`backend/app/api/routes.py`** — `_push_failure_hint()` 在消息已含「sudo 中转」提示时不再重复追加
- **`backend/tests/test_scp_transfer.py`** — 新增 SFTP 写失败不回退 scp、递归上传 mkdir 被拒上报远端目录、下载远端错误不回退 scp 三个用例

---

## [未发布] — 2026-12-18 — 单元测试提示词不再提供源码目录

### 变更 — 单元测试 AI 提示词（总览 + 单文件）只基于测试目录内的被测代码

- **`backend/app/api/casegen_routes.py`** — `_build_unit_test_ai_prompt()` 与 `_build_unit_test_root_prompt()` 移除「源码项目根目录」、源文件在源码项目中的绝对 / 相对路径，以及未覆盖报告中的「源码项目路径」字段；仅列出测试目录内 `mirror/` 下的被测代码，要求 AI 只依据测试目录内的代码编写单元测试，缺失头文件在 `stubs/` 中建立 shadow 头文件，不得访问或依赖测试目录之外的源码目录
- **`frontend/src/pages/casegen/UnitTestGenPage.tsx`** — 更新 AI_PROMPT.md 说明文案（不再包含源码项目路径）
- **`backend/app/templates/unit_test/README.md`** — 同步模板 AI_PROMPT.md 说明
- **`backend/tests/test_unit_test_scaffold.py`** — 提示词回归断言改为校验不包含源码目录路径、「源码项目根目录」与「源码项目路径」

---

## [未发布] — 2026-12-18 — 集成测试提示词不再提供源码目录

### 变更 — 集成测试 AI 提示词只基于测试目录内的被测代码

- **`backend/app/api/integration_routes.py`** — `_build_integration_ai_prompt()` 移除「源码项目根目录」与源文件的源码绝对路径，仅列出测试目录内 `mirror/` 下的被测源文件，要求 AI 只依据测试目录内的代码编写集成测试，缺失头文件在 `stubs/` 中建立 shadow 头文件，不得访问或依赖测试目录之外的源码目录；提示词中不再暴露源码目录路径
- **`backend/tests/test_integration_test_scaffold.py`** — 提示词回归断言改为校验不包含源码目录路径与「源码项目根目录」

---

## [未发布] — 2026-12-18 — 集成测试报告生成与导出

### 新增 — 集成测试报告（按《软件集成测试用例模板.xlsx》导出）

- **`backend/app/templates/integration_test/软件集成测试用例模板.xlsx`** — 纳入项目模板
- **`backend/app/api/integration_report_routes.py`** — 新增集成测试报告模块（`/api/casegen/integration-report`）：解析集成测试 `test_*.cpp` 中的 `CASE_BEGIN` / `CASE_END` 注释块（Test Class / Test API / Test Case ID / Test Case / Test Case Types / Test method / Test case design method / precondition / Test Procedure / Expect Result / Automation / Test Module），关联 `doc/test_results.xml` 的 gtest 结果与 `doc/coverage_summary.txt` / `doc/coverage_uut.info` 覆盖率；`POST /integration-report/build` 返回报告数据，`POST /integration-report/export` 按模板填充导出 Excel（`2-测试用例` 写入用例明细并按需扩展 / 裁剪带样式数据行、`1-测试用例统计` 按 Test Module 汇总 API 总数 / 已覆盖 API / 覆盖率 / 用例总数 / 已执行 / 通过 / 执行率 / 通过率、`Introduction 简介` 的 5 Test Object 写入模块 / 功能 / 软件版本、封面日期同步测试日期）
- **`backend/app/main.py`** — 挂载 `integration_report_router`
- **`frontend/src/types/integrationReport.ts`** — 集成测试报告类型
- **`frontend/src/api/integrationApi.ts`** — 新增 `buildIntegrationTestReport()` / `exportIntegrationTestReport()`
- **`frontend/src/pages/integrationtest/IntegrationTestReportPage.tsx`** — 集成测试报告页面：输入集成测试目录，展示用例表、统计、覆盖率与筛选，支持生成报告与导出 Excel
- **`frontend/src/App.tsx`** / **`frontend/src/components/Layout.tsx`** — 新增 `/integrationtest/report` 路由与「单元测试 → 集成测试报告」菜单
- **`scripts/user_manual_content.py`** / **`docs/测试执行管理系统_使用说明.docx`** — 补充集成测试与集成测试报告说明、接口列表，并重新生成说明书
- **`backend/tests/test_integration_test_report.py`** — 新增集成测试报告测试：注释解析、gtest 结果关联、覆盖率汇总、TEST 宏兜底、空文件、无测试文件报错、模板导出（用例表 / 统计表 / Introduction / 封面 / 扩展行 / 空行处理）

---

## [未发布] — 2026-12-18 — 集成测试执行页与单元测试执行页对齐

### 变更 — 集成测试执行页展示完整报告可视化

- **`backend/app/api/unit_run_routes.py`** — 抽出 `_read_artifact_text()` 复用产物文本读取（文件名合法性、后缀、大小上限校验），`/artifact-text` 接口改为调用它
- **`backend/app/api/integration_routes.py`** — 新增 `POST /api/casegen/integration-test/artifact-text` 接口，复用 `_read_artifact_text()` 读取集成测试 `doc/` 下单个产物文件内容（用于日志 / XML / Markdown 在线预览）
- **`frontend/src/api/integrationApi.ts`** — 新增 `getIntegrationTestArtifactText()` API
- **`frontend/src/components/unittest/UnitCaseReport.tsx`** — `UnitCaseReport` 新增可选 `loadArtifact` 属性，默认仍用单元测试接口，集成测试传入自己的接口，报告可视化组件完全复用
- **`frontend/src/components/integration/IntegrationCaseDetail.tsx`** — 与 `UnitCaseDetail` 对齐：新增「刷新报告」「HTML 覆盖率报告」按钮，展示报告生成时间、加载态与 `UnitCaseReport` 可视化（用例结果统计 / 覆盖率 / 覆盖率明细 / 未覆盖报告 / 产物与日志预览）
- **`frontend/src/pages/integrationtest/IntegrationTestRunPage.tsx`** — 选中用例、扫描完成、运行 / 清除后加载集成测试报告；新增报告请求序号防止过期响应；顶部统计新增「未覆盖」标签；向 `IntegrationCaseDetail` 传入 `report` / `reportLoading` / `onRefreshReport`
- **`backend/tests/test_integration_test_scaffold.py`** — 新增集成测试报告与产物文本接口回归用例

---

## [未发布] — 2026-12-18 — 集成测试提示词补充用例固定格式注释

### 新增 — 集成测试用例固定格式注释

- **`backend/app/api/integration_routes.py`** — `_build_integration_ai_prompt()` 新增第 4 节「每个用例必须带固定格式注释」，要求每个 `TEST` / `TEST_F` 正上方写入 `CASE_BEGIN` / `CASE_END` 注释块，字段顺序固定为 Test Class / Test API / Test Case ID / Test Case / Test Case Types / Test method / Test case design method / precondition / Test Procedure / Expect Result / Automation / Test Module，并说明各字段填写规则；原「修改范围」顺延为第 5 节，工作步骤第 5 条补充按第 4 节添加注释的要求
- **`backend/tests/test_integration_test_scaffold.py`** — 提示词回归断言补充固定格式注释章节与 12 个字段的顺序校验

---

## [4.0.0] — 2026-12-23 — dry-run 执行前可执行性预检（工具优化第一批·方案一 P0）

### 新增 — dry-run 从判据契约检查升级为可执行性预检

- **`backend/app/core/dry_run.py`** — 新增三项独立检查（异常不打断整份报告）：`check_command`（复用执行器 `preview_commands` 链路，检查能否生成非空命令，NA 用例放行、未识别步骤给 warning）、`check_placeholders`（扫描步骤/预期/前置条件里的 `{x}`、`${x}`、`<x>` 占位符，按 profile `params` 判断能否解析）、`check_board_files`（从步骤/前置条件提取绝对路径与常见扩展名文件，按 board `files` 声明与项目工程索引离线判断 `ok / missing / unknown`）；`build_contract_report` 新增 `precheck_failed` 桶、`blocking / warnings / summary` 字段与分级 `problems`，保留全部旧字段（`ok` 仍只看阻断与原有问题，警告不影响 `ok`）
- **`backend/app/api/routes.py`** — `_dry_run_one` 接入三项检查并写入行结果 `checks / blocking / warnings`；`DryRunRequest` 增加 `probe_board`；`dry_run_execution` 透传 `session.workspace`、`ai_parsed_steps` 与 `project_id`
- **`frontend/src/api/axios.ts` / `frontend/src/pages/Dashboard.tsx`** — dry-run 类型补充 `checks / blocking / warnings / precheck_failed / summary`；弹窗新增「预检阻断」统计、阻断/警告 Tag、「仅看问题用例」开关、展开行展示命令生成 / 占位符 / 板端文件三项明细；`handleDryRun` 提示改为阻断项与警告数量
- **`backend/tests/test_dry_run_precheck.py`** — 新增 17 条测试：占位符三种形式识别、参数表解析与空值、命令生成成功/空步骤/纯文字/异常、板端文件无数据源/声明缺失/声明存在、报告分级汇总与旧字段兼容、Unresolved 优先级

## [4.0.0] — 2026-12-23 — 全自动化里程碑版

### 新增 — 核心能力升级与全链路自动化

- **平台/工作区配置方案化** — 平台模板向导（5 步问答式生成 + 后端 schema/生成/草稿接口 + 从已有项目另存预填）、工作区配置方案列表（多方案新建/复制/重命名/删除/导入/导出/设为生效/设为默认）
- **测试执行全流程** — 执行后复位配置与复位命令预览、执行工具栏分组布局、SSH 配置抽屉与状态文案优化、执行会话恢复、多终端实时板端日志、执行耗时记录与日志草稿箱
- **用例生成自动化** — 功能测试（含内置「起流测试」、按掩码生成、标签拖拽排序）、压力测试/稳定性测试统一为模板编辑 + 掩码列表、集成测试用例生成与执行模块、生成预览表格固定列宽
- **ASPICE 文档生成全链路** — SWE.1/SWE.2/SWE.3（需求回灌向导、AI 候选、跨项目 RAG 样本库、组件开关、接口表分页、Campwr 克隆、流程图失败降级），PlantUML 本地渲染后端与双通道切换
- **AI 能力与工程化** — AI 后端配置重构、六阶段联动重构与阶段版本管理、代码分析导航整合、函数时序图工程化
- **文档与说明书** — 架构说明升至 v4.0.0、详细设计说明书 v4.0.0、用户说明书（工作区配置、热插拔自动化等）同步更新

### 说明 — 详细变更清单（按日期倒序）

## [4.0.0] — 2026-12-18 — 执行测试支持执行后复位

### 新增 — 工作区配置新增「执行复位配置」

- **`backend/app/core/test_case.py`** — `WorkspaceConfig` 新增 `reset_enabled`（默认关闭）与 `reset_steps`（复位步骤文本，写法和解析规则与用例「测试步骤」相同）
- **`backend/app/core/executor_adapter.py`** — 新增执行后复位：`execute_all()` 在每条用例完成通知之后调用 `_run_reset_after_case()`，开启复位时按 `reset_steps` 用与用例测试步骤相同的解析器与统一执行器执行一次复位（新建终端会话、执行后自动关闭，不复用也不影响用例自己的终端会话）；复位不参与 AI 判定、不写用例日志 / 归档与备注，实时日志前缀为「[原用例] 执行后复位」，进度条阶段文案带「执行后复位 · 」前缀；复位失败 / 异常 / 用户已停止只记录日志，不改变本条用例结果也不中断后续用例；开启但复位步骤为空时只提示一次；`_execute_unified()` 新增 `log_prefix` 参数并复用 `_current_case` 作为等待日志的用例标识；防抖字段 `_progress_phase` 统一给进度文案加阶段前缀
- **`frontend/src/types/index.ts`** — `WorkspaceConfig` 新增 `reset_enabled` / `reset_steps`
- **`frontend/src/pages/WorkspaceConfigPage.tsx`** — 新增「执行复位配置」折叠分组：勾选「执行完每条用例后复位」后显示复位步骤文本框（等宽字体）、说明文案与「查看将执行的复位命令」按钮（调用 `/steps/preview-commands` 按当前填写文本预览，不执行、不连接 SSH）
- **`frontend/src/components/manual/WorkspaceConfigManual.tsx`** / **`docs/user-guide.html`** / **`scripts/user_manual_content.py`** / **`docs/DETAILED_DESIGN.md`** — 补充执行复位配置说明与字段文档
- **`backend/tests/test_reset_after_case.py`** — 新增执行后复位测试：关闭时不执行、空步骤只提示一次、每条用例后按解析结果执行、异常吞掉并记日志、停止后跳过、进度阶段前缀、配置默认值与复位步骤解析

---

## [4.0.0] — 2026-12-18 — 稳定性测试改为模板编辑与掩码列表

### 变更 — 稳定性测试生成逻辑与压力测试对齐

- **`frontend/src/types/casegen.ts`** — `StabilityTestOptions` 改为与压力测试一致的模板字段（`description` / `prerequisites` / `steps` / `expected` / `priority` / `duration`（自由文本） / `masks?`），移除 `StabilityCameraCombination` 与 `combinations`；`DEFAULT_STABILITY_TEST_OPTIONS` 提供默认模板（命令 `./nvsipl_camera -c {config} -m "{mask}"`，步骤 `输入gc {sensorid}`、`等待{duration}`），默认每台已启用相机各一个单相机掩码
- **`frontend/src/utils/casegen/functionalCases.ts`** — `generateStabilityCases()` 改为复用 `templateMasks()` / `rowsForMask()` / `buildCaseTemplateContext()` / `renderCaseTemplate()`，按掩码逐个生成稳定性用例，新增 `STABILITY_TEMPLATE_PLACEHOLDERS`（在功能测试占位符基础上增加 `{duration}`）；新增 `normalizeStabilityOptions()` 兼容旧草稿中的 `combinations` 结构（按平台拓扑换算为掩码列表并迁移起流时长，早期 `duration_hours` 自动换算为分钟）；清理不再使用的 `buildStressPrerequisites()` / `combinationSensorFps()` / `appendCommandNotes()` 等辅助函数
- **`frontend/src/components/casegen/StabilityGenStep.tsx`** — 重写为与压力测试一致的编辑界面：可编辑用例描述 / 前置条件 / 测试步骤 / 预期结果 / 优先级，测试步骤带占位符标签（含 `{duration}`），「生成用例的掩码」标签列表与快捷键（全删 / 单独相机各一条 / 全体相机），保留持续起流时长自由输入（默认 `1小时30分钟`）、步骤预览与生成按钮；接收 `sensors`
- **`frontend/src/pages/casegen/CaseGenPage.tsx`** — 稳定性测试草稿恢复改用 `normalizeStabilityOptions()`，生成前校验与重置逻辑同步改为基于掩码列表，`StabilityGenStep` 传入 `sensors`
- **`docs/user-guide.html`** — 补充稳定性测试模板编辑与掩码列表说明

---

## [4.0.0] — 2026-12-18 — 生成用例预览表格固定列宽

### 修复 — 预览表格列宽随窗口变化

- **`frontend/src/components/casegen/CasePreviewStep.tsx`** — 提取 `COLUMN_WIDTHS` 统一定义各列固定宽度（# / 用例描述 / 测试类型 / 前置条件 / 测试步骤 / 预期结果 / 优先级），表格启用 `tableLayout="fixed"`，横向滚动宽度由各列宽度自动求和（`TABLE_SCROLL_X`），生成用例在前端展示时每列宽度固定不变

---

## [4.0.0] — 2026-12-18 — 掩码列表添加快捷键

### 新增 — 掩码列表快捷操作

- **`frontend/src/components/casegen/FunctionalGenStep.tsx`** / **`frontend/src/components/casegen/StressGenStep.tsx`** — 「生成用例的掩码」标签列表下方新增三个快捷键按钮：「全删」清空掩码列表（该用例/压力测试不生成用例）；「单独相机各一条」在现有掩码列表后追加每台已启用相机对应的单相机掩码（已存在的不重复添加）；「全体相机」在现有掩码列表后追加一个包含全部已启用相机的组合掩码（已存在则不重复添加）
- **`docs/user-guide.html`** — 补充掩码列表快捷键说明

---

## [4.0.0] — 2026-12-18 — 压力测试改为模板编辑与掩码列表

### 变更 — 压力测试生成逻辑与功能测试对齐

- **`frontend/src/types/casegen.ts`** — `StressTestOptions` 改为与功能测试预设一致的模板字段（`description` / `prerequisites` / `steps` / `expected` / `priority` / `repeat_count` / `masks?`），移除 `StressCameraCombination` 与 `combinations`；`DEFAULT_STRESS_TEST_OPTIONS` 内置默认模板，默认每台已启用相机各一个单相机掩码，每个掩码各生成一条用例
- **`frontend/src/utils/casegen/functionalCases.ts`** — `generateStressCases()` 改为复用 `templateMasks()` / `rowsForMask()` / `buildCaseTemplateContext()` / `renderCaseTemplate()`，按掩码逐个生成压力测试用例，支持所有功能测试占位符并新增 `{repeat_count}`（`STRESS_TEMPLATE_PLACEHOLDERS`）；新增 `normalizeStressOptions()` 兼容旧草稿中的 `combinations` 结构（按平台拓扑换算为掩码列表并迁移反复起流次数）
- **`frontend/src/components/casegen/StressGenStep.tsx`** — 重写为与功能测试一致的编辑界面：可编辑用例描述 / 前置条件 / 测试步骤 / 预期结果 / 优先级，测试步骤带可点击追加的占位符标签（含 `{repeat_count}`），「生成用例的掩码」使用 `Select mode="tags"` 标签列表（默认单相机掩码、手动输入组合掩码、恢复默认单相机掩码、空掩码提示），并保留反复起流次数输入、步骤预览与生成按钮；接收 `sensors` 以支持帧率等占位符
- **`frontend/src/pages/casegen/CaseGenPage.tsx`** — 压力测试草稿恢复改用 `normalizeStressOptions()`，生成前校验与重置逻辑同步改为基于掩码列表，`StressGenStep` 传入 `sensors`
- **`docs/user-guide.html`** — 补充压力测试模板编辑与掩码列表说明

---

## [4.0.0] — 2026-12-18 — 功能测试标签支持拖拽排序

### 新增 — 拖拽调整功能测试标签顺序

- **`frontend/src/types/casegen.ts`** — `FunctionalTestOptions` 新增 `tab_order: string[]`（预设 key 与自定义用例 id 的混合顺序，默认空数组）
- **`frontend/src/components/casegen/FunctionalGenStep.tsx`** — 标签拖拽改为指针事件实现：按下后移动超过 4px 才进入拖拽（不影响普通点击切换标签），渲染与标签同尺寸的浮动标签跟随鼠标；拖拽时直接用 `transform: translate3d` 更新浮动标签位置（不触发 React 重渲染），位置计算与换位判断合并到 `requestAnimationFrame` 每帧一次，并在拖拽开始时缓存各标签位置、换位后下一帧重新测量，解决拖动卡顿；按鼠标所在标签行与其他标签中点判断插入位置并实时更新 `tab_order`（随草稿自动保存），原标签半透明占位，拖拽结束抑制一次 click 防止误切换；未在 `tab_order` 中的标签按默认顺序（预设在前、自定义在后）追加；标签说明补充拖拽排序提示
- **`frontend/src/utils/casegen/functionalCases.ts`** — 新增 `orderedFunctionalTabs()`，`generateFunctionalCases()` 改为按标签页顺序（`tab_order`，未记录的预设在前、自定义用例在后，跳过已关闭预设）交替生成预设与自定义用例，生成结果的用例顺序与界面标签顺序一致
- **`frontend/src/components/casegen/FunctionalGenStep.tsx`** — 标签顺序复用 `orderedFunctionalTabs()`，与生成顺序保持一致
- **`docs/user-guide.html`** — 功能测试预设标签说明补充拖拽排序

---

## [4.0.0] — 2026-12-18 — 新增内置功能测试「起流测试」

### 新增 — 起流测试预设

- **`frontend/src/types/casegen.ts`** — `PRESET_CASE_KEYS` 新增 `stream`，新增 `TEST_TYPE_STREAM = '起流测试'`，`FunctionalTestSelection` 新增 `stream`（默认启用）
- **`frontend/src/utils/casegen/functionalCases.ts`** — `PRESET_COMMAND_TEMPLATES` 新增起流命令 `sudo ./nvsipl_camera -c {config} -m "{mask}" -R -0 -1 -2 -s`；`PRESET_CASE_DEFAULTS` 新增 `stream` 模板（步骤为在板端终端执行该命令，预期可正常起流且帧率稳定在 30FPS）
- **`frontend/src/components/casegen/FunctionalGenStep.tsx`** — 新增「起流测试」预设标签及说明
- **`frontend/src/pages/casegen/CaseGenPage.tsx`** — 生成前校验的功能测试类型列表加入 `stream`，草稿恢复补充 `stream` 默认值
- **`docs/user-guide.html`** / **`scripts/user_manual_content.py`** — 预设数量 5 → 6，补充起流测试说明

---

## [4.0.0] — 2026-12-17 — 功能测试用例支持按掩码配置生成相机

### 新增 — 每条功能测试用例通过掩码指定生成相机

- **`frontend/src/types/casegen.ts`** — `PresetCaseEdit` 与 `CustomCaseTemplate` 新增可选字段 `masks`（`-m` 掩码字符串列表），未填写时默认每台已启用相机各一个单相机掩码；删除 `per_camera` 字段，每个掩码固定各生成一条用例
- **`frontend/src/utils/casegen/functionalCases.ts`** — 新增 `defaultTemplateMasks()`、`templateMasks()`、`maskMatchesRow()`、`rowsForMask()`：按掩码解析各 Group 位掩码并匹配已启用相机；预设与自定义用例按掩码逐个生成用例（每个掩码各一条），`{mask}` 占位符取当前掩码，组合掩码的 `{group}` / `{module}` 合并为 `+` 连接、`sensor_id` 置空；掩码未匹配到已启用相机时仍用第一台已启用相机替换其他占位符；内置预设模板描述改为「验证 {mask} 的…」并恢复 ro 预设模板
- **`frontend/src/components/casegen/FunctionalGenStep.tsx`** — 原「生成用例的相机」多选改为「生成用例的掩码」标签列表（`Select mode="tags"`）：默认列出每台已启用相机的单相机掩码，可直接输入掩码后回车添加或删除标签，非默认配置时可一键恢复默认；删除「每个掩码各生成一条（否则仅生成一条）」开关，默认每个掩码各生成一条；未配置掩码时提示该用例不会生成；用例条数统计与测试步骤预览按掩码计算
- **`docs/user-guide.html`** — 更新功能测试按掩码配置生成相机的说明

---

## [4.0.0] — 2026-12-17 — 功能测试移除公共参数配置与对应占位符

### 移除 — 功能测试不再提供公共参数配置

- **`frontend/src/components/casegen/FunctionalGenStep.tsx`** — 删除「公共参数」区域的 `-f 输出目录`、`--skipFrames`、`--writeFrames`、`--nito NITO 目录` 输入框；自定义用例默认步骤直接写出 `./picture/`、`10`、`1` 等默认值
- **`frontend/src/types/casegen.ts`** — 删除 `RawLightingOptions`、`DEFAULT_RAW_LIGHTING_OPTIONS` 与 `FunctionalTestOptions` 中的 `image_path` / `skip_frames` / `write_frames` / `nito_path` 字段
- **`frontend/src/utils/casegen/functionalCases.ts`** — 删除 `{image_path}`、`{nito_path}`、`{skip_frames}`、`{write_frames}` 占位符与上下文字段；预设命令模板及命令构造函数直接使用默认值（`./picture/`、`./nito/`、`10`、`1`）
- **`frontend/src/utils/casegen/faultCases.ts`** — 移除构建基础上下文时对已删除 `nito_path` 字段的依赖；故障测试保留自身「`{nito_path}`」占位符
- **`docs/user-guide.html`** / **`scripts/user_manual_content.py`** — 同步删除占位符说明中的 `{image_path}` / `{nito_path}` / `{skip_frames}` / `{write_frames}` 条目

### 移除 — 再移除 al 有效像素 / 帧率预期 / YUV 通道占位符与通道配置

- **`frontend/src/utils/casegen/functionalCases.ts`** — 删除 `{al_pixels}`、`{expected_fps}`、`{yuv_channel_text}`、`{yuv_channel_args}`、`{yuv_channels}` 占位符及其上下文字段；预设模板中的对应文本改为固定文案，YUV 命令固定使用 `-1 -2`（启用 ISP0、关闭 ISP1/2）；`buildCaseTemplateContext` 移除不再使用的 `options` 参数
- **`frontend/src/components/casegen/FunctionalGenStep.tsx`** — 移除 YUV 标签页中的「YUV 输出通道」勾选区域与相关说明，YUV 预设描述改为固定的 ISP0 输出说明
- **`frontend/src/types/casegen.ts`** — 删除 `YUV_CHANNELS` / `YuvChannel` 及 `FunctionalTestOptions.yuv_channels`
- **`frontend/src/pages/casegen/CaseGenPage.tsx`** — 删除生成前的 YUV 通道校验与旧草稿的 `yuv_channels` 回退逻辑
- **`frontend/src/utils/casegen/functionalCases.ts`** — 删除 `{module_text}`、`{resolution_text}`、`{group_mask}`、`{mask_bit}` 占位符及其上下文字段；预设前置条件统一改为「模组 {module} 已正确连接」，YUV 预期结果改为固定文案
- **`frontend/src/types/casegen.ts`** / **`frontend/src/utils/casegen/functionalCases.ts`** / **`frontend/src/components/casegen/FunctionalGenStep.tsx`** / **`frontend/src/pages/casegen/CaseGenPage.tsx`** — 删除 al 测试与 th 测试两个内置预设模板：移除 `PRESET_CASE_KEYS` 中的 `al` / `th`、`TEST_TYPE_AL` / `TEST_TYPE_TH`、`FunctionalTestSelection` 的 `al` / `th`、`FunctionalTestOptions.th_sensors`、`isThTestSensor`、`buildThCommand`、`{th_command}` 及 th 型号选择面板与生成前校验；`CasePreviewStep` 测试类型颜色映射同步移除 `al测试` / `th测试`
- **`docs/user-guide.html`** / **`scripts/user_manual_content.py`** — 预设数量由 7 个改为 5 个，删除 al / th 预设说明

---

## [4.0.0] — 2026-12-17 — 说明书页面记住选中页签与滚动位置

### 新增 — 说明书页签与滚动位置保存到 sessionStorage

- **`frontend/src/pages/ManualPage.tsx`** — Tabs 改为受控：选中的条目页签与各页签在内容区（`.page-content`）的纵向滚动位置写入 sessionStorage（key 带 `sessionId`，与当前标签页会话同生命周期，新标签页不沿用旧状态）；切换页面后重新进入、刷新页面或 `pagehide` 时保存，重新挂载后等布局完成再用两层 `requestAnimationFrame` 恢复（内容高度尚在变化时逐帧重试，最多 8 帧），切换页签时先记录当前页签滚动位置、再恢复目标页签上次位置（未记录过的页签回到顶部）；恢复期间屏蔽滚动写回，避免布局未稳定时被截断的位置覆盖记录；滚动位置先缓存在 ref 中，卸载时若页面内容已被下一个路由替换（`isConnected` 为 false）则写回缓存值而非被浏览器截断的实时 `scrollTop`，防止切到较短页面时把记录覆盖成 0；读取时校验页签 key 与数值，数据损坏回退默认值

---

## [4.0.0] — 2026-12-17 — 删除工作区配置「Camera 翻转配置」

### 移除 — 工作区配置不再提供 Camera 翻转配置文件路径覆盖

- **`frontend/src/pages/WorkspaceConfigPage.tsx`** — 「路径覆盖配置」删除「启用 Camera 翻转配置」开关与「板端翻转配置文件路径」输入框
- **`frontend/src/types/index.ts`** / **`backend/app/core/test_case.py`** — `WorkspaceConfig` 删除 `cam_rotate_cfg_enabled` / `cam_rotate_cfg_path` 字段；已保存的旧配置文件中残留的这两个字段在读取时被忽略
- **`backend/app/core/executor_adapter.py`** — 删除步骤执行与命令预览中对 `export CAM_ROTATE_CFG_PATH=...` 的覆盖改写，命令按用例步骤原样下发
- **`frontend/src/components/manual/WorkspaceConfigManual.tsx`** — 说明书「工作区配置 → 路径覆盖配置」删除 Camera 翻转配置条目与提示
- **`docs/user-guide.html`** / **`docs/DETAILED_DESIGN.md`** — 同步删除 Camera 翻转配置的工作区配置说明与字段表条目

---

## [4.0.0] — 2026-12-17 — 说明书新增「工作区配置」条目

### 新增 — 说明书页面补充工作区配置说明

- **`frontend/src/components/manual/WorkspaceConfigManual.tsx`** — 新增说明书条目：说明工作区配置的入口与生效方式（保存到浏览器本地并同步后端、执行开始时取配置快照、下载时读取最新配置），逐项解释基础信息、路径覆盖配置（Nito / Image 存储）、拍图下载配置、日志上限与日志归档、备注列日志格式（图片与文字两种模式及图片参数）、报告生成配置（BugList）、AI 判定配置，以及「单元测试配置」中复用的字段与注意事项
- **`frontend/src/pages/ManualPage.tsx`** — 「软件测试 → 说明书」新增「工作区配置」页签，置于「热插拔自动化」之后

---

## [4.0.0] — 2026-12-17 — 工作区配置日志归档目录

### 新增 — 执行时把完整日志另存到指定目录（`<Sheet>/<用例编号>/`）

- **`backend/app/core/test_case.py`** — `WorkspaceConfig` 新增 `log_archive_enabled`（默认 `False`）与 `log_archive_path`；`TestCase` 新增 `log_archive_file`（归档说明，仅在执行结果中展示，不参与 Excel 回写）
- **`backend/app/core/log_archive.py`** — 新增归档模块：`archive_base_dir` 解析归档根目录（支持 `~` 与相对路径）、`case_archive_dir` 生成 `<归档路径>/<Sheet>/<用例编号>/`（Sheet 为空时不加这一层，目录名做非法字符替换与长度截断，`N/A` 不会生成子目录）、`archive_case_logs` 写出 `<时间戳>.log` 并复制多终端日志与终端清单（同秒重名追加 `_1` 序号，`reuse_stem` 复用同一份归档）、`check_archive_path` 创建目录并写空文件验证可写
- **`backend/app/core/executor_adapter.py`** — `_write_case_log` 保留一份**未经上限截断**的累计日志（`_archive_buffers`，追加写入时与上一份拼接）并调用 `_archive_case_log` 归档；同一用例多次写日志（判定前写入、异常时追加）复用同一文件基名，目录里只留一次执行的一套日志；`_execute_single` 开始处调用 `_reset_archive_state`，重跑用例不会覆盖上一轮的归档文件。归档失败只打印 `[WARN]`，不影响执行与判定
- **`backend/app/api/routes.py`** — 新增 `GET /api/workspace/log-archive/check`：检查（并尝试创建）归档目录，返回是否可用、说明与实际解析后的绝对路径
- **`frontend/src/types/index.ts`** / **`frontend/src/api/axios.ts`** — `WorkspaceConfig` 同步新增两个字段；新增 `checkLogArchivePath()` 调用检查接口
- **`frontend/src/pages/WorkspaceConfigPage.tsx`** — 「日志备注配置」新增「启用日志归档」开关、归档路径输入框与「检查目录」按钮；开启后说明归档结构为 `<归档目录>/<Sheet>/<用例编号>/`、归档内容不受「执行日志上限」截断、目录不存在会自动创建且重名不覆盖历史日志
- **`backend/tests/test_log_archive.py`** — 新增回归用例：目录名清洗、`<Sheet>/<用例编号>` 目录结构、完整日志不截断、同秒重名去重、`reuse_stem` 覆盖、终端日志与清单复制、写盘失败不抛异常、目录检查、内部日志被截断时归档仍完整、重跑用例生成新归档文件

---

## [4.0.0] — 2026-12-15 — 单条用例记录执行耗时并同步到日志草稿箱

### 新增 — 每条用例的执行耗时字段

- **`backend/app/core/test_case.py`** — `TestCase` 新增 `duration_seconds`（秒）：`model_dump` 一并返回，旧会话数据缺省为 0
- **`backend/app/core/executor_adapter.py`** — 用例执行结束（含 NA）时按 `TestResult.duration` 回写 `case.duration_seconds`；`case_complete` 消息带上该值
- **`backend/app/websocket/session_ws_manager.py`** / **`backend/app/websocket/manager.py`** — `send_case_complete` 新增 `duration_seconds` 字段
- **`backend/app/api/routes.py`** — 执行结果同步回会话时带上耗时；新执行开始时清零；草稿恢复接口接受 `duration_seconds` 并写回会话用例
- **`frontend/src/types/index.ts`** / **`frontend/src/hooks/useWebSocket.ts`** / **`frontend/src/stores/useStore.ts`** — 前端 `TestCase` 与 `case_complete` 增加耗时字段，实时执行时随用例完成一起落盘；重置用例时清零
- **`frontend/src/pages/Dashboard.tsx`** — 用例表格新增「执行耗时」列（可在「显示列」中开关、支持排序）
- **`frontend/src/stores/useStore.ts`** — 显示列配置增加版本迁移：旧配置首次读取时自动补上「执行耗时」列，之后用户隐藏该列不会被刷新重新加回
- **`frontend/src/utils/executionDraft.ts`** — 日志草稿的每条用例新增 `duration_seconds`：自动/手动保存、编辑同步、草稿导出导入与恢复均保留耗时；草稿箱查看与列表展示单条耗时及总耗时
- **`frontend/src/components/ExecutionDraftBox.tsx`** — 草稿详情展示每条用例耗时，草稿列表展示累计耗时
- **`backend/tests/test_case_duration.py`** — 新增回归用例：`TestResult` 耗时计算与序列化、会话同步保留单条耗时、重新执行时清零

---

## [4.0.0] — 2026-12-15 — 测试执行页支持手动编辑用例测试状态

### 新增 — 用例表格「状态」列可直接修改状态

- **`backend/app/api/routes.py`** — `/api/cases/update` 新增 `status` 字段：把手动选择的状态归一化为工作簿标准写法（`Pass` / `Fail` / `NT` / `NA` / `BLOCK` / `Review`，兼容大小写、中文「通过/失败/未测试/不适用/阻塞/待确认」与 `NEED_REVIEW`）；只改状态列，不覆盖实际结果、BUG 判定与执行日志；执行进行中仍拒绝编辑；非法状态返回 400。下载结果时沿用会话状态覆盖工作簿，手动状态会写进结果文件
- **`frontend/src/api/axios.ts`** — 新增 `updateCaseStatus(caseKey, status)` 调用 `/cases/update`
- **`frontend/src/pages/Dashboard.tsx`** — 用例表格「状态」列的 Tag 变为可点击下拉菜单，列出 Pass / Fail / NT / NA / BLOCK / 待确认 六个状态；保存后立即刷新状态、统计卡片与通过率，并同步到执行日志草稿；执行进行中禁用编辑，保存中的 Tag 显示加载图标
- **`frontend/src/pages/Dashboard.tsx`** — 统计卡片新增「NA」「Block」「待确认」三项计数，状态统一按大写匹配，兼容空状态与旧数据的大小写差异；NT / NA 卡片补充中文备注「未测试 / 不适用」
- **`frontend/src/pages/Dashboard.tsx`** — 通过 / 失败 / NT / NA / Block / 待确认 统计卡片支持点击直接筛选对应状态的用例，筛选结果同步到状态下拉框并回到第一页；再次点击当前卡片取消筛选，生效中的卡片以蓝色边框与浅蓝底色高亮
- **`frontend/src/pages/Dashboard.tsx`** — 页签栏新增「全部页签」选项：选中后用例表格同时展示功能测试、故障测试等所有用例表的内容，类型筛选、状态筛选、统计卡片点击筛选、批量选择与分页均按全部页签生效；切回单个页签仍只看该表
- **`backend/tests/test_manual_case_status.py`** — 新增回归用例：状态别名归一化、仅修改状态且不动实际结果 / BUG / 日志、拒绝非法状态、执行中拒绝编辑、下载副本写入手动状态
- **`scripts/user_manual_content.py`** / **`docs/测试执行管理系统_使用说明.docx`** — 「用例表格与行内编辑」补充「点击状态标签手动修改状态」「点击统计卡片筛选状态」与「全部页签合并展示」的操作说明
- **`docs/DETAILED_DESIGN.md`** — `/api/cases/update` 职责补充可更新字段

---

## [4.0.0] — 2026-12-14 — 说明书新增「热插拔自动化」测试方案

### 新增 — 用 I2C 上下电替代人工拔插的自动化测试条目

- **`frontend/src/components/manual/HotplugAutomationManual.tsx`** — 新增说明书条目：说明终端A 起流、终端B 通过 `i2cmastercmd` 给模组下电（`-w 0x20`）/ 上电（`-w 0x2f`）的方案，给出 4 步基础示例、循环热插拔浸泡示例、预期结果写法与注意事项；示例步骤按当前 `CommandParser` 规则编写，可在条目内直接预览下发到板端的命令
- **`frontend/src/pages/ManualPage.tsx`** — 「软件测试 → 说明书」新增「热插拔自动化」页签，并同步页脚的条目维护说明

---

## [4.0.0] — 2026-12-14 — 文字版日志改为「备注」单元格内文本框

### 变更 — 备注列「文字」日志模式：在单元格里创建文本框放全文

- **`backend/app/core/excel_textbox.py`** — 新增模块负责文本框（DrawingML 形状）的生成与读写：openpyxl 3.1.2 的形状序列化有缺陷（`cNvSpPr` 抛 `AttributeError: 'Bool' object has no attribute 'to_tree'`），且读盘时会丢弃所有形状，因此改在 openpyxl 保存后直接改写 xlsx 包（补 `xl/drawings/drawingN.xml`、工作表关系与内容类型）。对外提供 `plan_text_box`（按日志行数与宽度自适应字号，返回字号/宽/高）、`inject_text_boxes`（写入，先清掉旧的日志文本框，重复下载不叠加）、`read_text_boxes`（读回文本与原始片段）、`remove_text_boxes`（按单元格移除）
- **`backend/app/core/excel_textbox.py`** — 文本框的 `<a:bodyPr>` 带 `vertOverflow="clip" horzOverflow="clip"`：日志全文整份写进文本框，超出框体范围的部分由阅读器裁剪隐藏，不再溢出到单元格或打印到别的页。日志行不会被代码删减或截断，拖动放大文本框即可看到后面的内容
- **`backend/app/core/excel_handler.py`** — 新增 `embed_log_text_boxes`：把每条用例执行日志（多终端按 `===== 终端 =====` 分段）全文写入备注单元格的文本框，同时清掉该单元格里的日志文字与旧图片，并按文本框尺寸放大行高 / 列宽；`clear_log_text_boxes` 在切回图片模式或备注被改写时移除旧文本框；`save()` 统一在保存后注入文本框（原 7 处直接 `workbook.save(...)` 也改走 `save()`），保证其它写回路径不会丢形状；`_restore_log_text_boxes` 在 `load()` 时把文本框日志读回 `TestCase.remarks`，重新上传后再下载仍能取到完整日志
- **`backend/app/api/routes.py`** — 下载结果时 `log_remark_mode="text"` 改为调用 `embed_log_text_boxes`（先清旧图片与旧文本框），并把日志阶段纳入两种模式的进度总量
- **`backend/app/core/test_case.py`** — 工作区配置新增 `log_text_box_width`（默认 `360`，文本框宽度 px）
- **`frontend/src/pages/WorkspaceConfigPage.tsx`** — 文字模式下新增「文本框宽度 (px)」配置与说明；**`frontend/src/types/index.ts`** / **`docs/DETAILED_DESIGN.md`** 同步字段
- **`backend/tests/test_log_text_box.py`** — 新增回归用例：每条用例一个文本框、日志全文（含最后一行）都在文本框段落里、框体带 `clip` 属性、超过 32767 字符的日志不被截断、1500 行字号自动缩小、重复下载不叠加、切回图片模式移除文本框、部分导出保留其它用例文本框、文本框排在用例截图上方、下载接口文字模式完整链路

### 新增 — 日志备注配置：最大日志行数（从后往前截取）

- **`backend/app/core/test_case.py`** — 工作区配置新增 `log_remark_max_lines`（默认 `0` = 不限制）：只保留「备注」列日志末尾这么多行，从后往前截取以保留最近输出
- **`backend/app/core/terminal_log.py`** — 新增 `cap_log_lines()`（按行数保留末尾，返回截掉的行数）与 `cap_remark_log_lines()`（多终端 `===== 终端 =====` 日志按终端均分行数预算，每段都保留标题；避免整份尾部截取把靠前终端整段丢掉）
- **`backend/app/core/excel_handler.py`** — `embed_log_text_boxes(..., max_lines=0)` 与 `embed_log_images(..., max_lines=0)` 支持按行数截取：文本框在开头标注「… 日志过长，前部 N 行已省略（仅保留最近 M 行）…」；日志图片在渲染前截取并**同步平移 `source_line_offset`**，保证用户按行号手动选择的高亮仍指向正确的日志行
- **`backend/app/api/routes.py`** — 下载结果时把 `log_remark_max_lines`（0 ~ 1000000）传给日志图片与日志文本框两条路径
- **`frontend/src/pages/WorkspaceConfigPage.tsx`** — 「日志备注配置」新增「备注最大日志行数」输入框与说明，对图片 / 文字两种格式都生效；**`frontend/src/types/index.ts`** / **`docs/DETAILED_DESIGN.md`** 同步字段
- **`backend/tests/`** — `test_terminal_log.py` 新增 5 个截取用例（末尾保留、0 不限制、忽略结尾空行、多终端均分、无标题回退）；`test_log_text_box.py` 新增文字模式按行数截取 / 默认不限制；`test_embed_case_images.py` 新增图片按行数截取与**行号偏移随截取平移**的用例

---

## [4.0.0] — 2026-12-14 — 日志图片支持渲染完整日志文本，并按 Excel 缩放

### 新增 — 备注列日志图片可渲染完整日志文本（不省略任何行）

- **`backend/app/core/log_image.py`** — `render_log_image` 新增 `full_text` 参数：为 `True` 时按原始行号渲染每一行日志，既不裁剪板端系统日志分段、也不按 AI 证据挑选关键行、也不按 `max_height` 截断，图片高度随日志行数增长；超过 `_FULL_TEXT_MAX_ROWS` / `_FULL_TEXT_MAX_PIXELS` 的极端日志才在末尾追加一行省略提示，避免导出时渲染耗尽内存。`full_text` 同时进入渲染缓存键，与普通模式互不干扰
- **`backend/app/core/log_image.py`** — `_wrap_line` 改为按字符宽度累加（带字符宽度缓存）实现换行：原实现逐字符测量整段前缀，是 O(n²)，数千行完整日志要 30 秒；现在同一份 6000 行日志约 3 秒。行数超过 600 的图片保存时跳过 PNG `optimize` 全图扫描（体积略增，保存从数秒降到亚秒级）
- **`backend/app/core/excel_handler.py`** — `embed_log_images` 新增 `full_text` / `full_text_scale` 参数：完整日志图片插入 Excel 时除受显示宽度约束外，再按「Excel 单行行高上限 × 缩放比例」等比缩小，保证图片完整落在单元格内、不压住下一行；多终端时按数量均分允许高度
- **`backend/app/core/test_case.py`** — 工作区配置新增 `log_image_full_text`（默认 `False`）与 `log_image_full_text_scale`（默认 `100`）
- **`backend/app/api/routes.py`** — 下载结果时按工作区配置传入 `full_text` / `full_text_scale`（缩放比例限制在 10~100%）
- **`frontend/src/pages/WorkspaceConfigPage.tsx`** — 「日志备注配置」在图片模式下新增「渲染完整日志文本（不省略任何行）」勾选项，勾选后显示「完整日志在 Excel 中的缩放 (%)」配置项
- **`frontend/src/types/index.ts`** — `WorkspaceConfig` 新增两个字段的类型声明
- **`docs/DETAILED_DESIGN.md`** — 工作区配置表补充两个新字段
- **`backend/tests/test_log_image_cache.py`** / **`backend/tests/test_embed_case_images.py`** — 新增回归用例：完整日志保留全部行、极端日志有上限、模式切换重新渲染、插入 Excel 后受行高上限约束、缩放比例调小后图片与行高变小

---

## [4.0.0] — 2026-12-14 — 新增集成测试用例生成与执行模块

### 新增 — 集成测试用例：所选源文件作为一个测试套件生成到测试目录根

- **`backend/app/api/integration_routes.py`** — 新增 `/api/casegen/integration-test` 路由：`source-scan`（复用单元测试的源码扫描规则）、`generate-scaffold`（所选源文件视为一个集成测试套件，不划分 Module，直接生成到测试目录根）、`scan`（兼容旧的 类别/器件/用例 目录结构）、`run` / `clear` / `report`（执行 run.sh、清理产物、解析 gtest XML 与覆盖率）
- **`backend/app/templates/integration_test/`** — 新增 `Makefile.template` 与 `run.sh.template`：生成 `mirror/`（保留源码相对路径的源文件与同主文件名头文件）、测试源文件、`stubs/`、`doc/`、`AI_PROMPT.md`，并复用单元测试模块的 gtest / lcov 工具链；测试目录不允许与源码目录相同或位于其内部
- **`backend/app/api/unit_run_routes.py`** — `_scan_test_root` / `_resolve_case_directory` 增加 `kind_label` 参数，错误提示区分「单元测试 / 集成测试」；集成测试直接复用扫描、执行与报告解析逻辑
- **`backend/app/main.py`** — 注册集成测试路由（`/api/casegen/integration-test`）
- **`frontend/src/pages/casegen/IntegrationTestGenPage.tsx`** — 新增三步向导：源码目录 → 勾选参与集成的源文件 → 指定测试目录并生成；编辑状态自动保存到 sessionStorage，草稿箱独立于单元测试模块
- **`frontend/src/pages/integrationtest/IntegrationTestRunPage.tsx`** — 新增集成测试执行页：识别单个集成测试套件，支持运行、清除产物，展示用例文件是否仍为空、运行结果与覆盖率摘要
- **`frontend/src/components/Layout.tsx`** — 「单元测试」侧边栏改为单元测试 + 集成测试分区，新增「集成测试用例」「集成测试执行」入口；路由按 `/casegen/integration`、`/integrationtest/run` 高亮
- **`backend/tests/test_integration_test_scaffold.py`** — 新增集成测试脚手架回归用例

### 改进 — 单元测试用例页说明与 AI 提示词工作流对齐

- **`frontend/src/pages/casegen/UnitTestGenPage.tsx`** — 去掉「开发中」标签，说明改为：生成的 `test_源文件名.cpp` 为空白占位，将同目录 `AI_PROMPT.md` 交给 AI 编程工具补充 gtest 用例，完成后在「单元测试报告」页查看结果

---

## [4.0.0] — 2026-12-04 — 修复部分执行时未选用例备注被写入日志文字

### 修复 — 只执行 / 只下载部分用例时未选用例「备注」被上一轮日志覆盖

- **`backend/app/core/excel_handler.py`** — `save_results()` 按 `executed_case_keys` 限定执行结果的写回范围：实际结果、BUG 列、备注日志、测试版本 / 人员 / 日期只写本次真正执行过的用例；未选用例保持工作簿原内容。此前未选用例会按会话里遗留的 `log_file` / `remarks` 重新生成日志，导致「备注」被写入上一轮执行日志文字（图片模式下载清空文字后再执行部分用例时尤其明显）
- **`backend/app/api/routes.py`** — 执行结束同步会话与异常收尾同步均传入本次实际执行过的 `case_key`：未选用例的状态、备注等字段保持原内容，不再被上一轮遗留结果覆盖
- **`backend/tests/test_execution_log_draft.py`** — 新增回归用例：只执行部分用例时未选用例备注保持为空、会话同步只更新本次执行的用例

---

## [4.0.0] — 2026-12-04 — 修复 UYVY/YUYV 转 PNG 色度串行

### 修复 — 4:2:2 打包格式 YUV 转 PNG 图像下半部分颜色错误

- **`backend/app/core/yuv2img.py`** — `_packed422_to_rgb` 的色度平面高度由 `h//2` 改为 `h`：YUV422（UYVY/YUYV）只在水平方向降采样，每行都有独立的 U/V，原先按 YUV420 取半高色度只会用到上半部分的色度并拉伸到全幅，导致下半部分颜色串成上半部分
- **`backend/app/core/yuv2img.py`** — 无 Pillow 的内置编码器 `_fallback_yuv_to_rgb` 同步修正：422 格式按行取色度（`crow = i`），420 仍按 2x2 共用（`crow = i >> 1`）
- **`backend/tests/test_yuv2img.py`** — 新增回归用例：UYVY/YUYV 上下半幅不同色时每行取本行色度、内置编码器一致、同一字节按两种布局解读结果不同、420 色度仍垂直降采样

---

## [4.0.0] — 2026-12-03 — 推送文件页支持一键全选

### 新增 — 推送前可快速选择要推送的文件

- **`frontend/src/pages/FilePushPage.tsx`** — 扫描出的文件树上方新增「全选」「取消全选」按钮：全选勾选所有匹配文件并加入下方推送列表（保留已配置的板端路径与 sudo 设置），取消全选清空勾选与推送列表
- **`frontend/src/pages/FilePushPage.tsx`** — 下方推送列表新增「推送」勾选列（表头可一键全选/全不选）：取消勾选的文件仍保留在列表中但不会参与本次推送；推送前的路径/sudo 校验只针对勾选的文件，标题与按钮按实际待推送数量显示
- **`frontend/src/pages/FilePushPage.tsx`** — 在树上取消勾选再重新勾选时，恢复该文件之前填好的板端目标路径、sudo 与推送标记（配置缓存同步持久化到 localStorage）；只有点击列表行的删除按钮才清掉缓存
- **`frontend/src/pages/FilePushPage.tsx`** — 按批量目录生成目标路径时只拼接文件名、不保留扫描目录里的子目录层级：`sub/libfoo.so` → `<批量目录>/libfoo.so`

---

## [4.0.0] — 2026-12-03 — YUV 预期标注支持多路（按 cam 序号匹配）

### 新增 — 同一用例可为不同相机分别标注 YUV 分辨率与像素格式

- **`backend/app/core/executor_adapter.py`** — 预期结果支持多条 YUV 标注，格式为 `cam0：（1920x1080, uyvy）`、`cam1：（1920x1536, nv12）`；按 .yuv 文件名里的 `cam_<序号>`（从 0 开始，如 `default_cam_10_out_0.yuv`）匹配对应标注；不带序号的 `yuv图（...）` 作为默认标注，未命中序号时回退；兼容旧写法，像素格式只取该条标注自己括号内的内容
- **`backend/tests/test_yuv_annotations.py`** — 新增多条标注解析、cam 序号匹配、默认标注回退、中英文对照去重等用例
- **`frontend/src/components/manual/YuvCaptureManual.tsx`** — 说明书补充多条标注写法与 cam 序号匹配规则

---

## [4.0.0] — 2026-12-03 — 跳板机模式推送文件改用 SFTP

### 修复 — 跳板机模式下 PC 向板端推送文件失败（本机缺少 sshpass）

- **`backend/app/core/ssh_manager.py`** — 新增 `upload_file()`：优先复用已建立的 Paramiko 连接走 SFTP，直连/跳板机模式均不再依赖 `sshpass`；连接不可用（OpenSSH 回退）或板端未启用 SFTP 时自动回退 scp，保留原有 ProxyCommand 双密码逻辑；支持目录递归上传
- **`backend/app/api/routes.py`** — `/files/push-tree`、`/files/push-local`、`/files/push` 的上传改走 `upload_file()`；同时给板端 `mkdir -p` 的路径加引号，避免含空格/特殊字符时失败
- **`backend/tests/test_scp_transfer.py`** — 补充 SFTP 优先上传、目录递归上传与 scp 回退用例

---

## [4.0.0] — 2026-12-01 — 新增内置说明书页面（YUV 抓图条目）

### 新增 — 说明书页面，YUV 抓图作为一个条目

- **`frontend/src/pages/ManualPage.tsx`** — 新增「说明书」页面，按条目用 Tab 承载内容；当前只有「YUV 抓图」一项，后续追加条目只需在 `ENTRY_ITEMS` 里加一项
- **`frontend/src/components/manual/YuvCaptureManual.tsx`** — YUV 抓图条目只保留两块内容：「使用方法」（开启下载、预期结果尺寸/格式写法与别名表、两处看图入口与本地路径）和「注意事项」（支持的格式范围、422 无法区分 UYVY、自定义分辨率必须标注、多文件共用标注、标注回退、下载后才清理板端等 6 条）；不再包含快速开始的默认行为清单、整体流程、自动识别规则细节、多帧误判与只转首帧、色彩范围、NV21/YV12 顺序、板端抓图说明、常见问题排查表和对应代码位置，也不含命令行工具 `yuv2img.py` 的参数与示例
- **`frontend/src/App.tsx`** — 注册路由 `/docs/manual`
- **`frontend/src/components/Layout.tsx`** — 「软件测试」侧边栏新增「说明书」入口与选中态映射

---

## [4.0.0] — 2026-11-30 — 跟随型命令改为前台启动

### 变更 — slog2info -W / journalctl -f / tail -f 前台输出、执行器立即返回

- **`backend/app/core/executor_adapter.py`** — 跟随型命令不再转后台、重定向日志文件或收尾 kill/tail，改用 `shell.launch()` 前台启动；执行器只等 1.5 秒启动窗口就继续下一步，输出实时走 PTY 并落盘到终端日志
- **`backend/app/core/executor_adapter.py`** — 用例收尾只关闭会话，不再结束跟随进程或回收 `/tmp/at_follow_*.log`；关闭 PTY 时由板端挂断信号结束进程
- **`backend/app/core/executor_adapter.py`** — 该终端被前台跟随命令占用时，后续普通命令快速跳过（不再白等 15 秒），nvsipl 交互输入也直接跳过；收尾 q 不再发给前台跟随命令
- **`backend/app/core/executor_adapter.py`** — 用例收尾时把前台跟随命令尚未读取的输出一次性并入执行日志（最多保留末尾 512KB），解决执行日志只有一行命令回显、实时终端日志却完整的问题
- **`backend/app/core/terminal_session.py`** — `PersistentShell` 新增 `foreground_follow` 状态，区分前台跟随与阻塞型 nvsipl
- **注意** — 前台跟随命令会占住所在终端，后续步骤应使用其他终端，或把该命令放在该终端的最后一步

---

## [4.0.0] — 2026-11-30 — 命令显式前缀扩充

### 新增 — 支持「输入命令：」「运行以下命令：」等显式前缀

- **`backend/app/core/command_parser.py`** — 显式引导正则改为「执行/运行/输入/敲入/键入 + 可选（依次/以下/如下/下列/下面/的/shell）+ 命令/指令 + 冒号」，新增 `输入命令：`、`输入以下命令：`、`输入指令：`、`运行命令：`、`运行以下命令：`、`敲入命令：`、`键入命令：`、`依次执行以下 shell 命令：` 等写法，冒号后内容无条件按命令下发
- **`frontend/src/components/TestStepRulesModal.tsx`** — 规则弹窗「始终信任的前缀」清单同步扩充
- **`docs/TEST_CASE_WRITING_RULES.md`** — 前缀表补充新增写法
- **`backend/tests/test_exec_instruction.py`** — 新增各前缀变体与输入前缀的解析测试

---

## [4.0.0] — 2026-11-30 — 交互输入支持「不等待 / 立即返回」

### 变更 — nvsipl 交互输入默认不等待输出

- **`backend/app/core/executor_adapter.py`** — 所有 nvsipl 交互输入默认发送后只收集约 0.2 秒静默输出（上限 0.5 秒）就继续下一步；只有步骤里显式写 `等待输出` 时才按特征输出/超时阻塞；仍检测前台程序中途退出，`q` 仍等待退出；命令预览标注默认不等待
- **`backend/app/core/command_parser.py`** — 「不等待 / 无需等待 / 立即返回 / 直接返回」仍可识别（`CommandStep.no_wait`），但默认行为已是立即返回；标记不会混入发给板端的输入文本
- **`frontend/src/components/TestStepRulesModal.tsx`** — 规则弹窗改为「默认不等待，需要时显式写 `等待输出`」
- **`docs/TEST_CASE_WRITING_RULES.md`** / **`docs/user-guide.html`** — 同步默认行为与显式等待写法
- **`backend/tests/test_nvsipl_expect.py`** — 新增标记解析、默认值与预览说明的测试

---

## [4.0.0] — 2026-11-30 — 「重复步骤1-3」范围写法与次数支持

### 新增 — 重复指令支持「重复步骤N-M」与「重复1-4步骤 10次」

- **`backend/app/core/command_parser.py`** — 重复范围正则允许「重复」与数字之间出现「步骤」，`重复步骤1-3` 现在解析为 `1-3`（此前被单步规则捕获为 `1-1`）；`CommandStep` 新增 `repeat_count`，末尾 `N次` 按总轮数解析
- **`backend/app/core/executor_adapter.py`** — 重复指令按总轮数回跳执行（N 次 = 含首次执行共 N 轮，与「反复起流N次」一致）；未写次数保持旧行为 2 轮；命令预览显示实际轮数
- **`frontend/src/components/TestStepRulesModal.tsx`** — 规则弹窗支持写法补充 `重复步骤1-3` 与次数写法，旧警告改为「带范围必须写数字范围」提示
- **`docs/TEST_CASE_WRITING_RULES.md`** / **`docs/user-guide.html`** — 支持写法表与示例补充次数写法，修正重复指令的模式与序号说明
- **`backend/app/ai/prompts/step_rewrite.py`** — AI 重写提示词同步允许该写法与次数，原文没有次数时不补充
- **`backend/tests/test_step_repeat.py`** — 新增重复指令范围/单步/次数解析与预览轮数的测试

---

## [4.0.0] — 2026-11-30 — 等待时间支持组合时长

### 新增 — 「等待1小时30分钟」这类组合等待写法

- **`backend/app/core/command_parser.py`** — `_WAIT_UNIT_PATTERN` 支持一个引导词后跟多段「数值 + 单位」（如 `等待1小时30分钟`、`等待2分30秒`、`wait 1h 30m`），各段累加；新增 `_sum_duration_text` 统一换算；`超时` 配置同样支持组合时长
- **`backend/app/core/executor_adapter.py`** — `_format_wait` 按「小时 / 分钟 / 秒」组合展示，如 `5400` 秒显示为「1 小时 30 分钟」
- **`frontend/src/components/TestStepRulesModal.tsx`** — 「等待与延时」规则补充组合时长写法示例与说明
- **`backend/app/ai/prompts/step_rewrite.py`** — AI 重写提示词补充组合时长示例，要求保持一行、不拆分
- **`backend/tests/test_step_wait.py`** — 新增组合时长解析、等待步骤挂载、命令尾部剔除与超时组合时长的测试

---

## [4.0.0] — 2026-11-30 — 可关闭 AI 模型的 thinking

### 新增 — AI 配置新增「关闭模型思考」开关

- **`backend/app/core/test_case.py`** — `AIConfig` 新增 `ai_disable_thinking`（默认 `False`）；开启后减少思考型模型的 reasoning 等待时间与 token 消耗
- **`backend/app/ai/service.py`** — 创建 Provider 时透传 `disable_thinking`，`AIService` 与 `Swe3AI` 共用该配置
- **`backend/app/ai/providers/anthropic_provider.py`** — 开启后请求携带 `thinking={"type": "disabled"}`，流式响应中的 `thinking_delta` 不再透传前端
- **`backend/app/ai/providers/openai_provider.py`** — 开启后在请求体附加 `enable_thinking=false` 与 `chat_template_kwargs.enable_thinking=false`（兼容 Qwen/DashScope 与 vLLM 网关），并过滤 `reasoning_content` / `reasoning` 增量
- **`backend/app/ai/providers/ollama_provider.py`** — 开启后在 `/api/chat` 请求体附加 `think=false`，并过滤 `message.thinking`
- **`frontend/src/types/index.ts` / `AIConfigPanel.tsx`** — 配置类型新增字段，AI 配置页新增「关闭模型思考（thinking）」开关，提示仅对支持关闭思考的模型/网关生效
- **`backend/tests/test_ai_thinking_toggle.py`** — 新增测试：配置默认值、服务透传、Anthropic / OpenAI / Ollama 请求参数与关闭时不带参数

---

## [4.0.0] — 2026-11-30 — AI 调用全部移除结果缓存

### 变更 — 每次 AI 调用都真实请求模型

- **`backend/app/ai/cache.py`** — 删除文件级 `AICache` 实现；AI 调用不再读写 `runtime/ai_cache/`
- **`backend/app/ai/service.py`** — 移除 `AICache` 实例、提示词指纹缓存键与所有 `_cache.get/set`：结果判定、失败分析（含流式）、报告、步骤解析、步骤重写、需求解析、架构映射、函数简介、Module 划分、Bug 描述、统计页文案均改为每次真实调用模型；`_from_cache`、`_cache_hits` 不再返回；`force_refresh` / `force_ai` 参数保留仅为兼容旧前端请求，不再影响行为
- **`backend/app/core/swe3_ai.py`** — 移除函数介绍 / 流程图 / Class 图 / 时序图的独立缓存与重试前的缓存清理，每次生成都请求模型
- **`backend/app/core/test_case.py`** — 删除 `ai_cache_ttl_hours` 配置项；`frontend/src/types/index.ts` 与 `frontend/src/components/AIConfigPanel.tsx` 同步删除「缓存有效期（小时）」输入框
- **`backend/app/api/casegen_routes.py` / `aspice_routes.py` / `frontend`** — 移除响应字段 `_from_cache` / `_cache_hits`，并删除「缓存结果」「缓存命中」「复用缓存」等提示与类型字段
- **`backend/tests/*`** — 更新 AI 相关测试：重复调用同输入时 provider 调用次数增加，明确验证不缓存

---

## [4.0.0] — 2026-11-30 — AI 重写测试步骤直接输出纯文本

### 变更 — AI 重写步骤不再要求返回 JSON

- **`backend/app/ai/prompts/step_rewrite.py`** — 输出格式改为「直接输出完整、可直接替换原步骤的步骤文本」：删除 `只输出一个 JSON 对象` 与 `输出 JSON 结构` 说明，明确禁止 JSON、markdown 代码块、开场白和末尾解释；保留步骤编号、注释行原样保留、终端标签等原有约束；user prompt 同步改为要求直接输出文本
- **`backend/app/ai/service.py`** — 重写结果以模型原始文本为主；仅当模型仍返回旧版 `{"rewritten_steps": ...}` JSON 时兼容解包，正常纯文本输出不再解析 JSON；`summary` / `changes` 为空时前端按可选字段隐藏
- **`backend/tests/test_ai_prompts.py`** — 新增纯文本输出测试：直接接受模型返回的步骤文本、提示词不再包含 JSON 结构要求、旧 JSON 输出仍可兼容解析

---

## [4.0.0] — 2026-11-30 — 命令后同一行中文说明被当成命令参数

### 修复 — `tail -f … | grep nvsipl_camera，若本环境…` 整段被当成命令

- **`backend/app/core/command_parser.py`** — 新增 `trim_inline_prose()`：命令提取后按引号外的中文标点（`，。；、！？`）、英文逗号/分号后紧跟的中文、空白后紧跟的说明引导语（`若` / `注意` / `查看` / `确认` / `说明` / `持续` 等）截断同一行内的说明文字，避免规则解析把「，若本环境将 nvsipl_camera/驱动日志转存到 syslog…」整段作为命令参数下发；引号内的中文（`grep "故障" /var/log/app.log`、`echo "开始，结束"`）原样保留；`nvsipl_input` 的数字参数行含全角逗号，不走该截断
- **`backend/app/core/command_parser.py`** — 在 `extract_command()`、`_extract_multiline_commands()`、`_strip_decorations()`、`export/source` 分支以及 `apply_ai_parsed_steps()` 的 shell 命令结果上统一应用截断，规则解析与 AI 兜底结果保持一致
- **`backend/tests/test_command_prose_trim.py`** — 新增测试：全角逗号/空格引导语/英文逗号分号截断、引号内中文保留、参数内英文逗号保留、多行命令逐行截断、AI 解析结果只截断 shell 命令而保留交互输入全角逗号

---

## [4.0.0] — 2026-11-27 — 单元测试报告页面与单元测试工作区配置

### 新增 — 按源文件展示单元测试报告，配置测试人员与默认目录

- **`backend/app/api/unit_report_routes.py`** — 新增单元测试报告路由（挂载于 `/api/casegen/unit-report`）：
  - `POST /build`：扫描测试目录中的 `test_*.cpp`，解析每个 `TEST` / `TEST_F` 上方的 `CASE_BEGIN` / `CASE_END` 注释块（Case 序号、详细设计ID、Unit、Function、Test Suite、Test Case、测试用例设计方法、测试方法、测试先决条件、测试环境、Case Type、Priority、Test Input、Expected Result），关联用例 `doc/test_results.xml` 得到「实际输出」「判定结论」「备注」，按源文件生成用例表；缺少注释块时回退按 `TEST` 宏生成基础行并给出提示，空占位文件返回空表；测试人员与测试日期可传入，测试日期留空时取 gtest 报告文件日期，测试环境留空字段使用配置的默认环境
  - `POST /export`：读取项目内置模板 `backend/app/templates/unit_test/单元测试用例模板.xlsx`（封面、文件修改控制、简介、Outline、覆盖率结果统计、Module 用例表）并填写数据，不再从头新建工作簿；每个源文件（包括没有测试用例的空文件）复制一张 Module 表（页签命名为 `Module<编号>_<源文件名>`，如 `Module1.1.1_demo.cpp`，超过 Excel 31 字符上限时截断；沿用模板 21 列：19 个用例字段 + 测试日志链接 + BugID），写入用例行（超过模板预留行数时复制整行 A~U 样式，未填写的单元格同样带边框）、清理多余空行；空用例文件保留一行带边框的空白数据行并生成空表，按状态填写 Total / Pass / Fail / N/A / Block / Total test cases 统计；覆盖率统计表只针对有用例的文件，按 `doc/coverage_summary.txt` 填写行 / 函数 / 分支覆盖率和命中数，并在脚注前插入多行；Outline 页「2.2 Test object」按 Module 层级填写（空测试文件也会加入）：B 列保留为合并大单元格，C 列 = 类别（Module 1），D:G = 器件（Module 1.1），H:K = Module 编号 + 源文件名（Module 1.1.x: demo.cpp），L:R = 被测函数（按行依次排列），并删除模板中多余的模块行及对应合并区域，2.3 / 2.4 说明行自动上移且恢复原行高 / 样式
- **`frontend/src/pages/unittest/UnitTestReportPage.tsx`** — 新增单元测试报告页面：输入测试目录（默认取配置 / 上次使用目录并自动生成）、测试人员、默认测试环境与报告日期；按源文件逐张表格展示全部 19 列字段（Case 序号、详细设计ID、Unit、Function、Test Suite、Test Case、测试用例设计方法、测试方法、测试先决条件、测试环境、Case Type、Priority、Test Input、Expected Result、实际输出、判定结论、备注、测试人员、测试日期），支持关键字搜索、按判定结论筛选、显示 / 隐藏无用例文件、导出 Excel；顶部汇总源文件数、用例总数与通过 / 失败 / 跳过 / 未执行
- **`frontend/src/pages/unittest/UnitTestConfigPage.tsx`** — 新增「单元测试配置」页面：配置测试人员（写入报告「测试人员」列）、单元测试默认目录（报告页与执行页的初始路径）、默认测试环境（用例注释未填写时兜底）；采用完整工作区配置合并保存，不影响软件测试配置
- **`backend/app/core/test_case.py` / `frontend/src/types/index.ts`** — 工作区配置新增 `unit_test_root`（默认测试目录）与 `unit_test_environment`（默认测试环境）
- **`frontend/src/types/unitReport.ts` / `frontend/src/api/casegenApi.ts`** — 新增报告行 / 文件 / 汇总类型，以及生成报告与导出 Excel API
- **`frontend/src/components/Layout.tsx` / `frontend/src/App.tsx`** — 「单元测试」侧边菜单新增「单元测试报告」（`/unittest/report`）与「单元测试配置」（`/unittest/config`）及对应路由
- **`frontend/src/pages/unittest/UnitTestRunPage.tsx`** — 没有上次使用的目录时，自动扫描工作区配置中的单元测试默认目录
- **`backend/app/templates/unit_test/单元测试用例模板.xlsx`** — 新增项目内置单元测试报告模板（来源：`/home/tstj/下载/单元测试用例模板.xlsx`），导出报告时直接在模板的 Module 表与覆盖率统计表中填写
- **`backend/tests/test_unit_test_report.py`** — 新增测试：CASE_BEGIN 字段解析与 gtest 结果关联、测试环境兜底、未执行 / 跳过 / 失败结论、无注释块回退、空用例文件、无 test 文件报错、模板页面保留、每个源文件复制 Module 表、模板表头 / 统计区 / 覆盖率统计填写、Outline 按 Module 层级填写（含空测试文件）与多余行删除、无测试文件生成空 Module 表、多文件时脚注合并区移动、扩充行整行边框

---

## [4.0.0] — 2026-11-27 — 单元测试执行：扫描 Module 分层、按用例运行 / 清除并可视化 doc 报告

### 新增 — 单元测试执行页面

- **`backend/app/api/unit_run_routes.py`** — 新增单元测试执行路由（挂载于 `/api/casegen/unit-test`）：
  - `POST /scan`：扫描测试目录，按目录结构识别 `1_类别 / 1.1_器件 / 1.1.1_用例` 三级 Module 分层（支持直接传入单个用例目录，或用例内的 `doc/`、`build/` 等目录自动回到所属用例），返回每个用例的源文件、`test_*.cpp` 文件（含行数与是否仍为空占位）、脚本 / Makefile 状态与 `doc/` 报告摘要（用例总数、通过 / 失败 / 跳过、行 / 函数 / 分支覆盖率、未覆盖条数、lcov HTML 是否存在），以及整个目录的汇总统计
  - `POST /run`：调用用例目录内的 `run.sh`（build + gtest + coverage），支持 `EXTRA_INCLUDES` / `EXTRA_DEFINES` 编译参数，同一用例并发运行返回 409；执行完成后返回退出码、耗时、运行日志与解析后的完整报告
  - `POST /clear`：调用用例 `Makefile` 的 `clean` / `clean-doc` 并兜底删除残留，清除 `build/` 与 `doc/`，不影响 `mirror/` 与用例代码；返回清除日志与已清除目录
  - `GET /report`：解析 `doc/` 下的 `test_results.xml`（套件 / 用例状态、失败信息、文件与行号）、`coverage_summary.txt`（行 / 函数 / 分支百分比）、`coverage_uut.info`（按文件与函数的覆盖明细）、`UNCOVERED_REPORT.md`（固定 Markdown 表格：序号 / 范围类型 / 文件 / 函数 / 行号 / 分支条件 / 未覆盖代码或条件 / 未覆盖原因 / 建议补充用例 / 优先级），并列出全部产物与 lcov HTML 报告地址
  - `POST /artifact-text` / `GET /files/{token}/{path}`：doc 产物在线预览（大小与扩展名限制）与 lcov HTML 报告（含 css / 图片等静态资源）访问；测试目录以随机 token 登记，路径校验限制在登记目录内
- **`backend/app/main.py`** — 注册单元测试执行路由；`/api/casegen/unit-test/files/` 作为静态产物服务放行 `X-Session-ID`（浏览器 `window.open` 无法携带自定义 header）
- **`frontend/src/types/unitRun.ts` / `frontend/src/api/casegenApi.ts`** — 新增扫描 / 运行 / 清除 / 报告 / 产物预览类型与 API
- **`frontend/src/pages/unittest/UnitTestRunPage.tsx`** — 单元测试执行页面：测试目录输入与扫描（记住上次目录并自动扫描）、左侧 Module 分层树（类别 / 器件 / 用例，节点显示通过 / 失败 / 空用例 / 无用例 / 未运行 / 缺 `run.sh` 状态，每个用例节点直接提供运行 / 清除按钮）；用例代码仍为空占位时点击运行先弹确认框（列出空文件并说明只做编译与工具链自检），避免误以为已执行过用例、右侧用例详情；自动加载报告，运行 / 清除后刷新报告与树统计；切换用例时丢弃过期报告响应
- **`frontend/src/components/unittest/UnitCaseDetail.tsx`** — 用例详情：运行、清除（二次确认）、刷新报告、打开 lcov HTML 报告；可选 `EXTRA_INCLUDES` / `EXTRA_DEFINES` 构建参数（本地保存）；展示被测源文件、`test_*.cpp` 行数（空文件以橙色「（空）」标注）、测试目录与报告生成时间；用例代码为空时顶部给出警告提示；无报告时提示运行 `run.sh` 后生成
- **`frontend/src/components/unittest/UnitCaseReport.tsx`** — 报告可视化：用例总数 / 通过 / 失败 / 跳过统计，行 / 函数 / 分支覆盖率进度条；「用例结果」表格（状态、用例名、套件、文件:行、耗时、失败信息）、「覆盖率明细」表格（按源文件 + 可展开的函数覆盖情况）、「未覆盖报告」表格（按固定列渲染、优先级标签、无表格时回退展示原文）、「产物与日志」表格（类型 / 大小 / 时间 / 在线预览 / 打开产物）
- **`frontend/src/components/unittest/UnitCaseTree.tsx`** — Module 分层树组件与状态标签，每个用例节点内嵌运行 / 清除按钮（运行中 / 清除中显示 loading，缺 `run.sh` 时禁用运行，清除前二次确认）；新增 `hasNoTestCases` 判断与「空用例」「无用例」标签（报告存在但用例数为 0 时不再显示为通过），扫描后自动展开全部类别 / 器件
- **`backend/tests/test_unit_test_run.py`** — 新增测试：三级分层与单用例目录扫描、用例摘要、gtest XML / coverage summary / lcov / UNCOVERED_REPORT 解析、`run.sh` 执行与报告返回、未扫描 / 缺脚本拒绝、清除 build 与 doc、产物预览与路径越界拒绝、空 `test_*.cpp` 识别（0 字节与含内容文件区分）

---

## [4.0.0] — 2026-11-27 — 顶部菜单重组为「软件测试」与「单元测试」

### 变更 — 顶部 Header 菜单由「运行测试 / 用例生成」重组为「软件测试 / 单元测试」

- **`frontend/src/components/Layout.tsx`** — 顶部菜单调整为「软件测试 / 单元测试 / 记录报告 / ASPICE 文档 / 代码分析 / AI 配置」：原「运行测试」与原「用例生成」中的「软件测试用例」「合并测试用例」合并进「软件测试」，侧边菜单依次为测试执行、执行日志、板端实时日志、软件测试用例（`/casegen`）、合并测试用例（`/casegen/merge`）、SSH 连接、工作区配置、文件清理、文件推送；「单元测试」侧边菜单为单元测试用例（`/casegen/unit`）与单元测试执行（`/unittest/run`）；点击「单元测试」默认落地到单元测试用例页，菜单选中态与激活 Tab 同步识别 `/casegen/unit`、`/unittest/*` 路径
- **`frontend/src/pages/unittest/UnitTestRunPage.tsx`** — 新增单元测试执行页面入口，具体功能见上一节「单元测试执行」变更
- **`frontend/src/App.tsx`** — 新增 `/unittest/run` 路由；路由注释按「软件测试模块（用例生成）」与「单元测试模块」重新分组

---

## [4.0.0] — 2026-11-27 — 单元测试用例新增测试目录模板生成

### 新增 — 指定测试目录，按 Module 划分为每个源文件生成固定测试模板

- **`backend/app/templates/unit_test/`** — 新增项目内置的单元测试脚手架资源：`gtest/`（GoogleTest 头文件与 `libgtest.a` / `libgtest_main.a`）、`lcov/`（覆盖率工具）各保存一份，生成测试目录时复制到目标根目录的 `tools/` 下；同时保存固定模板 `Makefile.template`、`run.sh.template`，以及仅作后续参考、不再复制的 `stubs/`（mock 控制、SIPL / NVOS / log 头文件 shadow 模板）
- **`backend/app/api/casegen_routes.py`** — 新增 `POST /api/casegen/unit-test/generate-scaffold`：接收源码目录、用户指定的测试目录与当前三级 Module 划分，按 `1_类别 / 1.1_器件 / 1.1.1_源文件` 生成嵌套测试目录；每个源文件目录包含 `mirror/`（源文件及同目录同主文件名头文件）、`Makefile`、空白的 `test_源文件名.cpp`、`AI_PROMPT.md`、空的 `stubs/`、空的 `doc/`、`run.sh`（依次执行 build / gtest / coverage）；测试目录根另生成一份 `AI_PROMPT.md` 总览提示词。提示词写入源码项目根目录、被测文件路径、头文件查找与直接拷贝要求、stubs 建桩要求、尽可能高覆盖率要求、static 函数的 `UT_<函数名>` direct-call wrapper / `UT_Addr_*` 地址导出要求（`UNIT_TEST_ENABLED` + `LCOV_EXCL_START/STOP`），以及每个用例固定的 `CASE_BEGIN` / `CASE_END` 注释字段格式；提示词还要求 AI 在最终覆盖率分析后于 `doc/UNCOVERED_REPORT.md` 生成固定格式的未覆盖部分报告（`UNCOVERED_REPORT_BEGIN/END` 标记、固定列名：序号 / 范围类型 / 文件 / 函数 / 行号 / 分支条件 / 未覆盖代码或条件 / 未覆盖原因 / 建议补充用例 / 优先级，覆盖率 100% 时也要生成）；`Makefile` 与 `run.sh` 把 gtest XML、执行日志、覆盖率 summary / HTML 等测试产物统一写入 `doc/`；校验文件均在源码目录内、每个文件只归入一个器件、所有选中文件均已分配，测试目录不能位于源码目录内部；单次最多 300 个源文件；已存在文件一律跳过，避免覆盖后续补充的 gtest 代码或模板调整。SDK / 项目特有的头文件路径不在页面配置，构建时通过 `EXTRA_INCLUDES` / `EXTRA_DEFINES` 传入或直接修改生成的 Makefile
- **`frontend/src/types/casegen.ts` / `frontend/src/api/casegenApi.ts`** — 新增 `UnitTestScaffoldItem` / `UnitTestScaffoldResult` 类型与 `generateUnitTestScaffold()` API，结果包含 `prompt_file` / `doc_directory`
- **`frontend/src/pages/casegen/UnitTestGenPage.tsx`** — 向导新增第 4 步「生成测试目录」：输入测试目录路径，展示按 Module 编号展开的生成计划（每个源文件一行），未分配文件时阻止生成；生成后展示测试目录、目录数 / 新建 / 跳过文件数、内置工具复制状态、根目录 / 单文件 AI 提示词及每个源文件的目标目录；说明中注明 `AI_PROMPT.md`、`stubs/` 为空、测试产物写入 `doc/`、AI 需生成 `doc/UNCOVERED_REPORT.md` 未覆盖报告；测试目录与生成结果一并写入 sessionStorage 与草稿箱
- **`frontend/src/utils/casegen/unitStorage.ts` / `frontend/src/components/casegen/UnitDraftBox.tsx`** — 快照新增 `testDirectory` / `scaffoldResult`，步骤数更新为 4，草稿摘要显示已生成的测试目录数量与测试目录路径
- **`backend/tests/test_unit_test_scaffold.py`** — 新增测试：三级编号目录、mirror 源文件与同主文件名头文件、Makefile / 空白 test / 单文件与根目录 AI_PROMPT.md / 空 stubs / doc 目录 / run.sh / tools 复制、提示词包含源码路径、static direct-call wrapper 与固定字段格式、测试产物路径、重复生成不覆盖用户内容、接口生成与测试目录越界拒绝

---

## [4.0.0] — 2026-11-27 — 单元测试用例改为向导流程并新增草稿箱与自动保存

### 变更 — 单元测试用例按步骤推进

- **`frontend/src/pages/casegen/UnitTestGenPage.tsx`** — 页面由整页平铺改为与「软件测试用例」一致的步骤向导：`源码目录 → 被测文件 → Module 划分`，顶部 `Steps` 可点击跳转，底部提供「上一步 / 保存草稿 / 下一步（完成）」；向后跳步会校验前置条件（未扫描目录不能进入文件选择、未勾选文件不能进入 Module 划分），扫描成功后自动进入「被测文件」步骤；步骤内容按当前步骤条件渲染，扫描结果与手动调整状态在步骤间切换时保留

### 新增 — 单元测试用例草稿箱

- **`frontend/src/utils/casegen/unitStorage.ts`** — 新增单元测试模块的 sessionStorage 持久化：自动保存键 `casegen.unit.autosave`、草稿键 `casegen.unit.drafts`（与软件测试用例草稿相互独立）；自动保存防抖 400ms，提供 `flushUnitAutoSave()` 在页面关闭 / 切后台时立即落盘
- **`frontend/src/components/casegen/UnitDraftBox.tsx`** — 新增单元测试专用草稿箱：保存当前完整状态（目录、扫描结果、勾选文件、三级 Module 划分与手动调整）、显示步骤 / 文件数 / 器件数与目录摘要，支持恢复、重命名、删除
- **`frontend/src/pages/casegen/UnitTestGenPage.tsx`** — 页面启动时从 sessionStorage 恢复全部编辑状态（当前步骤、路径、扫描结果、语言筛选、搜索关键字、被测文件勾选、目录展开状态、Module 划分与 AI 划分信息），恢复后自动继续保存；任意编辑变化自动写入 sessionStorage，刷新页面不会丢失；顶部新增「草稿箱」抽屉与「清空」按钮（清空当前编辑内容并清除自动保存，不影响草稿箱）
- **`frontend/src/types/casegen.ts`** — 新增可编辑三级划分类型 `UnitEditableDevice` / `UnitEditableCategory` / `UnitEditableDivision` 与 `UnitDivisionInfo`，供页面、存储与草稿箱共用

---

## [4.0.0] — 2026-11-27 — 用例生成拆分为软件测试用例与单元测试用例

### 变更 — 现有用例生成更名为「软件测试用例」，新增「单元测试用例」入口

- **`frontend/src/components/Layout.tsx`** — 用例生成模块侧边菜单「生成测试用例」改为「软件测试用例」；新增「单元测试用例」菜单项（`/casegen/unit`），菜单选中态同步识别该路径
- **`frontend/src/pages/casegen/CaseGenPage.tsx`** — 页面标题由「生成测试用例」改为「软件测试用例」，向导步骤与用例生成逻辑保持不变
- **`frontend/src/App.tsx`** — 新增 `/casegen/unit` 路由指向单元测试用例页面

### 新增 — 单元测试用例：输入路径扫描被测源码目录

- **`backend/app/api/casegen_routes.py`** — 新增 `POST /api/casegen/unit-test/source-scan`：按用户输入的后端本机路径递归扫描目录，识别 C / C++ / CUDA / Python / Java / TS 等代码文件，返回相对路径、语言、大小与行数，并按语言汇总文件数 / 行数；跳过 `.git`、`node_modules`、`build` 等依赖、构建产物与隐藏目录，限制 20 层深度与 5000 个文件（超出标记 `truncated`），单文件超过 20MB 或单次扫描读取总量超过 200MB 时不再统计行数；遍历与统计放线程池执行，不阻塞事件循环
- **`frontend/src/types/casegen.ts` / `frontend/src/api/casegenApi.ts`** — 新增 `SourceCodeFile` / `SourceLanguageStat` / `SourceScanResult` 类型与 `scanSourceDirectory()` API
- **`frontend/src/pages/casegen/UnitTestGenPage.tsx`** — 页面新增「被测源码目录」路径输入与「扫描目录」按钮（路径在后端机器上解析，不上传源码）；扫描后展示目录、文件数、总行数、总大小与语言分布；识别结果按文件树展示（目录显示包含的文件数，文件显示语言与行数），可勾选被测文件并显示已选文件数 / 总行数，支持「全选当前」与「清空选择」，语言筛选与路径搜索同步作用于文件树；用例生成与导出仍待后续实现
- **`backend/tests/test_unit_source_scan.py`** — 新增测试：目录路径解析（空路径 / 不存在 / 相对路径）、代码文件识别与行数统计、依赖与构建产物及隐藏目录跳过、文件数上限截断、空目录、接口返回结构

### 新增 — 单元测试用例：AI 划分三级 Module 并支持手动调整

- **`backend/app/core/unit_modules.py`** — 新增固定第一级类别清单（Serializer / Deserializer / EEPROM / CameraModule / nvsipl_camera / nvsipl_multicast / PMIC）与 `normalize_division()`：把 AI 返回的类别别名归一化、去掉器件名编号前缀、同名器件合并、过滤非输入文件与重复文件，AI 漏掉或类别无法识别的文件统一进入 `unassigned_files`
- **`backend/app/ai/prompts/unit_module_division.py`** — 新增三级划分提示词：第一级固定类别、第二级根据文件名 / 目录推断器件型号（如 cdi_imx728.c → imx728v3）、第三级原样输出文件相对路径；只传路径 / 文件名 / 语言，不传源码内容
- **`backend/app/ai/service.py`** — 新增 `divide_unit_modules()`：调用模型输出严格 JSON，按文件清单归一化后返回；按文件数估算输出 token 预算，结果写入 AICache，`force_refresh=True` 时跳过缓存
- **`backend/app/ai/prompts/registry.py`** — 注册 `unit_module_division` 提示词功能，可在「AI 配置 → 提示词配置」中查看 / 自定义
- **`backend/app/api/casegen_routes.py`** — 新增 `POST /api/casegen/unit-test/divide-modules`：校验选中文件均在源码目录内（拒绝绝对路径与 `..` 越界）、过滤扫描后已失效的文件，单次最多 300 个文件；AI 未启用或调用失败时返回明确错误
- **`frontend/src/types/casegen.ts` / `frontend/src/api/casegenApi.ts`** — 新增 `UNIT_MODULE_CATEGORIES`、三级划分结果类型与 `divideUnitModules()` API
- **`frontend/src/pages/casegen/UnitTestGenPage.tsx`** — 勾选文件后新增「Module 划分」步骤：一键调用 AI 划分或手动创建空白划分；按 `1 / 1.1 / 1.1.1` 展示三级结构，支持重命名器件、修改器件所属第一级类别、新增 / 删除器件、文件在器件之间移动、移出到未分配、未分配文件归入器件；重新 AI 划分需确认（会覆盖手动调整）；勾选变化时自动裁剪 / 补充划分中的文件
- **`backend/tests/test_unit_module_division.py`** — 新增测试：类别别名与器件编号归一化、重复文件 / 非法类别 / 空器件处理、AIService 调用与缓存、划分接口的路径校验与文件数上限
- **`backend/tests/test_ai_prompts.py`** — 提示词注册表断言补充 `unit_module_division`

---

## [4.0.0] — 2026-11-26 — 修复同一用例 ID 的日志互相覆盖

### 修复 — 只选部分用例下载时「备注」里出现其它用例的日志

- **`backend/app/core/executor_adapter.py`** — 新增 `_new_case_log_path()`：用例聚合日志文件名由 `<case_id>_<秒级时间>.log` 改为再带上来源表与行号，并对同名文件追加序号兜底。此前两条 `case_id` 相同的用例（不同 Sheet 的同名 ID，或 Excel 未填 ID 时统一生成的 `N/A` 占位 ID）在同一秒内执行会生成同一个日志路径，后写入的日志覆盖前一条，执行结束时 `save_results` 读取该文件写回备注，导致一条用例的「备注」里显示另一条用例的日志；只勾选其中一条下载时尤其明显
- **`backend/app/core/executor_adapter.py`** — 日志文件名统一清洗非法字符：`N/A` 这类 ID 不会再生成 `N/<文件名>` 子目录；`_begin_terminal_capture()`、`_write_case_log()` 的兜底路径都改用 `_new_case_log_path()`，按终端落盘的 `*.term.log` / `*.terminals.json` 与聚合日志保持同一唯一基名
- **`backend/app/core/executor_adapter.py` / `backend/app/core/test_case.py`** — `_write_case_log()` 把最终写入的日志内容同时保存到用例内存（`TestCase._remark_log`，追加写入时合并），备注 / 历史记录改为优先使用这份内存日志：即使日志文件因旧命名规则被同名用例覆盖，也不会把别的用例的日志写进本条用例的「备注」
- **`backend/app/core/remarks.py`** — `build_remark_from_case()` / `build_log_remark_from_case()` 的日志来源顺序改为「用例内存日志 → 备注内嵌日志段 → 日志文件」：下载前由会话备注合并进工作簿的日志、草稿恢复 / 历史导入的备注内嵌日志都优先于可能已串号的日志文件
- **`backend/app/api/routes.py`** — `_save_run_to_history()` 的执行结果改为按选中用例顺序按位置匹配，不再用 `case_id` 建映射：同名 `case_id` 的多条用例此前都会取到最后一条结果的 `log_file`，历史记录里的日志同样会串到别的用例
- **`backend/tests/test_case_log_limit.py`** — 新增回归测试：同 `case_id`、不同行号的用例生成不同日志路径且内容互不覆盖、`N/A` 不再生成子目录、同一用例同一秒重复执行不覆盖旧日志；断言截断 / 追加后内存日志与最终文件一致
- **`backend/tests/test_remarks.py`** — 新增回归测试：两条用例共用同一个日志文件时，备注各自使用自己的内存日志，文件里最后写入的内容不会串到任何一条用例；无内存日志时仍按日志文件读取

---

## [4.0.0] — 2026-11-25 — 执行进度条显示等待倒计时

### 新增 — 步骤等待 / 等待输出时进度条倒计时

- **`backend/app/core/executor_adapter.py`** — 新增 `_begin_wait_progress()` / `_with_wait_countdown()`：等待开始时只推送一次总时长与剩余秒数，等待结束或输出提前返回时清空倒计时；不按秒重复发 WebSocket 消息。`_wait_step_delay()`（「等待N秒」「等待1小时」等步骤等待）与 `_wait_foreground_exit()`、nvsipl 交互输入的 `read_until` 输出等待、退出前台程序的 `wait_exit` 均已接入
- **`backend/app/core/executor_adapter.py`** — 执行进度上下文新增 `wait_total` / `wait_remaining`，等待快照按截止时间实时计算剩余秒数，页面中途打开或断线重连也能从正确的剩余时间继续倒计时
- **`backend/app/websocket/session_ws_manager.py` / `backend/app/websocket/manager.py`** — `send_progress()` 的 `progress` 消息新增 `wait_total` / `wait_remaining` 字段
- **`frontend/src/types/index.ts`** — `ExecutionProgress` 新增 `wait_total` / `wait_remaining`
- **`frontend/src/utils/countdown.ts` / `frontend/src/hooks/useWaitCountdown.ts`** — 新增剩余时间格式化与本地倒计时 Hook：收到总时长后前端每秒递减，不依赖后端逐秒推送
- **`frontend/src/stores/useStore.ts`** — 收到等待进度时把剩余秒数换算成 `wait_ends_at` 截止时间并保存在 `progress` 上；切换页面重新挂载时按同一截止时间继续倒计时，修复切换页面后倒计时从头重新开始的问题
- **`frontend/src/pages/Dashboard.tsx` / `frontend/src/pages/BoardLogPage.tsx`** — 执行进度条在等待期间把 `当前/总数` 切换为「等待 剩余时间」倒计时（前端本地递减），等待结束后恢复显示用例进度
- **`backend/tests/test_wait_countdown.py`** — 新增测试：等待开始只推送一次总时长、输出提前返回后清空、步骤等待同时写日志、快照按截止时间计算剩余秒数

---

## [4.0.0] — 2026-11-25 — 「写回原测试用例」改为「下载测试用例」

### 变更 — 直接下载不含任何执行信息的测试用例

- **`backend/app/core/excel_handler.py`** — 新增 `clear_execution_info()`：清空每条用例的「实际结果 / BUG / 备注（执行日志）/ 测试版本 / 实施者 / 测试日期」，同时清除实际结果的状态底色与「备注」单元格上锚定的日志/用例截图，只保留测试类型、需求 ID、设计方法、描述、前置条件、测试步骤、预期结果、优先级等定义字段
- **`backend/app/api/routes.py`** — 新增 `POST /cases/export`：以当前用例定义生成临时下载副本并直接返回 Excel，**不检查用例是否有修改**（无变更也照常下载），也不覆盖服务器上的上传文件；请求可携带前端当前展示的定义字段，保证下载内容与界面一致。删除原 `POST /cases/writeback` 与 `GET /cases/writeback/download`
- **`frontend/src/api/axios.ts`** — `writeBackCases()` / `downloadWrittenBackCases()` 替换为 `exportTestCases()`，`WriteBackCasesResponse` 等旧类型改为 `TestCaseContent`
- **`frontend/src/pages/Dashboard.tsx`** — 工具栏「写回原测试用例」按钮改为「下载测试用例」：点击直接下载，不再弹窗确认，也不再比较测试步骤/预期结果是否有改动；按钮不受执行状态限制，只要求已上传用例；下载文件名从 `Content-Disposition` 解析
- **`backend/tests/test_write_back_cases.py`** — 新增 `clear_execution_info()` 测试：定义字段原样保留，执行状态、结果、判定、日志、人员/日期、版本全部清空，状态底色一并清除

---


## [4.0.0] — 2026-11-25 — 等待步骤支持小时单位

### 新增 — 「等待1小时」「超时2小时」写法

- **`backend/app/core/command_parser.py`** — `_WAIT_UNIT_PATTERN` 与 `_EXPECT_TIMEOUT_PATTERN` 的单位表新增小时：`小时`、`钟头`、`h`、`hr`、`hrs`、`hour(s)`（不区分大小写）；`extract_wait_seconds` / `_duration_seconds` 按 ×3600 换算，`等待1.5小时` = 5400 秒，`输入 gc 0，等待输出：Frame rate，超时2小时` 同样生效
- **`backend/app/core/command_parser.py`** — 等待上限 `MAX_WAIT_SECONDS` 由 600 秒（10 分钟）放宽到 86400 秒（24 小时），否则小时级等待会被静默截断成 10 分钟；仍兜底防止笔误超长，执行器按 0.5 秒分片等待，等待中可随时「结束执行」中断
- **`backend/app/ai/prompts/step_rewrite.py`** — 步骤重写提示词「等待」一节补充小时写法与单位说明
- **`frontend/src/components/TestStepRulesModal.tsx`** — 「等待与延时」示例补充 `等待 1 小时`，单位列表与上限说明同步更新
- **`backend/tests/test_step_wait.py`** — 新增测试：`等待1小时` / `1.5小时` / `2h` / `2hr` / `2 hours` / `2钟头`、100 小时按 24 小时上限截断、交互输入「超时2小时」换算

---

## [4.0.0] — 2026-11-25 — 步骤解析支持逗号分隔与多行数字参数输入

### 新增 — 「输入1500, 1080, ...」及后续单独成行的数字参数行

- **`backend/app/core/command_parser.py`** — `parse_nvsipl_interactive_inputs` 的数字参数行模式支持逗号 / 全角逗号 / 顿号分隔：`输入1500, 1080, 800, 600, 2, 4` 解析为一条 `nvsipl_input`，整行原样下发（保留逗号写法）；数字片段限定为十进制与 `0x` 十六进制，避免把 `输入 0, dl 2` 误判为参数行
- **`backend/app/core/command_parser.py`** — 新增「省略『输入』、单独成行」的数字参数行识别：同一步骤里第一行写 `输入1500, 1080, 800, 600, 2, 4`、下一行写 `1000, 500, 2000, 1000, 2, 1` 时解析为 `1500, 1080, 800, 600, 2, 4;1000, 500, 2000, 1000, 2, 1`，两行各自作为一次交互输入依次下发；`执行 sr` 后再跟参数行的写法同样生效；整步只有数字参数行（无「输入」前缀、无子命令）时也识别为交互输入；含说明文字的行（如 `记录当前参数 1500, 1080, 800`、`e.g. 8000 256`）仍不误判；两组参数完全相同的 ROI 输入不会被去重
- **`backend/app/ai/prompts/step_parse.py`** — 步骤解析提示词补充数字参数行示例：按原文每行一条 `nvsipl_input`、用分号连接，不拆单个数、不改写或去掉逗号
- **`backend/app/ai/prompts/step_rewrite.py`** — 步骤重写提示词要求数字参数行保持原样、逐行保留，不合并、不改写分隔符
- **`frontend/src/components/TestStepRulesModal.tsx`** — 「nvsipl 交互命令」规则说明补充数字参数行写法与多行下发规则
- **`docs/TEST_CASE_WRITING_RULES.md`** — §4.1 补充逗号分隔 / 多行数字参数行的写法示例
- **`backend/tests/test_terminal_parse.py`** — 新增测试：逗号/全角逗号/顿号参数行、后续裸数字行合并、整步裸数字、`执行 sr` + 参数行、含说明文字不误判、`输入 0, dl 2` 不被截断

---


## [4.0.0] — 2026-11-24 — 多张 yuv 截图改为横向并排

### 修复 — 备注列有多张 yuv 图时表格行高不够、图片压到下一行

- **`backend/app/core/excel_handler.py`** — `embed_case_images()` 的多张 yuv 截图改为**同一行横向并排**（保持各自的显示尺寸 170px 宽），不再纵向堆叠：日志图片仍在上方按终端纵向排列，截图统一排在日志图片下方。此前日志图片（默认显示宽 320px、高可达 400px+）加 2 张截图时纵向总高约 630px，超过 Excel 单行行高上限 409 磅（约 545px），行高被截断而图片锚点仍按原像素偏移排列，越出单元格压住下一行，表现为「表格没有正确扩充、图片位置错乱」
- **`backend/app/core/excel_handler.py`** — 新增 `_layout_vertical_images()` / `_layout_horizontal_images()` / `_cell_images()`：横向排列按「左侧留白 + 图宽 + 图间距」计算锚点与列宽；整行总宽超过 Excel 列宽上限（255 字符）时截图整体等比缩小；高度超过 409 磅上限时**优先压缩上方日志图片**，尽量保持截图原尺寸，仍不够才缩小截图。`embed_log_images()` 的纵向排列复用同一套适配
- **`backend/app/core/excel_handler.py`** — 备注列宽按截图行总宽（含左右留白）计算并放宽到 Excel 上限 255 字符；行高只按「日志图片 + 一行截图」计算
- **`backend/tests/test_embed_case_images.py`** — 留白/间距/零留白测试改为横向排布断言；新增：2 张截图并排保持原尺寸且落在行高上限内、12 张截图超出列宽上限时等比缩小并保持在 255 字符内

---

## [4.0.0] — 2026-11-24 — 修复 -f 文件名前缀导致文件检查漏检

### 修复 — `-f ./picture/1` 拍图成功但「未找到 .yuv 文件」

- **`backend/app/core/executor_adapter.py`** — `_collect_image_dirs()` 按 nvsipl 实际语义解析 `-f`：`-f` 是**文件名前缀**（相机写出 `<前缀>_cam_<sensor>_out_<n>.yuv`），文件落在前缀所在目录；以 `/` 结尾的写法仍按目录处理（执行器会再补 `default`/`rotate` 前缀），不以 `/` 结尾时取前缀的父目录。此前把整个 `-f` 值当目录，`-f ./picture/1` 会去搜 `/storage/yxy/picture/1`（并不存在）而漏掉 `picture/1_cam_0_out_1.yuv`；执行前清空目录同样改到正确目录，避免历史产物残留
- **`backend/tests/test_image_dirs.py`** — 新增测试：前缀取父目录（相对/绝对/裸文件名）、`/` 结尾保持目录、无 `-f` 用工作目录、`cd` 后基准目录、多前缀去重

---

## [4.0.0] — 2026-11-24 — 步骤解析支持「执行指令」引导语

### 新增 — 「执行指令 xxx」按命令解析

- **`backend/app/core/command_parser.py`** — 命令提取模式新增「执行指令」显式引导（`_EXPLICIT_PATTERN_COUNT` 7→8）：`执行指令：ls /tmp` 与省略冒号的 `执行指令 ls /tmp` 都解析为 `command`，正文整体下发；显式引导不做命令关键字白名单校验，`执行指令 reboot` / `执行指令 pwd` 等不在 `_CMD_KEYWORDS` 中的命令也能执行；引导语与命令体之间必须有冒号或空白，`执行指令后确认画面正常` 这类说明文字仍按跳过处理；支持「终端B执行指令 …」终端标签与「然后执行指令 …」前置语；`执行指令 gc 3` 等交互子命令仍优先识别为 `nvsipl_input`
- **`backend/tests/test_exec_instruction.py`** — 新增测试：冒号可省略、白名单外命令、终端标签、说明文字不误判、交互子命令优先

### 修复 — 「执行指令‘th’查看内参」识别不到

- **`backend/app/core/command_parser.py`** — `parse_nvsipl_interactive_inputs()` 新增「执行/执行指令」引导模式（模式3）：引导语后带引号（`'` `"` `‘’“”`）或直接跟已知 nvsipl 子命令（`gc`/`ro`/`hs`/`al`/`dl`/`el`/`th` 等）时解析为 `nvsipl_input`，冒号与引号均可省略，如 `执行指令‘th’查看内参`、`执行指令 th`、`执行‘th’`、`执行指令：'th'` 均下发 `th`；引导语后不是已知子命令的内容（`执行指令 ls /tmp`、`执行指令 threshold`）仍按 shell 命令解析；该模式放在子命令列表模式之后，`执行dl 0, dl 2, dl 3` 等多条子命令不会被截断；`执行指令 gc3` 仍补空格为 `gc 3`
- **`backend/tests/test_exec_instruction.py`** — 新增测试：引号/弯引号/冒号各写法识别为 `nvsipl_input th`、非子命令仍按命令解析、多条子命令列表完整提取

---

## [4.0.0] — 2026-11-24 — 支持 nvsipl_multicast 阻塞型前台程序

### 修复 — nvsipl_multicast 起流步骤被当成普通命令，用例卡在第一步

- **`backend/app/core/command_parser.py`** — 新增 `is_nvsipl_tool_command()`：同时识别 `nvsipl_camera` 与 `nvsipl_multicast`；`is_blocking_nvsipl()` 改为基于该判定，`nvsipl_multicast` 不带 `-r N` 时同样视为阻塞型前台程序（起流后一直运行，输入 `q` 才退出）。此前只识别 `nvsipl_camera`，`./nvsipl_multicast ...` 会被当成同步命令执行，执行器一直等它返回（等满命令超时），表现为用例卡在起流步骤，后续 `gc/ro/hs/q` 交互输入也无法送达；`nvsipl_camera` 专属的 `-f` 出图与拍照命名逻辑仍只按 camera 判定
- **`backend/app/core/command_parser.py`** — 步骤主体含 `nvsipl_multicast` 起流命令时按 `command` 解析，不再因「输入 xx」子命令被整步误判为 `nvsipl_input`
- **`backend/app/core/executor_adapter.py`** — `_find_previous_nvsipl_pc()`（反复起流回跳）同时支持 `nvsipl_multicast`；交互输入查表键改为取命令字母前缀（`gc3` 按 `gc` 处理，避免落到默认 8 秒超时且不触发帧率检查）；执行预览说明改为「阻塞型 nvsipl 前台程序」
- **`backend/app/ai/prompts/step_parse.py`** — 步骤解析提示词补充 `nvsipl_multicast` 起流与交互子命令示例
- **`backend/tests/test_nvsipl_multicast.py`** — 新增测试：multicast 识别为阻塞型、camera `-r` 非阻塞、用例步骤解析为 `command + nvsipl_input`、交互输入查表键归一化



### 新增 — 下载结果时可关闭 BugList 自动登记

- **`backend/app/core/test_case.py`** — `WorkspaceConfig` 新增 `generate_bug_list`（默认 `true`）：下载结果报告时是否把失败用例自动登记到 BugList统计 页
- **`backend/app/api/routes.py`** — `/download/results` 生成下载副本时按 `generate_bug_list` 决定是否登记 BugList；关闭时下载副本保留工作簿原有的 BugList 内容，不做登记
- **`backend/app/api/routes.py`** — 执行结束时同样按 `generate_bug_list` 决定是否调用 AI 为失败用例生成 Bug 描述与 Severity：关闭时跳过该 AI 调用，不再输出「AI 已为 N 条失败用例生成 Bug 描述与 Severity」日志
- **`frontend/src/pages/WorkspaceConfigPage.tsx`** — 新增「报告生成配置」分组，提供「下载结果时生成 BugList」复选框
- **`frontend/src/types/index.ts`** — `WorkspaceConfig` 类型同步新增 `generate_bug_list`
- **`backend/tests/test_buglist_parser.py`** — 新增测试：开关关闭时不登记，开启时正常写入失败用例

## [4.0.0] — 2026-11-24 — 日志弹窗来源与下载结果保持一致

### 变更 — 日志弹窗改用备注中的日志（与下载结果同一份）

- **`frontend/src/components/CaseLogModal.tsx`** — 日志弹窗不再优先请求 `/logs/terminals` 的终端日志文件，改为优先使用用例备注中的日志文本：与「下载结果」写入备注列的日志来源一致，在线编辑过日志或草稿恢复的记录在弹窗与下载中看到的内容相同；仍按 `===== 终端 =====` 分段拆出终端标签页展示，备注没有日志时才回退读取 `/logs/content` 聚合日志
- **`frontend/src/components/CaseLogModal.tsx`** — 打开弹窗时少一次终端日志请求；来源说明按实际来源显示「备注日志」或「聚合日志」

## [4.0.0] — 2026-11-24 — 修复日志截断导致备注只剩最后一个终端

### 修复 — 用例日志按大小截断后，备注/弹窗中靠前的终端整段消失

- **`backend/app/core/executor_adapter.py`** — `_cap_log_text()` 改为按终端分段截断：先按 `===== 终端 =====` 标题把聚合日志拆成各终端段落，再把字符预算平均分给各段，每段保留标题与末尾输出；此前是对整份日志做一次全局尾部截取，日志超过上限时会把靠前终端的标题连同整段内容一起截掉，而备注与日志弹窗依赖该标题按终端解析，于是只显示最后一个终端（如只看到终端B）。预算不足以完整保留标题时退回整体尾部截断
- **`backend/tests/test_case_log_limit.py`** — 新增测试：多终端日志截断后两个终端标题都在、短终端完整保留、长终端保留末尾输出、截断结果仍能被 `parse_terminal_log` 解析出两个终端；追加写入异常日志后终端标题仍保留

## [4.0.0] — 2026-11-24 — 工作区配置全量持久化到 localStorage

### 修复 — 未展开折叠分组的配置未写入 localStorage / 后端

- **`frontend/src/pages/WorkspaceConfigPage.tsx`** — 保存时改用 `form.getFieldsValue(true)` 读取整个表单 store，并与加载时的完整配置合并后再提交：此前 `validateFields()` 只返回已挂载字段，折叠面板中未展开过的分组（路径覆盖、拍图下载、日志备注、AI 判定）以及条件隐藏字段不会被保存，后端收到缺省字段后又会回落默认值；现在所有 `WorkspaceConfig` 字段（含 `auto_save`、`output_dir` 等无表单项字段）都会写入后端和 localStorage
- **`frontend/src/pages/WorkspaceConfigPage.tsx`** — 四个配置分组设置 `forceRender`，折叠状态下也挂载全部表单字段，避免依赖字段/条件字段因未渲染而丢失
- **`frontend/src/pages/WorkspaceConfigPage.tsx` / `frontend/src/pages/Dashboard.tsx`** — 加载并合并后端与本地配置后，立即把合并后的完整配置写回 localStorage，补齐旧版本保存时缺失的字段

## [4.0.0] — 2026-11-24 — 用例执行日志增加大小上限

### 新增 — 执行结果日志超过上限时从后往前截取

- **`backend/app/core/test_case.py`** — `WorkspaceConfig` 新增 `case_log_max_kb`（默认 2048 KB，`0` 表示不限制）：用例执行结果日志超过上限时从末尾截取，只保留最近的输出
- **`backend/app/core/executor_adapter.py`** — `_write_case_log()` 保存/追加日志时按 `case_log_max_kb` 截断：超过上限时在文件开头写入截断标记，保留末尾内容（标记计入上限，重复截断不叠加标记）；追加写入先只读回文件末尾再合并截断，避免把超大文件整个读入内存，最终文件不超过上限
- **`frontend/src/pages/WorkspaceConfigPage.tsx`** — 工作区配置「日志备注配置」分组新增「执行日志上限 (KB)」输入项，说明截断规则
- **`frontend/src/types/index.ts`** — `WorkspaceConfig` 类型同步新增 `case_log_max_kb`
- **`backend/tests/test_case_log_limit.py`** — 新增测试：从末尾保留、标记不叠加、0 表示不限制、追加写入后总长度仍受限且保留最新输出

## [4.0.0] — 2026-11-24 — 人工操作步骤自动转为人工确认

### 变更 — 拔插 / 手动切换类步骤执行时暂停等待人工确认

- **`backend/app/core/command_parser.py`** — 步骤文本命中人工操作关键字（`人为手动`、`手动切换`、`手动操作`、`手动拔`、`手动插`、`人工操作`、`人工切换`、`人为操作`、`物理操作`、`拔插`、`插拔`）时，解析为 `kind="confirm"`（等价于步骤开头写 `MANUAL_CONFIRM`），不再解析为 `kind="manual"` 后直接跳过；原文保留在 `description` 作为确认弹窗说明，终端标签与「等待N秒」照常生效
- **`backend/app/core/executor_adapter.py`** — 无需改动：`confirm` 步骤沿用既有 `request_manual_confirm` 流程（默认等待 300 秒；未通过或超时判用例 Fail 并停止后续步骤）
- **`backend/tests/test_manual_confirm.py`** — 新增测试：人工关键字转 `confirm`、终端标签与等待时长保留、`MANUAL_CONFIRM` 显式写法兼容、人工动作与命令混写时整步按人工确认处理

## [4.0.0] — 2026-11-23 — 新增「写回原测试用例」

### 新增 — 用例定义信息写回上传的 Excel

- **`backend/app/core/excel_handler.py`** — 新增 `write_case_content()`：只写测试类型、需求 ID、设计方法、用例描述、前置条件、测试步骤、预期结果、优先级；按 `case_key` 定位工作簿实际行，不触碰实际结果、状态、BUG 判定、备注日志、测试人员与测试日期
- **`backend/app/api/routes.py`** — 新增 `POST /cases/writeback`：把当前会话中在线修改的用例定义信息写回上传的 Excel，返回写回用例数、变更单元格数与文件名；请求可携带前端当前展示的用例定义字段，写回前先同步到会话，避免本地修改尚未落库被旧数据覆盖；执行进行中拒绝操作
- **`backend/app/api/routes.py`** — 新增 `GET /cases/writeback/download`：下载刚写回的上传用例 Excel。浏览器无法直接覆盖用户本地选择的文件，因此写回后由前端自动下载更新后的文件
- **`frontend/src/api/axios.ts`** — 新增 `writeBackCases()`、`downloadWrittenBackCases()` 与相关类型
- **`frontend/src/pages/Dashboard.tsx`** — 工具栏新增「写回原测试用例」按钮：点击后弹窗确认，明确提示只写用例定义信息、不写执行状态/结果/日志；成功后自动下载更新后的 Excel，提示浏览器不能直接覆盖本地原文件，需用下载文件替换
- **`backend/tests/test_write_back_cases.py`** — 新增测试：验证定义字段写回成功，且执行结果、判定、日志、测试人员/日期保持原样；内容无变化时不重写文件

## [4.0.0] — 2026-11-23 — AI 重写测试步骤并以 Diff 确认替换

### 变更 — 测试步骤列的「AI 解析」改为「AI 重写为程序可识别写法」

- **`backend/app/ai/prompts/step_rewrite.py`** — 新增步骤重写提示词：要求 AI 在不改动命令、参数和执行顺序的前提下，把口语化步骤改写为带连续编号、显式命令前缀、终端标签、交互输入、等待/重复/人工确认等可识别句式，并输出 `rewritten_steps` / `summary` / `changes`；明确 `①`、`②`、`③` 等带圈数字是注释标记而非步骤编号，原有注释行（含带圈数字标记与说明文字）必须原样保留，不删除、合并或改写；输出编号只允许 `1.` / `2.` / `3.`；单终端用例不添加任何终端标签（程序默认终端A），仅多终端用例才在每一步标注 `终端A：` / `终端B：`
- **`backend/app/ai/prompts/step_parse.py`** — 同步修正：带圈数字不再作为多命令分隔符，其后的内容按注释处理
- **`backend/app/ai/service.py`** — 新增 `rewrite_steps()`：调用 AI 并清洗代码围栏与换行，返回原文、改写文、改写说明及是否变化；结果带缓存，`force_refresh` 供手动按钮强制重新生成
- **`backend/app/ai/prompts/registry.py`** — 注册 `step_rewrite` 提示词功能，系统设置页可直接查看/自定义
- **`backend/app/api/routes.py`** — 新增 `POST /ai/rewrite-steps`；同时用 `CommandParser` 校验改写前后文本，返回 `validation` / `original_validation`（可执行步骤数、仍无法识别的步骤），不写入命令解析缓存

### 新增 — GitHub 风格差异确认弹窗

- **`frontend/src/components/TestStepsRewriteDiffModal.tsx`** — 新增确认弹窗：展示 AI 改写说明、主要改写点、规则识别数量对比和未识别步骤提示；支持「并排对比 / 统一视图」切换，红色删除行、绿色新增行并带行号
- **`frontend/src/utils/textDiff.ts`** — 新增无依赖的行级 LCS diff：生成并排视图行、带 `@@` 分块的统一视图及增删行统计
- **`frontend/src/pages/Dashboard.tsx`** — 测试步骤列的 AI 按钮改为调用重写接口并打开 diff 弹窗；用户点击「替换测试步骤」后才写回后端与本地用例，同时清除该用例旧的 AI 解析缓存；「保留原步骤」不修改任何内容
- **`frontend/src/types/index.ts` / `frontend/src/api/axios.ts` / `frontend/src/stores/useStore.ts`** — 增加重写响应类型、`aiRewriteSteps` 接口与 `removeAIParsedCase`；步骤编辑说明与命令预览提示同步更新

### 测试

- **`backend/tests/test_ai_prompts.py`** — 注册表用例补充 `step_rewrite`，并新增重写结果字段与提示词调用测试

## [4.0.0] — 2026-11-23 — 修复测试执行页刷新后筛选、页码与滚动位置丢失

### 修复 — 刷新页面后筛选条件、页码与滚动距离不再丢失

- **`frontend/src/pages/Dashboard.tsx`** — 测试类型筛选、执行状态筛选（含状态下拉中待应用的值及筛选行快照）和当前页码写入 `sessionStorage`（key 带 sessionId），刷新页面后自动恢复；恢复的页码超出筛选后总页数时自动收敛到最后一页；切换页签、重新上传用例时的重置仍会同步记录

### 新增 — 记录并恢复滚动距离

- **`frontend/src/pages/Dashboard.tsx`** — 在内容区捕获滚动事件，节流写回内容区纵向滚动距离与用例表格横向滚动距离（`pagehide`/卸载时兜底保存）；刷新后等首屏布局完成再恢复，避免滚动范围未就绪时被截断

## [4.0.0] — 2026-11-23 — 用例生成新增 IMX728 故障测试步骤

### 变更 — 调整故障用例默认测试步骤

- **`frontend/src/utils/casegen/faultCases.ts`** — 默认步骤中的「查看模组名称 / 改为需要的模组名称」改为「查看配置名称 / 改为需要的配置名称」；清除故障命令改为 `<脚本> -i 9 -a 4c -n {fault_no} -c 1清除故障`

### 新增 — 故障测试支持按标签页选择用例使用的 Sensor

- **`frontend/src/components/casegen/FaultGenStep.tsx`** — 每个故障标签页内新增「用例使用的 Sensor」下拉，列出平台拓扑中已启用的相机（显示 Group / Link / Sensor / Sensor ID / 掩码）；选择结果写入 `FaultTestTabOptions.camera_key`，该标签页模板中的 `{sensorid}`、`{mask}` 以及生成用例的起流掩码都随之切换，未选择时仍回退到第一台已启用相机
- **`frontend/src/types/casegen.ts` / `frontend/src/utils/casegen/faultCases.ts`** — `camera_key` 从全局 `FaultTestOptions` 移至各标签页 `FaultTestTabOptions`；`selectFaultCamera()` 改为按相机 key 取相机，生成时逐标签页解析；旧草稿中的全局 `camera_key` 恢复时迁移到各标签页

### 变更 — 移除「生成『清除故障』步骤」开关

- **`frontend/src/components/casegen/FaultGenStep.tsx`** — 删除故障测试页面顶部的「生成『清除故障』步骤」勾选项及模板区相关提示
- **`frontend/src/types/casegen.ts` / `frontend/src/utils/casegen/faultCases.ts`** — 移除 `FaultTestOptions.clear_fault`；用例模板固定保留清除故障步骤与对应预期结果，旧草稿中的该字段在恢复时自动忽略

### 新增 — 故障单新增 IMX623

- **`frontend/src/types/casegen.ts`** — 新增 `IMX623_FAULT_CATALOG`：22 项故障名与 CDI 故障码对照（1~22 号），脚本默认路径 `./fault_simulation_623_qnx.sh`；追加到 `FAULT_CATALOGS`，故障测试标签页的故障单下拉中可直接选择
- **`frontend/src/utils/casegen/faultCases.ts`** — 内置默认模板按标签页所选故障单的 `script_path` 生成：默认步骤 / 前置条件中的注入脚本路径与 `{script}` 占位符都会随 IMX728 / IMX623 切换
- **`frontend/src/components/casegen/FaultGenStep.tsx`** — 页面说明文案补充 IMX623；模板预览按当前标签页故障单解析脚本路径

### 变更 — 故障测试标签页支持动态新增、重命名与选择故障单

- **`frontend/src/types/casegen.ts`** — `FaultTestTabOptions` 增加 `label` / `catalog`，标签页改为由配置动态生成（`FaultTabInstance`）；移除固定的 `FaultTestTabConfig` / `FAULT_TEST_TABS` / `findFaultTestTab`，未来新增故障单只需在 `FAULT_CATALOGS` 中追加，即可在标签页的故障单下拉中直接选择
- **`frontend/src/utils/casegen/faultCases.ts`** — 新增 `faultTabsOf()` / `nextFaultTabKey()` / `uniqueFaultTabLabel()`；`enabledFaultTabs()` / `selectedFaultItems()` 改为基于动态标签页实例；`normalizeFaultTestOptions()` 兼容旧草稿（旧标签 key 作为故障单标识并补全名称与所选故障单）
- **`frontend/src/components/casegen/FaultGenStep.tsx`** — 标签栏改为 `editable-card`：右侧「+」新建标签页，标签可关闭；每个标签页内可自定义名称、选择故障单、启用与勾选故障，切换故障单时保留在新故障单中仍然有效的故障号

### 新增 — 按故障清单批量生成故障注入用例

- **`frontend/src/types/casegen.ts`** — 新增 `TEST_TYPE_FAULT`（`故障上报`）、`FaultCatalogItem` / `FaultCatalog`、`IMX728_FAULT_CATALOG`（27 项故障名与 CDI 故障码对照）、`FaultTestOptions` 及默认值；`GeneratedCase` 增加 `requirement_id`
- **`frontend/src/types/casegen.ts`** — 新增 `FaultTestTabConfig` / `FAULT_TEST_TABS`：故障测试按标签页组织，每个标签对应一个故障清单并带有 `test_type`（当前均为「故障上报」，未来新增其它故障时追加标签即可）；`FaultTestOptions` 改为按标签页保存启用状态、勾选故障与模板
- **`frontend/src/utils/casegen/faultCases.ts`** — 新增故障用例生成：按启用标签页中勾选的故障号逐条生成用例（起流命令、注入命令 `-n <故障号>`、清除命令 `-n <故障号> -c`、预期结果含对应 `CDI_SENSOR_*_ERR` 故障码），同一相机的多条故障共用起流参数
- **`frontend/src/components/casegen/FaultGenStep.tsx`** — 新增「故障测试」步骤页，交互与功能测试一致：顶部标签栏点击切换故障类型，标签内独立启用、编辑模板并勾选故障项
- **`frontend/src/pages/casegen/CaseGenPage.tsx`** — 接入故障步骤（步骤序号随之后移），生成时把故障用例追加到结果并汇总提示；自动保存 / 恢复与「重置」一并处理故障配置
- **`frontend/src/utils/casegen/storage.ts`** — 自动保存数据增加 `faultOptions`
- **`frontend/src/components/casegen/CasePreviewStep.tsx`** — 预览列表补充 `故障上报` 类型颜色

### 变更 — 故障用例模板支持占位符自定义编辑

- **`frontend/src/types/casegen.ts`** — 新增 `FaultCaseTemplate` / `FaultCaseTemplatePatch`，`FaultTestTabOptions` 按标签页保存共享模板 `case_template` 与按故障号覆盖的 `fault_templates`
- **`frontend/src/utils/casegen/faultCases.ts`** — 新增 `DEFAULT_FAULT_CASE_TEMPLATE`、`FAULT_CASE_PLACEHOLDERS`（`{fault_no}` / `{error_code}` / `{script}` / `{i2c_bus}` / `{sensor_addr}` / `{observe_command}` / `{requirement_id}` 及相机占位符）与 `faultCaseTemplateOf()` / `effectiveFaultCaseTemplate()`；生成时逐条按模板替换占位符，单条覆盖优先于标签页共享模板
- **`frontend/src/types/casegen.ts` / `frontend/src/components/casegen/FaultGenStep.tsx`** — 故障清单只保留故障号与 CDI 故障码：移除 `FaultCatalogItem.name` 属性、故障表格的「故障名称」列、`{fault_name}` 占位符及界面文案中的故障名称；默认用例描述改为 `第{fault_no}号故障验证`
- **`frontend/src/utils/casegen/faultCases.ts`** — 恢复旧草稿时把模板中的 `{fault_name}` 自动替换为 `{error_code}`，避免生成结果残留未解析的占位符
- **`frontend/src/utils/casegen/faultCases.ts`** — 新增 `faultTabOptionsOf()` / `enabledFaultTabs()` / `normalizeFaultTestOptions()`：按标签页读取配置、筛选参与生成的标签，并把旧版单清单草稿迁移到标签页结构（旧 `selection.fault` 迁移为标签页启用状态）
- **`frontend/src/utils/casegen/faultCases.ts`** — 默认模板中的脚本路径 / I2C 总线 / Sensor 地址 / 观察指令 / nito 目录直接写成实际值（`./fault_simulation_728_qnx.sh`、`-i 9`、`-a 4c`、`df`、`./nito/`），用户可在模板中直接修改；占位符写法仍保留
- **`frontend/src/utils/casegen/faultCases.ts`** — 未自定义测试步骤 / 预期结果时，关闭「生成『清除故障』步骤」会同时去掉默认模板中的清除故障步骤与对应预期行（此前只去掉预期行）
- **`frontend/src/components/casegen/FaultGenStep.tsx`** — 每个标签页内新增用例模板编辑区：描述 / 前置条件 / 步骤 / 预期 / 优先级，占位符点击插入、步骤与预期实时预览、一键恢复默认；故障表格新增「编辑」入口，可对单条故障单独调整模板并恢复标签页共享模板
- **`frontend/src/components/casegen/FaultGenStep.tsx`** — 移除标签页底部的「生成结果预览」，只保留模板编辑区内的步骤 / 预期实时预览
- **`frontend/src/components/casegen/FaultGenStep.tsx`** — 全局启用开关改为标签页内的「参与本次生成」，移除 `FunctionalTestSelection.fault`；「生成『清除故障』步骤」仍为所有标签页共用
- **`frontend/src/components/casegen/FaultGenStep.tsx`** — 移除「故障注入脚本 / I2C 总线 / Sensor 地址 / 起流相机 / 观察指令 / 需求ID / --nito 目录」等独立配置项，这些参数直接在用例模板中编辑，不再需要在页面上单独设置

### 变更 — 导出的故障用例写入「故障测试」Sheet

- **`backend/app/api/casegen_routes.py`** — 新增 `FAULT_SHEET_NAME`、`_is_fault_case()`、`_partition_cases()`：按测试类型把用例分到功能 / 压力 / 稳定性 / 故障四类，故障用例写入「故障测试」Sheet；`_is_fault_case()` 同时识别以 `fault-` 开头的用例 key，未来新增其它故障测试类型时仍能正确归类；列映射补充「需求ID」，写入时填充 `requirement_id`
- **`backend/app/api/casegen_routes.py`** — `_build_case_ids()` 增加 `group_by_key` 参数：故障测试忽略每条用例各不相同的 `key`，按相机组合归组，编号为 `FT_001_01 … FT_001_27`；导出接口与响应增加 `fault_count`
- **`backend/tests/test_casegen_export_fault.py`** — 新增测试：故障用例识别与分类、写入模板「故障测试」Sheet（含需求ID、预期结果故障码）、编号归组、导出请求结构

- **`frontend/src/pages/casegen/CaseGenPage.tsx`** — 用例生成步骤条支持点击任意步骤跳转：向前跳转无需逐步点「下一步」，离开「基本信息」或跳到「Sensors 配置」及之后的步骤时仍会校验必填项与平台配置，校验失败则停留在当前步骤

---

## [4.0.0] — 2026-11-20 — 追加用例超出模板框线范围时自动补齐框线

### 修复 — 合并后新增行出现无边框的“裸行”

- **`backend/app/core/case_merger.py`** — 新增 `_reference_row_borders()`：在目标 Sheet 已有数据行中找一条带框线的行作为样式参考，优先取倒数第二条，避免把表格最后一行的收口底边（可能是 medium 粗线）复制到每条新增行
- **`backend/app/core/case_merger.py`** — 新增 `_fill_row_borders()`：只补齐新增行缺失的框线，已有框线保持不变；参考行也没有的边退回 thin 细线。目标 Sheet 还没有带框线的数据行（如新建 Sheet）时改用来源表参考
- **`backend/app/core/case_merger.py`** — 追加用例、`_copy_merged_ranges()` 之后调用上述逻辑，参考列取参考行框线列与内容列的并集

### 变更 — 用例模板新增「异常场景测试」Sheet

- **`docs/case.xlsx`** — 新增「异常场景测试」Sheet，与其他类别表结构一致
- **`backend/tests/test_case_merge.py`** — 新增框线补齐用例；`test_merge_creates_sheet_when_target_category_missing` 先移除模板中的「异常场景测试」，保证仍能覆盖“目标 Sheet 缺失时新建”的分支

---

## [4.0.0] — 2026-11-20 — 跟随型命令转入后台，用例结束统一收集日志

### 变更 — slog2info -W / journalctl -f / tail -f 不再占住前台终端

- **`backend/app/core/command_parser.py`** — 新增 `is_follow_command()`：识别 `slog2info -w/-W`、`journalctl -f`、`dmesg -w`、`tail -f/-F` 等持续输出、不会自行退出的命令，供执行器转入后台
- **`backend/app/core/terminal_session.py`** — 新增 `launch_background()`：在 `set -m` 下后台运行（独立进程组便于整组结束），stdin 指向 `/dev/null` 防止后台作业读终端被挂起，输出重定向到板端临时文件，返回 pid
- **`backend/app/core/terminal_session.py`** — 新增 `probe_line_buffered()` / `grep_supports_line_buffered`：终端建立时探测板端 `grep` 是否支持 `--line-buffered`
- **`backend/app/core/executor_adapter.py`** — 跟随型命令转后台后立即返回，用例结束时结束进程组、只取回末尾 512KB 日志写入该终端日志分段，再删除板端临时文件
- **`backend/app/core/executor_adapter.py`** — 输出重定向到文件时 `grep` 默认块缓冲、结束进程会丢日志；管道段的 `grep/egrep/fgrep` 自动注入 `--line-buffered`（只改段首 token）
- **`backend/app/core/executor_adapter.py`** — 收尾统一走 `_cleanup()`：先退出前台程序，再结束后台跟随命令、取回日志，最后关闭会话；`ManualConfirmFailed` 异常分支同样执行

---

## [4.0.0] — 2026-11-20 — 前台程序启动失败时快速判定并跳过后续交互

### 修复 — 命令没跑起来时不再逐个等满超时

- **`backend/app/core/terminal_session.py`** — `launch()` 返回值改为 `(exit_code, output)`：退出码标记并入等待条件，程序在启动窗口内就已退出（命令不存在、无执行权限、路径写错等）时立即返回退出码，并置 `start_failed=True`，不再空等整段 `timeout`
- **`backend/app/core/terminal_session.py`** — 新增 `start_failed` 状态、`pending_marker` 属性与 `mark_foreground_exited()`；`reset()` 一并清空这些状态。`read_until()` 在会话已关闭 / EOF / 通道断开时立即返回，不必等满超时
- **`backend/app/core/executor_adapter.py`** — 前台程序在启动窗口内退出时记录 `exit_code` 与末尾输出并标记失败，后续交互步骤不再发送
- **`backend/app/core/executor_adapter.py`** — `nvsipl_input` 步骤遇到 `start_failed` 直接跳过；前台程序未在运行时忽略 `q`，避免它被 shell 当命令执行并白等超时
- **`backend/app/core/executor_adapter.py`** — 交互输入把挂起的退出码标记并入等待条件：程序中途退出时标记出现即返回，跳过剩余输入并回收退出码；收尾阶段跳过已失败的终端
- **`backend/app/core/executor_adapter.py`** — `_nvsipl_has_real_error()` 增加 `cannot execute`、`No such file or directory`、`command not found`、`not found`、`Permission denied` 等硬错误模式，并统一忽略大小写，故障测试与正常测试共用

---

## [4.0.0] — 2026-11-20 — SSH 配置页改为测试连接即同步

### 变更 — 移除「保存配置」，测试连接直接同步后端

- **`frontend/src/pages/SSHConfigPage.tsx`** — 删除「保存配置」按钮及 `handleSave`；页面只保留「测试连接」作为提交入口。表单改动仍自动保存到本地配置，点击「测试连接」时用表单当前值测试并同步到后端
- **`backend/app/api/routes.py`** — `POST /ssh/test` 在连接成功后除更新 `session.ssh_config` 外，同步写入 `config_store`（`ssh_config`），后端重启后仍沿用这份已测试通过的配置

### 变更 — 配置名称并入表单，移除「重命名」

- **`frontend/src/pages/SSHConfigPage.tsx`** — 移除「重命名」按钮及其弹窗；表单首项新增「配置名称」，与连接参数一起 600ms 防抖自动保存到当前选中的本地配置，下拉框中的名称同步更新
- 重名校验排除自身；自动保存时若名称为空或与他份重名，则保留原名，字段校验会在表单内提示
- 「新建配置」不再弹窗询问名称，直接以「配置 N」创建空白配置并选中，名称随即可在表单中修改
- 「测试连接」只提交 `SSHConfig`，表单中仅本地使用的 `name` 字段在提交前被剔除

### 变更 — 移除「保存到本地」，表单改动自动保存

- **`frontend/src/pages/SSHConfigPage.tsx`** — 删除「保存到本地」按钮；表单任意字段变化后 600ms 防抖写回当前选中的本地配置。载入/切换配置等程序化赋值通过抑制标记跳过自动保存，避免误写；切换/删除前取消未触发的自动保存，防止闭包写入旧数据
- 同步到后端通过「测试连接」完成

### 变更 — 「另存为」改为「新建配置」，表单需选中配置才可编辑

- **`frontend/src/pages/SSHConfigPage.tsx`** — 「新建配置」直接创建一份空白配置（默认直连、端口 22、超时 30）并自动选中，名称自动避开重名；不再复制当前表单内容
- 表单设为 `disabled={!activeProfile}`：未选中（或未新建）本地配置时表单不可编辑，「测试连接」一并置灰，并在表单上方提示先新建/选择配置
- **`frontend/src/utils/sshConfigStorage.ts`** — 新增 `EMPTY_SSH_CONFIG` 常量；移除不再使用的 `suggestSSHProfileName`

---

## [4.0.0] — 2026-11-20 — 修复历史日志关键输出块吞掉后续日志

### 修复 — 关键输出块结束判断

- **`frontend/src/components/CollapsibleLogText.tsx`** — 时间戳正则 `LOG_LINE_PREFIX_RE` 的量词少写 `}`（`\d{1,2]`），导致没有汇总行的新日志无法识别下一条日志，第一个关键输出块会把后面全部内容纳入自身；收起时看起来像“把下面所有内容都收起了”。修正为 `\d{1,2}` 后，每个关键输出块只包含自己的明细行

---

## [4.0.0] — 2026-11-20 — 修复 AI 判定日志重复输出

### 修复 — case_complete 不再重复追加已推送的判定原因

- **`frontend/src/hooks/useWebSocket.ts`** — 收到 `case_complete` 时，如果 `reason` 已出现在最近的日志中（后端判定阶段已逐行推送），就不再追加；按 `; ` 拆分后逐段比对，兼容缩进与空格差异，避免同一条 AI 判定原因显示两次

---

## [4.0.0] — 2026-11-20 — 命令关键输出不再限制行数

### 变更 — 关键输出展示全部命中行

- **`backend/app/core/executor_adapter.py`** — `_extract_key_output_lines` 的 `max_lines` 默认改为 `None`，输出所有命中的关键行，不再追加 `... (total N lines, showing M key lines)` 汇总提示；显式传入 `max_lines` 时仍按原逻辑截断
- 历史日志中的旧汇总行仍可被前端折叠组件识别并切块，不影响回看

---

## [4.0.0] — 2026-11-20 — 命令关键输出改为可折叠

### 变更 — 执行日志中的关键输出默认折叠

- **`frontend/src/components/CollapsibleLogText.tsx`** — 新增日志折叠组件：识别 `命令关键输出:` 日志并拆分为标题与明细，默认折叠，点击「展开（N 行）」/「收起」切换；历史日志按 `[时间] [level]` 行与 `... (total N lines, showing M key lines)` 汇总行切块
- **`frontend/src/pages/LogViewer.tsx`** — 实时日志与历史日志内容中的命令关键输出块使用折叠组件
- **`frontend/src/pages/Dashboard.tsx`** — 首页「执行日志」面板同样支持命令关键输出折叠

---

## [4.0.0] — 2026-11-20 — 命令关键输出从 15 行改为 5 行

### 变更 — 精简执行日志中的命令关键输出

- **`backend/app/core/executor_adapter.py`** — `_extract_key_output_lines` 默认 `max_lines` 由 15 调整为 5；执行日志中的「命令关键输出」最多展示 5 条命中的关键行，仍保留末尾的 `... (total N lines, showing 5 key lines)` 汇总提示

---

## [4.0.0] — 2026-11-20 — 执行日志页：历史记录可折叠、实时日志框可拖动调整

### 变更 — 调整「执行日志」页面布局

- **`frontend/src/pages/LogViewer.tsx`** — 实时执行日志移到页面上方；历史执行日志改为 `Collapse` 折叠面板并放在实时日志下方，默认折叠，标题显示记录数量
- **`frontend/src/pages/LogViewer.tsx`** — 实时日志显示框新增底部拖拽条，按住上下拖动调整高度（最小 160px，最大不超过窗口可视高度），双击拖拽条恢复默认 360px；调整后的高度写入 `localStorage`，刷新页面后保持

---

## [4.0.0] — 2026-11-20 — 去掉判定日志中的「规则引擎已弃用」文案

### 变更 — AI 判定日志与转人工原因精简

- **`backend/app/core/executor_adapter.py`** — 判定日志改为 `AI 判定中...` / `=== AI 判定 ===`；AI 未启用、调用失败、未返回结果、状态异常等转人工原因去掉「规则引擎已弃用」，只保留具体原因与「需人工确认」
- **`backend/app/ai/prompts/judge.py`** — 判定 Prompt 说明同步移除该表述，避免 AI 判定理由里复述

---

## [4.0.0] — 2026-11-19 — 修复重新判定后板端日志与 AI 证据行消失

### 修复 — 重新判定不再覆盖备注中的执行日志

- **`backend/app/core/remarks.py`** — `compose_remark` 在重建 AI 判定段时，若日志文件缺失（草稿恢复 / 历史导入的日志只存在备注中），回退使用兜底备注里的 `--- 执行日志 ---` 段，不再直接丢弃；`build_log_remark_from_case` 同样从备注日志段回退，保证写入结果 Excel / 下载时备注列仍有日志
- **`backend/app/api/routes.py`** — 重新判定返回的 `case_patch` 在 `log_file` 非空时一并带回，前端可继续按路径读取板端日志
- **`frontend/src/pages/Dashboard.tsx`** — 「实际结果」栏展示 BUG 列内容时补齐 `ai_evidence`（或备注中的 `- 证据` 行），修复重新判定后 `judgment` 覆盖备注、导致 AI 证据行不再显示的问题
- **`backend/tests/test_remarks.py`** — 新增无 `log_file` 时重新判定保留备注日志、剔除旧 AI 段保留日志、备注列回退日志与优先日志文件四条回归测试

---

## [4.0.0] — 2026-11-19 — 执行日志持久化与历史回看

### 新增 — 执行日志记录（不是板端原始日志）

- **`backend/app/core/execution_log.py`** — 新建执行日志落盘模块：每次执行写入 `logs/execution/<时间>_<run_id>.log`，并用同名 `.json` 保存 run_id、用例文件、测试人员、开始/结束时间与状态；提供列表、按 run_id 查找、读取、删除能力
- **`backend/app/websocket/session_ws_manager.py`** — `send_log` 在推送给浏览器的同时写入本次执行日志文件；新增 `start_execution_log` / `end_execution_log`，执行开始创建、结束收尾
- **`backend/app/api/routes.py`** — `_run_execution` 启动时记录、`finally` 中关闭执行日志；新增 `GET /logs/execution`（历史列表）与 `GET /logs/execution/content`（按 path / run_id 读取全文）
- **`frontend/src/pages/LogViewer.tsx`** — 「执行日志」页新增历史执行日志表格（开始时间、状态、用例文件、测试人员、大小），可查看全文并下载文本；原有实时执行日志保留
- **`frontend/src/api/axios.ts`** / **`frontend/src/types/index.ts`** — 新增 `listExecutionLogs`、`getExecutionLogContent` 与 `ExecutionLogRecord` 类型
- **`backend/tests/test_execution_log.py`** — 覆盖日志落盘、元数据、列表排序、按 run_id 查找、删除与孤儿元数据跳过

---

## [4.0.0] — 2026-11-19 — 手动高亮去掉按内容选择，只保留按行号选择

### 变更 — 手动选择高亮行统一按行号

- **`frontend/src/components/CaseLogModal.tsx`** — 移除「按行号 / 按内容」切换（`Segmented`）与按内容匹配逻辑；点击或拖拽只按 `[终端标签, 行号]` 标识选择日志行，选择模式下行号列常显；工具栏、图例文案统一为「按行号匹配」
- **`frontend/src/components/CaseLogModal.tsx`** — 旧记录只保存了内容快照、没有行号时，日志加载后把命中的行转换为行号标识再展示，之后新增 / 清除选择都按行号保存，不再保留按内容选择入口
- **`frontend/src/api/axios.ts`** / **`frontend/src/pages/Dashboard.tsx`** — `ManualEvidencePayload` 去掉 `mode`，保存手动高亮固定发送 `manual_evidence_mode: "line"`；保存提示与同步到草稿的高亮方式统一为按行号
- **`backend/app/core/test_case.py`** / **`backend/app/api/routes.py`** — 手动高亮默认方式改为 `line`；日志变更 / 新一轮执行重置 / 会话同步时同样使用 `line`，接口仍接受旧的 `content` 便于兼容历史数据

---

## [4.0.0] — 2026-11-19 — 修复部分执行时未选用例 BUG 列被清空

### 修复 — 结果保存只清理本次执行用例的旧判定

- **`backend/app/core/excel_handler.py`** — `save_results` 新增 `executed_case_keys` 参数：传入后只清理这些用例上一次的系统 `[AI判定]` 内容；未执行用例的 BUG 列保持原样，不再因为本次没有 AI 判定而被置空
- **`backend/app/api/routes.py`** — 执行结束保存结果时传入本次实际执行过的 `case_key`（按执行结果对齐），修复「只勾选一条用例执行」时其它未选用例 BUG 列被一并清空的问题
- **`backend/tests/test_execution_log_draft.py`** — 新增「只执行部分用例时未执行用例 BUG 列保留」回归测试

---

## [4.0.0] — 2026-11-19 — 修复草稿箱导出再导入后无法恢复到用例

### 修复 — 草稿导入后的用例匹配

- **`frontend/src/utils/executionDraft.ts`** — 导出文本在用例头后新增 `用例标识：Sheet:行号:用例ID`，导入时解析回 `case_key`；之前只导出 case_id，重新导入后跨表 / 重复用例 ID 的工作簿无法定位到正确行
- **`frontend/src/utils/executionDraft.ts`** — `findCaseForDraftItem` 对旧版导出（没有 `用例标识`）在 case_id 重复时依次用来源表 / 用例描述 / 执行状态区分；仍无法唯一确定时返回未匹配，避免恢复到错误的行
- **`frontend/src/pages/Dashboard.tsx`** / **`frontend/src/api/axios.ts`** — 恢复请求改为只发送前端已匹配的用例，并带上解析后的 `case_key` 与 `description`，保证前后端定位到同一行
- **`backend/app/api/routes.py`** — 恢复接口的 `RestoreCaseLogItem` 新增 `description`；case_id 重复时依次按来源表 / 描述 / 执行状态区分，无法唯一确定则计入 `missing`，不再默认写到第一条重复用例
- **`backend/tests/test_execution_log_draft.py`** — 新增重复 case_id 按描述恢复、以及描述也相同则跳过恢复两条测试

### 修复 — 导入后实际结果 / AI 判定丢失

- **`frontend/src/utils/executionDraft.ts`** — 导出文本新增 `实际结果：`、`AI判定：`、`AI证据：`、`手动证据：`、`手动高亮：`、`高亮方式：`；多行文本用 JSON 字符串单行保存，避免破坏终端分段
- **`frontend/src/utils/executionDraft.ts`** — `parseDraftPlainText` 解析上述字段并写回草稿用例：实际结果与 AI 判定进入恢复补丁的 `actual_result` / `judgment`，同时还原 AI / 手动证据与高亮方式；「实际结果」栏不再因导入丢失 AI 判定内容
- 旧版已导出的 txt 没有这些字段，无法补回实际结果 / AI 判定；需要用新版重新导出（原草稿仍在浏览器草稿箱时可直接重新导出）

---

## [4.0.0] — 2026-11-19 — 下载结果支持只覆盖选中的用例

### 新增 — 按勾选用例导出结果

- **`frontend/src/pages/Dashboard.tsx`** — 「下载结果」弹窗新增「只覆盖选中的用例（当前勾选 N 条）」选项：勾选后忽略用例表选择，只提交当前列表勾选的用例；未勾选用例时该选项与「下载」按钮均不可用，并提示先勾选用例
- **`frontend/src/pages/Dashboard.tsx`** — 选中模式下的下载文件名追加 `_选中N条用例`，进度提示按选中用例数显示；「数据统计」页重新生成选项在该模式下禁用
- **`frontend/src/api/axios.ts`** — `downloadResults` 新增 `caseKeys` 参数，非空时以 `case_keys` 传给后端
- **`backend/app/api/routes.py`** — `download_results` 新增 `case_keys` 查询参数（优先于 `sheets`）：按 `case_key` 在结果工作簿中定位用例，缺失的 key 返回 400；只对选中用例执行会话编辑写回、BUG 列证据行清理、备注图片清理与日志 / 截图嵌入，其它用例行与工作表保留原内容；选中模式下不登记 BugList、不重新生成「数据统计」页
- **`backend/app/core/excel_handler.py`** — `clear_result_images` / `strip_evidence_from_judgment` / `embed_log_images` / `embed_case_images` 新增 `case_keys` 过滤参数，处理范围可精确到单条用例

### 修复 — 选中用例的测试人员 / 测试日期

- **`backend/app/api/routes.py`** — 下载副本的「测试人员」不再要求必须有执行日志：只要用例已执行（有日志或状态非 NT）就写入工作区配置的测试人员，未配置时回退到会话里记录的测试人员；修复了选中用例已判定但旧结果文件没有日志文本时测试人一栏不更新的问题
- **`backend/app/api/routes.py`** — 「测试日期」统一精确到天：`_date_only_text` 兼容 `2026-11-19 09:30:00` / `2026/11/17 08:00` / `2026年11月19日` 等写法；已执行用例按「会话执行日期 → 已有日期 → 当天」补全，未执行用例的已有日期也规整为日期，不再带时间
- **`backend/tests/test_execution_log_draft.py`** — 新增「已判定但无日志仍更新测试人员」「未执行用例已有斜杠日期规整到天」两条回归测试

---

## [4.0.0] — 2026-11-19 — 日志草稿箱支持导入导出的日志 txt

### 新增 — 从导出的日志文本恢复草稿

- **`frontend/src/utils/executionDraft.ts`** — 新增 `parseDraftPlainText`，把草稿箱导出的 txt 反向解析为 `ExecutionDraft`：头部还原草稿名 / 工作簿 / 保存时间，用例按 `===== 用例ID [状态] =====` 分段，日志按 `----- 终端 -----` 还原终端分段，末尾运行日志还原为 `LogEntry`；用例按 `case_id` 匹配，实际结果 / AI 判定等导出文本中没有的字段按空值处理
- **`frontend/src/utils/executionDraft.ts`** — 解析失败（没有可识别的用例日志）时返回 `null`；运行日志时间戳解析失败时用草稿保存时间兜底
- **`frontend/src/components/ExecutionDraftBox.tsx`** — 草稿箱顶部新增「导入日志」按钮（`Upload`，支持 `.txt` / `.log` / `.text`）：读取文件并保存为新草稿，刷新列表并提示导入的草稿名与用例数；提示文案补充「可以导入之前导出的日志 txt」

---

## [4.0.0] — 2026-11-19 — 执行日志草稿箱迁移到 IndexedDB

### 变更 — 日志草稿的浏览器存储

- **`frontend/src/utils/executionDraft.ts`** — 草稿改存 IndexedDB（数据库 `automatedTest.executionLogDrafts`、对象仓库 `drafts`，按草稿 `id` 单条读写）；日志全文很容易超过 localStorage 的 5MB 配额，迁移后不再受此限制
- **`frontend/src/utils/executionDraft.ts`** — 启动时异步把 IndexedDB 全量草稿预热到内存缓存，`getAllExecutionDrafts()` 仍保持同步读取；缓存就绪后派发 `execution-drafts-changed` 事件，Dashboard 徽标与草稿箱列表自动刷新
- **`frontend/src/utils/executionDraft.ts`** — 首次加载自动迁移旧版 localStorage 草稿：仅导入 IndexedDB 中不存在的草稿，成功后删除旧 key；浏览器不支持 IndexedDB 时降级回 localStorage
- **`frontend/src/utils/executionDraft.ts`** — `saveExecutionDraft` / `deleteExecutionDraft` / `renameExecutionDraft` / `syncCaseEditToDrafts` / `autoSaveCurrentExecution` 改为异步写入，并保持自动草稿最多保留 10 条；单条写入失败不会改动内存缓存
- **`frontend/src/components/ExecutionDraftBox.tsx`** / **`frontend/src/pages/Dashboard.tsx`** / **`frontend/src/hooks/useWebSocket.ts`** — 同步更新调用方为 `await` / `void ... .then(...)`，保存失败的提示改为「浏览器存储不可用或空间不足」

---

## [4.0.0] — 2026-11-19 — 备注列图片留白 / 间距改为工作区配置

### 变更 — 备注列图片排版的配置化

- **`backend/app/core/test_case.py`** — `WorkspaceConfig` 新增 `remark_image_padding`（备注图片四周留白，默认 12px）与 `remark_image_gap`（同一单元格内多张图片的间距，默认 16px）
- **`backend/app/core/excel_handler.py`** — `embed_log_images` / `embed_case_images` 新增 `pad` / `gap` 参数，缺省取类常量 `REMARK_IMAGE_PAD` / `REMARK_IMAGE_GAP`；列宽、行高、图片锚点全部改用传入值，设为 0 时图片贴着单元格排列
- **`backend/app/api/routes.py`** — 下载结果时按工作区配置传入 `pad` / `gap`（留白 0~60、间距 0~100）；`_workspace_int` 修正为「0 是有效值」，只有缺失 / 空值才回退默认，配置为 0 不会被默认值覆盖
- **`frontend/src/pages/WorkspaceConfigPage.tsx`** / **`frontend/src/types/index.ts`** — 工作区配置页「日志备注配置」新增「备注图片留白 (px)」「备注多图间距 (px)」两个输入项
- **`backend/tests/test_embed_case_images.py`** — 新增按配置排列日志图片 / 截图、以及 `pad = gap = 0` 场景的单测

---

## [4.0.0] — 2026-11-19 — 备注列图片留白与图片间距加大

### 变更 — 下载结果中「备注」列图片的排版

- **`backend/app/core/excel_handler.py`** — 新增类常量 `REMARK_IMAGE_PAD = 12` / `REMARK_IMAGE_GAP = 16`（像素），统一日志图片与用例截图的排版：图片距单元格上、左各 12px，列宽按「图片宽 + 左右各 12px」计算、行高按「顶部留白 + 各图高度 + 图间距 + 底部 12px」计算，右侧与下方留白与左侧、上方一致；同一单元格内多张日志图片 / 截图之间由 4~6px 增至 16px
- **`backend/app/core/excel_handler.py`** — `embed_log_images` 返回的底部偏移改为含顶部留白的图片实际底边，截图在此基础上再加一个图间距排列，日志图片与截图不再贴在一起；`embed_case_images` 仅在图片宽于现有列宽时加宽备注列，图片全部读取失败时不再改动行高与列宽
- **`backend/tests/test_embed_case_images.py`** — 新增留白与间距单测：左侧留白、顶部留白、截图间距、底部行高与列宽

---

## [4.0.0] — 2026-11-19 — 下载结果报告时补全测试日期

### 新增 — 下载结果的测试日期

- **`backend/app/api/routes.py`** — `_apply_session_case_edits` 新增「测试日期」写回：已执行用例（有执行日志或状态非 NT）在下载副本中补全日期，优先用会话里的执行日期；会话没有记录（如草稿恢复、重新上传工作簿）时用当天日期，工作簿已有的带时间日期统一规整为 `YYYY-MM-DD`，精确到天
- **`backend/app/core/excel_handler.py`** — 新增 `update_test_date`，按列映射写入「测试日期」栏；`update_case_status` 同步更新内存用例的 `actual_result`，保证状态写回后内存与单元格一致
- **`backend/tests/test_execution_log_draft.py`** — 新增测试日期补全（会话日期 / 当天日期兜底 / 已有时间戳规整 / 未执行不填）四条单测

---

## [4.0.0] — 2026-11-19 — BugList 改为下载报告时生成，测试人员取工作区配置

### 变更 — BugList 登记时机与测试人员来源

- **`backend/app/api/routes.py`** — 执行结束不再把失败用例登记到 BugList统计 页，执行阶段只回写用例结果；改为在 `/download/results` 生成下载副本时，由会话用例（含 AI 生成的 Bug 描述 / Severity）登记到下载副本的 BugList 页，原结果文件保持不变；登记成功后同步刷新会话 BugList，供前端页签展示
- **`backend/app/api/routes.py`** — 新增 `_sync_bug_list_for_download`：按会话中的失败用例合并 BugList 条目，Tester 取工作区配置的 `tester_name`，Version 取工作区配置的 `test_version`（未配置时回退用例字段）；BugList 生成失败不影响结果文件下载
- **`backend/app/core/bug_list.py`** — `sync_failed_cases_to_bug_list` / `build_bug_entry` 的 Tester 列改为工作区配置优先：传入的 `tester` 非空时覆盖用例自带测试人员，已存在的 Bug 条目也会刷新为该值；未配置时才回退用例的 `tester`
- **`frontend/src/pages/Dashboard.tsx`** — 下载结果成功后重新拉取 `/buglist`，BugList 页签立即展示本次下载登记的数据
- **`frontend/src/api/axios.ts`** / **`frontend/src/hooks/useWebSocket.ts`** — 更新注释：BugList 在下载结果报告时登记
- **`backend/tests/test_buglist_parser.py`** — 新增工作区测试人员优先级与下载时登记 BugList 的单测

---

## [4.0.0] — 2026-11-18 — 测试用例界面支持按状态过滤

### 新增 — 状态筛选下拉框

- **`frontend/src/pages/Dashboard.tsx`** — 「测试用例」卡片右上角新增多选「按状态筛选」下拉框与「筛选」按钮：选择状态后不立即刷新表格，点击「筛选」才按当时状态生成行快照并应用；之后用例状态变化（例如开始执行后 Fail 被重置为 NT）不会把行移出当前结果，只有再次点击「筛选」才按最新状态重新计算；已生效筛选时按钮仍可点击用于刷新快照，选项按当前表页（及测试类型筛选结果）动态列出状态与数量，可与测试类型筛选叠加使用；应用后回到第一页，切换页签 / 重新上传时清空状态筛选
- **`frontend/src/pages/Dashboard.tsx`** — 「按状态选择」快捷操作的统计范围保持不变（按测试类型筛选后的全部用例统计），不会因为已启用状态筛选而无法选中其它状态

---

## [4.0.0] — 2026-11-18 — 下载结果时显示逐用例导出进度

### 新增 — 下载弹窗进度条

- **`frontend/src/pages/Dashboard.tsx`** — 下载结果时在弹窗内显示进度条：展示当前阶段（准备 / 渲染日志图片 / 嵌入用例截图 / 生成统计页 / 保存）、已处理用例数与总用例数、当前正在处理的用例编号；点击「下载」时生成一次性 `progress_token`，只接收本次下载的进度消息
- **`frontend/src/api/axios.ts`** — `downloadResults` 新增 `progressToken` 参数，随 `progress_token` 查询参数下发
- **`frontend/src/hooks/useWebSocket.ts`** / **`frontend/src/stores/useStore.ts`** / **`frontend/src/types/index.ts`** — 新增 `download_progress` WebSocket 消息与 `downloadProgress` 状态
- **`backend/app/api/routes.py`** — `/download/results` 新增 `progress_token` 参数；工作簿准备、日志图片 / 用例截图嵌入移到线程池执行，避免阻塞事件循环导致进度消息延迟，并通过 `download_progress` 推送准备、逐用例处理、生成统计页、保存、完成等阶段；导出失败回退原文件的行为保持不变
- **`backend/app/websocket/session_ws_manager.py`** — 新增 `send_download_progress`
- **`backend/app/core/excel_handler.py`** — `embed_log_images` / `embed_case_images` 新增 `progress_callback`，按「当前序号 / 用例总数 / 用例编号」逐用例回调

---

## [4.0.0] — 2026-11-18 — 日志图片不再把 ERROR 行标红

### 变更 — 仅保留成功行绿色标注

- **`backend/app/core/log_image.py`** — 下载结果时渲染的日志图片不再按 `ERROR` / `ERR` / `FATAL` / `PANIC` / `FAIL` / `ASSERT` 及中文「失败」把日志行标红，避免被测程序正常的 ERROR 输出被误认为失败；AI 证据高亮与 `SUCCESS` 行的绿色标注保持不变

---

## [4.0.0] — 2026-11-18 — AI 证据高亮不再把证据行的一小段日志当成证据

### 修复 — 公共前缀误高亮

- **`frontend/src/components/CaseLogModal.tsx`** / **`backend/app/core/log_image.py`** — AI 证据匹配从「双向包含」收紧为「日志行包含证据」：此前证据行是 `nvsipl_camera: ERROR: LOCAL SER ERROR: ...` 时，仅含公共前缀 `nvsipl_camera: ERROR:` 的其它日志行也会被当成证据高亮；现在只有实际日志行包含完整证据时才高亮（带时间戳等前缀的日志行仍可命中），弹窗与下载的日志图片行为一致

---

## [4.0.0] — 2026-11-18 — 下载结果可只更新指定用例表

### 新增 — 保留原工作簿，仅更新选中的用例表

- **`frontend/src/pages/Dashboard.tsx`** — 点击「下载结果」改为打开弹窗：勾选要更新结果的用例表（默认全选，可全选 / 清空 / 仅当前页签），并选择是否重新生成「数据统计」页；只勾选部分用例表时文件名带表名，下载文件仍保留原工作簿的全部工作表
- **`frontend/src/api/axios.ts`** — `downloadResults` 新增 `sheets` 参数，数组以重复 query key 下发（`sheets=故障测试&sheets=功能测试`）
- **`backend/app/api/routes.py`** — `/download/results` 新增 `sheets` 查询参数：校验表名属于当前工作簿的用例表；只对这些表应用会话编辑、BUG 证据清理、日志图片与用例截图，其它工作表及「数据统计」页保持原样；非法表名返回 400 并列出可选用例表
- **`backend/app/core/excel_handler.py`** — `clear_result_images` / `embed_log_images` / `embed_case_images` / `strip_evidence_from_judgment` 新增 `sheet_names` 范围参数，支持按用例表限定修改范围

---

## [4.0.0] — 2026-11-18 — 上传用例不再自动全选

### 变更 — 用例默认不勾选

- **`backend/app/core/excel_handler.py`** — 移除「功能测试 Sheet 默认全部选中」逻辑，新上传（含修改后重新上传）的所有用例 `selected` 统一默认为 `False`，由用户在表格中手动勾选后再执行

---

## [4.0.0] — 2026-11-17 — 手动高亮支持「按行号 / 按内容」两种匹配方式

### 变更 — 重复行不再误高亮

- **`frontend/src/components/CaseLogModal.tsx`** — 新增「按行号 / 按内容」切换（`Segmented`）：按行号用 `[终端标签, 行号]` 标识精确选中某一行，内容相同的其它行不会被一起高亮，选择模式下行号列可见；按内容沿用整行文本匹配；按行号保存时自动解析选中行的内容快照供下载日志图片使用；切换方式会放弃未保存的选择
- **`frontend/src/index.css`** — 新增 `.case-log-line-no` 行号列样式
- **`backend/app/api/routes.py`** — `CaseUpdateRequest` 新增 `manual_evidence_lines` / `manual_evidence_mode`；按行号标识去重保存（上限 2000），mode 仅接受 `line` / `content`；编辑日志内容时清空手动高亮（行号已失效）并重置为 `content`；`restore-logs`、新一轮执行重置、结果同步均带上两个新字段
- **`backend/app/core/test_case.py`** — `TestCase` 新增 `manual_evidence_lines` / `manual_evidence_mode` 并加入 `to_dict`
- **`frontend/src/api/axios.ts`** — `updateCaseManualEvidence` 改为提交 `ManualEvidencePayload`（mode / lines / contents）
- **`frontend/src/types/index.ts` / `frontend/src/utils/executionDraft.ts`** — 类型与草稿记录、恢复补丁、编辑同步补齐两个新字段
- **`frontend/src/pages/Dashboard.tsx`** — 手动高亮保存改用 payload，同步用例、弹窗与草稿；编辑日志后同步清空的手动高亮

---

## [4.0.0] — 2026-11-17 — 日志弹窗可手动选择高亮行（覆盖 AI 证据）

### 新增 — 手动校正日志高亮

- **`frontend/src/components/CaseLogModal.tsx`** — 新增「手动选择高亮行」模式：点击日志行切换高亮，按整行精确匹配（同一行在多个终端出现一起高亮）；手动选择非空时覆盖 AI 证据，工具栏显示已选行数、「未保存」状态、「保存高亮」与「清除手动高亮」；关闭弹窗或进入「编辑实际结果与日志」前自动保存未保存的选择
- **`frontend/src/index.css`** — 新增 `.case-log-select-line`：可点击行的手型光标与虚线描边
- **`backend/app/api/routes.py`** — `CaseUpdateRequest` 新增 `manual_evidence`（按日志图片规则归一化空白、去重，上限 1000 行，空数组表示恢复 AI 证据）；`POST /cases/restore-logs` 支持写入 `manual_evidence`；新一轮执行重置选中用例时清空；下载结果嵌入日志图片时手动高亮优先于 `ai_evidence`
- **`backend/app/core/test_case.py`** — `TestCase` 新增 `manual_evidence` 字段并加入 `to_dict`
- **`frontend/src/api/axios.ts` / `frontend/src/types/index.ts`** — 新增 `updateCaseManualEvidence` 接口与 `manual_evidence` 类型
- **`frontend/src/utils/executionDraft.ts`** — 草稿用例记录与恢复补丁带上 `manual_evidence`，编辑同步时一并写回
- **`frontend/src/pages/Dashboard.tsx`** — 日志弹窗传入当前手动高亮行并接入保存回调；保存成功后同步会话用例、弹窗与当前工作簿草稿

---

## [4.0.0] — 2026-11-17 — 可在执行测试页直接编辑实际结果与执行日志

### 新增 — 「BUG」列文本与日志均可手动修正

- **`frontend/src/components/CaseResultLogEditModal.tsx`（新增）** — 实际结果 + 执行日志双文本框编辑弹窗，说明保存后写回的位置
- **`frontend/src/pages/Dashboard.tsx`** — 「实际结果」单元格新增编辑按钮（执行中禁用）；日志弹窗（`CaseLogModal`）底部新增「编辑实际结果与日志」入口；抽出 `getCaseResultText` 统一单元格展示文本（BUG 列 → 备注 AI 区块 → 原备注）
- **`frontend/src/components/CaseLogModal.tsx`** — 新增可选 `onEdit`，提供时显示编辑入口
- **`frontend/src/api/axios.ts`** — 新增 `updateCaseResultLog`：提交 `result_text` 与（仅在修改时提交的）`log_text`
- **`backend/app/api/routes.py`** — `CaseUpdateRequest` 新增 `result_text` / `log_text`；`result_text` 写回 `judgment` 并按其中的「- 证据」行刷新 `ai_evidence`；`log_text` 经新增的 `_write_case_log_files` 写回聚合日志、按终端日志文件与 `terminals.json` 清单（无终端分段时删除旧终端文件），同时重建备注中的日志段
- **`frontend/src/utils/executionDraft.ts`** — 新增 `syncCaseEditToDrafts`：保存成功后把判定、证据与日志同步到当前工作簿最近的草稿，恢复草稿时不再拿到编辑前的内容
- **`frontend/src/pages/BoardLogPage.tsx`** — 当前用例信息卡移到日志区域下方，先看日志再看用例信息

---

## [4.0.0] — 2026-11-17 — 结束执行立即强制停止，不再等当前用例跑完

### 变更 — 停止按钮直接取消后台执行任务

- **`backend/app/core/session_store.py`** — `SessionState` 新增 `execution_task`，保存后台执行任务句柄
- **`backend/app/api/routes.py`** — `start_execution` 保存任务句柄；`_run_execution` 新增 `asyncio.CancelledError` 分支：标记 stopped、保存已执行部分的历史记录、广播 `execution_stopped`，`finally` 统一复位 `is_running` / `_stop_requested` / `executor` / `execution_task`；SSH 连接期间收到停止指令时不再启动任何用例，直接收尾
- **`backend/app/main.py`** — `stop_execution` 消息置 `_stop_requested`、调用 `executor.stop()` 并 `task.cancel()`，不再等待当前步骤 / 当前用例自然结束；无执行器（如 SSH 连接中）或没有任务时分别提示
- **`backend/app/core/executor_adapter.py`** — `stop()` 额外关闭持久化终端池（新增 `_terminal_pool` 引用，调用 `close_now()`），正在等待输出的 `read_until` 立即退出；用例结束清理终端时同步置空引用
- **`frontend/src/pages/Dashboard.tsx`** — 移除统计卡片中的「阻塞」项

---

## [4.0.0] — 2026-11-17 — 执行页新增底部固定操作条

### 新增 — 已选数量与开始/结束执行常驻可见

- **`frontend/src/index.css`** — 新增 `.execution-action-bar`：`position: sticky` 固定在内容区底部（`page-content` 是滚动容器），半透明白底 + 背景模糊，细边框与上方投影，不再随列表滚出视野
- **`frontend/src/pages/Dashboard.tsx`** — 页面底部新增操作条：左侧显示全局已选用例数与「执行中」标记，右侧为「开始执行」「结束执行」「取消选择全部」按钮，按执行状态与已选数量禁用
- **`frontend/src/pages/Dashboard.tsx`** — 新增 `handleDeselectAllCases`：取消所有表页的已选用例（执行时下发的是跨 Sheet 的全局选择），与后端同步失败时回滚

---

## [4.0.0] — 2026-11-17 — 修复「重新生成统计页内容」不生效

### 修复 — 统计页标签带英文副标题时匹配失败

- **`backend/app/core/excel_handler.py`** — `_normalize_statistics_label` 只取标签首行，去掉换行后的英文副标题（如 `测试基本信息\nTest Basic Information`）；`fill_statistics_summary` 改为前缀匹配（`label.startswith(key)`），兼容 `测试总结（必填）` 等变体
- **`backend/tests/test_statistics_summary.py`** — 新增双语多行标签用例：Sheet 名为 `数据统计Data Statistics`，B10~B12 为「中文\n英文」，断言 AI 文案仍写入 C10~C12

此前真实模板的栏目标签为两行（中文名 + 英文名），旧逻辑将整段文本（含换行）与「测试基本信息」全等比较，匹配不到时静默跳过，于是 AI 虽被调用并返回内容，却一个字也没写进统计页。

---

## [4.0.0] — 2026-11-17 — 下载结果改为可选「是否重新生成统计页内容」

### 变更 — 备注列固定包含执行日志

- **`frontend/src/pages/Dashboard.tsx`** — 「下载结果」下拉菜单移除「备注含/不含执行日志」，改为「重新生成统计页内容」/「保留现有统计页内容」；备注列始终附带日志，导出文件名固定为 `test_results.xlsx`，提示文案按选项区分
- **`frontend/src/api/axios.ts`** — `downloadResults(regenerateStats = true)` 改为传 `regenerate_stats`，不再传 `include_log`
- **`backend/app/api/routes.py`** — `GET /download/results` 参数由 `include_log` 改为 `regenerate_stats`：备注列始终按工作区 `log_remark_mode` 输出日志图片/文字；`regenerate_stats=True` 时才调用 AI 填写「数据统计」页，否则保留工作簿已有内容直接导出；下载副本生成失败时统一回退原始结果文件
- **`backend/app/ai/service.py`** — `generate_test_statistics` 新增 `force_refresh`：重新生成时跳过结果缓存，确保拿到新内容
- **`backend/tests/test_statistics_summary.py`** — 更新下载用例签名，并新增「未勾选重新生成时不调用 AI、保留原有统计页」用例

---

## [4.0.0] — 2026-11-17 — 结果 Excel 的日志图片不再压到备注列边框

### 修复 — 图片略微超出单元格

- **`backend/app/core/excel_handler.py`** — `embed_log_images` / `embed_case_images` 图片左侧偏移由 2px 调到 6px；备注列宽度由 `图片宽度 / 7` 改为 `图片宽度 / 7 + 2`（约多 14px），图片左右各留出 6~8px 空白，不再压到列边框
- **`backend/app/core/excel_handler.py`** — 行高改按实际堆叠偏移计算（顶部偏移 + 各图高度 + 图间距 + 底部余量），多终端日志上下堆叠时也不会压住下一行

---

## [4.0.0] — 2026-11-16 — 全选用例不再卡顿

### 修复 — 200 条用例全选时的性能问题

- **`frontend/src/stores/useStore.ts`** — 新增 `updateCasesSelected(caseKeys, selected)`：一次 `set` 合并更新所有选中状态、只持久化一次。此前逐条调用 `updateCaseSelected`，每条都会遍历数组、通知订阅者并把全部用例 `JSON.stringify` 写入 `localStorage`，200 条全选即产生 200 次全量序列化
- **`frontend/src/pages/Dashboard.tsx`** — 表头「全选」、按页选中、按状态快捷选中及其失败回滚改用批量接口，逻辑不变，交互立即响应

---

## [4.0.0] — 2026-11-16 — 滚动条收进内容区，顶栏与侧栏固定不滚动

### 改进 — 页面整体不再滚动，左侧菜单不跟随内容移动

- **`frontend/src/components/Layout.tsx`** — 外层 `AntLayout` 改为 `className="app-shell"`（原 `minHeight: 100vh`），内层改为 `className="app-body"`
- **`frontend/src/index.css`** — `.app-shell` 固定 `height: 100vh` + `overflow: hidden`；`.app-body` 设 `min-height: 0` + 隐藏溢出；`.page-content` 移除 `min-height: calc(100vh - 44px)`，改为 `overflow: auto` 让滚动条出现在内容区内部；侧栏 `.ant-layout-sider-children` 改为纵向 flex，菜单 `flex: 1` + `overflow-y: auto`，菜单过长时只在侧栏内部滚动
- **`frontend/src/index.css`** — 新增 `@media print` 规则，打印报告时解除外壳固定高度与内部滚动，避免内容被截断

---

## [4.0.0] — 2026-11-16 — 下载结果时放宽 AI 生成「数据统计」页的超时

### 改进 — 统计页文案生成不再被过早打断

- **`backend/app/api/routes.py`** — `GET /download/results` 中 AI 填写「数据统计」页的 `asyncio.wait_for` 超时由 60s 提高到 120s，给模型汇总多个 Sheet 执行数据留足时间；失败仍只影响三栏文案，不影响文件下载
- **`frontend/src/api/axios.ts`** — `downloadResults` 单独设置 `timeout: 180000`：默认全局 30s 会先于后端（AI 最长 120s + 嵌图）中断，导致浏览器侧拿到超时错误

---

## [4.0.0] — 2026-11-16 — 用例表格长文本限高，超出后单元格内滚动

### 改进 — 行高不再被超长文本撑高

- **`frontend/src/index.css`** — 新增 `.case-cell-scroll`：单元格内容 `max-height: 120px`，超出后纵向滚动（细滚动条），横向不滚动
- **`frontend/src/pages/Dashboard.tsx`** — 「测试用例」表格的「用例描述」「前置条件」「测试步骤」「预期结果」「实际结果」列改用限高滚动容器，编辑 / 查看日志等操作按钮仍固定在单元格顶部
- **`frontend/src/components/casegen/CasePreviewStep.tsx`** — 用例预览表格的「前置条件」「测试步骤」「预期结果」同样限高滚动，避免长用例把整行撑高

---

## [4.0.0] — 2026-11-16 — 交互输入步骤可指定「等待输出 / 超时」

### 新增 — `输入 gc 0，等待输出：Frame rate，超时20秒`

- **`backend/app/core/command_parser.py`** — `CommandStep` 新增 `expect_pattern` / `expect_is_regex` / `expect_timeout`；新增 `extract_nvsipl_expect`，识别交互输入步骤里的「等待输出：xxx」（也可写 `等待输出:/正则/`）与可选的「超时N秒 / 500ms / 2s / 分钟」，`/.../` 包裹按正则使用、其余按普通文本；未写超时则沿用内置默认值
- **`backend/app/core/executor_adapter.py`** — 执行交互输入时，步骤内配置覆盖 `_NVSIPL_INPUT_EXPECT` 的默认特征与超时（作用于该步骤最后一个交互子命令，表示整步完成条件），并向日志输出实际等待条件；命令预览备注同步展示「等待输出 + 超时」
- **`frontend/src/components/TestStepRulesModal.tsx`** — 步骤规则说明补充「等待输出 / 超时」写法与正则用法
- **`backend/tests/test_nvsipl_expect.py`（新增）** — 覆盖带超时、不带超时、正则、毫秒与英文单位、无配置沿用默认、多子命令等场景

---

## [4.0.0] — 2026-11-16 — 执行测试不再调用步骤解析，AI 解析仅按手动触发

### 变更 — 解析时机与触发方式

- **`backend/app/core/executor_adapter.py`** — 执行测试只使用规则解析结果，删除执行过程中「未识别步骤 → AI 实时兜底解析」的逻辑（含按需写回 `_ai_parsed_steps`）；AI 步骤解析仅用于命令预览，由用户在步骤表格中手动触发
- **`backend/app/api/routes.py`** — 上传后的异步预解析任务保存为 `session.ai_parse_task`：同一会话重新上传时取消上一次未完成的任务，`start_execution` 启动执行时也取消，避免结果串扰与执行期间继续调用；`_async_ai_parse_steps` 在发起 AI 前及每条解析前检查 `session.is_running`，已取消时广播「步骤解析已中断（执行已启动）」并礼貌退出
- **`backend/app/api/routes.py`** — `POST /ai/parse-steps`、`POST /ai/parse-steps-batch` 在执行中直接返回 400「测试执行中，不进行步骤解析」
- **`backend/app/ai/service.py`** — `AIService.parse_steps` 新增 `force_refresh` 参数，为 `True` 时跳过结果缓存，保证手动解析拿到模型真实结果
- **`backend/app/api/routes.py`** — `ParseStepsRequest` 新增 `force_ai`：为 `True` 时跳过规则解析与缓存，强制调用大模型（「AI 解析」按钮语义）；规则能解出可执行步骤时仍直接返回、不调 AI
- **`frontend/src/api/axios.ts`** — `aiParseSteps` 增加 `force_ai` 字段
- **`frontend/src/pages/Dashboard.tsx`** — 「AI 解析」按钮改为 `force_ai: true`，执行中禁用；失败时优先展示后端返回的 `detail`（例如「测试执行中，不进行步骤解析」），AI 步骤解析相关文案统一为「步骤解析」

---

## [4.0.0] — 2026-11-16 — 步骤解析：支持 nvsipl 数字参数行输入

### 修复 — `输入 8000 256` 等二次输入未被解析

- **`backend/app/core/command_parser.py`** — `parse_nvsipl_interactive_inputs` 新增数字/十六进制参数行模式：`输入 8000 256`、`输入8000 256`、`输入 0x8000 256` 均解析为 `nvsipl_input`；该模式结果与引号子命令、`输入 xxx` 子命令结果合并，`输入sh0 … 输入8000 256` 会解析为 `sh0;8000 256`，不再只保留 `sh0` 而丢弃后续参数行；`Please enter <address_hex> <length_dec>, e.g. 8000 256` 这类无「输入」前缀的示例文本，以及 `输入命令：echo …` 不会误判
- **`backend/tests/test_terminal_parse.py`** — 新增数字参数行、同一步骤子命令 + 参数行合并、示例文本 / 命令前缀不误判等用例

---

## [4.0.0] — 2026-11-16 — 修复：草稿恢复后重新执行仍显示旧 AI 判定

### 修复 — 新一轮执行未清空「BUG」列

- **`backend/app/api/routes.py`** — 启动执行时把选中用例的 `judgment`（「BUG」列 AI 判定）、`bug_description` / `bug_severity` 一并清空，并抽出 `_reset_selected_case_results`；不清 `judgment` 时 `build_judgment_from_case` 会回退到草稿恢复的旧值，本轮没有 AI 判定时实际结果仍显示上一次的 `[AI判定] Pass (置信度=…)`
- **`backend/app/api/routes.py`** — SSH 参数校验提前到清空结果之前：启动失败（如未配置 SSH）时保留草稿恢复的执行记录，便于修正配置后再次执行
- **`frontend/src/stores/useStore.ts`** — `resetSelectedCases` 同步清空 `judgment`、`ai_judged` / `ai_status` / `ai_confidence` / `ai_reason` / `ai_evidence` 与 `bug_description` / `bug_severity`，避免前端本地缓存继续展示草稿里的旧结论
- **`frontend/src/types/index.ts`** — `TestCase` 补齐后端返回的 AI 判定与 Bug 描述字段
- **`backend/tests/test_execution_log_draft.py`** — 新增草稿恢复后启动执行清空旧结果、未选用例不受影响、SSH 校验失败保留恢复结果三类用例

---

## [4.0.0] — 2026-11-16 — 步骤解析：终端字样在任意位置均可识别

### 变更 — 终端识别更宽松

- **`backend/app/core/command_parser.py`** — 终端标签不再要求写在步骤开头、也不再要求带冒号：步骤中任意位置出现「终端A」「终端B」「终端2」等字样即归属该终端；支持 `[终端B]`、`（终端B）` 及命令末尾的标注（`./tool --flag（终端B）`）；同一步骤出现多个终端字样时按出现位置切分，各管其后的命令；「另一个终端」「辅终端」等旧写法仍兼容；标签只取单个字母/数字/中文数字，避免把「终端上」「终端中」等普通词误判成终端。新增 `find_terminal_mentions` / `_split_segments_by_terminal`，等待与交互输入步骤同样带上标注的终端；提取正文时去掉终端标注及「执行」「运行」等引导语
- **`backend/app/ai/prompts/step_parse.py`** — 步骤解析 prompt 同步放宽：不要求终端字样位于开头或带冒号，一个步骤内多个终端字样时命令分别归属各自终端
- **`backend/tests/test_terminal_parse.py`** — 新增任意位置识别、无冒号、命令后标注、单步骤多终端、等待/交互输入带终端、普通词不误判等用例

---

## [4.0.0] — 2026-11-16 — 日志草稿箱 / 备注列统一按终端存储日志

### 变更 — 统一日志存储方式

- **`backend/app/core/terminal_log.py`（新增）** — 集中定义按终端日志的统一读写格式：`read_terminal_logs`（读取 `<基名>.terminals.json` / `<基名>.<终端>.term.log`）、`format_terminal_log`、`parse_terminal_log`、`load_terminal_log_text`；`log_image.py` 改为复用该模块，不再各写一份读取逻辑
- **`backend/app/api/routes.py`** — `GET /logs/terminals` 改用统一读取函数，并在没有终端级文件时从备注日志的 `===== 终端 =====` 分段解析；`POST /cases/restore-logs` 新增 `terminals` 字段，恢复时按终端分段写入备注（与板端日志系统同一文本格式）
- **`backend/app/core/remarks.py`** — 新增 `read_case_log`：聚合日志缺失时回退到按终端落盘的日志并拼成同一分段格式，备注列 / 历史记录 / 预览保持一致
- **`backend/app/core/excel_handler.py`** — 下载结果嵌日志图片时，若没有终端级文件则从备注的终端分段拆回各终端，仍按终端分别渲染
- **`frontend/src/utils/terminalLogFormat.ts`（新增）** — 统一的终端日志分段解析 / 拼接工具（`parseTerminalLog` / `formatTerminalLog` / `toTerminalSections`）
- **`frontend/src/utils/executionDraft.ts`** — 草稿用例日志改为 `terminals: [{ label, content }]`；收集日志时优先读取 `/logs/terminals` 的按终端日志，旧草稿自动从 `log_text` 迁移；恢复与导出均使用终端分段格式
- **`frontend/src/components/ExecutionDraftBox.tsx`** — 「查看」弹窗按终端标签页展示每个用例的日志，列表展示终端数量与总字符数
- **`frontend/src/components/CaseLogModal.tsx`** — 接口无终端级日志时，从备注 / 聚合日志的终端分段拆出标签页，仍按终端分别展示

### 修复 — 日志分隔线被误识别为终端分段

- **`backend/app/core/terminal_log.py` / `frontend/src/utils/terminalLogFormat.ts`** — 终端标题识别改为「恰好 5 个等号 + 非空标签 + 恰好 5 个等号」，标签内不允许再出现 `=`；`========================================` 等分隔线不再触发分段，系统分区标题（`完整执行日志` / `板端系统日志`）也不会被当作终端
- **`backend/tests/test_terminal_log.py`（新增）** — 覆盖分隔线、系统分区标题、拼接往返与终端清单读取

### 修复 — 日志中混入 `[?2004l` 等终端控制序列

- **`backend/app/core/terminal_log.py`** — 新增 `strip_ansi_sequences`，统一剔除 ANSI / OSC 控制序列、不可见控制字符，以及早期日志里残留的 `[?2004h` / `[?2004l`（bash 括号粘贴模式开关）；`format_terminal_log` / `parse_terminal_log` / `read_terminal_logs` 均先清理再处理
- **`backend/app/core/executor_adapter.py`** — 聚合日志 `_record`、按终端日志 `_write_case_log`、实时流 `_TerminalStreamFilter` 写入前统一清理控制序列，`ESC[?2004l` 不再出现在 `.log` / `.term.log` 中
- **`backend/app/core/remarks.py` / `backend/app/api/routes.py`** — 读取备注日志、`GET /logs/content` 返回前清理，历史日志也能正常显示
- **`frontend/src/utils/terminalLogFormat.ts`** — 新增 `stripTerminalControl`，终端日志解析 / 拼接 / 草稿迁移时清理控制序列；`CaseLogModal` 展示前同样清理
- **`backend/tests/test_terminal_log.py`** — 新增带 ESC 与只剩 `[?2004l` 两种形态的回归用例

---

## [4.0.0] — 2026-11-16 — 执行测试新增「多终端实时板端日志」

### 新增 — 多终端实时板端日志

- **`backend/app/core/terminal_session.py`** — `PersistentShell` / `TerminalPool` 新增 `on_output` 回调：读泵每收到一段 PTY 原始输出即回调执行器，用于实时推送与落盘
- **`backend/app/core/executor_adapter.py`** — 新增按终端的实时日志采集：PTY 输出按行清洗（去除 `__RCn__` 退出码标记、还原命令回显、统一换行）、攒批推送 WebSocket、按 `<用例日志基名>.<终端名>.term.log` 落盘，并写出 `<基名>.terminals.json` 终端清单；新增 `case_start` 推送（用例编号/描述/类型/优先级/步骤/预期结果/终端列表）；`live_terminal_snapshot()` 提供执行中的实时快照
- **`backend/app/websocket/session_ws_manager.py`** — 新增 `send_case_start` 与 `send_terminal_log` 消息
- **`backend/app/api/routes.py`** — 新增 `GET /logs/terminals/live`（当前任务实时快照）与 `GET /logs/terminals`（按 case_key / path / run_id 读取已保存的按终端日志，旧记录回退聚合日志）
- **`frontend/src/pages/BoardLogPage.tsx`（新增）** — 「板端实时日志」页：多终端并列（网格布局、每终端自动滚动/复制/下载）、当前用例信息与执行进度、实时/历史回看切换、WebSocket 断线或中途打开时用快照补齐
- **`frontend/src/stores/useStore.ts` / `frontend/src/hooks/useWebSocket.ts` / `frontend/src/types/index.ts`** — 新增板端终端状态与 `case_start` / `terminal_log` 消息处理（终端文本上限 20 万字符，超出保留尾部）
- **`backend/app/core/log_image.py` / `excel_handler.py`** — 下载测试结果时按终端渲染日志图片：新增 `read_terminal_logs` 读取 `<基名>.terminals.json`（兼容按命名扫描），每个终端单独渲染一张图片并在「备注」单元格内纵向堆叠、顶部标注终端名；终端较多时均分高度避免整格膨胀；无终端级日志的旧记录回退为原聚合日志图片
- **`frontend/src/components/CaseLogModal.tsx`** — 执行日志弹窗改为按终端分页展示（每个终端独立标签页、可单独复制/下载，AI 证据行高亮按终端分别生效）；无终端级日志的旧记录自动回退到原聚合日志
- **`frontend/src/pages/Dashboard.tsx` / `components/Layout.tsx` / `App.tsx`** — 工具栏新增「板端日志」入口（执行中显示状态点）、进度卡片新增「板端实时日志 →」链接、侧边菜单新增「板端实时日志」路由 `/logs/board`

### 修复 — 命令执行完但用例/执行状态一直不结束

- **`backend/app/websocket/session_ws_manager.py`** — 广播改为各连接并发发送 + 单条超时（`_SEND_TIMEOUT`，含等待发送锁）；慢/失联连接会被移除并关闭，终端实时流不再能阻塞 `case_complete` / `execution_finished`
- **`backend/app/main.py`** — WebSocket 断开时顺带清理该连接的发送锁
- **`frontend/src/hooks/useWebSocket.ts`** — 页面卸载不再无条件关闭共享连接（仍有订阅者时保持）；连接（重连）成功后调用 `getCurrentExecution()` 校准运行态，补齐断线期间错过的结束消息；发送指令以模块级共享连接为准，避免重连后用旧连接发送失败

---

## [4.0.0] — 2026-11-16 — 统一为多终端持久化 Shell 执行器

### 变更 — 执行引擎统一

- **`backend/app/core/terminal_session.py`（新增）** — 新增 `PersistentShell` / `TerminalPool`：一个终端标签对应一个长期存活的交互式 shell，后台泵任务持续收取输出，`run()` 用 `__RC<token>__=$?` 标记回收退出码，`launch()` / `wait_exit()` 支持阻塞型前台程序，`read_until()` 按特征输出/静默收敛，终端断开自动重建
- **`backend/app/core/executor_adapter.py`** — 删除 `_execute_with_persistent_shell` / `_execute_parallel_fault_test` / `_merge_nvsipl_interactive` / `_find_blocking_nvsipl_index` 及三模式分流，改为单一 `_execute_unified`：程序计数器驱动，`repeat` / `repeat_stream` 通过回跳实现，交互输入按 `_NVSIPL_INPUT_EXPECT` 表等待特征输出；日志按终端分组、AI 判定输入按时间序；用例结束时统一退出各终端的前台程序
- **`backend/app/core/executor_adapter.py`** — 移除已无引用的 `_filter_pty_output` / `_match_dl_elr_stages` / `_check_round_fps`；`preview_commands` 改为展示统一执行器模式与终端清单
- **`backend/app/core/command_parser.py`** — 新增「终端A：」「[终端B]」「A>」步骤前缀解析与 `normalize_terminal_label()`；`DEFAULT_TERMINAL` 由「主终端」改为「终端A」；旧写法「另一个终端」「辅终端」统一归一为终端B；带终端前缀的步骤正文整体视为命令
- **`backend/app/ai/prompts/step_parse.py` / `backend/app/ai/service.py`** — 步骤解析 prompt 的 `terminal` 字段改为开放标签（终端A/终端B/终端C…），AI 返回结果统一经 `normalize_terminal_label()` 归一
- **`frontend/src/types/index.ts` / `CommandPreviewModal.tsx`** — 预览结果新增 `terminals` 字段并展示终端标签
- **`backend/tests/test_terminal_parse.py`（新增）** — 覆盖终端前缀、开放标签、旧写法兼容与默认终端

---

## [4.0.0] — 2026-11-13 — 测试执行新增「执行日志草稿箱」

### 新增 — 执行日志草稿箱

- **`frontend/src/utils/executionDraft.ts`** — 新增日志草稿的本地持久化（localStorage）：保存每条用例的日志全文、执行状态、AI 判定与证据、运行日志，支持保存 / 恢复 / 重命名 / 删除 / 指纹去重与文本导出；执行结束或停止时可按开关自动保存；备注中没有日志时回退读取后端日志文件
- **`frontend/src/components/ExecutionDraftBox.tsx`** — 新增草稿箱内容：保存当前执行日志、自动保存开关、草稿列表（恢复 / 查看全文 / 导出 txt / 重命名 / 删除）
- **`frontend/src/pages/Dashboard.tsx`** — 「测试执行」工具栏新增「日志草稿箱」入口与数量徽标；恢复弹窗支持重新上传用例文件后写回日志（当前用例已匹配时也可直接恢复），恢复后同步到后端会话
- **`frontend/src/stores/useStore.ts`** — 新增上传文件名、批量写回用例补丁与追加运行日志等状态，支撑草稿恢复
- **`frontend/src/hooks/useWebSocket.ts`** — 执行结束 / 停止时自动保存日志草稿并提示
- **`backend/app/api/routes.py`** — 新增 `POST /cases/restore-logs`：按 case_key（或唯一 case_id）恢复日志文本、执行状态、BUG 判定与证据；下载结果时把恢复的日志写回工作簿副本，再次下载仍可附带日志
- **`backend/app/core/excel_handler.py`** — 新增 `update_remarks`，用于下载结果时更新备注列日志
- **`backend/tests/test_execution_log_draft.py`** — 新增备注写回、下载副本恢复日志、`/cases/restore-logs` 匹配与未匹配用例、保留原有非日志备注的回归测试
- **`frontend/src/api/axios.ts`** — 新增 `restoreCaseLogs` 接口

---

## [4.0.0] — 2026-11-13 — YUV 转 PNG 支持 UYVY，并可在预期结果中指定像素格式

### 新增 — YUV 出图格式选择

- **`backend/app/core/yuv2img.py`** — 新增 UYVY422（Y422/UYNV）支持：新增 `PACKED_422_LAYOUTS` 布局表与通用 `_packed422_to_rgb`，`yuyv_to_rgb` / 新 `uyvy_to_rgb` 仅传入不同字节偏移；`CONVERTERS` 注册 `uyvy`，命令行 `-f` 自动多出该选项；新增 `frame_bytes_for()` 统一 422（`w*h*2`）与 420（`w*h*1.5`）帧长计算，CLI 与 `convert_frame_to_png` 共用；无 Pillow 的内置编码器同步支持 UYVY；`detect_pixfmt` 的 422 判定说明改为提示「YUYV 与 UYVY 帧长相同无法区分，错位时改 -f uyvy」；`infer_resolution()` 新增 `pixfmt` 参数，422 格式按 `w*h*2` 推断分辨率
- **`backend/app/core/executor_adapter.py`** — 预期结果支持在分辨率后追加像素格式标注，如 `yuv图（1920x1080, uyvy）`：新增 `_parse_pixfmt_from_text`（支持 `nv12` / `i420`(yuv420p、yv12) / `yuyv`(yuy2、yuyv422) / `uyvy`(uyvy422、y422、uynv)，大小写与半角/全角逗号均可）；`_parse_resolution_from_text` 放宽括号内匹配，兼容旧写法 `（1920x1536）`；`_convert_yuv_to_png` 按标注格式转换并推送日志，标注格式与实际数据不符（如帧长不匹配）时自动回退 `auto` 重新转换并告警；分辨率推断按标注格式计算帧长
- **`frontend/src/utils/casegen/functionalCases.ts`** — 分辨率文本字段提示更新为「YUV 可带像素格式，如（1920x1080, uyvy）」

---

## [4.0.0] — 2026-11-13 — 修复跳板机模式下图片/文件传输失败

### 修复 — 跳板机模式 SCP 传输

- **`backend/app/core/ssh_manager.py`** — 新增 `_build_jump_proxycommand` / `build_scp_command` / `download_file`：SCP 命令统一按登录方式构建，跳板机模式自动附加 `ProxyCommand`（内层 sshpass 提供跳板机密码，外层 sshpass 提供板端密码），不再退化为直连；`download_file` 优先复用已建立的 SSH 连接走 SFTP（直连/跳板机通用、不依赖 sshpass），板端未启用 SFTP 或已回退 OpenSSH 时再回退 scp，并在异常信息中返回板端错误
- **`backend/app/core/executor_adapter.py`** — 板端图片下载改用 `SSHManager.download_file`，跳板机模式下可正常下载；下载失败不再静默忽略，改为推送带原因的 WebSocket 警告日志
- **`backend/app/api/routes.py`** — 文件/目录推送到板端（`/files/push`、`/files/push-local`）改用 `SSHManager.build_scp_command`，跳板机模式同样穿越跳板机
- **`backend/tests/test_scp_transfer.py`** — 新增 SCP/SFTP 命令构建与下载路径单测（含跳板机 ProxyCommand、sshpass 缺失提示、SFTP 优先与 scp 回退）

---

## [4.0.0] — 2026-11-12 — 新增内置测试「dl el 热插拔」

### 新增 — dl el 热插拔测试预设

- **`frontend/src/types/casegen.ts`** — 新增 `dl_el` 预设 key、`TEST_TYPE_DL_EL` 测试类型与 `FunctionalTestSelection.dl_el` 开关（默认参与生成）
- **`frontend/src/utils/casegen/functionalCases.ts`** — 新增内置预设默认模板：起流命令 `./nvsipl_camera -c {config} -m "{mask}" -R -0 -1 -2 -s -Z`，依次输入 `gc {sensorid}`、`dl {sensorid}`、`el {sensorid}`；预期结果为「执行命令无报错 / 输入dl后帧率降为0,输入el后帧率恢复」
- **`frontend/src/components/casegen/FunctionalGenStep.tsx`** — 新增「dl el测试」预设标签与说明
- **`frontend/src/pages/casegen/CaseGenPage.tsx`** — 生成校验与旧草稿恢复逻辑纳入 `dl_el`

---

## [4.0.0] — 2026-11-12 — 内置预设用例命令改为基础占位符写法

### 变更 — 去掉 `{xxx_command}` 整条命令占位符

- **`frontend/src/utils/casegen/functionalCases.ts`** — 内置预设（raw图 / YUV / ro / al / 内参 / th）的默认步骤不再使用 `{lighting_command}`、`{yuv_command}`、`{readout_command}`、`{intrinsic_command}`、`{th_command}`，改为像自定义用例一样直接写出完整命令，仅使用 `{config}`、`{mask}`、`{image_path}`、`{nito_path}`、`{skip_frames}`、`{write_frames}`、`{yuv_channel_args}` 等基础占位符；生成结果与旧版命令完全一致
  - 占位符候选列表移除上述整条命令占位符，编辑内置预设时可直接看到并修改命令中的每一项参数
  - `yuv_channel_args` 取值带前导空格（未选中通道时为空），保证 `"{mask}"{yuv_channel_args} -s` 在不同通道配置下都不会粘连或产生多余空格
  - 新增 `upgradeLegacyCommandPlaceholders` / `upgradeLegacyPresetCaseEdits`：恢复草稿 / 自动保存时把旧预设编辑内容中残留的 `{xxx_command}` 就地升级为基础占位符命令，保留用户的其他编辑
- **`frontend/src/pages/casegen/CaseGenPage.tsx`** — 恢复功能测试参数时调用上述升级逻辑，兼容旧草稿

---

## [4.0.0] — 2026-11-12 — 测试步骤支持「等待N秒」

### 新增 — 步骤级等待

- **`backend/app/core/command_parser.py`** — 新增 `extract_wait_seconds` / `is_wait_only_step`：逐条解析测试步骤中的「等待2秒」「等待 2 秒钟」「延时1.5s」「等待1分钟」「wait 2s」等写法（支持小数、全角数字、同一文本多处累加），并把等待时长挂到该步骤产出的最后一条 `CommandStep` 上
  - 纯等待步骤（如「1. 等待3秒」）解析为新的 `kind="wait"` 步骤；命令行尾部的等待说明会从实际下发命令中剔除，避免被当作命令参数
  - 命令本身即 `sleep N` 时不再重复等待；AI 解析替换后的步骤同样继承原步骤的等待时长
- **`backend/app/core/executor_adapter.py`** — 新增 `_wait_step_delay`：在顺序执行、持久 Shell、并行故障测试三种模式下，步骤命令执行完成后按解析出的时长等待，等待过程可被「停止执行」中断并推送日志
  - `_merge_nvsipl_interactive` 合并管道命令时累加被合并步骤的等待时长，避免等待丢失
  - `preview_commands` 输出 `wait_seconds` 并在预览说明中标注「执行后等待 N 秒」
- **`frontend/src/types/index.ts`**、**`frontend/src/components/CommandPreviewModal.tsx`** — 命令预览支持「等待」类型与等待时长展示
- **`backend/tests/test_step_wait.py`** — 覆盖中英文等待写法、纯等待步骤、命令尾剔除、多命令步骤挂载、`sleep` 去重与 AI 步骤继承

---

## [4.0.0] — 2026-11-12 — 预期结果支持在线编辑

### 新增 — 预期结果列编辑

- **`frontend/src/components/TestCaseStepsEditModal.tsx`** — 文本编辑弹窗通用化：新增 `hint` / `placeholder` / `monospace` 参数，测试步骤保持等宽字体，预期结果使用普通字体和专用说明文案
- **`frontend/src/components/casegen/CasePreviewStep.tsx`** — 生成用例预览的「预期结果」列新增编辑按钮，保存后按用例 key 更新本地生成用例并提示
- **`frontend/src/pages/Dashboard.tsx`** — 用例列表的「预期结果」列新增编辑按钮（执行进行中禁用），保存后同步后端当前会话与前端 store
- **`frontend/src/api/axios.ts`** — 新增 `updateCaseExpected` 接口
- **`backend/app/api/routes.py`** — `/cases/update` 的 `CaseUpdateRequest` 支持 `test_steps` / `expected_result` 可选字段；编辑预期结果时同步更新会话用例及 `expected_keywords`；下载结果时 `_apply_session_case_edits` 同时应用在线编辑的测试步骤与预期结果
- **`backend/app/core/excel_handler.py`** — 新增 `update_expected_result`，编辑后重新解析预期关键字；`save_results` 执行结束时同步写回在线编辑的「预期结果」列

---

## [4.0.0] — 2026-11-12 — 功能测试标签页式自定义用例（内置预设可编辑）

### 新增 — 内置测试类型预设 + 标签页交互

- **`frontend/src/components/casegen/FunctionalGenStep.tsx`** — 功能测试步骤改为浏览器标签页式交互：raw图 / YUV图 / ro / al / 内参 / th 六类内置测试作为预设标签，点击标签切换配置
  - **预设与自定义标签均可通过 `×` 关闭**：关闭的预设不显示、不参与本次生成，其启用状态与编辑内容仍保留；重新打开后恢复原状
  - 点击标签栏末尾的 `+`：存在已关闭的预设时弹出选择框，可重新打开任一预设（也可直接新增自定义用例）；没有任何已关闭预设时直接新增自定义用例标签
  - 预设面板内提供「参与本次生成」开关，左上角状态圆点显示启用 / 禁用状态；关闭的预设圆点状态在重新打开选择框中仍可见
  - **内置预设与自定义用例使用同一套可编辑字段**：描述 / 前置条件 / 测试步骤 / 预期结果 / 优先级 / 「每台已启用相机各生成一条」，预设编辑后显示「恢复默认」按钮，可一键还原默认模板
  - 预设与自定义面板均提供测试步骤占位符预览与一键插入占位符
  - 「将生成 N 条用例」按预设的 `per_camera` 设置与 th sensor 匹配情况统计，与生成结果一致
- **`frontend/src/utils/casegen/functionalCases.ts`** — 新增占位符上下文与替换逻辑，支持 `{config}`、`{mask}`、`{sensorid}`、`{group}`、`{link_index}`、`{module}`、`{sensor}`、`{sensor_i2c}`、`{resolution}`、`{fps}`、`{image_path}`、`{nito_path}` 等；生成时按相机属性自动替换，未识别占位符保持原样
  - 内置六类测试改为默认模板 `PRESET_CASE_DEFAULTS`，通过 `resolvePresetCaseTemplate` 合并用户编辑；默认内容与原硬编码生成结果完全一致，用例顺序与 key 格式保持不变
  - 生成时跳过 `closed_presets` 中的预设标签，同时保留其启用状态与编辑内容
  - 自定义用例按模板自身的「参与本次生成」开关逐条生成
- **`frontend/src/types/casegen.ts`** — 新增 `CustomCaseTemplate` 类型与「自定义测试」类型名；新增 `PresetCaseKey` / `PresetCaseEdit` / `PresetCaseEdits` 与 `PRESET_CASE_KEYS`；`FunctionalTestOptions` 增加 `custom_cases`、`preset_cases` 与 `closed_presets`，自定义模板增加 `enabled` 独立开关
- **`frontend/src/pages/casegen/CaseGenPage.tsx`** — 生成校验按「存在已启用的有效自定义模板」和「未关闭的功能测试预设」判断，已关闭的预设不再触发 YUV / th 参数校验；在草稿 / 自动保存恢复中兼容旧数据（旧草稿缺少 `preset_cases` / `closed_presets` 时回退默认值）
- **`frontend/src/components/casegen/CasePreviewStep.tsx`** — 预览表为「自定义测试」增加标签颜色

---

## [4.0.0] — 2026-11-11 — 合并测试用例

### 新增 — 主用例 + 来源用例合并

- **`backend/app/core/case_merger.py`** — 新增用例合并核心：解析两个 case.xlsx 格式工作簿，按 Sheet 同名 / 同类别匹配目标表，把选中的来源用例行追加到主用例末尾
  - 只复制用例定义列（用例ID / 类型 / 需求ID / 描述 / 前置条件 / 步骤 / 预期结果 / 优先级），默认不复制来源的执行结果，可选用 `include_results` 保留
  - 复制单元格样式、行高、合并单元格；主用例缺少对应类别 Sheet 时自动新建并复制来源表头
  - 合并后延长 Sheet 顶部 `Total` 统计公式的统计范围、扩展自动筛选区域，并刷新「数据统计」页汇总公式
  - 支持按用例ID跳过主用例中已存在的重复用例；无真实用例ID的自动编号行不参与重复判断
- **`backend/app/api/merge_routes.py`** — 新增合并 API：`POST /api/merge/preview`（上传两个文件并解析来源用例）、`POST /api/merge/execute`（按选中用例生成合并文件）、`GET /api/merge/download/{token}`（下载结果）；临时文件保存在 `uploads/merge/<token>/`
- **`backend/app/main.py`** — 注册合并路由与 `uploads/merge` 目录
- **`frontend/src/pages/casegen/MergeCasesPage.tsx`** — 新增「合并测试用例」页面：拖拽上传主用例 / 来源用例，按 Sheet 过滤与关键字搜索来源用例，勾选后合并；支持“同时复制执行结果”“跳过重复用例 ID”“自定义输出文件名”，合并完成后可直接下载
- **`frontend/src/api/mergeApi.ts`**、**`frontend/src/types/merge.ts`** — 合并接口与类型
- **`frontend/src/App.tsx`**、**`frontend/src/components/Layout.tsx`** — 「用例生成」模块新增 `/casegen/merge` 路由与侧边菜单
- **`backend/tests/test_case_merge.py`** — 覆盖来源用例解析、追加合并、重复跳过、缺失 Sheet 新建、统计公式范围延长

---

## [4.0.0] — 2026-11-10 — 测试步骤支持在线编辑

### 新增 — 测试步骤编辑入口

- **`frontend/src/components/TestCaseStepsEditModal.tsx`** — 新增通用测试步骤编辑弹窗
- **`frontend/src/pages/Dashboard.tsx`** — 「测试步骤」列新增编辑按钮；保存后同步更新会话用例并清理该用例的 AI 解析缓存；执行进行中禁止编辑
- **`frontend/src/components/casegen/CasePreviewStep.tsx`** — 生成用例预览的「测试步骤」列新增编辑按钮，修改后同步到本地缓存与草稿
- **`frontend/src/pages/casegen/CaseGenPage.tsx`** — 新增 `handleUpdateCase`，按用例 key 更新生成的用例并写入 localStorage
- **`frontend/src/api/axios.ts`**、**`frontend/src/stores/useStore.ts`** — 新增 `updateCaseSteps` 接口与 `updateCaseFields` 状态更新方法
- **`backend/app/api/routes.py`** — 新增 `POST /cases/update`，仅更新当前会话内存；下载结果时把编辑后的步骤覆盖到下载副本
- **`backend/app/core/excel_handler.py`** — `save_results` 执行结束时同步写回「测试步骤」列，保证结果文件与下载内容一致

---

## [4.0.0] — 2026-11-10 — 取消 gc 自动注入，仅执行显式 gc

### 变更 — gc 发送策略

- **`backend/app/core/executor_adapter.py`**
  - 移除所有自动注入 gc 的逻辑：普通顺序模式的 `{ sleep; echo gc; } | nvsipl_camera` 管道包裹、非阻塞起流的合并管道 gc、持久 Shell 的自动 gc、PTY 模式初始化后的自动 gc，以及反复起流每轮自动生成 `gc` 步骤
  - 只有测试步骤中显式写出的 `nvsipl_input`（如 `输入 gc 0`）才会发送 gc；PTY/持久 Shell/管道模式均按步骤执行
  - 反复起流模式每轮执行显式交互步骤；未检测到真实帧率时该轮判定失败并提示需显式写 gc
  - 删除不再使用的 `_auto_inject_gc`、`_generate_gc_commands`、`_wrap_nvsipl_with_gc`
- **`frontend/src/utils/casegen/functionalCases.ts`**
  - raw图 / YUV图 / 压力测试 / 稳定性测试生成的步骤中补充显式 `输入gc <sensorId>` 步骤，避免取消自动注入后无法出帧
- **`frontend/src/components/TestStepRulesModal.tsx`**、**`frontend/src/components/casegen/StressGenStep.tsx`** — 同步更新步骤规则与压力测试说明
- **`docs/TEST_CASE_WRITING_RULES.md`** — 4.4 改为「gc 必须显式写出」，同步更新重复/压力测试与执行模式说明

---

## [4.0.0] — 2026-11-06 — 功能测试新增内参读取用例

### 新增 — 内参读取用例生成

- **`frontend/src/types/casegen.ts`** — 新增测试类型 `TEST_TYPE_INTRINSIC = '内参测试'`，`FunctionalTestSelection` 增加 `intrinsic` 开关（默认开启）
- **`frontend/src/utils/casegen/functionalCases.ts`** — 新增 `buildIntrinsicCommand()`，按相机生成 `./nvsipl_camera -c <平台> -m "<掩码>" -R -0 -1 -2 -e -r 4` 命令（-r 4 让进程运行 4 秒后自动退出）；每个相机生成一条内参读取用例，预期结果为「执行命令无报错；日志中打印出eeprom芯片内容；CRC校验通过」
- **`frontend/src/utils/casegen/functionalCases.ts`** — `-m` 掩码组数改为按平台配置 `enableMasks` 数量生成：单组配置只输出一个掩码值（如 `"0x0001"`），不再固定补成四组；功能测试、压力测试、稳定性测试及命令预览同步生效
- **平台配置支持逐台启用/禁用相机**
  - `frontend/src/types/casegen.ts` — `PlatformTopologyRow` 新增 `enabled` 字段（缺省视为启用）
  - `frontend/src/components/casegen/PlatformStep.tsx` — 拓扑表新增「启用」勾选列，并显示已启用相机数量；启用状态写回平台配置并随自动保存/草稿持久化
  - `frontend/src/utils/casegen/functionalCases.ts` — 功能 / 压力 / 稳定性用例生成均跳过未启用相机（保留拓扑原始下标，草稿中的组合 key 仍可解析）
  - `frontend/src/components/casegen/FunctionalGenStep.tsx`、`StressGenStep.tsx`、`StabilityGenStep.tsx` — 用例计数、命令预览、相机组合选项与快捷按钮均只使用已启用相机
- **`frontend/src/components/casegen/FunctionalGenStep.tsx`** — 功能测试配置新增「内参测试」勾选项、命令预览与用例数统计
- **`frontend/src/components/casegen/CasePreviewStep.tsx`** — 预览列表补充内参测试类型标签颜色
- **`frontend/src/pages/casegen/CaseGenPage.tsx`** — 生成校验与旧草稿恢复兼容 `intrinsic` 开关
- **生成的测试步骤附带参数备注** — `frontend/src/utils/casegen/functionalCases.ts` 新增 `appendCommandNotes()`，在命令步骤后追加带圈数字备注行（从 `①` 开始，如 `①、-m 指定模组位置`、`②、-c 指定平台配置`），作用于 raw图 / YUV图 / ro / al / 内参 / th 及压力、稳定性用例；①②… 开头的行按执行器约定视为注释，不参与命令执行

---

## [4.0.0] — 2026-11-02 — 用例执行期间采集板端系统日志

### 新增 — 板端系统日志采集（journalctl / QNX slog2info）

- **`backend/app/core/executor_adapter.py`**
  - `_detect_syslog_backend()` — 自动识别板端可用工具：Linux 优先 `journalctl`，QNX 使用 `slog2info`，结果按执行器缓存
  - `_start_syslog_capture()` / `_stop_syslog_capture()` — 用例执行期间在板端后台运行 `journalctl -f -o short-iso` 或 `slog2info -w`，结束后停止进程、读回日志并清理 `/tmp` 临时文件
  - 自动处理权限：root 直接读取；普通用户有 sudo 密码时用 `sudo -S` 提权，无密码时尝试 `sudo -n`
  - 采集前清空板端系统日志缓冲：Linux `journalctl --rotate` + `--vacuum-time=1s`，QNX `slog2info -c`（可用 `syslog_capture_clear` 关闭）
  - 采集结果按关键字过滤：默认 `grep nvsipl_camera`，在板端执行 grep 后再回传（可用 `syslog_capture_grep` 修改，留空不过滤）
  - 系统日志追加到用例 `.log` 末尾（`===== 板端系统日志 (journalctl, grep nvsipl_camera) =====`），不参与 AI 判定；单用例最多保留最后 2000 行 / 300 KB
  - 覆盖普通顺序、PTY、持久 Shell、并行故障测试等所有执行模式；异常与人工确认失败路径同样保留日志
- **`backend/app/core/test_case.py`** — `WorkspaceConfig` 新增 `syslog_capture_enabled` / `syslog_capture_mode` / `syslog_capture_extra_args` / `syslog_capture_clear` / `syslog_capture_grep`
- **`frontend/src/pages/WorkspaceConfigPage.tsx`** — 工作区配置新增「板端系统日志采集」折叠项（开关 + 采集方式 + 附加参数）
- **`frontend/src/types/index.ts`** — 同步新增配置字段类型
- **`docs/user-guide.html`** — 工作区配置章节补充系统日志采集说明

---

## [3.9.0] — 2026-10-09 — 代码分析导航整合 + 函数时序图工程化

### 新增 — 函数时序图项目化（工程化改造）

函数时序图从「粘贴代码」模式升级为与类图分析完全对称的工程项目模式。

- **`backend/app/core/seqdiag_store.py`** — 新建
  - 时序图项目持久化存储（`runtime/seqdiag_projects/<id>/project.json`）
  - CRUD：`list_projects / create_project / get_project / delete_project`
  - 源码目录管理：`source_dir / clear_source / source_absolute_path`
  - include 目录管理：`include_dir / remove_include / include_absolute_paths`
  - 快照更新：`update_last_query`（记录 `func_a_name`、`func_b_name`、`uml`、`matched_files`）
- **`backend/app/core/cpp_seq_parser.py`** — 新建
  - `find_function(source_roots, func_name)` — 扫描 `.h/.cpp` 定位函数体，namespace + class 上下文感知，多匹配返回列表
  - `extract_var_types(body, params)` — 提取变量类型映射
  - `extract_calls(body, class_name, var_types)` — 提取调用链，返回 `CallEvent[]`
  - `collect_headers(source_root)` — 列举头文件（autocomplete 用）
- **`backend/app/core/seq_uml_emit.py`** — 新建
  - `build_seq_uml(func_a, calls_a, func_b?, calls_b?, opts)` → PlantUML `@startuml … @enduml` 文本
  - 支持 `autonumber / show_returns / caller_name` 三个选项
  - 函数 B 存在时，在 A 调用 B 处自动展开 B 的内部调用
- **`backend/app/api/seqdiag_routes.py`** — 新建，挂载到 `/api/seqdiag`
  - `GET/POST /projects`、`GET/DELETE /projects/{id}`
  - `POST /projects/{id}/source` — 流式上传主源码 zip，安全解压（zip bomb 检测），重传自动清空旧目录
  - `POST /projects/{id}/includes` — 追加 include zip（可多次）
  - `DELETE /projects/{id}/includes/{name}`
  - `GET /projects/{id}/headers` — 头文件 autocomplete（mtime 缓存，增量更新）
  - `POST /projects/{id}/generate` — `{func_a_name, func_b_name?, options?}` → `{uml, resolved_func_a, matched_files, …}`；多匹配时返回 409 + 候选列表
- **`backend/app/main.py`** — 注册 seqdiag 路由，`lifespan` 创建 `runtime/seqdiag_projects/` 目录，HTTP 中间件白名单加 `/api/seqdiag/`（session-agnostic，同 classdiag）
- **`frontend/src/types/seqDiag.ts`** — 新建：`SeqDiagProject / SeqDiagProjectSummary / SeqLastQuery / SeqGenerateRequest / MultiMatchCandidate`
- **`frontend/src/api/seqDiagApi.ts`** — 新建：封装所有 `/api/seqdiag/*` 端点（list / create / delete / uploadSource / uploadInclude / deleteInclude / listHeaders / generateSeqDiagram）
- **`frontend/src/pages/seqdiag/SeqDiagProjectsPage.tsx`** — 新建：项目列表页（Table + 新建 Modal + 删除 Popconfirm），与 ClassDiagProjectsPage 对称
- **`frontend/src/pages/seqdiag/SeqDiagWorkspacePage.tsx`** — 新建：工作区页
  - 左列：函数 A 输入框（`ClassName::method`）+ 函数 B 可选输入框 + 生成按钮 + 源码/include 上传管理
  - 右列 Tabs：时序图 SVG / PlantUML 源码 / 匹配的文件
  - 409 多匹配时弹候选 Modal，点选后自动填回输入框并重新提交

### 新增 — 代码分析统一 Tab 导航

- **`frontend/src/components/Layout.tsx`**
  - 删除原独立的 `flowchart / seqdiag / classdiag` 三个顶层 tab
  - 新增 `analysis`「代码分析」顶层 tab，点击落地到 `/classdiag/projects`
  - 新增 `ANALYSIS_SIDER_MENUS`：函数流程图 → 类图分析 → 函数时序图，通过左侧 Sider 切换
- **`frontend/src/App.tsx`** — 新增 `/seqdiag/projects` 和 `/seqdiag/workspace/:projectId` 路由

---

## [3.5.0] — 2026-09-07 — Phase 3: AI 测试步骤智能识别

### 新增 — AI 步骤解析全链路

上传 Excel 用例后，系统自动调用 AI 逐条解析自然语言测试步骤，提取可执行命令、交互指令和操作类型。

- **`backend/app/ai/prompts/parse_steps.py`** — 新建
  - 步骤解析专用 Prompt 模板，输入自然语言步骤，输出结构化 `AIParsedStep[]`
  - 识别 5 种 kind：`command` / `cd` / `nvsipl_input` / `manual` / `skip`
- **`backend/app/ai/service.py`** — 新增 `parse_steps()` 方法
  - 带缓存的异步步骤解析，缓存 key 为步骤文本哈希
  - 返回 `{parsed_steps, total, ai_recognized, _model, _tokens, _from_cache}`
- **`backend/app/api/routes.py`** — 新增 AI 步骤解析端点与异步触发
  - `POST /api/ai/parse-steps` — 单条用例解析
  - `POST /api/ai/parse-steps/batch` — 批量解析（带进度 WebSocket 推送）
  - `GET /api/ai/parsed-steps/{case_key}` — 查询已解析结果
  - 上传用例后自动触发 `_async_ai_parse_steps()`，通过 `asyncio.create_task` 不阻塞上传响应
- **`frontend/src/types/index.ts`** — 新增类型
  - `AIParsedStep`、`AIParseStepsResponse`、`AIParseStepsBatchResponse`
  - `WsAIParseProgressMessage`、`WsAIParseCompleteMessage`、`WsAIParseCaseDoneMessage`
- **`frontend/src/stores/useStore.ts`** — 新增状态字段
  - `aiParsedSteps: Record<string, AIParsedStep[]>`
  - `aiParsedCases: Set<string>`（已解析完成的用例 key 集合）
  - `aiParseProgress: { current, total, status, message, success, failed } | null`
- **`frontend/src/hooks/useWebSocket.ts`** — 新增消息处理
  - `ai_parse_progress` → 更新解析进度
  - `ai_parse_case_done` → 标记用例已解析，前端显示 🤖 标记
  - `ai_parse_complete` → 解析完成，30 秒后自动清除完成状态
- **`frontend/src/pages/Dashboard.tsx`** — 用例表增强
  - 已 AI 解析的用例行显示 🤖 标记（Tooltip 提示 AI 已识别步骤数）
  - 底部全局进度条：AI 步骤解析实时进度（parsing / done / interrupted 三态）
- **`frontend/src/api/axios.ts`** — 新增 AI 步骤解析 API 函数

### 新增 — AI 自动解析配置开关

- **`backend/app/core/test_case.py`** — `AIConfig` 新增 `ai_auto_parse_steps: bool = True`
- **`backend/app/api/routes.py`** — 上传后同时检查 `ai_enabled` 和 `ai_auto_parse_steps`
- **`frontend/src/components/AIConfigPanel.tsx`** — "功能开关" 区域新增 "AI 识别测试步骤" Switch

### 修复

- **AI 解析二次上传不显示**：上传前先清除旧 AI 解析状态（`aiParsedSteps` / `aiParsedCases` / `aiParseProgress`），避免 WS 消息与清除操作时序冲突
- **进度条消失过快**：`ai_parse_complete` 自动清除延长至 30 秒

---

## [3.4.0] — 2026-09-05 — 跳板机 SSH 回退增强

### 修复 — 跳板机 system SSH 回退

Paramiko 3.4.0 不支持 AES-GCM cipher（目标板端仅支持 AES-GCM），连接触发 `IncompatiblePeer`。

- **`backend/app/core/ssh_manager.py`** — 跳板机模式 system SSH 回退
  - 新增 `_has_sshpass()` 静态方法：检测 `sshpass` 是否可用
  - `_should_fallback_to_system_ssh()` — 跳板机模式允许回退（前提：`sshpass` 可用）
  - `_build_ssh_base_command()` — 跳板机模式从 `-J` 改为 `ProxyCommand="sshpass -p jump_pwd ssh -W %h:%p ..."`
  - `_run_system_ssh()` — 外层 `sshpass -p target_pwd` 包裹 SSH 命令（双密码传递）
  - `_open_system_ssh_pty()` — 同样支持 sshpass 包裹的 PTY 交互
  - `connect()` — 跳板机 Paramiko 失败时走 system SSH 回退，无 sshpass 时提示安装

### 修复 — SSH/Workspace 配置页无限轮询

- **`frontend/src/pages/SSHConfigPage.tsx`** — 替换 `useStore()` 为精确 selector
  - `useStore(s => s.setSSHConfig)` 等精确选择器，避免 Zustand 全量引用导致无限重渲染
  - 删除 `useCallback` 无限依赖循环，改用带 cancelled flag 的 `useEffect`
- **`frontend/src/pages/WorkspaceConfigPage.tsx`** — 同样修复

---

## [3.3.0] — 2026-09-02 — 记录报告模块

### 新增 — 执行历史与报告管理

- **`backend/app/core/history_store.py`** — 新建
  - 执行历史持久化存储（JSON 文件）
  - 支持按日期范围查询、分页
- **`backend/app/api/routes.py`** — 新增端点
  - `GET /api/history` — 查询执行历史列表
  - `GET /api/history/{run_id}` — 查询单次执行详情
  - `POST /api/report/generate` — 触发 AI 报告生成
  - `GET /api/reports` — 报告列表
  - `GET /api/reports/{report_id}` — 报告详情
- **`frontend/src/pages/HistoryPage.tsx`** — 新建
  - 执行历史列表（表格 + 筛选 + 对比分析）
- **`frontend/src/pages/ReportPage.tsx`** — 新建
  - AI 报告渲染（Markdown）
  - 报告管理与下载

---

## [3.2.0] — 2026-09-01 — 前端 UI 重构

### 改进 — Jira 清淡风格 + 侧边导航布局

- **`frontend/src/App.tsx`** — 侧边栏导航布局重构
  - 替换顶部 Tab 为左侧 Sider 导航
  - 图标化菜单项 + 可折叠侧边栏
- **`frontend/src/pages/`** — 所有页面适配新布局
  - 统一卡片风格、间距、配色
  - Jira 风格的清淡色调（低饱和灰蓝主色）

---

## [3.1.0] — 2026-09-02

### 改进 — 故障测试交错执行

重写 `_execute_parallel_fault_test` 方法，支持 shell 命令（故障注入脚本）与 PTY 交互命令（df/q）按步骤原始顺序交替执行。

- **`backend/app/core/executor_adapter.py`** — `_execute_parallel_fault_test` 方法重写
  - 去除提前收集 `gc_cmds` 列表的逻辑，改为按步骤原始顺序遍历
  - `nvsipl_input` 步骤 → 注入 PTY channel（gc/df/al/ro/q 等交互命令）
  - `command` 步骤 → 通过 `_ssh_execute` 在独立 SSH channel 执行（故障注入脚本等）
  - 支持 `repeat` 指令：第一轮执行 blocking_idx 后全部步骤，后续轮仅执行 repeat 范围内步骤
  - 新增 `_filter_pty_output` 静态方法：提取 PTY 输出中有效行（去除菜单提示和 fps 行）
  - 新增 `_send_pty` 内部方法：统一 PTY 发送逻辑，channel 关闭时安全降级
  - 保持反复起流、showmetadata、dl/elr 链路操作等原有功能不受影响

**典型用例支持**：
```
1、nvsipl_camera（PTY 阻塞运行）
2、fault_simulation（独立 SSH channel 执行）
3、df 查看故障（PTY 交互）
4、q 退出（PTY 交互）
5、重复 2-4 步骤
```
执行顺序：PTY(nvsipl) → auto gc → 等出帧 → fault_sim(SSH) → df(PTY) → q(PTY) → 重复

---

## [3.0.0] — 2026-09-01

### 新增 — 多会话隔离（多 PC 端并行测试）

支持多个浏览器标签页/多台 PC 同时访问同一服务，各自独立运行不同项目的测试，互不干扰。

- **`backend/app/core/session_store.py`** — 新建
  - `SessionState` 类：封装单个会话的全量状态（用例、SSH、配置、执行器、WS 连接）
  - `SessionStore` 类：全局会话注册表，`asyncio.Lock` 保护并发创建
  - `is_valid_session_id()` 验证 32 位十六进制 session ID 格式
- **`backend/app/websocket/session_ws_manager.py`** — 新建
  - `SessionWSManager` 类：session 隔离的 WebSocket 管理器
  - 与原 `ConnectionManager` 接口完全一致（`send_log`、`send_progress`、`broadcast`、`request_manual_confirm` 等）
  - `broadcast()` 仅向该 session 的 WS 连接发送
  - `_pending_confirmations` / `_confirm_results` per-session 独立
- **`frontend/src/api/axios.ts`**
  - 自动生成 UUID session ID，存入 `localStorage`
  - Axios 请求拦截器自动注入 `X-Session-ID` HTTP Header
  - 导出 `sessionId` 供 WebSocket 使用
- **`frontend/src/hooks/useWebSocket.ts`**
  - WebSocket URL 追加 `?session_id=${sessionId}` 参数

### 变更

- **`backend/app/main.py`** — 重写
  - 移除全局 `app_state`、`manager`、`config_store` 单例
  - 新增全局 `session_store = SessionStore()` 注册表
  - HTTP 中间件：从 `X-Session-ID` Header 解析 → `session_store.get_or_create()` → 注入 `request.state.session`
  - WebSocket 端点：从 `?session_id=` 查询参数解析，加入 `session.ws_connections`
  - 后台定时任务：每 5 分钟清理超时 session（无 WS 连接 + 未执行 + 1 小时无活动）
  - 应用关闭时停止所有 session 的执行器
  - FastAPI 版本号更新至 `3.0.0`
- **`backend/app/api/routes.py`** — 重写
  - 所有路由从 `app_state["key"]` 字典访问改为 `session.key` 属性访问
  - 文件上传路径隔离：`uploads/{filename}` → `uploads/{session_id}/{filename}`
  - 日志路径隔离：`logs/` → `logs/{session_id}/`
  - `_run_execution(session)` 使用 session 的 `ws_manager` 和隔离 `log_dir`
  - `_sync_cases_to_state(session, cases)` 参数改为 session 对象
- **`backend/app/core/executor_adapter.py`**
  - 构造函数新增 `log_dir="logs"` 参数，日志目录 per-session 隔离

### 隔离机制

| 维度 | 隔离方式 |
|------|---------|
| HTTP 请求 | `X-Session-ID` Header → 路由到对应 `SessionState` |
| WebSocket | `?session_id=` 查询参数 → 加入对应 session 的连接列表 |
| 文件存储 | `uploads/{session_id}/`、`logs/{session_id}/`、`runtime/{session_id}/` |
| SSH 连接 | 每个 session 独立 `SSHManager` 实例 |
| 执行器 | 每个 session 独立 `ExecutorAdapter` 实例 |
| 配置持久化 | `runtime/{session_id}/` 下独立 `ConfigStore` |

---

## [2.2.0] — 2026-08-31

### 新增 — 多拍照自动命名 & 文件计数校验

- **`backend/app/core/executor_adapter.py`**
  - 新增 `_inject_capture_name()` 静态方法：自动为 nvsipl 拍照命令注入唯一文件名
  - 第一次拍照路径 `-f /storage/zja/` → `-f /storage/zja/default`
  - 第二次拍照路径 `-f /storage/zja/` → `-f /storage/zja/rotate`（按配置含义命名）
  - `_execute_with_persistent_shell` 中维护 `capture_idx` 计数器
- **`backend/app/core/expected_parser.py`**
  - `ExpectedCriteria` 新增 `file_count: int = 0` 字段
  - 支持解析中文数量词（"两个文件"→2、"三个"→3，支持 两~十 及阿拉伯数字）
  - 在 `file_check` 检测后自动解析文件计数要求

### 新增 — 持久化 Shell 执行模式

- **`backend/app/core/executor_adapter.py`**
  - 新增 `_execute_with_persistent_shell()` 方法
  - 支持 `export` + `repeat` + `nvsipl` 组合命令在同一 `invoke_shell` 中顺序执行
  - 环境变量通过 `export` 设置后在后续命令中保持有效
  - 自动检测 nvsipl 阻塞型命令并走 PTY 交互模式

---

## [2.1.0] — 2026-08-30

### 新增 — 摄像头旋转配置支持

- **`frontend/src/types/index.ts`**
  - `WorkspaceConfig` 新增 `cam_rotate_cfg_path: string` 和 `cam_rotate_cfg_enabled: boolean`
- **`frontend/src/pages/Dashboard.tsx`**
  - "路径覆盖配置" 折叠面板中新增摄像头旋转配置的开关和路径输入框

---

## [2.0.0] — 2026-08-28

### 新增 — Web UI 前端 + 文件推送

- **前端应用**（React 18 / TypeScript / Vite / Ant Design / Zustand）
  - 仪表板页面：用例管理、SSH 配置、工作区配置、执行控制
  - 日志查看器：实时 WebSocket 日志流
  - 人工确认弹窗：步骤级手动确认机制
  - 文件推送功能：上传文件或指定本地路径推送到板端
  - 板端 so 文件复制：推送后复制到运行 so 路径
- **`backend/app/api/routes.py`**
  - `/files/push` — 上传文件并 SCP 推送到板端
  - `/files/push-local` — 从 PC 本地路径推送文件/目录到板端
  - `/files/copy-to-so` — 板端文件复制到运行 so 路径（支持 Linux/QNX）

---

## [1.2.0] — 2026-08-23

### 新增 — 跳板机模式 & 配置持久化

- **`backend/app/core/ssh_manager.py`**
  - 跳板机模式（`login_mode="jump"`）：通过跳板机 SSH 隧道连接目标板端
  - `test_connection()` 方法：快速验证 SSH 可达性
- **`backend/app/core/test_case.py`**
  - `SSHConfig` 新增 `login_mode`、`jump_host`、`jump_port`、`jump_username`、`jump_password` 字段
- **`backend/app/core/config_store.py`**
  - 通用 JSON 配置持久化，支持 `base_dir` 参数
  - SSH 配置和工作区配置自动保存/恢复

---

## [1.1.0] — 2026-08-17

### 新增 — PTY 交互式 nvsipl 执行

- **`backend/app/core/executor_adapter.py`**
  - `_execute_parallel_fault_test()` 重写为 PTY channel 方案
  - 支持 nvsipl_camera 阻塞型进程的交互命令注入（gc、al、ro 等）
  - 异步 `_read_channel()` 辅助函数：带超时和 `stop_pattern` 的增量读取
- **`backend/app/core/command_parser.py`**
  - 修复 Unicode 弯引号匹配（U+2018/2019/201C/201D）
  - "起流" pattern 加严：必须有冒号，避免 "起流后" 误匹配
  - nvsipl 交互输入检测前置，防止误提取为 shell 命令
- **`backend/app/core/ssh_manager.py`**
  - `execute()` 方法重写：channel 级 polling + timeout，解决 QNX 阻塞问题
  - `open_interactive_channel()` 方法：打开 PTY channel 用于交互式命令

### 修复

- 修复 Excel 中 Unicode 弯引号导致 `al`/`gc` 等交互命令无法识别
- 修复 "起流后" 被误匹配为执行命令
- 修复 Paramiko `exec_command` 在 QNX 后台进程不关 channel 时永久阻塞

---

## [1.0.0] — 2026-08-13

### 初始版本 — 规则引擎版

- **后端**（Python / FastAPI / Paramiko / openpyxl）
  - Excel 用例上传与解析
  - SSH 远程连接管理
  - 命令解析引擎（26 条正则 + 关键字白名单）
  - 顺序执行 + nvsipl 并行模式
  - 结果判定（关键字匹配 + FPS 检测 + 错误扫描）
  - NA 用例自动识别
  - Excel 结果回写
  - WebSocket 实时日志推送
- **前端**（React / TypeScript / Ant Design）
  - 基础仪表板 UI
  - 实时日志显示
  - 执行进度追踪
