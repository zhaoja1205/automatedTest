"""单元测试执行：测试目录扫描、用例运行 / 清除与 doc 报告解析。

覆盖：
- 三级 Module 分层识别（类别 / 器件 / 用例）与不足三级的兼容
- 用例产物摘要（gtest 数量、覆盖率百分比、未覆盖条数）
- gtest XML / coverage_summary.txt / lcov info / UNCOVERED_REPORT.md 解析
- run.sh 执行结果与清除（build/ 与 doc/）的行为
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

from app.api.unit_run_routes import (  # noqa: E402
    ClearUnitTestCaseRequest,
    RunUnitTestCaseRequest,
    _parse_case_report,
    _parse_uncovered_markdown,
    _register_root,
    _scan_test_root,
    clear_unit_test_case,
    get_unit_test_artifact_text,
    run_unit_test_case,
    serve_unit_test_file,
    UnitArtifactTextRequest,
)

_TEST_XML = """<?xml version="1.0" encoding="UTF-8"?>
<testsuites tests="3" failures="1" disabled="0" errors="0" time="0.01" name="AllTests">
  <testsuite name="DemoTest" tests="3" failures="1">
    <testcase name="Pass_A" classname="DemoTest" file="test_demo.cpp" line="12"
              status="run" result="completed" time="0.002" />
    <testcase name="Fail_B" classname="DemoTest" file="test_demo.cpp" line="30"
              status="run" result="completed" time="0.003">
      <failure message="expect_eq failed" type="Assertion">line 30</failure>
    </testcase>
    <testcase name="Skip_C" classname="DemoTest" file="test_demo.cpp" line="40"
              status="run" result="completed" time="0">
      <skipped message="not implemented" />
    </testcase>
  </testsuite>
</testsuites>
"""

_COVERAGE_SUMMARY = """Summary coverage rate:
  lines......: 82.5% (33 of 40 lines)
  functions..: 100.0% (2 of 2 functions)
  branches...: 66.7% (10 of 15 branches)
"""

_UNCOVERED_MD = """# 未覆盖部分报告

<!-- UNCOVERED_REPORT_BEGIN -->

| 序号 | 范围类型 | 文件 | 函数 | 行号 | 分支条件 | 未覆盖代码或条件 | 未覆盖原因 | 建议补充用例 | 优先级 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 分支 | demo.cpp | Demo::Run | 88 | `flag` | **else 分支** | 无用例覆盖 | 补充 flag=false 用例 | 高 |
| 2 | 行 | demo.cpp | Demo::Run | 102 | - | `return kError` | 错误路径未触发 | 补充读失败用例 | 中 |

