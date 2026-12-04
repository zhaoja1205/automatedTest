"""SWE.2 组件「是否体现在文档中」开关：后端口径测试。

需求：SWE.2 组装详细设计里每个组件都能选择是否写进导出文档。
- 默认体现（enabled 缺失 / True）
- 主动选择不体现（enabled=False → 模板条件 false，章节跳过）
"""
from __future__ import annotations

from app.core.arch_generator import _build_swe2_context, _component_enabled


def test_component_enabled_default_true():
    assert _component_enabled({}) is True
    assert _component_enabled(None) is True
    assert _component_enabled({"enabled": None}) is True
    assert _component_enabled({"enabled": True}) is True


def test_component_enabled_false_variants():
    assert _component_enabled({"enabled": False}) is False
    assert _component_enabled({"enabled": "false"}) is False
    assert _component_enabled({"enabled": "0"}) is False


def test_swe2_context_carries_enabled_flag():
    project = {
        "name": "p",
        "aspice": {
            "project_code": "PRE_001",
            "swe2": {
                "components": [
                    {"id": "A001", "name": "Serializer", "enabled": False},
                    {"id": "A002", "name": "Deserializer"},
                ],
            },
        },
    }
    ctx = _build_swe2_context(project)
    by_id = {c["id"]: c for c in ctx["components_by_id"].values()}
    assert by_id["A001"]["enabled"] is False
    assert by_id["A002"]["enabled"] is True
