"""
集成测试用例模块 API 路由。

集成测试不再按 Module 划分。向导流程简化为：

    扫描源码目录 → 勾选参与集成的源文件 → 生成一个集成测试目录

测试目录直接使用用户指定的路径，目录内包含：

- ``mirror/``：所选源文件（保留源码目录下的相对路径）及同主文件名头文件；
- ``Makefile`` / ``run.sh`` / ``stubs/`` / ``doc/`` / ``AI_PROMPT.md``；
- ``tools/``：与单元测试模块共用的 gtest 工具链。

用例重点验证所选源文件之间的接口、调用链、数据流与错误传播。
集成测试不要求覆盖率与未覆盖报告：执行页解析 doc/ 下的 gtest XML
与日志产物，支持在线预览与打开产物。
"""
from __future__ import annotations

import asyncio
import os
import threading
import time
import urllib.parse

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel

from app.api.casegen_routes import (
    _BACKEND_ROOT,
    _MAX_DIVIDE_FILES,
    _collect_divide_files,
    _copy_file_if_absent,
    _copy_tree_if_absent,
    _relative_posix,
    _resolve_source_dir,
    _resolve_test_dir,
    _sanitize_path_component,
    _same_stem_headers,
    _write_text_if_absent,
)
from app.api.unit_run_routes import (
    _ARCHIVE_CHUNK_BYTES,
    _archive_root_name,
    _assert_case_in_project,
    _build_case_info,
    _clear_case_artifacts,
    _iso,
    _looks_like_case_dir,
    _normalize_scan_root,
    _parse_case_report,
    _project_test_root,
    _read_artifact_text,
    _register_root,
    _resolve_case_directory,
    _resolve_existing_dir,
    _run_case_script,
    _scan_test_root,
    _write_directory_archive,
)

router = APIRouter(prefix="/integration-test")

_TEMPLATE_ROOT = os.path.join(_BACKEND_ROOT, "app", "templates", "integration_test")
# gtest 工具链与单元测试模块共用，避免重复存放几十 MB 的二进制文件
_TOOLS_TEMPLATE_ROOT = os.path.join(_BACKEND_ROOT, "app", "templates", "unit_test")

# 正在执行的用例目录（避免同一用例被重复点击运行）
_running_cases: dict[str, float] = {}
_running_lock = threading.Lock()


# ============================================================================
# 源码扫描（复用单元测试模块）
# ============================================================================

class ScanSourceDirectoryRequest(BaseModel):
    """被测源码目录扫描请求，path 为后端所在机器上的本地路径。"""
    path: str


@router.post("/source-scan")
async def scan_integration_source_directory(req: ScanSourceDirectoryRequest):
    """扫描被测源码目录，识别其中的代码文件。"""
    # 扫描逻辑与单元测试完全一致，直接复用单元测试接口，保证文件识别规则一致
    from app.api.casegen_routes import scan_unit_test_source_directory
    return await scan_unit_test_source_directory(req)


# ============================================================================
# 生成单个集成测试目录（不再划分 Module）
# ============================================================================

class GenerateIntegrationScaffoldRequest(BaseModel):
    """把所选源文件作为一个集成测试套件，生成到指定测试目录。"""
    source_directory: str
    test_directory: str
    files: list[str] = []


def _render_integration_template(name: str, replacements: dict[str, str]) -> str:
    template_path = os.path.join(_TEMPLATE_ROOT, name)
    try:
        with open(template_path, "r", encoding="utf-8") as handle:
            content = handle.read()
    except OSError as exc:
        raise RuntimeError(f"读取集成测试模板失败 {template_path}: {exc}") from exc
    for key, value in replacements.items():
        content = content.replace("{{" + key + "}}", value)
    return content


