"""单元测试用例：按 Module 划分生成固定测试目录模板。

覆盖：三级编号目录 / mirror 源文件与同主文件名头文件 / Makefile /
空白 test 文件 / 空的 stubs / doc 产物目录 / run.sh / 内置 tools 复制，
以及已存在文件不覆盖。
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

from app.api.casegen_routes import (  # noqa: E402
    GenerateUnitTestScaffoldRequest,
    UnitTestScaffoldCategory,
    UnitTestScaffoldDevice,
    _generate_unit_test_scaffold,
    _plan_scaffold_modules,
    generate_unit_test_scaffold,
)


def _make_source_tree(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "cdi_imx728.c").write_text("int add(int a, int b) { return a + b; }\n")
    (root / "cdi_imx728.h").write_text("int add(int a, int b);\n")
    (root / "unrelated.h").write_text("/* not same stem */\n")
    (root / "cdi_pmic.c").write_text("int power;\n")


def _modules(category: str = "serializer") -> list[UnitTestScaffoldCategory]:
    return [
        UnitTestScaffoldCategory(
            category=category,
            devices=[UnitTestScaffoldDevice(name="1.1 imx728v3", files=["cdi_imx728.c"])],
        ),
        UnitTestScaffoldCategory(
            category="PMIC",
            devices=[UnitTestScaffoldDevice(name="max20087", files=["cdi_pmic.c"])],
        ),
    ]


def test_plan_uses_module_numbering_and_same_stem_headers(tmp_path):
    source = tmp_path / "src"
    _make_source_tree(source)
    plans = _plan_scaffold_modules(
        str(source), _modules(), ["cdi_imx728.c", "cdi_pmic.c"], []
    )

    first = plans[0]
    assert first["category"] == "Serializer"
    assert first["category_number"] == 1
    assert first["device"] == "imx728v3"  # 编号前缀被去掉
    assert first["device_number"] == "1.1"
    assert first["file_number"] == "1.1.1"
    assert first["directory_component"] == "1.1.1_cdi_imx728"
    assert first["headers"] == [str(source / "cdi_imx728.h")]

    second = plans[1]
    assert second["category_number"] == 7
    assert second["file_number"] == "7.1.1"


def test_plan_rejects_unassigned_duplicate_and_invalid_category(tmp_path):
    source = tmp_path / "src"
    _make_source_tree(source)

    with pytest.raises(HTTPException) as unassigned:
        _plan_scaffold_modules(
            str(source), _modules(), ["cdi_imx728.c", "cdi_pmic.c"],
            ["cdi_pmic.c"],
        )
    assert unassigned.value.status_code == 400
    assert "未归入器件" in unassigned.value.detail

    duplicate_modules = [
        UnitTestScaffoldCategory(
            category="Serializer",
            devices=[
                UnitTestScaffoldDevice(name="a", files=["cdi_imx728.c"]),
                UnitTestScaffoldDevice(name="b", files=["cdi_imx728.c"]),
            ],
        )
    ]
    with pytest.raises(HTTPException) as duplicate:
        _plan_scaffold_modules(str(source), duplicate_modules, ["cdi_imx728.c"], [])
    assert "重复归入" in duplicate.value.detail

    unknown_modules = [
        UnitTestScaffoldCategory(
            category="unknown",
            devices=[UnitTestScaffoldDevice(name="a", files=["cdi_imx728.c"])],
        )
    ]
    with pytest.raises(HTTPException) as unknown:
        _plan_scaffold_modules(str(source), unknown_modules, ["cdi_imx728.c"], [])
    assert "未知的 Module 类别" in unknown.value.detail


def test_generate_creates_fixed_template_and_is_idempotent(tmp_path):
    source = tmp_path / "src"
    test_root = tmp_path / "tests"
    _make_source_tree(source)
    plans = _plan_scaffold_modules(
        str(source), _modules(), ["cdi_imx728.c", "cdi_pmic.c"], []
    )
    result = _generate_unit_test_scaffold(str(source), str(test_root), plans)

    assert result["directory_count"] == 2
    assert result["tools_copied"] is True
    assert (test_root / "tools" / "gtest" / "include" / "gtest" / "gtest.h").is_file()
    assert (test_root / "tools" / "lcov" / "bin" / "lcov").is_file()

    test_dir = test_root / "1_Serializer" / "1.1_imx728v3" / "1.1.1_cdi_imx728"
    assert (test_dir / "mirror" / "cdi_imx728.c").is_file()
    assert (test_dir / "mirror" / "cdi_imx728.h").is_file()
    assert not (test_dir / "mirror" / "unrelated.h").exists()

    test_file = test_dir / "test_cdi_imx728.cpp"
    assert test_file.is_file()
    assert test_file.read_text() == ""

    prompt_file = test_dir / "AI_PROMPT.md"
    assert prompt_file.is_file()
    prompt = prompt_file.read_text()
    # 提示词不再暴露源码目录，只让 AI 根据测试目录内的被测代码编写单元测试
    assert str(source) not in prompt
    assert "源码项目根目录" not in prompt
    assert "源码项目路径" not in prompt
    assert "cdi_imx728.c" in prompt
    assert "直接使用" in prompt
    assert "shadow 头文件" in prompt
    assert "尽可能高覆盖率" in prompt
    assert "// CASE_BEGIN" in prompt
    assert "// Case 序号:" in prompt
    assert "// ID: D004-F086.001" in prompt
    assert "D<Module Number>-F<Function Number>.<Case Number>" in prompt
    assert "// Unit: Serializer" in prompt
    assert "不要填写器件型号" in prompt
    assert "CameraModule" in prompt and "imx623" in prompt
    assert "// Function:" in prompt
    assert "// Test Suite: cdi_imx728.c" in prompt
    assert "被测源文件名" in prompt
    assert "函数名关键词拼接" in prompt
    assert "// Test Case:" in prompt
    assert "// 测试用例设计方法: <需求分析 / 边界值分析 / 错误推测 / 等价类划分>" in prompt
    assert "`测试用例设计方法` 只能填写" in prompt
    assert "// 测试方法: 接口测试" in prompt
    assert "`测试方法` 固定填写 `接口测试`" in prompt
    assert "// 测试先决条件: 系统正常运行" in prompt
    assert "`测试先决条件` 固定填写 `系统正常运行`" in prompt
    assert "// 测试环境:" in prompt
    assert "// Case Type: <有效输入 / 无效输入 等>" in prompt
    assert "`Case Type` 填写输入类型描述" in prompt
    assert "// Priority: <1 / 2 / 3 等>" in prompt
    assert "`Priority` 填写数字序号" in prompt
    assert "// Test Input:" in prompt
    assert "// Expected Result:" in prompt
    assert "// CASE_END" in prompt
    assert "stubs/" in prompt
    assert "static 函数必须加 direct-call wrappers" in prompt
    assert "UT_<原函数名>" in prompt
    assert "void *UT_GetHandlePrivBR24H128" in prompt
    assert "#ifdef UNIT_TEST_ENABLED" in prompt
    assert "LCOV_EXCL_START" in prompt
    assert "UT_Addr_" in prompt
    assert "UNCOVERED_REPORT.md" in prompt
    assert "未覆盖部分报告" in prompt
    assert "UNCOVERED_REPORT_BEGIN" in prompt
    assert "UNCOVERED_REPORT_END" in prompt
    assert "| 序号 | 范围类型 | 文件 | 函数 | 行号 | 分支/条件 | 未覆盖代码或条件 | 未覆盖原因 | 建议补充用例 | 优先级 |" in prompt
    assert "无未覆盖项" in prompt

    root_prompt_file = test_root / "AI_PROMPT.md"
    assert root_prompt_file.is_file()
    root_prompt = root_prompt_file.read_text()
    assert str(source) not in root_prompt
    assert "源码项目根目录" not in root_prompt
    assert "AI_PROMPT.md" in root_prompt
    assert "1_Serializer/1.1_imx728v3/1.1.1_cdi_imx728" in root_prompt
    assert "direct-call wrapper" in root_prompt
    assert "UT Helper" in root_prompt
    assert "UNCOVERED_REPORT.md" in root_prompt
    assert "未覆盖" in root_prompt

    makefile = (test_dir / "Makefile").read_text()
    assert "UT_ROOT   := ../../.." in makefile
    assert "mirror/cdi_imx728.c" in makefile
    assert "test_cdi_imx728" in makefile
    assert "$(TOOLS_DIR)/gtest/include" in makefile
    assert "$(TOOLS_DIR)/lcov/bin/lcov" in makefile
    assert "DOC_DIR    := doc" in makefile
    assert "doc/test_results.xml" in makefile
    assert "doc/coverage/html" in makefile
    assert "SDK_ROOT" not in makefile

    run_script = test_dir / "run.sh"
    assert run_script.is_file()
    assert os.access(run_script, os.X_OK)
    run_content = run_script.read_text()
    assert "build + gtest + coverage" in run_content
    assert 'DOC_DIR="doc"' in run_content
    assert "doc/test_results.xml" in run_content
    assert "coverage/html/index.html" in run_content
    assert "SDK_ROOT" not in run_content

    # 固定模板阶段 stubs 目录只创建、不预置文件
    stubs_dir = test_dir / "stubs"
    assert stubs_dir.is_dir()
    assert list(stubs_dir.iterdir()) == []

    # 测试输出产物目录
    doc_dir = test_dir / "doc"
    assert doc_dir.is_dir()
    assert list(doc_dir.iterdir()) == []

    # 用户补充 gtest 代码后重新生成：不覆盖已有文件，只补齐缺失内容
    test_file.write_text("// user test code\n")
    prompt_file.write_text("# edited prompt\n")
    root_prompt_file.write_text("# edited root prompt\n")
    rerun = _generate_unit_test_scaffold(str(source), str(test_root), plans)
    assert test_file.read_text() == "// user test code\n"
    assert prompt_file.read_text() == "# edited prompt\n"
    assert root_prompt_file.read_text() == "# edited root prompt\n"
    assert rerun["tools_copied"] is False
    assert "1_Serializer/1.1_imx728v3/1.1.1_cdi_imx728/test_cdi_imx728.cpp" in (
        rerun["skipped_files"]
    )
    assert "1_Serializer/1.1_imx728v3/1.1.1_cdi_imx728/AI_PROMPT.md" in (
        rerun["skipped_files"]
    )
    assert "AI_PROMPT.md" in rerun["skipped_files"]


def test_endpoint_generates_and_rejects_test_dir_inside_source(tmp_path):
    source = tmp_path / "src"
    test_root = tmp_path / "out"
    _make_source_tree(source)
    request = GenerateUnitTestScaffoldRequest(
        source_directory=str(source),
        test_directory=str(test_root),
        modules=_modules(),
        files=["cdi_imx728.c", "cdi_pmic.c"],
        unassigned_files=[],
    )
    result = asyncio.run(generate_unit_test_scaffold(request))
    assert result["test_directory"] == str(test_root)
    assert result["prompt_file"] == "AI_PROMPT.md"
    assert result["file_count"] == 2
    assert result["source_directory"] == str(source)
    assert result["items"][0]["test_file"].endswith("test_cdi_imx728.cpp")
    assert result["items"][0]["prompt_file"].endswith("1.1.1_cdi_imx728/AI_PROMPT.md")
    assert result["items"][0]["doc_directory"].endswith("1.1.1_cdi_imx728/doc")

    inside_request = GenerateUnitTestScaffoldRequest(
        source_directory=str(source),
        test_directory=str(source / "tests"),
        modules=_modules(),
        files=["cdi_imx728.c", "cdi_pmic.c"],
    )
    with pytest.raises(HTTPException) as inside:
        asyncio.run(generate_unit_test_scaffold(inside_request))
    assert inside.value.status_code == 400
    assert "不能与源码目录相同或位于其内部" in inside.value.detail
