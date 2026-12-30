"""集成测试用例：不划分 Module，把所有所选源文件生成到一个测试目录。

覆盖：测试目录根即集成测试套件 / mirror 保留源码相对路径（含同名文件）/
同主文件名头文件 / Makefile 递归编译 mirror 全部源文件 / 空白 test 文件 /
空的 stubs / doc 产物目录 / run.sh / 内置 tools 复用 / 已存在文件不覆盖 /
扫描识别为单个集成测试用例。
"""
import asyncio
import os
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

_HERE = Path(__file__).resolve().parent
_BACKEND_DIR = _HERE.parent
sys.path.insert(0, str(_BACKEND_DIR))

from app.api.integration_routes import (  # noqa: E402
    GenerateIntegrationScaffoldRequest,
    IntegrationArtifactTextRequest,
    ScanIntegrationTestTreeRequest,
    _generate_integration_test_scaffold,
    _plan_integration_suite,
    _scan_integration_root,
    generate_integration_test_scaffold,
    get_integration_test_artifact_text,
    get_integration_test_case_report,
    scan_integration_test_tree,
)


def _make_source_tree(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "lib").mkdir()
    (root / "power").mkdir()
    (root / "lib" / "cdi_dev.c").write_text(
        "int dev_init(void) { return 0; }\n"
    )
    (root / "lib" / "cdi_dev.h").write_text("int dev_init(void);\n")
    (root / "power" / "cdi_dev.c").write_text(
        "int dev_power_on(void) { return 0; }\n"
    )
    (root / "power" / "cdi_dev.h").write_text("int dev_power_on(void);\n")
    (root / "unrelated.h").write_text("/* not same stem */\n")


def _selected() -> list[str]:
    return ["lib/cdi_dev.c", "power/cdi_dev.c"]


def test_plan_is_single_suite_with_relative_paths_and_headers(tmp_path):
    source = tmp_path / "src"
    _make_source_tree(source)
    plan = _plan_integration_suite(str(source), _selected())

    assert plan["suite_name"] == "src"
    assert plan["suite_stem"] == "src"
    assert plan["file_count"] == 2
    assert plan["files"] == ["lib/cdi_dev.c", "power/cdi_dev.c"]
    assert [entry["relative"] for entry in plan["source_entries"]] == [
        "lib/cdi_dev.c",
        "power/cdi_dev.c",
    ]
    assert [entry["relative"] for entry in plan["header_entries"]] == [
        "lib/cdi_dev.h",
        "power/cdi_dev.h",
    ]


def test_plan_rejects_empty_and_missing_files(tmp_path):
    source = tmp_path / "src"
    _make_source_tree(source)

    with pytest.raises(HTTPException) as empty:
        _plan_integration_suite(str(source), [])
    assert empty.value.status_code == 400
    assert "请先选择" in empty.value.detail

    with pytest.raises(HTTPException) as missing:
        _plan_integration_suite(
            str(source), ["lib/cdi_dev.c", "lib/not_exists.c"]
        )
    assert missing.value.status_code == 400
    assert "扫描后已不存在" in missing.value.detail


