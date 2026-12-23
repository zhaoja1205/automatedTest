"""用例可执行性预检（Unresolved 语义，Phase 2.4）。"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from app.core.unresolved_check import check_unresolved  # noqa: E402

CMD_STEPS = (
    "1. 进入测试目录：cd ~/cbn\n"
    "2. 运行 nvsipl_camera -f /home/nvidia/cbn -m \"0x0001 0 0x0010 0\"\n"
    "3. 查看输出无报错"
)


def _case(**kwargs):
    base = {
        "test_steps": CMD_STEPS,
        "expected_result": "输出正常，无报错",
        "prerequisites": "板端环境正常",
        "description": "基础出图",
    }
    base.update(kwargs)
    return base


def test_normal_case_is_executable():
    assert check_unresolved(_case()) == (False, "")


def test_placeholder_in_steps_is_unresolved():
    unresolved, reason = check_unresolved(_case(test_steps="1. 运行 <待补充>\n2. 查看输出"))
    assert unresolved is True
    assert "<待补充>" in reason
    assert "测试步骤" in reason


def test_placeholder_variants_detected():
    for token in ("<待补充>", "【待补充】", "<待填写>", "<待确认>", "<TODO>", "{{sensor}}"):
        unresolved, _ = check_unresolved(_case(test_steps=f"1. 运行 {token}"))
        assert unresolved is True, token


def test_placeholder_in_other_fields_is_unresolved():
    unresolved, reason = check_unresolved(_case(expected_result="输出包含 <待补充>"))
    assert unresolved is True and "预期结果" in reason

    unresolved, reason = check_unresolved(_case(prerequisites="<TODO>"))
    assert unresolved is True and "前置条件" in reason

    unresolved, reason = check_unresolved(_case(description="待补 {{case}}"))
    assert unresolved is True and "用例描述" in reason


def test_empty_steps_is_unresolved():
    unresolved, reason = check_unresolved(_case(test_steps=""))
    assert unresolved is True
    assert "为空" in reason


def test_prose_only_steps_is_unresolved():
    unresolved, reason = check_unresolved(
        _case(test_steps="1. 确认系统状态正常\n2. 观察画面")
    )
    assert unresolved is True
    assert "没有可执行命令" in reason


def test_mixed_prose_and_command_is_executable():
    unresolved, _ = check_unresolved(
        _case(test_steps="1. 确认系统状态正常\n2. 执行 nvsipl_camera -f /tmp")
    )
    assert unresolved is False


def test_unparseable_steps_without_numbering_still_checked():
    unresolved, reason = check_unresolved(_case(test_steps="<待补充>"))
    assert unresolved is True and "<待补充>" in reason


def test_fault_case_without_fault_name_is_unresolved():
    unresolved, reason = check_unresolved(
        _case(expected_result="注入故障后观察故障报出，并经 DTC 上报")
    )
    assert unresolved is True
    assert "故障名" in reason


def test_fault_case_with_fault_name_is_executable():
    unresolved, _ = check_unresolved(
        _case(
            test_steps="1. 运行故障注入脚本 inject_fault.sh\n2. dmesg | grep SENSOR_FAULT",
            expected_result="观察 SENSOR_FAULT 故障报出",
        )
    )
    assert unresolved is False


def test_fault_name_adjacent_to_chinese_is_recognized():
    """故障名紧挨中文（无空格 / 标点）时也应识别，不误判为缺少故障名。"""
    unresolved, reason = check_unresolved(
        _case(
            description="IMX728clock monitor故障验证",
            expected_result="查看到CDI_SENSOR_CLK_ABNORMAL_ERR故障报出",
        )
    )
    assert unresolved is False, reason


def test_non_fault_case_needs_no_fault_name():
    unresolved, _ = check_unresolved(_case(expected_result="输出正常"))
    assert unresolved is False


def test_none_fields_do_not_crash():
    unresolved, reason = check_unresolved(
        {"test_steps": None, "expected_result": None,
         "prerequisites": None, "description": None}
    )
    assert unresolved is True
    assert "为空" in reason


def test_missing_keys_do_not_crash():
    unresolved, _ = check_unresolved({})
    assert unresolved is True


def test_na_style_tbd_does_not_become_unresolved_when_steps_present():
    """NA 关键字（待写入/TBD）由 NA 逻辑处理，这里不抢判定。"""
    unresolved, _ = check_unresolved(
        _case(prerequisites="待写入", test_steps="1. 执行 nvsipl_camera -f /tmp")
    )
    assert unresolved is False