def _plan_integration_suite(root: str, selected_files: list[str]) -> dict:
    """校验所选源文件，返回单个集成测试目录的生成计划。"""
    if not selected_files:
        raise HTTPException(
            status_code=400,
            detail="请先选择参与集成测试的源文件",
        )

    valid_files, invalid_files = _collect_divide_files(root, selected_files)
    if invalid_files:
        raise HTTPException(
            status_code=400,
            detail=f"以下文件在扫描后已不存在: {', '.join(invalid_files[:5])}",
        )
    if not valid_files:
        raise HTTPException(status_code=400, detail="请先选择参与集成测试的源文件")
    if len(valid_files) > _MAX_DIVIDE_FILES:
        raise HTTPException(
            status_code=400,
            detail=(
                f"一次最多为 {_MAX_DIVIDE_FILES} 个源文件生成集成测试目录，"
                f"当前选了 {len(valid_files)} 个，请缩小选择范围"
            ),
        )

    source_entries: list[dict] = []
    header_entries: list[dict] = []
    seen_headers: set[str] = set()
    for item in valid_files:
        relative = item["relative_path"]
        source_path = os.path.join(root, relative)
        source_entries.append({"relative": relative, "path": source_path})
        for header_path in _same_stem_headers(source_path):
            header_relative = _relative_posix(root, header_path)
            if header_relative in seen_headers:
                continue
            seen_headers.add(header_relative)
            header_entries.append({"relative": header_relative, "path": header_path})

    suite_name = os.path.basename(root.rstrip(os.sep)) or "integration"
    suite_stem = _sanitize_path_component(
        suite_name, "integration", max_length=100
    )

    return {
        "suite_name": suite_name,
        "suite_stem": suite_stem,
        "files": [item["relative"] for item in source_entries],
        "source_entries": source_entries,
        "header_entries": header_entries,
        "file_count": len(source_entries),
    }


