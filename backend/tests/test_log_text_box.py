"""文字版日志：在「备注」单元格里建文本框，把日志全文放进去。"""
import os
import re
import sys
import zipfile

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from openpyxl import Workbook, load_workbook  # noqa: E402

from app.core import excel_textbox  # noqa: E402
from app.core.excel_handler import ExcelHandler  # noqa: E402

LOG_MARKER = "--- 执行日志 ---"


def _build_workbook(path, rows=(15, 16)):
    wb = Workbook()
    ws = wb.active
    ws.title = "功能测试"
    headers = {
        "B": "测试用例ID", "C": "测试类型", "E": "测试用例描述",
        "K": "实际结果", "L": "BUG", "M": "备注",
        "N": "测试版本", "O": "实施者", "P": "测试日期",
    }
    for col, title in headers.items():
        ws[f"{col}13"] = title
    for index, row in enumerate(rows):
        ws[f"B{row}"] = f"FT_{index + 1:03d}"
        ws[f"C{row}"] = "功能"
        ws[f"E{row}"] = f"用例 {index + 1}"
        ws[f"M{row}"] = LOG_MARKER + "\nline-a\nline-b"
    wb.save(path)
    return str(path)


def _drawing_xml(path):
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if n.startswith("xl/drawings/drawing")]
        return [(n, z.read(n).decode("utf-8")) for n in sorted(names)]


def _box_count(xml):
    return xml.count('name="%s' % excel_textbox._TEXTBOX_NAME_PREFIX)


def test_text_mode_writes_one_textbox_per_case(tmp_path):
    path = _build_workbook(tmp_path / "case.xlsx")
    handler = ExcelHandler()
    handler.load(path)
    # 日志文件不存在时回退用备注里已有的日志段（模拟草稿恢复）
    assert handler.embed_log_text_boxes(width=320) == 2
    handler.save(str(path))

    drawings = _drawing_xml(path)
    assert drawings, "应当生成 drawing 部件"
    total = sum(_box_count(xml) for _name, xml in drawings)
    assert total == 2
    # 日志全文都写进文本框，且「备注」单元格不再保留日志文字
    boxes = excel_textbox.read_text_boxes(str(path))
    assert boxes[("功能测试", 15, 13)].splitlines() == ["line-a", "line-b"]
    ws = load_workbook(str(path))["功能测试"]
    assert ws["M15"].value in (None, "")
    # 行高 / 列宽放大到能容纳文本框
    assert (ws.row_dimensions[15].height or 0) > 15
    assert (ws.column_dimensions["M"].width or 0) > 8


def test_text_mode_keeps_full_log_in_box(tmp_path):
    """日志全文都写进文本框，靠 vertOverflow="clip" 隐藏超出框体的部分。"""
    path = _build_workbook(tmp_path / "case.xlsx", rows=(15,))
    long_log = "\n".join("第 %04d 行输出 500ms ok" % i for i in range(1, 1501))
    handler = ExcelHandler()
    handler.load(path)
    handler.update_remarks(f"功能测试:15:FT_001",
                           LOG_MARKER + "\n" + long_log, save=False)
    assert handler.embed_log_text_boxes(width=320) == 1
    handler.save(str(path))

    html = "".join(xml for _n, xml in _drawing_xml(path))
    # 全文（含最后一行）都在文本框段落里，没有「已隐藏」之类的替代文字
    assert "第 0001 行输出" in html
    assert "第 1500 行输出" in html
    assert "已隐藏" not in html
    # 溢出由 DrawingML 属性裁剪
    assert 'vertOverflow="clip"' in html
    assert 'horzOverflow="clip"' in html
    # 1500 行日志挤在 409 磅行高里：字号自动缩小
    assert 'sz="600"' in html or 'sz="700"' in html or 'sz="800"' in html


def test_long_log_is_not_truncated_at_char_limit(tmp_path):
    """超过 32767 字符的日志不再被截断：全文写进文本框。"""
    path = _build_workbook(tmp_path / "case.xlsx", rows=(15,))
    long_log = "\n".join("第 %05d 行输出 500ms ok" % i for i in range(1, 4001))
    assert len(long_log) > 32767
    log_file = tmp_path / "case.log"
    log_file.write_text(long_log, encoding="utf-8")

    handler = ExcelHandler()
    handler.load(path)
    # 生产环境日志来自执行日志文件（不受单元格 32000 字符上限影响）；
    # 备注里没有日志段时才会回退读日志文件，这里清掉模板里的占位日志
    handler.test_cases[0].log_file = str(log_file)
    handler.test_cases[0].remarks = ""
    handler.embed_log_text_boxes(width=320)
    handler.save(str(path))

    html = "".join(xml for _n, xml in _drawing_xml(path))
    assert "日志共" not in html and "单框上限" not in html
    # 首行与末行都在框里
    assert "第 00001 行输出" in html
    stored = excel_textbox.read_text_boxes(str(path))[("功能测试", 15, 13)]
    assert len(stored) > 32767
    assert "第 04000 行输出" in stored


