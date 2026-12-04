"""SWE.1→SWE.2 映射表：无正式 SWE.1 ID 的需求一律不进映射。

背景：NV 工程的需求是客户原始文本，回灌后大量行 `or_id`/`req_id` 都是 `NA`。
这类行应由 SWE.1 阶段人工补正式 ID，SWE.2 只对「有需求 ID」的需求做映射；
否则会生成 `NA-A001` 这类 ID，并顺着 ID 链污染 SWE.3 的 D-id。
"""
from __future__ import annotations

import pytest

from app.core import arch_generator
from app.core.id_chain import has_req_id


@pytest.mark.parametrize("value", ["", "NA", "na", "N/A", " n/a ", None])
def test_has_req_id_rejects_placeholders(value):
    assert has_req_id(value) is False


@pytest.mark.parametrize("value", ["PRE_001-R001", "NA_001-R002", "PREDEV_024"])
def test_has_req_id_accepts_real_ids(value):
    assert has_req_id(value) is True


REQS = [
    {"or_id": "PRE_001", "req_id": "PRE_001-R001", "content": "支持 YUV 图像输出"},
    {"or_id": "NA", "req_id": "NA", "content": "客户原始需求：硬件同步触发"},
    {"or_id": "NA", "req_id": "", "content": "客户原始需求：切图时序"},
    {"or_id": "PRE_001", "req_id": "PRE_001-R002", "content": "支持 RAW 图像输出"},
]


def test_rule_generation_skips_requirements_without_id():
    mappings = arch_generator.generate_mappings(REQS)
    assert {m["swe1_id"] for m in mappings} == {"PRE_001-R001", "PRE_001-R002"}
    assert mappings, "有 ID 的需求仍应生成映射"
    for m in mappings:
        assert not m["swe2_id"].upper().startswith(("NA-", "N/A-"))
        assert m["swe2_id"].startswith(m["swe1_id"] + "-")


def test_rule_generation_with_no_valid_req_returns_empty():
    assert arch_generator.generate_mappings(REQS[1:3]) == []


def test_ai_merge_drops_na_findings():
    from app.api.aspice_routes import _merge_ai_mappings

    ai_maps = [
        {"req_id": "NA", "component_ids": ["A004"], "interface_desc": "x"},
        {"req_id": "", "component_ids": ["A001"], "interface_desc": "y"},
        {"req_id": "PRE_001-R001", "component_ids": ["A001", "A004"], "interface_desc": "z"},
    ]
    merged = _merge_ai_mappings(ai_maps, REQS, [])
    assert {m["swe1_id"] for m in merged} == {"PRE_001-R001"}
    assert [m["swe2_id"] for m in merged] == ["PRE_001-R001-A001", "PRE_001-R001-A002"]


def test_filter_drops_existing_na_rows_and_renumbers_swe2_ids():
    """存量数据里已有的 NA 行要清掉；同一需求重编 A 序号不能和残留的 NA-A00x 撞号。"""
    from app.api.aspice_routes import _filter_na_mappings

    existing = [
        {"swe1_id": "NA", "swe2_id": "NA-A001", "component_id": "A001",
         "component": "A001 Serializer", "description": "d", "release_version": "V1.0"},
        {"swe1_id": "", "swe2_id": "", "component_id": "A004",
         "component": "A004 Camera Module", "description": "d", "release_version": "V1.0"},
        {"swe1_id": "PRE_001-R001", "swe2_id": "NA-A002", "component_id": "A004",
         "component": "A004 Camera Module", "description": "d", "release_version": "V1.0"},
    ]
    out = _filter_na_mappings(existing)
    assert [m["swe1_id"] for m in out] == ["PRE_001-R001"]
    assert out[0]["swe2_id"] == "PRE_001-R001-A001"