def _build_integration_ai_prompt(test_root: str, plan: dict) -> str:
    """生成交给 AI 工具的单个集成测试套件提示词（仅基于测试目录内的被测代码）。"""
    test_root_abs = test_root.replace(os.sep, "/")

    file_rows = "\n".join(
        f"- `mirror/{entry['relative']}`"
        for entry in plan["source_entries"]
    )

    return f"""# 集成测试用例生成提示词

你是一名熟悉 C/C++ 集成测试、模块接口验证和桩（stub/mock）设计的测试工程师。
请在当前测试目录内，根据 `mirror/` 中已提供的被测代码编写集成测试，验证文件之间的接口、调用链、数据流与错误传播，并保证可以直接构建执行。

## 1. 任务上下文

- 测试套件：`{plan['suite_name']}`
- 被测源文件（共 {plan['file_count']} 个，均位于本测试目录的 `mirror/` 下）：
{file_rows}
- 目标测试文件：`{test_root_abs}/test_{plan['suite_stem']}.cpp`（当前为空）
- 桩 / mock 目录：`{test_root_abs}/stubs/`（当前为空）
- Makefile：`{test_root_abs}/Makefile`（递归编译 `mirror/` 下全部 .c/.cc/.cpp/.cxx 与 `stubs/*.c`）
- 构建 / 执行脚本：`{test_root_abs}/run.sh`
- 测试产物目录：`{test_root_abs}/doc/`
- 内置工具链：`{test_root_abs}/tools/gtest`
- 只依据本测试目录内的代码编写用例：不要访问、查找或依赖测试目录之外的任何源码目录；缺少的依赖头文件按第 2 节自行补齐。
- `mirror/` 中的业务代码必须保持原样；只允许在文件末尾追加 `#ifdef INTEGRATION_TEST_ENABLED` 的 UT Helper 块（如确实需要访问 static 函数）。

## 2. 工作步骤

1. 通读 `mirror/` 中的全部源文件及同目录头文件，识别：
   - 每个源文件对外暴露的函数 / 接口；
   - 源文件之间的调用链、共享数据结构、回调与状态流转；
   - 对外部硬件、OS、SDK、其它模块的依赖点。
2. 根据 `#include` 与实际调用关系补齐缺失的头文件，**所有构建需要的头文件都必须位于本测试目录内**，不能引用测试目录之外的路径：
   - `mirror/` 中已有同主文件名头文件的直接使用。
   - 其余头文件按代码中的使用方式在 `stubs/` 中建立同名 shadow 头文件，声明被测代码实际用到的类型、宏与函数原型；保持与 `#include` 相同的相对路径结构，必要时调整 `EXTRA_INCLUDES` / `INCLUDES` 中的 `-I` 参数。
   - 不得把测试目录外的源码或头文件复制进测试目录以外的位置，也不要修改源码项目中的任何文件。
3. 对外部依赖（硬件寄存器、OS 调用、SDK、其它模块函数等）在 `stubs/` 中编写最小可用桩；所选源文件之间的调用应尽量使用真实实现。
4. 设计并编写集成测试用例。对每个对外接口，只需要有一条正常用例（`功能/Function`）和一条异常用例（`异常/Exception`），不要为同一接口额外增加同类用例，也不要遗漏正常或异常用例。用例编写时重点验证：
   - 正常用例验证初始化 → 配置 → 正常处理 → 关闭等完整链路，以及所选源文件之间的接口契约（返回值、输出参数、共享状态、回调顺序与计数）；
   - 异常用例验证参数校验、边界值、空指针、非法参数、错误码与失败分支在文件之间的传播，以及资源释放与重复调用。
5. 在 `test_{plan['suite_stem']}.cpp` 中编写 gtest 用例。每个用例验证一个明确的集成行为，使用有效的 `EXPECT_*` / `ASSERT_*` 断言；不写空测试，不依赖真实硬件、网络、sleep 或不确定时序。每个 `TEST` / `TEST_F` 正上方必须按第 4 节的固定格式添加用例注释块。
6. 执行 `bash run.sh`，根据 `doc/build.log`、`doc/test_execution.log` 与 `doc/test_results.xml` 修复编译 / 链接 / 断言问题，并迭代补充用例，直到全部测试通过。
7. 不要通过跳过测试或空断言伪造通过结果。

## 3. static 函数 direct-call wrapper（如需要）

如果某个源文件包含文件作用域 `static` 函数且集成场景必须直接调用，可在对应 `mirror` 源文件末尾追加 UT Helper 块：

- 使用 `#ifdef INTEGRATION_TEST_ENABLED ... #endif` 包裹。
- 为每个需要调用的 static 函数提供 `UT_<原函数名>` wrapper，参数与原函数一致，只做参数透传和返回值转换。
- 多个源文件中的 wrapper 名称必须唯一（可加文件名前缀避免重名）。
- Makefile 已定义 `-DINTEGRATION_TEST_ENABLED`；wrapper 必须定义在原 static 函数之后。

## 4. 每个用例必须带固定格式注释

每个 `TEST` / `TEST_F` **正上方**必须写一个完整的 `CASE_BEGIN` / `CASE_END` 注释块。字段顺序和字段名不能改，每行只写一个字段，值必须是单行；缺失或不适用时填 `N/A`。后续程序会按这个格式解析，因此不要省略字段、不要合并字段、不要在块内写其他内容。

```cpp
// CASE_BEGIN
// Test Class: <被测代码的类名；没有类则按被测源文件名和所属路径推测 model 名>
// Test API: <测试接口>
// Test Case ID: <测试用例 ID>
// Test Case: <测试用例名称>
// Test Case Types: <用例类型，只能是 功能/Function 或 异常/Exception>
// Test method: <固定填写 Interface test/接口测试>
// Test case design method: <异常测试填 Analysis of boundary values/边界值分析，功能测试填 Requirements-based test/基于需求的测试>
// precondition: <前置条件，单行>
// Test Procedure: <测试步骤，单行；必要时用 \\n 表示换行>
// Expect Result: <预期结果，单行；必要时用 \\n 表示换行>
// Automation: <是否可以自动化，如 是 / 否 / 部分>
// Test Module: <被测模块，根据被测源文件名和所属路径推测，只能从 Serializer / Deserializer / EEPROM / Camera Module / PMIC / LED / nvsipl_camera / Camera Security 中选择>
// CASE_END
TEST_F(ExampleSuite, ExampleCase) {{
    // ...
}}
```

- 字段顺序固定为：`Test Class` → `Test API` → `Test Case ID` → `Test Case` → `Test Case Types` → `Test method` → `Test case design method` → `precondition` → `Test Procedure` → `Expect Result` → `Automation` → `Test Module`，不得增删、改名或调换顺序。
- `Test Class` 填被测代码的类名；如果没有类，填 model 名（被测模块名），不要再填 gtest 测试套件名。`Test Case` 填测试用例名称（`TEST` / `TEST_F` 的第二个参数），要与实际的 `TEST` / `TEST_F` 名称一致。
- model 名必须根据被测源文件名和所属路径推测，不得根据接口 / 函数名称推测。
- `Test API` 填该用例验证的对外接口 / 函数名。
- `Test Module` 必须根据被测源文件名和所属路径推测，不得根据接口 / 函数名称推测，且只能从以下列表中选择：`Serializer`、`Deserializer`、`EEPROM`、`Camera Module`、`PMIC`、`LED`、`nvsipl_camera`、`Camera Security`，不得填写其他值。
- `Test Case ID` 在同一文件中必须唯一，建议按 `TC_<模块或文件名>_<序号>` 编号，例如 `TC_cdi_dev_001`。
- `precondition` 填用例执行前需要满足的条件；`Test Procedure` 填主要测试步骤，多个步骤用 `；` 或字面量 `\\n` 连接，保持单行。
- 对于每个接口，`Test Case Types` 只允许填写两种值：`功能/Function` 或 `异常/Exception`，不得填写其他值。
- `Test method` 统一填写 `Interface test/接口测试`，不得填写其他值。
- `Test case design method` 按 `Test Case Types` 填写：`功能/Function` 填 `Requirements-based test/基于需求的测试`；`异常/Exception` 填 `Analysis of boundary values/边界值分析`，不得填写其他值。
- `Automation` 按实际情况填写，取值保持简短。
- `Test Procedure` 和 `Expect Result` 如果包含换行，请用字面量 `\\n` 转义，保证字段仍然只有一行。

## 5. 修改范围

- 只修改本测试目录内的 `test_{plan['suite_stem']}.cpp`、`stubs/`、必要的 include 路径和 Makefile 编译参数。
- `mirror/` 中的生产代码不得改动；唯一允许的修改是第 3 节规定的 `INTEGRATION_TEST_ENABLED` UT Helper 块。
- 不要访问或修改测试目录之外的任何源码 / 文件；不要依赖外部源码目录参与编译。
- 不要删除 `doc/` 产物，不要改动 `tools/` 工具链。
- 完成后运行 `bash run.sh`，确认 build 与 gtest 全部成功，并在最终回复中给出测试结果和产物路径。
"""


