"""P1 id_chain：SWE.5/6 派生、上游缺失降级编号、序号递增与别名解析。"""
from __future__ import annotations

import pytest

from app.core import id_chain


def test_derive_levels_5_6():
    assert id_chain.derive_integration_id("PREDEV_001-R001-A001", 1) == "PREDEV_001-R001-A001-I001"
    assert id_chain.derive_sw_test_id("PREDEV_001-R001", 12) == "PREDEV_001-R001-T012"
    assert id_chain.derive_unit_test("PREDEV_001-R001-A001-D001", 1, 2) == \
        "PREDEV_001-R001-A001-D001-F01.02"


def test_degraded_ids():
    assert id_chain.derive_degraded_unit_test_id("PREDEV", 1, 1) == "PREDEV-F01.01"
    assert id_chain.derive_degraded_integration_id("PREDEV", 1) == "PREDEV-I001"
    assert id_chain.derive_degraded_sw_test_id("PREDEV", 1) == "PREDEV-T001"


def test_next_seq_helpers():
    assert id_chain.next_integration_seq(["PREDEV_001-R001-A001-I001", "PREDEV-I002"]) == 3
    assert id_chain.next_sw_test_seq([{"case_id": "PREDEV-T003"}, {"case_id": "FUNC_001"}]) == 4
    assert id_chain.next_integration_seq([]) == 1
    assert id_chain.next_sw_test_seq([]) == 1


def test_resolve_id_and_register_alias():
    project = {"id_aliases": []}
    assert id_chain.register_alias(project, "PREDEV-T001", "PREDEV_001-R001-T001") is True
    assert id_chain.register_alias(project, "PREDEV-T001", "PREDEV_001-R001-T001") is False
    assert id_chain.resolve_id(project, "PREDEV-T001") == "PREDEV_001-R001-T001"
    assert id_chain.resolve_id(project, "OTHER") == "OTHER"
    assert id_chain.resolve_id({}, "PREDEV-T001") == "PREDEV-T001"
    with pytest.raises(ValueError):
        id_chain.register_alias(project, "PREDEV-T001", "PREDEV_001-R002-T001")
    assert id_chain.register_alias(project, "", "x") is False
    assert id_chain.register_alias(project, "X", "X") is False
