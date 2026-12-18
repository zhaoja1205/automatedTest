"""profile_consumption：标注哪些 profile 键真正进了执行链路。

需求（用户要求 B：让配置页诚实起来）：
- 只有执行器实际读取的键才标 applied=True
- 未生效的键必须给出人能看懂的原因，不能只说"未读取"
- 父节点路径不单独列，子键各自带上解释
- mark_rows 不改入参
- 一致性守卫：_CONSUMED 里的每一项都能在执行器源码里找到对应读取点，
  防止代码改了而标注没跟上（标注一旦不准，比不标注更糟）
"""
from __future__ import annotations

import copy
import os
import re

import pytest

from app.core import profile_consumption


CNY = {}


class TestAnnotateKeys:
    def test_threshold_is_applied(self):
        table = profile_consumption.annotate_keys(
            {"criterion_mapping": {"log_keyword_present": {"threshold": 0.7}}}
        )
        assert table["criterion_mapping.log_keyword_present.threshold"]["applied"] is True
        assert "Pass" in table["criterion_mapping.log_keyword_present.threshold"]["hint"]

    def test_oracles_applied_only_behind_gate(self):
        """oracles 已接入，但只在 oracle_gate=on 时生效 —— 标注要说出这个前提。"""
        table = profile_consumption.annotate_keys({"oracles": {"duration": {"min_seconds": 3600}}})
        item = table["oracles.duration.min_seconds"]
        assert item["applied"] is True
        assert "oracle_gate" in item["hint"]

    def test_oracles_unused_subkey_stays_not_applied(self):
        table = profile_consumption.annotate_keys({"oracles": {"fps": {"tolerance": 0.1}}})
        item = table["oracles.fps.tolerance"]
        assert item["applied"] is False
        assert "tolerance" in item["hint"]

    def test_unknown_key_gets_generic_hint(self):
        table = profile_consumption.annotate_keys({"some_future_key": 1})
        assert table["some_future_key"]["applied"] is False
        assert table["some_future_key"]["hint"]

    def test_parent_path_not_listed_separately(self):
        table = profile_consumption.annotate_keys({"oracles": {"fps": {"tolerance": 0.1}}})
        assert "oracles" not in table
        assert "oracles.fps.tolerance" in table

    def test_board_keys_are_applied(self):
        merged = {
            "board": {"host": "nvidia@1.2.3.4"},
            "components": {"sensor": "IMX728"},
            "usable_mask_positions": [],
        }
        table = profile_consumption.annotate_keys(merged)
        assert table["board.host"]["applied"] is True
        assert table["components.sensor"]["applied"] is True
        # 空列表也是叶子值，仍按所在前缀判定
        assert table["usable_mask_positions"]["applied"] is True

    def test_list_scalar_leaf(self):
        table = profile_consumption.annotate_keys({"semantic_hints": ["foo"]})
        assert table["semantic_hints"]["applied"] is False

    def test_empty_merged(self):
        assert profile_consumption.annotate_keys({}) == {}


class TestSummarize:
    def test_counts_and_groups(self):
        summary = profile_consumption.summarize(
            {
                "criterion_mapping": {"log_keyword_present": {"threshold": 0.7}},
                "oracles": {"duration": {"min_seconds": 10}, "fps": {"tolerance": 0.1}},
            }
        )
        assert summary["total"] == 3
        assert summary["applied"] == 2
        assert summary["not_applied"] == 1
        assert summary["groups"] == {"oracles": ["oracles.fps.tolerance"]}

    def test_all_applied_has_empty_groups(self):
        summary = profile_consumption.summarize(
            {"criterion_mapping": {"log_keyword_present": {"threshold": 0.7}}}
        )
        assert summary["not_applied"] == 0
        assert summary["groups"] == {}