def _generate_integration_test_scaffold(
    root: str,
    test_root: str,
    plan: dict,
) -> dict:
    """在测试目录根下创建一个集成测试套件；已存在文件一律跳过。"""
    os.makedirs(test_root, exist_ok=True)
    created: list[str] = []
    skipped: list[str] = []
    tools_created: list[str] = []
    tools_skipped: list[str] = []

    # 1) 把项目内置的 gtest 工具复制到测试目录根下（与单元测试共用）
    for tool_name in ("gtest",):
        tool_src = os.path.join(_TOOLS_TEMPLATE_ROOT, tool_name)
        tool_dst = os.path.join(test_root, "tools", tool_name)
        _copy_tree_if_absent(tool_src, tool_dst, test_root, tools_created, tools_skipped)

    mirror_dir = os.path.join(test_root, "mirror")
    stubs_dir = os.path.join(test_root, "stubs")
    doc_dir = os.path.join(test_root, "doc")
    os.makedirs(mirror_dir, exist_ok=True)
    os.makedirs(stubs_dir, exist_ok=True)
    os.makedirs(doc_dir, exist_ok=True)

    mirror_files: list[str] = []
    # 保留源码目录下的相对路径，避免不同目录中的同名文件互相覆盖
    for entry in plan["source_entries"] + plan["header_entries"]:
        target = os.path.join(mirror_dir, entry["relative"])
        if _copy_file_if_absent(entry["path"], target):
            created.append(_relative_posix(test_root, target))
        else:
            skipped.append(_relative_posix(test_root, target))
        mirror_files.append(_relative_posix(test_root, target))

    makefile_path = os.path.join(test_root, "Makefile")
    makefile_content = _render_integration_template("Makefile.template", {
        "SUITE_NAME": plan["suite_name"],
        "SUITE_STEM": plan["suite_stem"],
        "SOURCE_COUNT": str(plan["file_count"]),
    })
    _write_text_if_absent(makefile_path, makefile_content, test_root, created, skipped)

    test_file_path = os.path.join(test_root, f"test_{plan['suite_stem']}.cpp")
    _write_text_if_absent(test_file_path, "", test_root, created, skipped)

    prompt_path = os.path.join(test_root, "AI_PROMPT.md")
    prompt_content = _build_integration_ai_prompt(test_root, plan)
    _write_text_if_absent(prompt_path, prompt_content, test_root, created, skipped)

    script_path = os.path.join(test_root, "run.sh")
    script_content = _render_integration_template("run.sh.template", {
        "SUITE_NAME": plan["suite_name"],
        "SUITE_STEM": plan["suite_stem"],
    })
    if not os.path.exists(script_path):
        _write_text_if_absent(script_path, script_content, test_root, created, skipped)
        os.chmod(script_path, 0o755)
    else:
        skipped.append(_relative_posix(test_root, script_path))

    return {
        "test_directory": test_root,
        "prompt_file": _relative_posix(test_root, prompt_path),
        "source_directory": root,
        "suite_name": plan["suite_name"],
        "file_count": plan["file_count"],
        "directory_count": 1,
        "files": plan["files"],
        "mirror_files": mirror_files,
        "test_file": _relative_posix(test_root, test_file_path),
        "makefile": _relative_posix(test_root, makefile_path),
        "stubs_directory": _relative_posix(test_root, stubs_dir),
        "doc_directory": _relative_posix(test_root, doc_dir),
        "script": _relative_posix(test_root, script_path),
        "tools_directory": "tools",
        "tools_copied": bool(tools_created),
        "tools_file_count": len(tools_created),
        "created_files": created,
        "skipped_files": skipped,
    }


