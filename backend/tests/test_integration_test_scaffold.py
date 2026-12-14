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
    ScanIntegrationTestTreeRequest,
    _generate_integration_test_scaffold,
    _plan_integration_suite,
    _scan_integration_root,
    generate_integration_test_scaffold,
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
    assert (test_root / "tools" / "lcov" / "bin" / "lcov").is_file()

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
    assert str(source) in prompt
    assert "lib/cdi_dev.c" in prompt
    assert "power/cdi_dev.c" in prompt
    assert "mirror/lib/cdi_dev.c" in prompt
    assert "集成测试" in prompt
    assert "调用链" in prompt
    assert "错误码与失败分支在文件之间的传播" in prompt
    assert "stubs/" in prompt
    assert "INTEGRATION_TEST_ENABLED" in prompt
    assert "UT_<原函数名>" in prompt
    # 不再出现 Module / 器件划分概念
    assert "Module 类别" not in prompt
    assert "器件：" not in prompt
    # 集成测试暂不要求生成未覆盖报告
    assert "UNCOVERED_REPORT" not in prompt

    makefile = (test_root / "Makefile").read_text()
    assert "UT_ROOT   := ." in makefile
    assert "MIRROR_DIR := mirror" in makefile
    assert "find $(MIRROR_DIR) -type f -name '*.c'" in makefile
    assert "test_src" in makefile
    assert "$(TOOLS_DIR)/gtest/include" in makefile
    assert "$(TOOLS_DIR)/lcov/bin/lcov" in makefile
    assert "-DUNIT_TEST_ENABLED -DINTEGRATION_TEST_ENABLED" in makefile
    assert "*/$(MIRROR_DIR)/*" in makefile
    assert "$(OBJ_DIR)/uut_c/%.o" in makefile
    assert "mkdir -p $(dir $@)" in makefile
    assert "SDK_ROOT" not in makefile

    run_script = test_root / "run.sh"
    assert run_script.is_file()
    assert os.access(run_script, os.X_OK)
    run_content = run_script.read_text()
    assert "build + gtest + coverage" in run_content
    assert "test_src.cpp" in run_content
    assert 'DOC_DIR="doc"' in run_content
    assert "doc/test_results.xml" in run_content
    assert "coverage/html/index.html" in run_content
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
