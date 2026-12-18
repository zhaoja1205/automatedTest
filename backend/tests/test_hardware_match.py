"""hardware_match：用例与板卡 profile 的硬件匹配校验。

规则对齐参考 skill 的 check_hardware_match：
1. mask 位：用例 -m 的非 0 位必须在 usable_mask_positions 内
2. sensor：用例要测的 sensor 必须在 sensors_available 内
3. 解串器：用例前置条件提到的 96712/96724 等须与板子一致
4. 加串器 / 电源：同理

评审结论 #3：mismatch 只警告，不阻断执行。
"""
import pytest

from app.core import hardware_match


BOARD = {
    "board": {"name": "新石器 Hirain BowNeo", "platform_config": "MIXGROUP_HIRAINBOWNEO_CPHY"},
    "components": {
        "deserializer": "MAX96712",
        "serializer": "MAX96717",
        "power": "MAX20087",
        "sensors_available": ["IMX728"],
    },
    "usable_mask_positions": [3],
    "mask_positions": {
        3: {"usable_links": [0, 1, 2, 3], "sensor": "IMX728"},
        1: {"status": "unavailable", "note": "Master start failed. status: 6（实测起流失败）"},
    },
}


def case(steps="", prerequisites="", description="", expected=""):
    return {
        "test_steps": steps,
        "prerequisites": prerequisites,
        "description": description,
        "expected_result": expected,
    }


# ---------- 无板卡 profile：一律视为未知，不误报 ----------

def test_no_board_profile_is_unknown_not_mismatch():
    res = hardware_match.check_hardware_match(case(steps="./nvsipl_camera -m 0 0 0x0001 0"), {})
    assert res["hardware_match"] == "unknown"
    assert res["matched"] is True
    assert res["reason"] == ""


def test_empty_board_is_unknown():
    res = hardware_match.check_hardware_match(case(steps="./nvsipl_camera -m 0 0 0x0001 0"), {"board": {}})
    assert res["hardware_match"] == "unknown"


# ---------- mask 位 ----------

def test_mask_position_3_ok():
    res = hardware_match.check_hardware_match(case(steps="./nvsipl_camera -m 0 0 0x0001 0"), BOARD)
    assert res["hardware_match"] == "match"
    assert res["matched"] is True
    assert res["active_positions"] == [3]


def test_mask_position_1_mismatch_with_suggestion():
    res = hardware_match.check_hardware_match(case(steps="./nvsipl_camera -m 0x0001 0 0 0"), BOARD)
    assert res["hardware_match"] == "mismatch"
    assert res["matched"] is False
    assert "第1位" in res["reason"]
    assert any("第3位" in s for s in res["suggestions"])
    assert res["expected_mask"] == "0 0 0x0001 0"


def test_mask_suggestion_none_when_all_positions_unusable():
    # 板卡 profile 没写可用位清单 = 未实测，不能判 mismatch
    board = dict(BOARD, usable_mask_positions=[])
    res = hardware_match.check_hardware_match(case(steps="./nvsipl_camera -m 0x0001 0 0 0"), board)
    assert res["hardware_match"] == "unknown"
    assert res["active_positions"] == [1]


def test_mask_quoted_with_hex_padding():
    res = hardware_match.check_hardware_match(
        case(steps='./nvsipl_camera -c cfg -m "0x0001 0 0x0010 0"'), BOARD)
    assert res["active_positions"] == [1, 3]
    # 第1位不可用 → 整体 mismatch
    assert res["hardware_match"] == "mismatch"
    assert res["expected_mask"] == "0 0 0x0001 0"


def test_mask_without_usable_list_only_reports_position():
    # board 段为空、无组件、无可用位清单 → 整个 profile 视为空，直接 unknown，不解析
    board = {"board": {}, "components": {}, "usable_mask_positions": [], "mask_positions": {}}
    res = hardware_match.check_hardware_match(case(steps="./nvsipl_camera -m 0x0001 0 0 0"), board)
    assert res["hardware_match"] == "unknown"
    assert res["active_positions"] == []


def test_mask_seen_but_no_usable_list_is_unknown():
    # 板卡有组件信息但没实测 mask 位 → 不判 mismatch，仍记录用例点亮的位
    board = {"board": {"name": "x"}, "components": {"deserializer": "MAX96712"},
             "usable_mask_positions": [], "mask_positions": {}}
    res = hardware_match.check_hardware_match(case(steps="./nvsipl_camera -m 0x0001 0 0 0"), board)
    assert res["hardware_match"] == "unknown"
    assert res["active_positions"] == [1]


def test_case_without_mask_is_not_unknown():
    # 没有任何硬件线索 → unknown（未判定），但绝不是 mismatch
    res = hardware_match.check_hardware_match(case(steps="./nvsipl_camera -c cfg -f 1"), BOARD)
    assert res["hardware_match"] == "unknown"
    assert res["matched"] is True
    assert res["active_positions"] == []


