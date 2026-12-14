"""上板探测回填的解析与回填测试（不真连板）。"""
import pytest

from app.core.probe_board import (
    build_probe_report,
    classify_stream_result,
    extract_detected_components,
    parse_mask_command,
    probe_positions,
)
from app.core.profile_gen import PENDING_MARK, generate_board_skeleton

PLATFORM = {
    "platformConfigs": [{
        "deviceBlocks": [{
            "cameraModules": [{
                "sensors": [{"name": "IMX728"}],
                "deserializer": "MAX96724",
            }],
        }],
    }],
}

CMD = '-c test -m "0x0001 0 0x0010 0" -p 4'


def _ok_output(group: int) -> str:
    return (
        "MAX96712: Revision 5 detected\n"
        "IMX728 detected\n"
        f"Starting group {group} ... streaming\n"
        "got 120 frames\n"
    )


def _fail_output(group: int, status: int = 6) -> str:
    return (
        "MAX96712: Revision 5 detected\n"
        f"Master start failed. status: {status}\n"
    )


class TestParseMaskCommand:
    def test_picks_nonzero_groups(self):
        assert parse_mask_command(CMD) == ["0x0001", "0x0010"]

    def test_no_mask_returns_empty(self):
        assert parse_mask_command("./run -c test") == []

    def test_empty(self):
        assert parse_mask_command("") == []


class TestClassifyStreamResult:
    def test_success(self):
        status, note = classify_stream_result(_ok_output(1))
        assert status == "usable"
        assert note

    def test_failure_keeps_status_code(self):
        status, note = classify_stream_result(_fail_output(1, 6))
        assert status == "failed"
        assert "6" in note

    def test_unknown_when_no_signal(self):
        status, _ = classify_stream_result("booting...\n")
        assert status == "unknown"

    def test_empty_is_unknown(self):
        assert classify_stream_result("")[0] == "unknown"


class TestExtractDetected:
    def test_chips_found_once(self):
        out = _ok_output(1) + _ok_output(3)
        names = extract_detected_components(out)
        assert "IMX728" in names
        assert len(names) == len(set(names))

    def test_none_when_absent(self):
        assert extract_detected_components("nothing here") == []


class TestProbePositions:
    def test_candidates_from_command(self):
        seen = []

        def runner(cmd):
            seen.append(cmd)
            return _ok_output(1)

        probe_positions(CMD, runner)
        # 命令里点亮了第 1 位和第 3 位，每次探测只点亮一位
        assert len(seen) == 2
        assert '0x0001 0 0 0' in seen[0]
        assert '0 0 0x0001 0' in seen[1]

    def test_explicit_positions_override(self):
        seen = []
        probe_positions(CMD, lambda c: (seen.append(c), _ok_output(2))[1],
                        positions=[2])
        assert len(seen) == 1
        assert "0 0x0001 0 0" in seen[0]

    def test_runner_exception_recorded_not_raised(self):
        def boom(cmd):
            raise RuntimeError("ssh dropped")

        res = probe_positions(CMD, boom, positions=[1])
        assert res[1]["status"] == "error"
        assert "ssh dropped" in res[1]["note"]


class TestBuildProbeReport:
    def _skeleton(self):
        return generate_board_skeleton(PLATFORM, name="probe-test",
                                       host="10.0.0.9")

    def test_usable_positions_filled(self):
        def runner(cmd):
            if '-m "0 0 0x0001 0"' in cmd:
                return _ok_output(2)
            return _fail_output(1, 6)

        report = build_probe_report(self._skeleton(), CMD, runner)
        # 命令点亮第 1、3 位；只有第 3 位起流成功
        assert report["usable_mask_positions"] == [3]
        assert report["mask_positions"][1]["status"] == "unavailable"
        assert "6" in report["mask_positions"][1]["note"]
        assert report["mask_positions"][3]["status"] == "usable"

    def test_pending_fields_lose_measured_keys(self):
        sk = self._skeleton()
        assert "usable_mask_positions" in sk["pending_fields"]
        report = build_probe_report(sk, CMD, lambda c: _ok_output(1))
        assert "usable_mask_positions" not in report["pending_fields"]
        assert "mask_positions" not in report["pending_fields"]

    def test_probe_section_has_timestamp(self):
        report = build_probe_report(self._skeleton(), CMD, lambda c: _ok_output(1))
        probe = report["probe"]
        assert probe["probed_at"]
        assert probe["stream_cmd"] == CMD
        assert "IMX728" in probe["detected"]

    def test_components_filled_from_log(self):
        sk = self._skeleton()
        sk["components"]["deserializer"] = ""
        report = build_probe_report(sk, CMD, lambda c: _ok_output(1))
        assert report["components"]["deserializer"] == "MAX96712"

    def test_original_skeleton_not_mutated(self):
        sk = self._skeleton()
        build_probe_report(sk, CMD, lambda c: _ok_output(1))
        assert sk["usable_mask_positions"] == []

    def test_all_failed_still_returns_structured(self):
        report = build_probe_report(self._skeleton(), CMD,
                                    lambda c: _fail_output(1, 1))
        assert report["usable_mask_positions"] == []
        assert set(report["mask_positions"]) == {1, 3}