@router.post("/generate-scaffold")
async def generate_integration_test_scaffold(req: GenerateIntegrationScaffoldRequest):
    """把所选源文件生成为一个集成测试目录，不再进行 Module 划分。"""
    root = _resolve_source_dir(req.source_directory)
    test_root = _resolve_test_dir(req.test_directory)
    try:
        if os.path.commonpath([root, test_root]) == root:
            raise HTTPException(
                status_code=400,
                detail="测试目录不能与源码目录相同或位于其内部，请选择源码目录之外的路径",
            )
    except ValueError:
        pass

    plan = _plan_integration_suite(root, req.files)

    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(
            None,
            _generate_integration_test_scaffold,
            root,
            test_root,
            plan,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"生成集成测试目录失败: {exc}",
        ) from exc

    return result


# ============================================================================
# 执行：扫描 / 运行 / 清除 / 报告
# ============================================================================

class ScanIntegrationTestTreeRequest(BaseModel):
    directory: str = ""
    project_id: str = ""


class RunIntegrationTestCaseRequest(BaseModel):
    case_directory: str
    extra_includes: str = ""
    extra_defines: str = ""
    project_id: str = ""


class ClearIntegrationTestCaseRequest(BaseModel):
    case_directory: str
    project_id: str = ""


class IntegrationArtifactTextRequest(BaseModel):
    case_directory: str
    name: str
    project_id: str = ""


def _walk_mirror_files(mirror_dir: str) -> list[str]:
    """列出 mirror 下全部源文件 / 头文件，保留相对路径。"""
    if not os.path.isdir(mirror_dir):
        return []
    files: list[str] = []
    for dirpath, dirnames, filenames in os.walk(mirror_dir):
        dirnames.sort()
        for filename in sorted(filenames):
            path = os.path.join(dirpath, filename)
            files.append(_relative_posix(mirror_dir, path))
    return files


def _scan_integration_root(root: str) -> dict:
    """扫描单个集成测试目录；兼容旧的 类别/器件/用例 目录结构。"""
    if not _looks_like_case_dir(root):
        return _scan_test_root(root, "集成", include_coverage=False)

    token = _register_root(root)
    suite_name = os.path.basename(root.rstrip(os.sep)) or "integration"
    info = _build_case_info(
        root, "集成测试", "", suite_name, "", root, token,
        include_coverage=False)
    info["source_files"] = _walk_mirror_files(os.path.join(root, "mirror"))
    info["relative_directory"] = "."

    summary = info["summary"]
    totals = {
        "case_count": 1,
        "script_count": 1 if info["has_script"] else 0,
        "report_count": 1 if summary["has_report"] else 0,
        "tests": summary["tests"],
        "passed": summary["passed"],
        "failed": summary["failed"],
        "skipped": summary["skipped"],
        "uncovered": 0,
    }
    return {
        "directory": root,
        "root_token": token,
        "categories": [{
            "name": "集成测试",
            "number": "",
            "label": "集成测试",
            "devices": [{
                "name": suite_name,
                "number": "",
                "label": suite_name,
                "cases": [info],
            }],
        }],
        "totals": totals,
        "scanned_at": _iso(time.time()),
    }


