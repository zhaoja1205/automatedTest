"""中英对照的步骤文本：相同编号只识别第一次出现（中文），英文翻译列表忽略。"""
from app.core.command_parser import CommandParser


ZH = (
    "1. 执行命令：./nvsipl_camera -c JLR_MIXGROUP_CPHY_x4 -m \"0 0 0x1000 0\" -R -0 -1 -2 -s -Z\n"
    "2. 在终端B执行命令：./fault_simulation_728_qnx_landrover.sh -i 7 -a 1a -n 1\n"
    "3. 在终端A观察故障被主动上报\n"
    "4. 将板卡终端A输出截图保存到N列"
)

EN = (
    "1. SSH to the board, navigate to /storage/lgl/git, enter: "
    "./nvsipl_camera -c JLR_MIXGROUP_CPHY_x4 -m \"0 0 0x1000 0\" -R -0 -1 -2 -s -Z\n"
    "(1) View configuration name: ./nvsipl_camera -l\n"
    "2. In board terminal B, SSH to the board, navigate to /storage/lgl/git, inject fault\n"
    "   ./fault_simulation_728_qnx_landrover.sh -i 7 -a 1a -n 1\n"
    "3. In board terminal A, observe the fault being actively reported\n"
    "4. Save board terminal A output screenshot to column N"
)


def test_duplicate_step_number_keeps_first_occurrence_only():
    steps = CommandParser.parse(ZH + "\n" + EN)
    assert [s.step_num for s in steps] == [1, 2, 3, 4]
    commands = [s.command for s in steps if s.kind == "command"]
    assert commands == [
        "./nvsipl_camera -c JLR_MIXGROUP_CPHY_x4 -m \"0 0 0x1000 0\" -R -0 -1 -2 -s -Z",
        "./fault_simulation_728_qnx_landrover.sh -i 7 -a 1a -n 1",
    ]


def test_english_only_step_text_still_parsed():
    steps = CommandParser.parse(EN)
    assert [s.step_num for s in steps] == [1, 2, 3, 4]
    assert "./fault_simulation_728_qnx_landrover.sh -i 7 -a 1a -n 1" in [
        s.command for s in steps if s.kind == "command"
    ]


def test_duplicate_number_with_empty_first_content_keeps_second():
    text = "1.\n1. 执行命令：./nvsipl_camera -l\n2. 执行命令：ls /tmp"
    steps = CommandParser.parse(text)
    assert [s.command for s in steps if s.kind == "command"] == [
        "./nvsipl_camera -l", "ls /tmp",
    ]
