"""阈值调优建议（Phase 3.6）的样本筛选与建议生成。"""
import pytest

from app.core.threshold_tuning import (
    build_tuning_report,
    classify_failure_noise,
    collect_samples,
    heuristic_suggestions,
    infer_criterion_type,
)

MAPPING = {
    "log_keyword_present": {"oracle": "keyword", "threshold": 0.8},
    "numeric_fps": {"oracle": "numeric", "tolerance": 0.2},
}

DEFAULTS = {
    "log_keyword_present": {"oracle": "keyword", "threshold": 0.8},
    "numeric_fps": {"oracle": "numeric", "tolerance": 0.2},
}


class TestClassifyNoise:
    @pytest.mark.parametrize("text,expected", [
        ("命令执行超时 (timeout)", "执行超时"),
        ("Connection refused", "连接中断"),
        ("Permission denied", "权限问题"),
        ("No such file or directory", "文件缺失"),
        ("Segmentation fault (core dumped)", "进程崩溃"),
        ("Authentication failed", "SSH 认证失败"),
        ("No space left on device", "磁盘空间"),
    ])
    def test_env_patterns(self, text, expected):
        assert classify_failure_noise("Fail", text) == expected

    def test_real_failure_is_not_noise(self):
        assert classify_failure_noise("Fail", "检测到帧数为 0，与期望 30fps 不符") is None

    def test_only_fail_counts(self):
        assert classify_failure_noise("Pass", "Connection refused") is None
        assert classify_failure_noise("Unresolved", "timeout") is None

    def test_empty(self):
        assert classify_failure_noise("Fail", "") is None


class TestCollectSamples:
    def test_picks_noisy_fails_only(self):
        results = [
            {"case_id": "C1", "status": "Fail", "actual_result": "timeout",
             "expected_result": "日志中出现 ABC，无报错"},
            {"case_id": "C2", "status": "Fail", "actual_result": "帧数不符，期望 30",
             "expected_result": "帧率达到 30fps"},
            {"case_id": "C3", "status": "Pass", "actual_result": "ok"},
        ]
        samples = collect_samples(results)
        assert [s["case_id"] for s in samples] == ["C1"]
        assert samples[0]["noise_reason"] == "执行超时"

    def test_truncates_actual_output(self):
        long_text = "Connection refused\n" + "x" * 1000
        samples = collect_samples([
            {"case_id": "C1", "status": "Fail", "actual_result": long_text}])
        assert len(samples[0]["actual_result"]) <= 400

    def test_empty_input(self):
        assert collect_samples([]) == []
        assert collect_samples(None) == []


class TestInferCriterion:
    def test_numeric(self):
        assert infer_criterion_type("帧率不低于 30fps") == "numeric_fps"

    def test_keyword(self):
        assert infer_criterion_type("日志中出现 ABC 关键字") == "log_keyword_present"

    def test_unknown(self):
        assert infer_criterion_type("") == "unknown"


class TestHeuristicSuggestions:
    def _samples(self, n=3):
        return [{
            "case_id": f"C{i}", "status": "Fail", "expected_result": "日志中出现 ABC",
            "actual_result": "timeout", "noise_reason": "执行超时", "match_reason": "",
        } for i in range(n)]

    def test_no_samples_no_suggestions(self):
        assert heuristic_suggestions([], MAPPING) == []

    def test_threshold_moves_down(self):
        tips = heuristic_suggestions(self._samples(), MAPPING)
        tip = next(t for t in tips if t["criterion"] == "log_keyword_present")
        assert tip["key"] == "threshold"
        assert tip["proposed"] < tip["current"]
        assert tip["sample_count"] == 3

    def test_threshold_clamped(self):
        low = {"log_keyword_present": {"threshold": 0.3}}
        tips = heuristic_suggestions(self._samples(), low)
        assert tips[0]["proposed"] >= 0.3

    def test_fps_tolerance_moves_up(self):
        samples = [{"case_id": "C1", "status": "Fail", "expected_result": "帧率达到 30fps",
                    "actual_result": "timeout", "noise_reason": "执行超时"}]
        tips = heuristic_suggestions(samples, MAPPING)
        tip = next(t for t in tips if t["criterion"] == "numeric_fps")
        assert tip["key"] == "tolerance"
        assert tip["proposed"] > tip["current"]

    def test_falls_back_to_defaults_when_mapping_empty(self):
        tips = heuristic_suggestions(self._samples(), {}, DEFAULTS)
        assert tips and tips[0]["current"] == 0.8


class TestBuildReport:
    def _results(self):
        return [{"case_id": "C1", "status": "Fail",
                 "expected_result": "日志中出现 ABC", "actual_result": "Connection refused"}]

    def test_heuristic_source_without_ai(self):
        report = build_tuning_report(self._results(), MAPPING, DEFAULTS)
        assert report["source"] == "heuristic"
        assert report["sample_count"] == 1
        assert report["needs_review"] is True
        assert report["suggestions"][0]["source"] == "heuristic"

    def test_ai_source_overrides(self):
        advice = {
            "suggestions": [{
                "criterion": "log_keyword_present", "key": "threshold",
                "current": 0.8, "proposed": 0.6,
                "reason": "关键字常因模式差异缺一两个", "confidence": "medium",
            }],
            "note": "多集数据支持下调",
        }
        report = build_tuning_report(self._results(), MAPPING, DEFAULTS, advice)
        assert report["source"] == "ai"
        assert report["note"] == "多集数据支持下调"
        tip = report["suggestions"][0]
        assert tip["proposed"] == 0.6
        assert tip["sample_count"] == 1  # 保留本地统计
        assert tip["source"] == "ai"

    def test_ai_missed_items_kept_as_heuristic(self):
        advice = {"suggestions": [{
            "criterion": "log_keyword_present", "proposed": 0.7, "reason": "x"}]}
        samples = [
            {"case_id": "C1", "status": "Fail", "expected_result": "日志中出现 ABC",
             "actual_result": "timeout"},
            {"case_id": "C2", "status": "Fail", "expected_result": "帧率达到 30fps",
             "actual_result": "timeout"},
        ]
        report = build_tuning_report(samples, MAPPING, DEFAULTS, advice)
        sources = {s["criterion"]: s["source"] for s in report["suggestions"]}
        assert sources["log_keyword_present"] == "ai"
        assert sources["numeric_fps"] == "heuristic"

    def test_malformed_ai_items_ignored(self):
        advice = {"suggestions": [{"criterion": "", "proposed": 0.5},
                                  {"criterion": "numeric_fps", "proposed": "abc"}]}
        report = build_tuning_report(self._results(), MAPPING, DEFAULTS, advice)
        assert report["source"] == "heuristic"

    def test_no_samples_reports_empty(self):
        report = build_tuning_report([], MAPPING, DEFAULTS)
        assert report["sample_count"] == 0
        assert report["suggestions"] == []
        assert report["needs_review"] is False

    def test_samples_capped(self):
        results = [{"case_id": f"C{i}", "status": "Fail",
                    "expected_result": "日志中出现 ABC", "actual_result": "timeout"}
                   for i in range(80)]
        report = build_tuning_report(results, MAPPING, DEFAULTS)
        assert report["sample_count"] == 80
        assert len(report["samples"]) == 50