class TestMarkRows:
    def test_marks_rows_and_keeps_other_fields(self):
        rows = [
            {"key": "oracles.fps.tolerance", "path": "oracles.fps.tolerance", "value": 0.1},
        ]
        out = profile_consumption.mark_rows(rows)
        assert out[0]["applied"] is False
        assert out[0]["value"] == 0.1

    def test_does_not_mutate_input(self):
        rows = [{"path": "oracles.fps.tolerance", "value": 0.1}]
        snapshot = copy.deepcopy(rows)
        profile_consumption.mark_rows(rows)
        assert rows == snapshot

    def test_applied_key(self):
        rows = [{"path": "criterion_mapping.log_keyword_present.threshold", "value": 0.7}]
        out = profile_consumption.mark_rows(rows)
        assert out[0]["applied"] is True
        assert "Pass" in out[0]["hint"]

    def test_empty_rows(self):
        assert profile_consumption.mark_rows([]) == []
        assert profile_consumption.mark_rows(None) == []

    def test_row_with_key_instead_of_path(self):
        rows = [{"key": "oracles.loop.min_rounds", "value": 2}]
        assert profile_consumption.mark_rows(rows)[0]["applied"] is True
        rows2 = [{"key": "oracles.fps.tolerance", "value": 0.1}]
        assert profile_consumption.mark_rows(rows2)[0]["applied"] is False


def _read_core(rel: str) -> str:
    root = os.path.dirname(os.path.dirname(os.path.abspath(profile_consumption.__file__)))
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return f.read()


class TestConsistencyGuard:
    """标注必须与源码一致，否则就是在骗用户。"""

    def test_threshold_really_read(self):
        src = _read_core("core/test_profile.py")
        assert "def keyword_threshold" in src
        assert "log_keyword_present" in src

    def test_oracles_are_not_read_by_executor(self):
        # 只在执行链路的消费点找：test_profile 的读取函数、executor_adapter 的取值。
        # profile_schema 里检查键名不算消费，排除在外。
        # oracles 已通过 profile_oracle_gate 接入（受 oracle_gate 开关保护），
        # 读取点收敛在 test_profile.get_oracle；这里只允许那一处。
        for rel in ("core/test_profile.py", "core/executor_adapter.py"):
            src = _read_core(rel)
            hits = [
                src.count("\n", 0, m.start()) + 1
                for m in re.finditer(r"\.get\(\s*[\"']oracles[\"']|\[\s*[\"']oracles[\"']\s*\]", src)
            ]
            allowed = 1 if rel == "core/test_profile.py" else 0
            assert len(hits) <= allowed, f"{rel} 新增了 oracles 读取点，请同步 _CONSUMED：{hits}"

    def test_resolve_oracle_has_caller_and_is_annotated(self):
        """resolve_oracle 已由 profile_oracle_gate 调用 —— 标注必须写 oracles 生效。"""
        core = os.path.dirname(os.path.abspath(profile_consumption.__file__))
        callers = [
            name for name in os.listdir(core)
            if name.endswith(".py") and name not in ("test_profile.py",)
            and "resolve_oracle" in _read_core(os.path.join("core", name))
        ]
        prefixes = profile_consumption.consumed_prefixes()
        if callers:
            assert "oracles" in prefixes or any(
                p.startswith("oracles") for p in prefixes), \
                f"resolve_oracle 已被调用（{callers}），_CONSUMED 必须标注 oracles"
            assert "oracle_gate" in prefixes, "oracle_gate 开关必须标注为生效"

    def test_oracle_gate_is_off_by_default(self):
        """后路：默认不读平台配置判据，行为与接入前一致。"""
        from app.core import profile_oracle_gate, test_profile
        assert test_profile.oracle_gate_enabled({}) is False
        assert profile_oracle_gate.check(
            {}, "老化 8 小时", duration_seconds=1) is None

    def test_board_is_consumed(self):
        src = _read_core("core/executor_adapter.py")
        assert "_precheck_hardware" in src
        assert "board_profile" in src

    def test_consumed_prefixes_nonempty(self):
        assert profile_consumption.consumed_prefixes()
