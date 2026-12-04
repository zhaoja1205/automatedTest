"""SWE.3 第 3 章 3.2 模块构成追溯表导出回归。

问题：模板 swe3_detail.docx 里这张表只有表头 + 一行固定占位
「（映射数据待 SWE.2 填充）」，没有做数据循环，导出的文档没有 SWE.1/SWE.2
溯源 ID、组件名、需求描述。修复后数据行是 docxtpl 循环
{%tr for r in composition_rows %}，context 里由 SWE.2 映射派生。
"""
from __future__ import annotations

import re
import tempfile
import zipfile

from app.core.arch_generator_swe3 import export_swe3_docx_v2


def _project():
    return {
        "project_id": "p_ch3",
        "name": "Ch3Proj",
        "meta": {"doc_version": "V1.0", "company": "Co"},
        "aspice": {
            "project_code": "CH3",
            "swe2": {"mappings": [
                {"swe1_id": "S1-R001", "swe2_id": "S1-R001-A001", "component_id": "A001",
                 "component": "Serializer", "description": "需求一"},
                {"swe1_id": "S1-R002", "swe2_id": "S1-R002-A004", "component_id": "A004",
                 "component": "Camera Module", "description": "需求二"},
            ]},
            "swe3": {"modules": []},
        },
    }


def _ch3_rows(path: str) -> list[list[str]]:
    x = zipfile.ZipFile(path).read("word/document.xml").decode()
    i = x.find("功能模块图")
    assert i > 0, "第 3 章表头缺失"
    seg = x[i:i + 60000]
    out = []
    for r in re.findall(r"<w:tr[ >].*?</w:tr>", seg, re.S):
        cells = re.findall(r"<w:tc>.*?</w:tc>", r, re.S)
        out.append(["".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", c)) for c in cells])
    return out


def test_ch3_table_filled_from_swe2():
    out = tempfile.mktemp(suffix=".docx")
    export_swe3_docx_v2(_project(), out)
    rows = _ch3_rows(out)
    assert rows[0][0].strip() == "SWE.1"
    body = [r for r in rows[1:] if len(r) == 6 and r[0].strip()]
    assert len(body) == 2, body
    assert body[0][0] == "S1-R001"
    assert body[0][1] == "需求一"
    assert body[0][2] == "S1-R001-A001"
    assert body[0][3] == "Serializer"
    assert body[1][2] == "S1-R002-A004"
    assert body[1][3] == "Camera Module"


def test_ch3_table_prefers_saved_rows():
    p = _project()
    p["aspice"]["swe3"]["composition"] = {"composition_rows": [{
        "swe1_id": "USER-1", "req_desc": "手填需求", "swe2_id": "USER-1-A001",
        "component": "Serializer", "classes": "CNvMX", "swe3_ids": "D1",
    }]}
    out = tempfile.mktemp(suffix=".docx")
    export_swe3_docx_v2(p, out)
    body = [r for r in _ch3_rows(out)[1:] if len(r) == 6 and r[0].strip()]
    assert len(body) == 1
    assert body[0][0] == "USER-1"
    assert body[0][4] == "CNvMX"
