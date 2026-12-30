# 单元测试目录模板资源

此目录由「单元测试用例 → 生成测试目录」接口使用，**只包含所有用例共用的固定模板，不包含任何源码分析结果**。

## 目录内容

| 路径 | 说明 |
| --- | --- |
| `gtest/` | GoogleTest 头文件与 `libgtest.a` / `libgtest_main.a`（来自 `/home/tstj/桌面/tools/gtest`） |
| `lcov/` | lcov / genhtml 覆盖率工具（来自 `/home/tstj/桌面/tools/lcov`） |
| `stubs/` | 参考 `unit_test/tests/cdi_br24h128/stubs` 的 mock / 头文件 shadow 模板，仅作为后续补充时的参考资料，生成时不复制 |
| `Makefile.template` | 每个源文件测试目录的 Makefile 模板 |
| `run.sh.template` | build + gtest + coverage 执行脚本模板 |
| `单元测试用例模板.xlsx` | 单元测试报告导出模板（V1.1）：封面、修改控制、简介、Outline、Summary results of software、Software Unit Verfication A、覆盖率统计与 M01 用例表；导出时每个源文件复制一张 Module 表并填写数据（页签命名为 `M01_<源文件名>`，没有测试的文件也生成一张保留空白数据行的空表），填写模板统计区与 Summary results of software（Unit 填 Module sheet 名、File 填源文件名、Review/Verification Conclusion 填 `Pass`、Function name 填被测源文件中的全部函数名、是否与特定功能相关填 `No`、测试结论按用例结果填写、综合结论综合评审 / 验证 / 测试结论填写、其余未填单元格在有数据的行填 `-`（空行不补）；各数据表按实际内容行数自动增删模板行，最少保留 5 行），同时按 Module 层级填写 Outline「2.2 Test object」（C=类别、D:G=器件、H=源文件名、I=单元测试 sheet 名、J:R=被测函数，包含空测试文件）并删除多余模块行，不再新建工作簿 |

报告页面还提供「下载产物」：后端接口 `POST /api/casegen/unit-report/export-artifacts` 打包 zip（只含三部分：`01_测试用例与测试报告/` 下的用例 / 报告两个 xlsx、`02_coverage_html/<单元相对目录>/` 下的各单元 coverage HTML、`03_未覆盖报告/未覆盖报告.md`、`04_测试代码/<单元相对目录>/` 下的测试代码与 `Makefile` / `run.sh` 以及 `04_测试代码/tools/` 下的 gtest / lcov 工具链（解压后可在单元目录直接 `bash run.sh`）；测试代码部分不包含 `doc/`、`build/` 与 `AI_PROMPT.md`）。

报告页面另提供「下载未覆盖报告」：后端接口 `POST /api/casegen/unit-report/export-uncovered` 会把测试目录下所有单元的 `doc/UNCOVERED_REPORT.md` 整合成一份 Markdown（含全部单元概要表与各单元原始报告，未生成的单元也会列出提示）。

## 生成时的复制规则

- 项目内的 `gtest/`、`lcov/` 会复制到用户指定的测试目录根下的 `tools/`，生成出来的每个测试目录通过相对路径 `../../..` 引用它。
- 测试目录根会生成一份 `AI_PROMPT.md` 总览提示词，列出全部被测源文件和对应测试目录。
- 每个源文件生成一个测试目录：`<编号>_<类别>/<编号>_<器件>/<编号>_<源文件主名>/`，内部包含：
  - `mirror/`：源文件与源文件同目录、同主文件名的头文件
  - `Makefile`：由 `Makefile.template` 渲染
  - `test_<源文件主名>.cpp`：空文件，后续补充 gtest 代码
  - `AI_PROMPT.md`：交给 AI 工具的单文件提示词，只基于测试目录内 `mirror/` 的被测代码编写用例（不提供源码项目路径，缺失头文件在 `stubs/` 中建立 shadow 头文件）、stubs 与高覆盖率要求、static 函数 direct-call wrappers（`UT_*` / `UT_Addr_*`，`UNIT_TEST_ENABLED` + `LCOV_EXCL_START/STOP`）、每个用例固定的 Case 注释格式，以及最终必须生成的固定格式 `doc/UNCOVERED_REPORT.md` 未覆盖部分报告
  - `stubs/`：只创建空目录，不预置文件，后续按源文件依赖补充
  - `doc/`：只创建空目录，运行 `make test` / `make coverage` / `run.sh` 后存放 gtest XML、执行日志、覆盖率 summary 与 HTML 报告
  - `run.sh`：由 `run.sh.template` 渲染
- 已存在的文件一律跳过，不覆盖用户后续补充或修改的内容。

## 模板占位符

`Makefile.template` / `run.sh.template` 使用 `{{KEY}}` 占位符，由后端在生成时替换：

`ROOT_REL`、`SOURCE_NAME`、`SOURCE_STEM`、`CATEGORY`、`CATEGORY_INDEX`、
`DEVICE`、`DEVICE_INDEX`、`FILE_INDEX`、`UUT_COMPILER`、`UUT_FLAGS`。

项目特有的 include 路径 / 宏不固化进模板：构建时通过 `EXTRA_INCLUDES` / `EXTRA_DEFINES`
传入，或直接修改生成的 `Makefile`。

修改模板后重新生成测试目录即可对新目录生效；已生成目录中的旧文件不会被覆盖。