def test_hidden_lines_are_restored_on_reload(tmp_path):
    """重新上传时整个日志都能读回备注。"""
    path = _build_workbook(tmp_path / "case.xlsx", rows=(15,))
    long_log = "\n".join("第 %04d 行输出" % i for i in range(1, 1501))
    handler = ExcelHandler()
    handler.load(path)
    handler.update_remarks(f"功能测试:15:FT_001",
                           LOG_MARKER + "\n" + long_log, save=False)
    handler.embed_log_text_boxes(width=320)
    handler.save(str(path))

    handler = ExcelHandler()
    handler.load(str(path))
    remarks = handler.test_cases[0].remarks
    assert "第 0001 行输出" in remarks
    assert "第 1500 行输出" in remarks
    assert "已隐藏" not in remarks


def test_plain_long_text_is_not_clipped_by_code():
    """文本框内容由代码原样写入，不再按框体尺寸删行。"""
    text = "\n".join("line %03d" % i for i in range(400))
    font_pt, width_px, height_px = excel_textbox.plan_text_box(text, 320, 400)
    anchor = excel_textbox.build_anchor_xml(
        0, 0, 0, 0, width_px, height_px, text, font_pt, 3)
    assert "line 000" in anchor and "line 399" in anchor
    assert "已隐藏" not in anchor


def test_text_mode_does_not_stack_on_redownload(tmp_path):
    path = _build_workbook(tmp_path / "case.xlsx", rows=(15,))

    for _ in range(3):
        handler = ExcelHandler()
        handler.load(str(path))
        handler.embed_log_text_boxes(width=320)
        handler.save(str(path))

    total = sum(_box_count(xml) for _n, xml in _drawing_xml(path))
    assert total == 1
    # 重新打开时日志被读回备注，前端 / 重新判定仍能看到
    handler = ExcelHandler()
    handler.load(str(path))
    assert "line-a" in handler.test_cases[0].remarks


def test_switch_to_image_mode_removes_textbox(tmp_path):
    path = _build_workbook(tmp_path / "case.xlsx", rows=(15,))

    handler = ExcelHandler()
    handler.load(path)
    handler.embed_log_text_boxes(width=320)
    handler.save(str(path))
    assert sum(_box_count(xml) for _n, xml in _drawing_xml(path)) == 1

    # 切换为图片模式：下载时先清掉日志文本框
    handler = ExcelHandler()
    handler.load(str(path))
    handler.clear_log_text_boxes()
    handler.save(str(path))
    assert sum(_box_count(xml) for _n, xml in _drawing_xml(path)) == 0


def test_partial_export_keeps_other_textboxes(tmp_path):
    path = _build_workbook(tmp_path / "case.xlsx", rows=(15, 16))
    handler = ExcelHandler()
    handler.load(path)
    handler.embed_log_text_boxes(width=320)
    handler.save(str(path))

    handler = ExcelHandler()
    handler.load(str(path))
    handler.embed_log_text_boxes(
        width=320, case_keys={"功能测试:15:FT_001"})
    handler.save(str(path))

    boxes = excel_textbox.read_text_boxes(str(path))
    assert set(boxes) == {("功能测试", 15, 13), ("功能测试", 16, 13)}


def test_text_mode_limits_log_lines_from_tail(tmp_path):
    """「备注最大日志行数」只保留末尾若干行，并在开头标注省略行数。"""
    path = _build_workbook(tmp_path / "case.xlsx", rows=(15,))
    long_log = "\n".join("第 %04d 行输出" % i for i in range(1, 301))
    handler = ExcelHandler()
    handler.load(path)
    handler.update_remarks(f"功能测试:15:FT_001",
                           LOG_MARKER + "\n" + long_log, save=False)
    assert handler.embed_log_text_boxes(width=320, max_lines=50) == 1
    handler.save(str(path))

    text = excel_textbox.read_text_boxes(str(path))[("功能测试", 15, 13)]
    assert "第 0300 行输出" in text          # 最近输出保留
    assert "第 0001 行输出" not in text      # 前部截掉
    assert "前部 250 行已省略" in text
    body = [line for line in text.split("\n") if line.startswith("第 0")]
    assert len(body) == 50
    assert body[0] == "第 0251 行输出" and body[-1] == "第 0300 行输出"


def test_text_mode_unlimited_lines_by_default(tmp_path):
    path = _build_workbook(tmp_path / "case.xlsx", rows=(15,))
    long_log = "\n".join("第 %04d 行输出" % i for i in range(1, 301))
    handler = ExcelHandler()
    handler.load(path)
    handler.update_remarks(f"功能测试:15:FT_001",
                           LOG_MARKER + "\n" + long_log, save=False)
    handler.embed_log_text_boxes(width=320)
    handler.save(str(path))

    text = excel_textbox.read_text_boxes(str(path))[("功能测试", 15, 13)]
    assert "第 0001 行输出" in text and "第 0300 行输出" in text
    assert "已省略" not in text


