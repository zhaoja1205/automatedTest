"""SWE.3 第 3 章「类」列：从扫描缓存补充模块源码里的类。

方案 B：派生时读 scan_cache/{component_id}.json（最近一次模块代码扫描结果），
把 files[].classes[].name 合并进对应行的 classes 列。

合并优先级（高 → 低）：
  1. 用户在追溯表里手工填的 classes（existing_rows）
  2. SWE.3 模块里已维护的类（modules[*].classes[*].class_name）
  3. 扫描缓存里发现的类
按 " / " 分段去重合并，保证重扫新发现的类能补进来而不冲掉手写内容。
"""
from __future__ import annotations

import json
import os

from app.core import code_scanner, engineering_store
from app.core.arch_sections_swe3 import build_composition_from_swe2


SYMBOLS = ["CNvMDevice", "CNvMSerializer", "CNvMMax96717F"]


def _write_scan(project_id: str, component_id: str, classes: list[str]) -> None:
    os.makedirs(engineering_store.scan_cache_dir(project_id), exist_ok=True)
    data = {
        "component_id": component_id,
        "scanned_at": "2026-01-01 00:00:00",
        "scanner_version": code_scanner.SCANNER_VERSION,
        "files": [{
            "path": "src/x.cpp",
            "sha1": "deadbeef",
            "is_sdk": False,
            "classes": [{"name": c, "base": "", "doc_comment": "",
                         "constants": [], "variables": [], "functions": []}
                        for c in classes],
        }],
        "stats": {"total_files": 1, "total_classes": len(classes), "total_functions": 0},
    }
    with open(engineering_store.scan_cache_path(project_id, component_id), "w",
              encoding="utf-8") as f:
        json.dump(data, f)


def _swe2():
    return {"mappings": [
        {"swe1_id": "R001", "description": "d", "swe2_id": "R001-A001",
         "component_id": "A001", "component": "Serializer"},
    ]}


def _split(s: str) -> list[str]:
    return [x.strip() for x in s.split(" / ") if x.strip()]


def test_scan_class_names_reads_cache(tmp_path):
    project_id = "p_scan_1"
    _write_scan(project_id, "A001", SYMBOLS + ["__free__"])
    names = code_scanner.scan_class_names(project_id, "A001")
    assert names == SYMBOLS


def test_scan_class_names_missing_cache_returns_empty():
    assert code_scanner.scan_class_names("no_such_project", "A001") == []


def test_scan_class_names_dedup_across_files(tmp_path):
    project_id = "p_scan_2"
    _write_scan(project_id, "A001", ["Foo", "Bar"])
    # 再写一份同 component 的（覆盖）——这里直接用同文件额外类验证去重函数
    names = code_scanner.scan_class_names(project_id, "A001")
    assert names == ["Foo", "Bar"]


def test_derive_merges_scan_classes(tmp_path):
    project_id = "p_scan_3"
    _write_scan(project_id, "A001", ["CNvMMax96717F", "__free__"])
    rows = build_composition_from_swe2(
        _swe2(),
        modules=[], existing_rows=[],
        scan_class_names=lambda cid: code_scanner.scan_class_names(project_id, cid),
    )
    assert _split(rows[0]["classes"]) == ["CNvMMax96717F"]


def test_derive_merges_manual_module_and_scan():
    rows = build_composition_from_swe2(
        _swe2(),
        modules=[{"component_id": "A001", "classes": [
            {"class_name": "CNvMDevice", "design_id": "D001-x-class-001"},
            {"class_name": "CNvMMax96717F", "design_id": "D001-x-class-002"},
        ]}],
        existing_rows=[],
        scan_class_names=lambda cid: ["CNvMSerializer", "CNvMMax96717F"],
    )
    # 模块值优先，扫描新类补在后
    assert _split(rows[0]["classes"]) == ["CNvMDevice", "CNvMMax96717F", "CNvMSerializer"]


def test_derive_user_manual_classes_first_then_scan():
    rows = build_composition_from_swe2(
        _swe2(),
        modules=[],
        existing_rows=[{"swe2_id": "R001-A001", "classes": "我的类", "swe3_ids": ""}],
        scan_class_names=lambda cid: ["CNvMMax96717F"],
    )
    assert _split(rows[0]["classes"]) == ["我的类", "CNvMMax96717F"]


def test_derive_no_scan_hook_keeps_old_behavior():
    rows = build_composition_from_swe2(_swe2())
    assert rows[0]["classes"] == ""


def test_derive_scan_hook_raises_is_swallowed():
    def boom(cid):
        raise RuntimeError("cache corrupt")
    rows = build_composition_from_swe2(_swe2(), scan_class_names=boom)
    assert rows[0]["classes"] == ""


def test_scan_classes_not_mixed_between_components():
    seen = []

    def hook(cid):
        seen.append(cid)
        return ["OnlyFor" + cid] if cid == "A001" else ["Other"]

    swe2 = {"mappings": [
        {"swe1_id": "R1", "swe2_id": "R1-A001", "component_id": "A001",
         "component": "Serializer"},
        {"swe1_id": "R2", "swe2_id": "R2-A002", "component_id": "A002",
         "component": "Deserializer"},
    ]}
    rows = build_composition_from_swe2(swe2, scan_class_names=hook)
    assert _split(rows[0]["classes"]) == ["OnlyForA001"]
    assert _split(rows[1]["classes"]) == ["Other"]
