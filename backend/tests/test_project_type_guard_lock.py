"""P0 行为锁定：现有 project_type 推断规则在 P0 期间不得改变。"""
from __future__ import annotations

from app.core import creator_store


def test_project_type_explicit_wins():
    assert creator_store._project_type({"project_type": "test"}) == "test"
    assert creator_store._project_type({"project_type": "aspice"}) == "aspice"
    assert creator_store._project_type({"project_type": "creator"}) == "creator"


def test_project_type_infers_test_block():
    assert creator_store._project_type({"test": {}}) == "test"
    assert creator_store._project_type({"project_type": "aspice", "test": {}}) == "aspice"


def test_project_type_infers_creator_cases():
    assert creator_store._project_type({"functional_cases": [1]}) == "creator"


def test_project_type_infers_aspice_content():
    p = {"aspice": {"swe1": {"requirements": [{"req_id": "X_001-R001"}]}}}
    assert creator_store._project_type(p) == "aspice"


def test_project_type_falls_back_to_creator():
    assert creator_store._project_type({}) == "creator"
    assert creator_store._project_type({"aspice": {}}) == "creator"


def test_legacy_type_guards_still_reject_non_test():
    """P0 期间旧守卫保持原样；P1 才会替换为 project_capabilities。"""
    assert creator_store._project_type({"project_type": "aspice", "aspice": {}}) != "test"