def test_generate_creates_one_suite_at_test_root_and_is_idempotent(tmp_path):
    source = tmp_path / "src"
    test_root = tmp_path / "tests"
    _make_source_tree(source)
    plan = _plan_integration_suite(str(source), _selected())
    result = _generate_integration_test_scaffold(str(source), str(test_root), plan)

    assert result["directory_count"] == 1
    assert result["file_count"] == 2
    assert result["suite_name"] == "src"
    assert result["test_directory"] == str(test_root)
    assert result["tools_copied"] is True
    assert (test_root / "tools" / "gtest" / "include" / "gtest" / "gtest.h").is_file()
    # 集成测试不需要覆盖率，只复制 gtest 工具链
    assert not (test_root / "tools" / "lcov").exists()

    # 测试目录根就是集成测试套件，mirror 保留源码相对路径
    assert (test_root / "mirror" / "lib" / "cdi_dev.c").is_file()
    assert (test_root / "mirror" / "lib" / "cdi_dev.h").is_file()
    assert (test_root / "mirror" / "power" / "cdi_dev.c").is_file()
    assert (test_root / "mirror" / "power" / "cdi_dev.h").is_file()
    assert not (test_root / "mirror" / "unrelated.h").exists()

    test_file = test_root / "test_src.cpp"
    assert test_file.is_file()
    assert test_file.read_text() == ""

    prompt_file = test_root / "AI_PROMPT.md"
    assert prompt_file.is_file()
    prompt = prompt_file.read_text()
    # 提示词不再暴露源码目录，只让 AI 根据测试目录内的被测代码编写集成测试
    assert str(source) not in prompt
    assert "源码项目根目录" not in prompt
    assert "lib/cdi_dev.c" in prompt
    assert "power/cdi_dev.c" in prompt
    assert "mirror/lib/cdi_dev.c" in prompt
    assert "集成测试" in prompt
    assert "调用链" in prompt
    assert "错误码与失败分支在文件之间的传播" in prompt
    assert "stubs/" in prompt
    assert "INTEGRATION_TEST_ENABLED" in prompt
    assert "UT_<原函数名>" in prompt
    # 每个用例正上方的固定格式注释块：字段与顺序固定
    assert "## 4. 每个用例必须带固定格式注释" in prompt
    assert "// CASE_BEGIN" in prompt
    assert "// CASE_END" in prompt
    expected_fields = [
        "// Test Class:",
        "// Test API:",
        "// Test Case ID:",
        "// Test Case:",
        "// Test Case Types:",
        "// Test method:",
        "// Test case design method:",
        "// precondition:",
        "// Test Procedure:",
        "// Expect Result:",
        "// Automation:",
        "// Test Module:",
    ]
    positions = [prompt.index(field) for field in expected_fields]
    assert positions == sorted(positions)
    # 不再出现 Module / 器件划分概念
    assert "Module 类别" not in prompt
    assert "器件：" not in prompt
    # 集成测试不要求覆盖率与未覆盖报告
    for keyword in ("coverage", "lcov", "LCOV", "UNCOVERED_REPORT", "覆盖率"):
        assert keyword not in prompt
    # 每个接口的用例类型只允许「功能/Function」与「异常/Exception」
    assert "// Test Case Types: <用例类型，只能是 功能/Function 或 异常/Exception>" in prompt
    assert "`Test Case Types` 只允许填写两种值：`功能/Function` 或 `异常/Exception`" in prompt
    # 测试方法统一为「Interface test/接口测试」
    assert "// Test method: <固定填写 Interface test/接口测试>" in prompt
    assert "`Test method` 统一填写 `Interface test/接口测试`" in prompt
    # 被测模块只能从固定列表中选择
    modules = [
        "Serializer", "Deserializer", "EEPROM", "Camera Module",
        "PMIC", "LED", "nvsipl_camera", "Camera Security",
    ]
    assert "// Test Module: <被测模块，根据被测源文件名和所属路径推测，只能从 " + " / ".join(modules) + " 中选择>" in prompt
    assert "`Test Module` 必须根据被测源文件名和所属路径推测，不得根据接口 / 函数名称推测，且只能从以下列表中选择：" + "、".join(f"`{item}`" for item in modules) in prompt
    # 设计方法按用例类型固定取值
    assert "// Test case design method: <异常测试填 Analysis of boundary values/边界值分析，功能测试填 Requirements-based test/基于需求的测试>" in prompt
    assert "`功能/Function` 填 `Requirements-based test/基于需求的测试`；`异常/Exception` 填 `Analysis of boundary values/边界值分析`" in prompt
    # 每个接口只需要一条正常用例和一条异常用例
    assert "对每个对外接口，只需要有一条正常用例（`功能/Function`）和一条异常用例（`异常/Exception`）" in prompt
    # Test Class 填类名，没有类时填 model 名
    assert "// Test Class: <被测代码的类名；没有类则按被测源文件名和所属路径推测 model 名>" in prompt
    assert "`Test Class` 填被测代码的类名；如果没有类，填 model 名（被测模块名），不要再填 gtest 测试套件名" in prompt
    assert "model 名必须根据被测源文件名和所属路径推测，不得根据接口 / 函数名称推测" in prompt

    makefile = (test_root / "Makefile").read_text()
    assert "UT_ROOT   := ." in makefile
    assert "MIRROR_DIR := mirror" in makefile
    assert "find $(MIRROR_DIR) -type f -name '*.c'" in makefile
    assert "test_src" in makefile
    assert "$(TOOLS_DIR)/gtest/include" in makefile
    assert "-DUNIT_TEST_ENABLED -DINTEGRATION_TEST_ENABLED" in makefile
    for keyword in ("lcov", "LCov", "LCOV", "genhtml", "--coverage", "coverage", "html"):
        assert keyword not in makefile
    assert "$(OBJ_DIR)/uut_c/%.o" in makefile
    assert "mkdir -p $(dir $@)" in makefile
    assert "SDK_ROOT" not in makefile

    run_script = test_root / "run.sh"
    assert run_script.is_file()
    assert os.access(run_script, os.X_OK)
    run_content = run_script.read_text()
    assert "build + gtest" in run_content
    assert "test_src.cpp" in run_content
    assert 'DOC_DIR="doc"' in run_content
    assert "doc/test_results.xml" in run_content
    for keyword in ("coverage", "lcov", "UNCOVERED_REPORT", "覆盖率"):
        assert keyword not in run_content
    assert "SDK_ROOT" not in run_content

    assert (test_root / "stubs").is_dir()
    assert list((test_root / "stubs").iterdir()) == []
    assert (test_root / "doc").is_dir()
    assert list((test_root / "doc").iterdir()) == []

    # 用户补充 gtest 代码后重新生成：不覆盖已有文件
    test_file.write_text("// user integration test code\n")
    prompt_file.write_text("# edited prompt\n")
    rerun = _generate_integration_test_scaffold(str(source), str(test_root), plan)
    assert test_file.read_text() == "// user integration test code\n"
    assert prompt_file.read_text() == "# edited prompt\n"
    assert rerun["tools_copied"] is False
    assert "test_src.cpp" in rerun["skipped_files"]
    assert "AI_PROMPT.md" in rerun["skipped_files"]


