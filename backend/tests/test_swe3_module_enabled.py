"""SWE.3 模块「是否体现在文档中」开关测试。

需求：SWE.3 详细设计里每个组件模块都能选择是否写进导出文档。
- 默认体现（enabled 字段缺失 / True → 照常出章）
- 主动选择不体现（enabled=False → 模板里的模块章节整块删除，不占章号）
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

from app.core.arch_generator_swe3_v3 import (
    _module_enabled,
    _normalize_modules,
    export_swe3,
)
from app.core.arch_skeleton_scanner import SkeletonScanner, _heading_level, _text_of_paragraph


# ---------------------------------------------------------------- 归一化口径
def test_module_enabled_default_true():
    assert _module_enabled({}) is True
    assert _module_enabled({"enabled": None}) is True
    assert _module_enabled({"enabled": True}) is True


def test_module_enabled_false_variants():
    assert _module_enabled({"enabled": False}) is False
    assert _module_enabled({"enabled": "false"}) is False


def test_normalize_modules_keeps_disabled_flag():
    mods = _normalize_modules([
        {"id": "A001", "name": "Serializer", "enabled": False},
        {"id": "A007", "name": "PMIC"},
    ])
    assert mods["A001"]["enabled"] is False
    assert _module_enabled(mods["A001"]) is False
    assert _module_enabled(mods["A007"]) is True


# ---------------------------------------------------------------- 导出文档
def _l2_titles(body) -> list[str]:
    out = []
    for el in body:
        if el.tag == qn("w:p") and _heading_level(el) == 2:
            out.append(_text_of_paragraph(el).strip())
    return out


def _export(modules: list[dict]) -> list[str]:
    project = {
        "name": "p",
        "aspice": {
            "project_code": "PRE_001",
            "swe3": {"modules": modules},
        },
    }
    with tempfile.TemporaryDirectory() as td:
        export_swe3(project, Path(td), project_root=Path(td))
        files = list(Path(td).glob("*.docx"))
        assert files, "docx 未生成"
        scanner = SkeletonScanner("swe3_detail")
        scanner.doc = Document(str(files[0]))
        return _l2_titles(scanner.doc.element.body)


def test_disabled_module_chapter_removed():
    titles = _export([
        {"id": "A001", "name": "Serializer", "enabled": False},
        {"id": "A007", "name": "PMIC"},
    ])
    assert not any("Serializer" in t for t in titles), titles
    assert any("PMIC" in t for t in titles), titles
    # 其余模块默认体现
    assert any("EEPROM" in t for t in titles), titles


def test_disabled_extra_module_not_cloned():
    titles = _export([
        {"id": "A007", "name": "PMIC"},
        {"id": "A009", "name": "Campwr", "enabled": False},
    ])
    assert not any("Campwr" in t for t in titles), titles
    assert any("PMIC" in t for t in titles), titles


def test_all_enabled_keeps_every_chapter():
    titles = _export([
        {"id": "A001", "name": "Serializer"},
        {"id": "A009", "name": "Campwr"},
    ])
    assert any("Serializer" in t for t in titles), titles
    assert any("Campwr" in t for t in titles), titles


def test_enabled_string_false_matches_backend():
    assert _module_enabled({"enabled": "0"}) is False
    assert _module_enabled({"enabled": "no"}) is False
    assert _module_enabled({"enabled": "off"}) is False
    assert _module_enabled({"enabled": "true"}) is True
    assert _module_enabled({"enabled": 0}) is False
    assert _module_enabled({"enabled": 1}) is True


def test_disabled_module_chapter_does_not_remove_other_chapters():
    titles = _export([
        {"id": "A003", "name": "EEPROM", "enabled": False},
    ])
    assert not any("EEPROM" in t for t in titles), titles
    # 序列图/类图所在的其他模块章仍在
    for kw in ("Serializer", "PMIC", "Deserializer"):
        assert any(kw in t for t in titles), (kw, titles)