<!-- UNCOVERED_REPORT_END -->
"""


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _make_case(
    root: Path,
    rel: str = "1_Serializer/1.1_demo/1.1.1_demo",
    test_content: str = "// gtest placeholder\n",
) -> Path:
    case = root / rel
    (case / "mirror").mkdir(parents=True)
    (case / "doc").mkdir(parents=True)
    (case / "mirror" / "demo.cpp").write_text("int f() { return 0; }\n", encoding="utf-8")
    (case / "test_demo.cpp").write_text(test_content, encoding="utf-8")
    (case / "Makefile").write_text(
        "clean:\n\t@rm -rf build\nclean-doc:\n\t@rm -rf doc\n", encoding="utf-8")
    (case / "run.sh").write_text(
        "#!/usr/bin/env bash\n"
        "set -e\n"
        "mkdir -p doc build\n"
        "echo 'build ok'\n"
        f"cat > doc/coverage_summary.txt <<'EOT'\n{_COVERAGE_SUMMARY}EOT\n"
        f"cat > doc/test_results.xml <<'EOT'\n{_TEST_XML}EOT\n"
        f"cat > doc/UNCOVERED_REPORT.md <<'EOT'\n{_UNCOVERED_MD}EOT\n"
        "cat > doc/coverage_uut.info <<EOT\n"
        "TN:\n"
        "SF:$(pwd)/mirror/demo.cpp\n"
        "FN:5,Demo::Run\n"
        "FNDA:12,Demo::Run\n"
        "DA:5,12\n"
        "DA:8,0\n"
        "BRDA:8,0,0,12\n"
        "BRDA:8,0,1,0\n"
        "BRF:2\n"
        "BRH:1\n"
        "LF:2\n"
        "LH:1\n"
        "end_of_record\n"
        "EOT\n"
        "echo 'tests finished'\n",
        encoding="utf-8",
    )
    return case


def _scan(root: Path) -> dict:
    return _scan_test_root(str(root))


def test_scan_builds_three_level_hierarchy(tmp_path):
    root = tmp_path / "test_root"
    _make_case(root, "1_Serializer/1.1_demo/1.1.1_demo")
    _make_case(root, "2_Deserializer/2.1_other/2.1.1_other")
    (root / "tools").mkdir()

    tree = _scan(root)
    assert tree["directory"] == str(root)
    assert tree["totals"]["case_count"] == 2
    assert tree["totals"]["script_count"] == 2
    assert tree["totals"]["report_count"] == 0

    categories = [item["label"] for item in tree["categories"]]
    assert categories == ["Serializer", "Deserializer"]

    first = tree["categories"][0]
    assert first["number"] == "1"
    device = first["devices"][0]
    assert device["number"] == "1.1"
    case = device["cases"][0]
    assert case["number"] == "1.1.1"
    assert case["label"] == "demo"
    assert case["relative_directory"] == "1_Serializer/1.1_demo/1.1.1_demo"
    assert case["has_script"] is True
    assert case["source_files"] == ["demo.cpp"]
    assert case["test_files"][0]["name"] == "test_demo.cpp"
    assert case["test_files"][0]["is_empty"] is False
    assert case["summary"]["has_report"] is False


def test_scan_marks_empty_test_files(tmp_path):
    root = tmp_path / "test_root"
    empty_case = _make_case(root, "1_Serializer/1.1_demo/1.1.1_empty", test_content="")
    filled_case = _make_case(root, "1_Serializer/1.1_demo/1.1.2_filled")

    tree = _scan(root)
    cases = {
        case["label"]: case
        for case in tree["categories"][0]["devices"][0]["cases"]
    }
    assert cases["empty"]["test_files"][0]["is_empty"] is True
    assert cases["empty"]["test_files"][0]["size"] == 0
    assert cases["filled"]["test_files"][0]["is_empty"] is False
    assert filled_case.exists()


def test_scan_accepts_single_case_directory(tmp_path):
    root = tmp_path / "test_root"
    case = _make_case(root)
    tree = _scan(case)
    assert tree["totals"]["case_count"] == 1
    info = tree["categories"][0]["devices"][0]["cases"][0]
    assert info["directory"] == str(case)


def test_scan_rejects_directory_without_cases(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(HTTPException) as excinfo:
        _scan(empty)
    assert excinfo.value.status_code == 400
    assert "未在测试目录中识别到单元测试用例" in excinfo.value.detail


def test_parse_report_reads_xml_coverage_and_uncovered(tmp_path):
    root = tmp_path / "test_root"
    case = _make_case(root)
    doc = case / "doc"
    _write(doc / "test_results.xml", _TEST_XML)
    _write(doc / "coverage_summary.txt", _COVERAGE_SUMMARY)
    _write(doc / "coverage_uut.info",
           "TN:\n"
           f"SF:{case}/mirror/demo.cpp\n"
           "FN:5,Demo::Run\n"
           "FNDA:12,Demo::Run\n"
           "DA:5,12\n"
           "DA:8,0\n"
           "BRDA:8,0,0,12\n"
           "BRDA:8,0,1,0\n"
           "end_of_record\n")
    _write(doc / "UNCOVERED_REPORT.md", _UNCOVERED_MD)

    token = _register_root(str(root))
    report = _parse_case_report(str(case), str(root), token)

    totals = report["test_results"]["totals"]
    assert totals["tests"] == 3
    assert totals["passed"] == 1
    assert totals["failed"] == 1
    assert totals["skipped"] == 1
    failure = report["test_results"]["suites"][0]["cases"][1]
    assert failure["status"] == "failed"
    assert "expect_eq failed" in failure["failure_message"]

    assert report["coverage"]["summary"]["lines"] == {"pct": 82.5, "hit": 33, "total": 40}
    assert report["coverage"]["summary"]["branches"]["pct"] == 66.7

    file_cov = report["coverage"]["files"][0]
    assert file_cov["source_file"] == "demo.cpp"
    assert file_cov["lines"] == {"pct": 50.0, "hit": 1, "total": 2}
    assert file_cov["branches"] == {"pct": 50.0, "hit": 1, "total": 2}
    functions = file_cov["function_details"]
    assert functions == [{"name": "Demo::Run", "line": 5, "calls": 12, "covered": True}]

    uncovered = report["uncovered_report"]
    assert uncovered["exists"] is True
    assert uncovered["count"] == 2
    assert uncovered["columns"][0] == "序号"
    assert uncovered["rows"][0]["优先级"] == "高"
    assert uncovered["rows"][0]["未覆盖代码或条件"] == "else 分支"

    artifact_names = {item["name"] for item in report["artifacts"]}
    assert {"test_results.xml", "coverage_summary.txt", "coverage_uut.info",
            "UNCOVERED_REPORT.md"} <= artifact_names
    assert report["generated_at"] is not None


def test_parse_uncovered_markdown_handles_missing_table(tmp_path):
    path = tmp_path / "UNCOVERED_REPORT.md"
    path.write_text("# 报告\n\n覆盖率 100%，无未覆盖项。\n", encoding="utf-8")
    parsed = _parse_uncovered_markdown(str(path))
    assert parsed["exists"] is True
    assert parsed["columns"] == []
    assert parsed["count"] == 0


def test_run_case_executes_script_and_parses_report(tmp_path):
    root = tmp_path / "test_root"
    case = _make_case(root)
    _scan(root)

    result = asyncio.run(run_unit_test_case(RunUnitTestCaseRequest(
        case_directory=str(case),
    )))
    assert result["success"] is True
    assert result["exit_code"] == 0
    assert "build ok" in result["log"]
    assert "tests finished" in result["log"]

    report = result["report"]
    assert report["test_results"]["totals"]["tests"] == 3
    assert report["coverage"]["summary"]["lines"]["pct"] == 82.5
    assert report["uncovered_report"]["count"] == 2
    assert (case / "doc" / "test_results.xml").is_file()


def test_run_case_requires_scan_and_script(tmp_path):
    root = tmp_path / "test_root"
    case = _make_case(root)

    with pytest.raises(HTTPException) as unscanned:
        asyncio.run(run_unit_test_case(RunUnitTestCaseRequest(
            case_directory=str(case),
        )))
    assert unscanned.value.status_code == 400
    assert "请先扫描测试目录" in unscanned.value.detail

    _scan(root)
    (case / "run.sh").unlink()
    # 移除 run.sh 后仍可作为用例（有 Makefile / mirror），但无法运行
    with pytest.raises(HTTPException) as no_script:
        asyncio.run(run_unit_test_case(RunUnitTestCaseRequest(
            case_directory=str(case),
        )))
    assert no_script.value.status_code == 400
    assert "run.sh" in no_script.value.detail


def test_clear_case_removes_build_and_doc(tmp_path):
    root = tmp_path / "test_root"
    case = _make_case(root)
    _scan(root)
    asyncio.run(run_unit_test_case(RunUnitTestCaseRequest(case_directory=str(case))))
    assert (case / "doc").is_dir()
    assert (case / "build").is_dir()

    result = asyncio.run(clear_unit_test_case(ClearUnitTestCaseRequest(
        case_directory=str(case),
    )))
    assert result["success"] is True
    assert set(result["removed"]) == {"build", "doc"}
    assert not (case / "doc").exists()
    assert not (case / "build").exists()
    assert result["report"]["test_results"] is None
    assert result["report"]["coverage"] is None
    # 用例代码与 mirror 不受影响
    assert (case / "test_demo.cpp").is_file()
    assert (case / "mirror" / "demo.cpp").is_file()


def test_artifact_text_and_file_serving(tmp_path):
    root = tmp_path / "test_root"
    case = _make_case(root)
    _scan(root)
    _write(case / "doc" / "build.log", "compiler output\n")

    text = asyncio.run(get_unit_test_artifact_text(UnitArtifactTextRequest(
        case_directory=str(case), name="build.log",
    )))
    assert "compiler output" in text.body.decode("utf-8")

    with pytest.raises(HTTPException) as bad_suffix:
        asyncio.run(get_unit_test_artifact_text(UnitArtifactTextRequest(
            case_directory=str(case), name="build.bin",
        )))
    assert bad_suffix.value.status_code == 400

    with pytest.raises(HTTPException) as traversal:
        asyncio.run(get_unit_test_artifact_text(UnitArtifactTextRequest(
            case_directory=str(case), name="../mirror/demo.cpp",
        )))
    assert traversal.value.status_code == 400

    token = _register_root(str(root))
    response = asyncio.run(serve_unit_test_file(token, "1_Serializer/1.1_demo/1.1.1_demo/doc/build.log"))
    assert os.path.isfile(response.path)

    with pytest.raises(HTTPException) as escaped:
        asyncio.run(serve_unit_test_file(token, "../../etc/passwd"))
    assert escaped.value.status_code == 404


def test_archive_endpoint_returns_zip_and_skips_symlinks(tmp_path):
    import io
    import uuid
    import zipfile
    from fastapi.testclient import TestClient
    from app.main import app

    suite = tmp_path / "unit_suite"
    case = suite / "1_Demo" / "1.1_dev" / "1.1.1_demo"
    (case / "mirror").mkdir(parents=True)
    (case / "doc").mkdir(parents=True)
    (case / "stubs").mkdir(parents=True)
    (case / "run.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (case / "mirror" / "demo.c").write_text("int x;\n", encoding="utf-8")

    outside = tmp_path / "outside.txt"
    outside.write_text("secret\n", encoding="utf-8")
    os.symlink(outside, case / "mirror" / "link.txt")

    client = TestClient(app, headers={"X-Session-ID": uuid.uuid4().hex})
    response = client.post(
        "/api/casegen/unit-test/archive", json={"directory": str(suite)},
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert "attachment" in response.headers["content-disposition"]
    assert "unit_suite.zip" in response.headers["content-disposition"]

    with zipfile.ZipFile(io.BytesIO(response.content)) as zf:
        names = set(zf.namelist())
    assert "unit_suite/" in names
    assert "unit_suite/1_Demo/" in names
    assert (
        "unit_suite/1_Demo/1.1_dev/1.1.1_demo/mirror/demo.c" in names
    )
    assert "unit_suite/1_Demo/1.1_dev/1.1.1_demo/stubs/" in names
    assert "unit_suite/1_Demo/1.1_dev/1.1.1_demo/mirror/link.txt" not in names

    # 传入用例内部 doc/ 目录时自动回到所属用例目录
    inner = client.post(
        "/api/casegen/unit-test/archive", json={"directory": str(case / "doc")},
    )
    assert inner.status_code == 200
    with zipfile.ZipFile(io.BytesIO(inner.content)) as zf:
        inner_names = set(zf.namelist())
    assert "1.1.1_demo/" in inner_names
    assert "1.1.1_demo/mirror/demo.c" in inner_names

    # 目录不存在 400；空路径 400
    missing = client.post(
        "/api/casegen/unit-test/archive", json={"directory": str(tmp_path / "nope")},
    )
    assert missing.status_code == 400
    empty = client.post("/api/casegen/unit-test/archive", json={"directory": ""})
    assert empty.status_code == 400

    # 该接口放行 X-Session-ID，不带 session 头也能直接下载
    bare = TestClient(app).post(
        "/api/casegen/unit-test/archive", json={"directory": str(suite)},
    )
    assert bare.status_code == 200
    assert bare.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(bare.content)) as zf:
        assert "unit_suite/1_Demo/1.1_dev/1.1.1_demo/mirror/demo.c" in zf.namelist()