def test_endpoint_generates_and_rejects_test_dir_inside_source(tmp_path):
    source = tmp_path / "src"
    test_root = tmp_path / "out"
    _make_source_tree(source)
    request = GenerateIntegrationScaffoldRequest(
        source_directory=str(source),
        test_directory=str(test_root),
        files=_selected(),
    )
    result = asyncio.run(generate_integration_test_scaffold(request))
    assert result["test_directory"] == str(test_root)
    assert result["prompt_file"] == "AI_PROMPT.md"
    assert result["file_count"] == 2
    assert result["directory_count"] == 1
    assert result["source_directory"] == str(source)
    assert result["test_file"] == "test_src.cpp"
    assert result["doc_directory"] == "doc"
    assert result["mirror_files"] == [
        "mirror/lib/cdi_dev.c",
        "mirror/power/cdi_dev.c",
        "mirror/lib/cdi_dev.h",
        "mirror/power/cdi_dev.h",
    ]

    inside_request = GenerateIntegrationScaffoldRequest(
        source_directory=str(source),
        test_directory=str(source / "tests"),
        files=_selected(),
    )
    with pytest.raises(HTTPException) as inside:
        asyncio.run(generate_integration_test_scaffold(inside_request))
    assert inside.value.status_code == 400
    assert "不能与源码目录相同或位于其内部" in inside.value.detail


def test_scan_recognizes_single_integration_suite(tmp_path):
    source = tmp_path / "src"
    test_root = tmp_path / "tests"
    _make_source_tree(source)
    plan = _plan_integration_suite(str(source), _selected())
    _generate_integration_test_scaffold(str(source), str(test_root), plan)

    tree = _scan_integration_root(str(test_root))
    assert tree["totals"]["case_count"] == 1
    assert tree["totals"]["script_count"] == 1
    assert tree["categories"][0]["label"] == "集成测试"
    case = tree["categories"][0]["devices"][0]["cases"][0]
    assert case["label"] == "tests"
    assert case["relative_directory"] == "."
    assert case["has_script"] is True
    assert case["test_files"][0]["name"] == "test_src.cpp"
    assert case["test_files"][0]["is_empty"] is True
    assert case["source_files"] == [
        "lib/cdi_dev.c",
        "lib/cdi_dev.h",
        "power/cdi_dev.c",
        "power/cdi_dev.h",
    ]

    result = asyncio.run(
        scan_integration_test_tree(
            ScanIntegrationTestTreeRequest(directory=str(test_root))
        )
    )
    assert result["totals"]["case_count"] == 1


