"""单元测试用例：被测源码目录扫描。

覆盖：目录路径解析、代码文件识别与语言 / 行数统计、
依赖与构建产物等目录跳过、文件数上限截断、扫描接口返回结构。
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

from app.api import casegen_routes  # noqa: E402
from app.api.casegen_routes import (  # noqa: E402
    ScanSourceDirectoryRequest,
    _resolve_source_dir,
    _scan_source_directory,
    scan_unit_test_source_directory,
)


def _write(path: Path, content: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _build_tree(root: Path) -> None:
    _write(root / "src" / "a.cpp", "int main() {\n  return 0;\n}\n")   # 3 行
    _write(root / "src" / "b.h", "// header\n#define X 1")             # 2 行（末行无换行）
    _write(root / "src" / "c.py", "")                                  # 空文件，0 行
    _write(root / "src" / "notes.txt", "not code\n")
    _write(root / "src" / "node_modules" / "dep.js", "module.exports = 1\n")
    _write(root / "src" / "build" / "f.c", "int x;\n")
    _write(root / "src" / ".hidden" / "e.c", "int y;\n")
    _write(root / "README.md", "# readme\n")


def test_resolve_source_dir_errors(tmp_path: Path):
    with pytest.raises(HTTPException) as empty:
        _resolve_source_dir("   ")
    assert empty.value.status_code == 400

    with pytest.raises(HTTPException) as missing:
        _resolve_source_dir(str(tmp_path / "not-exists"))
    assert missing.value.status_code == 404


def test_resolve_source_dir_relative_to_backend():
    # 相对路径统一相对于 backend/ 目录解析，与平台配置读取保持一致
    resolved = _resolve_source_dir("tests")
    assert resolved == os.path.join(str(_BACKEND_DIR), "tests")


def test_scan_recognizes_code_files_and_skips_noise(tmp_path: Path):
    _build_tree(tmp_path)
    result = _scan_source_directory(str(tmp_path))

    assert result["file_count"] == 3
    assert result["truncated"] is False
    assert result["root_name"] == tmp_path.name
    assert result["total_lines"] == 5
    assert result["total_size"] == sum(
        (tmp_path / rel).stat().st_size
        for rel in ("src/a.cpp", "src/b.h", "src/c.py")
    )

    files = {item["relative_path"]: item for item in result["files"]}
    assert set(files) == {"src/a.cpp", "src/b.h", "src/c.py"}

    assert files["src/a.cpp"]["language"] == "C++"
    assert files["src/a.cpp"]["extension"] == ".cpp"
    assert files["src/a.cpp"]["line_count"] == 3

    assert files["src/b.h"]["language"] == "C/C++"
    assert files["src/b.h"]["line_count"] == 2

    assert files["src/c.py"]["language"] == "Python"
    assert files["src/c.py"]["line_count"] == 0

    # 非代码文件、依赖、构建产物与隐藏目录都不参与识别
    assert "src/notes.txt" not in files
    assert "src/node_modules/dep.js" not in files
    assert "src/build/f.c" not in files
    assert "src/.hidden/e.c" not in files
    assert "README.md" not in files

    languages = {item["language"]: item for item in result["languages"]}
    assert languages["C++"]["file_count"] == 1
    assert languages["C++"]["line_count"] == 3
    assert languages["C/C++"]["file_count"] == 1
    assert languages["Python"]["file_count"] == 1

    # 文件清单按相对路径稳定排序
    assert [item["relative_path"] for item in result["files"]] == sorted(files)


def test_scan_truncates_at_file_limit(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(casegen_routes, "_MAX_SCAN_FILES", 2)
    for index in range(5):
        _write(tmp_path / f"file_{index}.cpp", "int x;\n")

    result = _scan_source_directory(str(tmp_path))
    assert result["truncated"] is True
    assert result["file_count"] == 2
    assert len(result["files"]) == 2


def test_scan_skips_line_count_when_budget_exhausted(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(casegen_routes, "_MAX_TOTAL_LINE_COUNT_BYTES", 0)
    _write(tmp_path / "a.cpp", "int a;\n")

    result = _scan_source_directory(str(tmp_path))
    # 预算耗尽后仍返回文件清单，只是不统计行数
    assert result["file_count"] == 1
    assert result["files"][0]["line_count"] is None
    assert result["total_lines"] == 0


def test_scan_empty_directory(tmp_path: Path):
    result = _scan_source_directory(str(tmp_path))
    assert result["file_count"] == 0
    assert result["total_lines"] == 0
    assert result["total_size"] == 0
    assert result["files"] == []
    assert result["languages"] == []


def test_scan_endpoint_returns_local_directory(tmp_path: Path):
    _build_tree(tmp_path)
    request = ScanSourceDirectoryRequest(path=str(tmp_path))
    result = asyncio.run(scan_unit_test_source_directory(request))

    assert result["path"] == os.path.abspath(str(tmp_path))
    assert result["file_count"] == 3
    assert result["files"][0]["relative_path"] == "src/a.cpp"