@router.post("/scan")
async def scan_integration_test_tree(req: ScanIntegrationTestTreeRequest):
    """扫描集成测试目录，返回单个集成测试套件及其产物摘要。带 project_id 时使用项目绑定目录。"""
    if req.project_id:
        root = _project_test_root(req.project_id, "integration", "集成")
    else:
        root = _normalize_scan_root(_resolve_existing_dir(req.directory))
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _scan_integration_root, root)


@router.post("/run")
async def run_integration_test_case(req: RunIntegrationTestCaseRequest):
    """执行用例目录内的 run.sh（build + gtest）。"""
    if req.project_id:
        _assert_case_in_project(req.project_id, "integration", "集成", req.case_directory)
    root, case_path = _resolve_case_directory(req.case_directory, "集成")
    if not os.path.isfile(os.path.join(case_path, "run.sh")):
        raise HTTPException(status_code=400, detail="该用例目录缺少 run.sh，无法运行")

    with _running_lock:
        if case_path in _running_cases:
            raise HTTPException(status_code=409, detail="该用例正在运行，请等待本次执行结束")
        _running_cases[case_path] = time.time()

    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(
            None, _run_case_script, case_path,
            req.extra_includes, req.extra_defines,
        )
    finally:
        with _running_lock:
            _running_cases.pop(case_path, None)

    token = _register_root(root)
    result["report"] = await loop.run_in_executor(
        None, _parse_case_report, case_path, root, token, False)
    return result


@router.post("/clear")
async def clear_integration_test_case(req: ClearIntegrationTestCaseRequest):
    """清除集成测试用例的构建产物与报告产物（build/ 与 doc/）。"""
    if req.project_id:
        _assert_case_in_project(req.project_id, "integration", "集成", req.case_directory)
    root, case_path = _resolve_case_directory(req.case_directory, "集成")
    with _running_lock:
        if case_path in _running_cases:
            raise HTTPException(status_code=409, detail="该用例正在运行，无法清除产物")
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(None, _clear_case_artifacts, case_path)
    token = _register_root(root)
    result["report"] = await loop.run_in_executor(
        None, _parse_case_report, case_path, root, token, False)
    return result


@router.get("/report")
async def get_integration_test_case_report(case_directory: str, project_id: str = ""):
    """解析指定用例目录 doc/ 下的 gtest XML 与日志产物。"""
    if project_id:
        _assert_case_in_project(project_id, "integration", "集成", case_directory)
    root, case_path = _resolve_case_directory(case_directory, "集成")
    token = _register_root(root)
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        None, _parse_case_report, case_path, root, token, False)


@router.post("/artifact-text")
async def get_integration_test_artifact_text(req: IntegrationArtifactTextRequest):
    """读取 doc/ 下单个产物文件内容（用于日志 / XML / Markdown 在线预览）。"""
    if req.project_id:
        _assert_case_in_project(req.project_id, "integration", "集成", req.case_directory)
    _root, case_path = _resolve_case_directory(req.case_directory, "集成")
    content = _read_artifact_text(case_path, req.name)
    return PlainTextResponse(content, media_type="text/plain; charset=utf-8")


class ArchiveIntegrationTestRequest(BaseModel):
    """把整个集成测试目录打包为 zip 下载。"""
    directory: str = ""


@router.post("/archive")
async def archive_integration_test_directory(req: ArchiveIntegrationTestRequest):
    """把传入路径下的整个集成测试套件目录打成 zip 返回。

    传入测试目录根或用例目录均可（内部 doc/ build/ mirror/ stubs/ 会自动回到用例目录）；
    zip 内保留相对目录结构并带顶层目录名，跳过符号链接。
    """
    root = _normalize_scan_root(_resolve_existing_dir(req.directory, "集成测试套件目录"))
    arc_root = _archive_root_name(root)
    loop = asyncio.get_running_loop()
    archive = await loop.run_in_executor(None, _write_directory_archive, root, arc_root)
    zip_name = f"{arc_root}.zip"
    quoted = urllib.parse.quote(zip_name)
    headers = {
        "Content-Disposition": (
            f"attachment; filename=\"integration_test_suite.zip\"; filename*=UTF-8''{quoted}"
        ),
        "Cache-Control": "no-store",
    }

    def _iter_archive():
        try:
            while True:
                chunk = archive.read(_ARCHIVE_CHUNK_BYTES)
                if not chunk:
                    break
                yield chunk
        finally:
            archive.close()

    return StreamingResponse(
        _iter_archive(), media_type="application/zip", headers=headers
    )