def test_report_and_artifact_text_match_unit_test_detail(tmp_path):
    source = tmp_path / "src"
    test_root = tmp_path / "tests"
    _make_source_tree(source)
    plan = _plan_integration_suite(str(source), _selected())
    _generate_integration_test_scaffold(str(source), str(test_root), plan)

    doc = test_root / "doc"
    doc.mkdir(exist_ok=True)
    (doc / "test_results.xml").write_text(
        '<testsuites tests="1" name="AllTests">'
        '<testsuite name="Suite" tests="1">'
        '<testcase name="Case" classname="Suite" time="0.01" />'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    # 即使目录里残留旧的覆盖率 / 未覆盖报告产物，集成测试也不解析、不展示
    (doc / "coverage_summary.txt").write_text(
        "  lines......: 50.0% (1 of 2 lines)\n", encoding="utf-8")
    (doc / "UNCOVERED_REPORT.md").write_text("# legacy report\n", encoding="utf-8")
    (doc / "build.log").write_text("compiler output\n", encoding="utf-8")

    tree = asyncio.run(scan_integration_test_tree(
        ScanIntegrationTestTreeRequest(directory=str(test_root))
    ))
    assert tree["totals"]["uncovered"] == 0
    case = tree["categories"][0]["devices"][0]["cases"][0]
    assert case["summary"]["uncovered_count"] == 0
    assert case["summary"]["lines_pct"] is None
    assert case["summary"]["html_report_exists"] is False
    report = asyncio.run(get_integration_test_case_report(str(test_root)))
    assert report["test_results"]["totals"]["tests"] == 1
    assert report["coverage"] is None
    assert report["uncovered_report"]["exists"] is False
    assert report["html_report"]["exists"] is False
    artifacts = {item["name"] for item in report["artifacts"]}
    assert {"test_results.xml", "build.log"} <= artifacts
    assert "coverage_summary.txt" not in artifacts
    assert "UNCOVERED_REPORT.md" not in artifacts

    text = asyncio.run(get_integration_test_artifact_text(
        IntegrationArtifactTextRequest(case_directory=str(test_root), name="build.log")
    ))
    assert "compiler output" in text.body.decode("utf-8")


def test_archive_endpoint_returns_zip_without_session_header(tmp_path):
    import io
    import os
    import zipfile
    from fastapi.testclient import TestClient
    from app.main import app

    suite = tmp_path / "integration_suite"
    (suite / "mirror" / "lib").mkdir(parents=True)
    (suite / "stubs").mkdir(parents=True)
    (suite / "doc").mkdir(parents=True)
    (suite / "run.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (suite / "mirror" / "lib" / "a.c").write_text("int a;\n", encoding="utf-8")

    outside = tmp_path / "outside.txt"
    outside.write_text("secret\n", encoding="utf-8")
    os.symlink(outside, suite / "mirror" / "link.txt")

    client = TestClient(app)
    response = client.post(
        "/api/casegen/integration-test/archive",
        json={"directory": str(suite)},
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert "integration_test_suite.zip" in response.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(response.content)) as zf:
        names = set(zf.namelist())
    assert "integration_suite/" in names
    assert "integration_suite/mirror/lib/a.c" in names
    assert "integration_suite/stubs/" in names
    assert "integration_suite/mirror/link.txt" not in names

    # 传入用例内部 doc/ 目录时自动回到所属套件目录
    inner = client.post(
        "/api/casegen/integration-test/archive",
        json={"directory": str(suite / "doc")},
    )
    assert inner.status_code == 200
    with zipfile.ZipFile(io.BytesIO(inner.content)) as zf:
        assert "integration_suite/mirror/lib/a.c" in zf.namelist()

    missing = client.post(
        "/api/casegen/integration-test/archive",
        json={"directory": str(tmp_path / "nope")},
    )
    assert missing.status_code == 400


def test_generate_endpoint_works_without_session_header(tmp_path):
    from fastapi.testclient import TestClient
    from app.main import app

    source = tmp_path / "src"
    test_root = tmp_path / "int_test"
    _make_source_tree(source)

    client = TestClient(app)
    response = client.post(
        "/api/casegen/integration-test/generate-scaffold",
        json={
            "source_directory": str(source),
            "test_directory": str(test_root),
            "files": _selected(),
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["suite_name"] == "src"
    assert body["file_count"] == 2
    assert (test_root / "mirror" / "lib" / "cdi_dev.c").is_file()
    assert (test_root / "mirror" / "power" / "cdi_dev.c").is_file()
    assert (test_root / "AI_PROMPT.md").is_file()