def test_plan_text_box_shrinks_font_for_long_log():
    short = excel_textbox.plan_text_box("hello", 320, 500)
    long = excel_textbox.plan_text_box(
        "\n".join("line %d" % i for i in range(200)), 320, 500)
    assert short[0] >= long[0]
    assert long[2] <= 500
    assert short[1] == long[1] == 320


def test_export_roundtrip_keeps_images_and_shapes(tmp_path):
    """同一工作簿既有图片又有文本框时，注入后仍能被 openpyxl 正常读取。"""
    from PIL import Image as PILImage

    path = _build_workbook(tmp_path / "case.xlsx", rows=(15,))
    wb = load_workbook(path)
    logo = tmp_path / "logo.png"
    PILImage.new("RGB", (40, 30), (0, 0, 255)).save(logo)
    from openpyxl.drawing.image import Image as XLImage

    wb["功能测试"].add_image(XLImage(str(logo)), "A1")
    wb.save(path)

    handler = ExcelHandler()
    handler.load(path)
    handler.embed_log_text_boxes(width=320)
    handler.save(str(path))

    wb = load_workbook(str(path))
    ws = wb["功能测试"]
    assert len(ws._images) == 1
    boxes = excel_textbox.read_text_boxes(str(path))
    assert ("功能测试", 15, 13) in boxes


def test_download_text_mode_creates_textbox(tmp_path, monkeypatch):
    """下载接口在文字模式下的完整链路：备注列日志 → 文本框。"""
    import uuid

    from fastapi.testclient import TestClient

    from app.api import routes as routes_module
    from app.main import app

    session_id = uuid.uuid4().hex
    monkeypatch.chdir(tmp_path)
    # 结果文件按会话上传目录查找，指向临时目录以免写入真实 backend/uploads
    monkeypatch.setattr(routes_module, "_BACKEND_ROOT", str(tmp_path))
    client = TestClient(app, headers={"X-Session-ID": session_id})

    path = _build_workbook(tmp_path / "case.xlsx", rows=(15,))
    # 结果文件放在会话上传目录，下载接口从这里定位
    upload_dir = tmp_path / "uploads" / session_id
    upload_dir.mkdir(parents=True)
    result_path = upload_dir / "case.xlsx"
    os.replace(path, result_path)

    resp = client.post("/api/workspace/config", json={
        "log_remark_mode": "text",
        "log_text_box_width": 360,
        "generate_bug_list": False,
    })
    assert resp.status_code == 200, resp.text

    resp = client.get("/api/download/results", params={"regenerate_stats": False})
    assert resp.status_code == 200, resp.text
    out_path = tmp_path / "out.xlsx"
    out_path.write_bytes(resp.content)

    boxes = excel_textbox.read_text_boxes(str(out_path))
    assert ("功能测试", 15, 13) in boxes
    assert "line-a" in boxes[("功能测试", 15, 13)]
    # 「备注」单元格里不再重复保存同一份日志文字
    ws = load_workbook(str(out_path))["功能测试"]
    assert ws["M15"].value in (None, "")


def test_textbox_sits_above_case_screenshots(tmp_path):
    """同一备注单元格里：日志文本框在上，用例截图排在文本框下方。"""
    from PIL import Image as PILImage

    path = _build_workbook(tmp_path / "case.xlsx", rows=(15,))
    image_dir = tmp_path / "images" / "FT_001"
    image_dir.mkdir(parents=True)
    PILImage.new("RGB", (200, 120), (10, 200, 10)).save(image_dir / "1.png")

    handler = ExcelHandler()
    handler.load(path)
    handler.embed_log_text_boxes(width=360)
    assert handler.embed_case_images(str(tmp_path / "images")) == 1
    handler.save(str(path))

    import re

    xml = "".join(x for _n, x in _drawing_xml(path))
    blocks = re.findall(r"<oneCellAnchor>.*?</oneCellAnchor>", xml, re.S)
    assert len(blocks) == 2

    def _anchor(block):
        off = int(re.search(r"<rowOff>(\d+)</rowOff>", block).group(1))
        height = int(re.search(r'<ext cx="\d+" cy="(\d+)"/>', block).group(1))
        return off, height

    box_off, box_h = _anchor(next(b for b in blocks if "<sp " in b))
    pic_off, _pic_h = _anchor(next(b for b in blocks if "<pic>" in b))
    # 文本框从单元格顶部开始，截图排在文本框下方
    assert box_off < pic_off
    assert pic_off >= box_off + box_h
