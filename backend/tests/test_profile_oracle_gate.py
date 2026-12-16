"""oracle_gate：AI 判定前的确定性否决。

需求（用户要求 A，且必须保留"不启用平台配置"的后路）：
- 默认 off：profile 里没写 oracle_gate 时，check() 永远返回 None，行为与现在完全一样
- 非法值一律当 off：宁可少判，不可误判
- 开启后只做否决，永远不返回 Pass
- 判据从预期结果文本里识别：没写的判据不做检查
- 参数来源：criterion_mapping 条目 + oracles 段，oracles 优先
- 任何异常都放行给 AI，不因配置问题阻断执行
"""
from __future__ import annotations

import pytest

from app.core import profile_oracle_gate as gate
from app.core import test_profile


ON = {"oracle_gate": "on", "oracles": {"duration": {"min_seconds": 3600}}}
OFF = {"oracles": {"duration": {"min_seconds": 3600}}}


class TestGateSwitch:
    def test_default_is_off(self):
        assert test_profile.oracle_gate_mode({}) == "off"
        assert test_profile.oracle_gate_enabled({}) is False

    def test_explicit_on(self):
        assert test_profile.oracle_gate_enabled({"oracle_gate": "on"}) is True

    @pytest.mark.parametrize("value", ["ON", "  on  ", True])
    def test_on_variants(self, value):
        assert test_profile.oracle_gate_enabled({"oracle_gate": value}) is True

    @pytest.mark.parametrize("value", ["off", "maybe", 1, None, "", [], {}])
    def test_off_and_invalid_values(self, value):
        profile = {"oracle_gate": value}
        assert test_profile.oracle_gate_enabled(profile) is False

    def test_disabled_gate_never_blocks(self):
        """这是后路：off 时无论判据差多少都不否决。"""
        assert gate.check(
            OFF, "老化 8 小时", duration_seconds=1) is None

    def test_disabled_gate_never_blocks_fps(self):
        profile = {"oracles": {"fps": {"stable_min": 20}}}
        assert gate.check(profile, "帧率 30fps", actual_fps=1.0) is None


class TestDuration:
    def test_insufficient_duration_blocked(self):
        out = gate.check(ON, "老化 8 小时", duration_seconds=600)
        assert out is not None
        assert out["passed"] is False
        assert out["oracle"] == "duration"
        assert "600" in out["reason"]

    def test_sufficient_duration_passes_through(self):
        # 足够时长不放行成"通过"，而是交给 AI：返回 None
        assert gate.check(ON, "老化 8 小时", duration_seconds=7200) is None

    def test_no_duration_text_not_checked(self):
        assert gate.check(ON, "起流成功", duration_seconds=1) is None

    def test_no_measured_value_not_checked(self):
        assert gate.check(ON, "老化 8 小时", duration_seconds=None) is None

    def test_zero_min_seconds_not_checked(self):
        profile = {"oracle_gate": "on", "oracles": {"duration": {"min_seconds": 0}}}
        assert gate.check(profile, "老化 8 小时", duration_seconds=1) is None

    def test_hour_unit_recognized(self):
        out = gate.check(ON, "持续运行 1 hour", duration_seconds=10)
        assert out is not None


class TestLoop:
    def test_insufficient_rounds_blocked(self):
        profile = {"oracle_gate": "on", "oracles": {"loop": {"min_rounds": 3}}}
        out = gate.check(profile, "反复起流 5 次", loop_rounds=2)
        assert out is not None
        assert out["oracle"] == "loop"

    def test_sufficient_rounds_pass_through(self):
        profile = {"oracle_gate": "on", "oracles": {"loop": {"min_rounds": 2}}}
        assert gate.check(profile, "反复起流 5 次", loop_rounds=5) is None

    def test_no_loop_text_not_checked(self):
        profile = {"oracle_gate": "on", "oracles": {"loop": {"min_rounds": 3}}}
        assert gate.check(profile, "起流成功", loop_rounds=0) is None


class TestFile:
    def test_insufficient_files_blocked(self):
        profile = {"oracle_gate": "on", "oracles": {"file": {"min_count": 4}}}
        out = gate.check(profile, "生成 .yuv 文件", file_count=2)
        assert out is not None
        assert out["oracle"] == "file"

    def test_enough_files_pass_through(self):
        profile = {"oracle_gate": "on", "oracles": {"file": {"min_count": 1}}}
        assert gate.check(profile, "生成 .yuv 文件", file_count=3) is None

    def test_default_min_count_is_one(self):
        profile = {"oracle_gate": "on"}
        out = gate.check(profile, "生成 .yuv 文件", file_count=0)
        assert out is not None


class TestFps:
    def test_below_stable_min_blocked(self):
        profile = {"oracle_gate": "on", "oracles": {"fps": {"stable_min": 20}}}
        out = gate.check(profile, "帧率 30fps", actual_fps=12.5)
        assert out is not None
        assert out["oracle"] == "fps"

    def test_above_stable_min_pass_through(self):
        profile = {"oracle_gate": "on", "oracles": {"fps": {"stable_min": 20}}}
        assert gate.check(profile, "帧率 30fps", actual_fps=29.8) is None


class TestSpecMerge:
    def test_oracles_section_overrides_mapping(self):
        profile = {
            "oracle_gate": "on",
            "criterion_mapping": {"long_run_no_error": {"min_seconds": 10}},
            "oracles": {"duration": {"min_seconds": 3600}},
        }
        # oracles 优先 → 3600，600 秒不够
        assert gate.check(profile, "老化 8 小时", duration_seconds=600) is not None

    def test_mapping_used_when_oracles_missing(self):
        profile = {
            "oracle_gate": "on",
            "criterion_mapping": {"long_run_no_error": {"min_seconds": 10}},
        }
        assert gate.check(profile, "老化 8 小时", duration_seconds=600) is None


class TestDetectCriteria:
    def test_empty_text(self):
        assert gate.detect_criteria("") == []
        assert gate.detect_criteria(None) == []

    def test_plain_text_no_criteria(self):
        assert gate.detect_criteria("起流成功，画面正常") == []

    def test_multiple(self):
        found = gate.detect_criteria("老化 8 小时，生成 .yuv 文件，帧率 30fps")
        assert "duration" in found
        assert "file" in found
        assert "fps" in found


class TestExplain:
    def test_explain_reports_mode(self):
        info = gate.explain(ON)
        assert info["mode"] == "on"
        assert any(r["oracle"] == "duration" and r["active"] for r in info["oracles"])

    def test_explain_off_marks_inactive(self):
        info = gate.explain(OFF)
        assert info["mode"] == "off"
        assert all(not r["active"] for r in info["oracles"])

    def test_explain_empty_profile(self):
        info = gate.explain({})
        assert info["mode"] == "off"
        assert len(info["oracles"]) == 4


class TestGetOracle:
    def test_missing_returns_empty(self):
        assert test_profile.get_oracle({}, "fps") == {}

    def test_non_dict_returns_empty(self):
        assert test_profile.get_oracle({"oracles": {"fps": "bad"}}, "fps") == {}

    def test_returns_copy(self):
        profile = {"oracles": {"fps": {"tolerance": 0.1}}}
        got = test_profile.get_oracle(profile, "fps")
        got["tolerance"] = 99
        assert profile["oracles"]["fps"]["tolerance"] == 0.1