def test_unextractable_mask_is_not_mismatch():
    # 交互输入行里的 mask 不算（必须带 -m 且能解析出值）
    res = hardware_match.check_hardware_match(case(steps="输入 0x0001"), BOARD)
    assert res["hardware_match"] == "unknown"
    assert res["matched"] is True


# ---------- sensor ----------

def test_sensor_available_match():
    res = hardware_match.check_hardware_match(
        case(steps="./nvsipl_camera -m 0 0 0x0001 0", description="测试 IMX728 出流"), BOARD)
    assert res["hardware_match"] == "match"
    assert res["sensor"] == "IMX728"


def test_sensor_not_available_mismatch():
    res = hardware_match.check_hardware_match(
        case(steps="./nvsipl_camera -m 0 0 0x0001 0", description="测试 ISX031 出流"), BOARD)
    assert res["hardware_match"] == "mismatch"
    assert "ISX031" in res["reason"]
    assert any("IMX728" in s for s in res["suggestions"])


def test_sensor_in_prerequisites_detected():
    res = hardware_match.check_hardware_match(
        case(steps="./nvsipl_camera -c cfg", prerequisites="板端接 OX05B1S"), BOARD)
    assert res["hardware_match"] == "mismatch"
    assert res["sensor"] == "OX05B1S"


def test_no_sensor_mentioned_gives_unknown_not_match():
    # 用例不涉及任何硬件线索 → 未判定，不冒充 match
    res = hardware_match.check_hardware_match(case(steps="./nvsipl_camera -c cfg"), BOARD)
    assert res["hardware_match"] == "unknown"
    assert res["sensor"] == ""


def test_sensors_available_empty_skips_sensor_check():
    board = dict(BOARD, components={"deserializer": "MAX96712"})
    res = hardware_match.check_hardware_match(case(steps="./nvsipl_camera -c cfg", description="测试 ISX031"), board)
    # 板卡没写 sensors_available → 该维度未实测，不判 mismatch
    assert res["hardware_match"] == "unknown"


# ---------- 解串器 / 加串器 / 电源 ----------

def test_deserializer_match():
    res = hardware_match.check_hardware_match(
        case(steps="./nvsipl_camera -c cfg", prerequisites="解串器 MAX96712"), BOARD)
    assert res["hardware_match"] == "match"
    assert res["deserializer"] == "MAX96712"


def test_deserializer_mismatch():
    res = hardware_match.check_hardware_match(
        case(steps="./nvsipl_camera -c cfg", prerequisites="解串器 MAX96724"), BOARD)
    assert res["hardware_match"] == "mismatch"
    assert "MAX96724" in res["reason"]
    assert any("MAX96712" in s for s in res["suggestions"])


def test_deserializer_short_form_detected():
    # 参考 skill 里的写法：96712 / 96724
    res = hardware_match.check_hardware_match(
        case(steps="./nvsipl_camera -c cfg", prerequisites="板端 96724 解串"), BOARD)
    assert res["hardware_match"] == "mismatch"
    assert res["deserializer"] == "MAX96724"


def test_serializer_mismatch():
    res = hardware_match.check_hardware_match(
        case(steps="./nvsipl_camera -c cfg", prerequisites="加串器 MAX9295"), BOARD)
    assert res["hardware_match"] == "mismatch"
    assert res["serializer"] == "MAX9295"


def test_power_mismatch():
    res = hardware_match.check_hardware_match(
        case(steps="./nvsipl_camera -c cfg", prerequisites="电源芯片 MPQ5864"), BOARD)
    assert res["hardware_match"] == "mismatch"
    assert res["power"] == "MPQ5864"


# ---------- 组合与边界 ----------

def test_multiple_mismatches_all_reported():
    res = hardware_match.check_hardware_match(
        case(steps="./nvsipl_camera -m 0x0001 0 0 0",
             prerequisites="解串器 MAX96724", description="测试 ISX031"), BOARD)
    assert res["hardware_match"] == "mismatch"
    assert "第1位" in res["reason"]
    assert "MAX96724" in res["reason"]
    assert "ISX031" in res["reason"]


def test_none_fields_do_not_crash():
    res = hardware_match.check_hardware_match(
        {"test_steps": None, "prerequisites": None, "description": None, "expected_result": None}, BOARD)
    # 没有硬件线索 → unknown，但绝不能崩或误判 mismatch
    assert res["hardware_match"] == "unknown"
    assert res["matched"] is True


def test_result_always_has_required_keys():
    res = hardware_match.check_hardware_match(case(), BOARD)
    for key in ("hardware_match", "matched", "reason", "suggestions",
                "active_positions", "expected_mask", "sensor",
                "deserializer", "serializer", "power"):
        assert key in res


def test_unknown_position_listed_in_reason():
    res = hardware_match.check_hardware_match(case(steps="./nvsipl_camera -m 0x0001 0 0 0"), BOARD)
    # mask_positions 里第 1 位有实测失败原因，应带出来便于诊断
    assert "status" in res["reason"] or "Master start failed" in res["reason"]
