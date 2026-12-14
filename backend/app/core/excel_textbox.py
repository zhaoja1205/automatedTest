"""把「备注」列的执行日志放进 Excel 文本框（DrawingML 形状）。

openpyxl 3.1.2 的形状支持不完整：``Shape`` 序列化时 ``cNvSpPr`` 会抛出
``AttributeError: 'Bool' object has no attribute 'to_tree'``，无法通过 API
生成文本框。因此这里在 openpyxl 保存工作簿**之后**直接改写 xlsx 包：
往该工作表的 drawing 部件里追加 ``<oneCellAnchor><sp txBox="1">`` 段落。

另外，openpyxl 读取时同样会丢弃所有形状（``reader/drawings.py`` 只保留
图片与图表），所以「下载 → 重新上传 → 再下载」时形状天然不会叠加：
``ExcelHandler.load`` 用 :func:`read_text_boxes` 把文本框里的日志读回
``TestCase.remarks``，再下载时按当前配置重新生成。

对外接口：

- :func:`plan_text_box`  按日志内容估算文本框字号与尺寸（px）
- :func:`inject_text_boxes`  保存后把文本框写进 xlsx
- :func:`read_text_boxes`  读取工作簿里已有的日志文本框
- :func:`remove_text_boxes`  按单元格移除日志文本框
- :func:`anchor_text`  解析一个文本框片段里的日志文本
"""
from __future__ import annotations

import math
import os
import posixpath
import re
import zipfile
from typing import Dict, Iterable, List, Mapping, Optional, Tuple
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape, unescape

# Excel 中 1 像素 = 9525 EMU（96 DPI）
_EMU_PER_PX = 9525
# 1 磅 = 4/3 像素
_PX_PER_PT = 4.0 / 3.0

# 文本框内边距（EMU）：0.05 英寸，左右上下各 3.6 磅
_TEXT_INSET_EMU = 45720
_TEXT_INSET_PT = 3.6

# 文本框名称前缀：用于「重新下载」时识别并替换上一次注入的形状
_TEXTBOX_NAME_PREFIX = "LogBox"

# 单个文本框的字符上限。Excel 的形状文本与单元格文本一样受 32767 字符
# 限制，超出后 Excel 打开时可能提示「内容有问题」甚至修复文件；日志本身
# 也受工作区 ``case_log_max_kb`` 约束。截断时在末尾追加提示，不会静默丢内容。
_TEXT_BOX_MAX_CHARS = 32767

# 估算自动换行时最多采样的行数：超长日志按样本行宽 × 总行数外推，
# 避免逐字扫描几百万字符拖慢导出。
_SIZE_SAMPLE_LINES = 300

# 文本框允许的字号范围（磅）
FONT_MIN_PT = 6
FONT_MAX_PT = 12

_TEXT_FILL = "FFFFFF"
_TEXT_BORDER = "D0D7DE"
_TEXT_COLOR = "1F2937"

_DRAWING_REL_TYPE = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing"
)
_DRAWING_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.drawing+xml"
)
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
_XDR_NS = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ANCHOR_RE = re.compile(r"<oneCellAnchor>.*?</oneCellAnchor>", re.S)
_CNVPR_ID_RE = re.compile(r'cNvPr id="(\d+)"')
_DRAWING_PART_RE = re.compile(r"^xl/drawings/drawing(\d+)\.xml$")
_T_RE = re.compile(r"<a:t(?:\s[^>]*)?>(.*?)</a:t>", re.S)



def sanitize_text(text: str) -> str:
    """清理日志文本：剔除 XML / Excel 不接受的控制字符，统一换行与制表符。"""
    if not text:
        return ""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _CONTROL_CHARS.sub("", cleaned)
    # 制表符在文本框里没有制表位，按 4 个空格展开，保持缩进层次
    cleaned = cleaned.replace("\t", "    ")
    return cleaned


def truncate_text(text: str, limit: int = _TEXT_BOX_MAX_CHARS) -> str:
    """超过 ``limit`` 个字符时保留开头并追加省略提示。

    Excel 的文本框最多容纳 32767 个字符（与单元格一致），因此超长日志必须
    截断；提示里说明原始长度，用户可到执行日志文件里看完整内容。
    返回文本（含提示）总长度不超过 ``limit``。
    """
    if limit <= 0 or len(text) <= limit:
        return text
    suffix = (
        "\n… 日志共 %d 个字符，超出文本框单框上限（%d），"
        "已保留前 %%d 个字符；完整内容见该用例的执行日志文件 …"
    ) % (len(text), limit)
    keep = max(1, limit - len(suffix))
    kept = text[:keep]
    cut = kept.rfind("\n")
    if cut > keep // 2:
        kept = kept[:cut]
    return kept + (suffix % len(kept))


def _is_wide(ch: str) -> bool:
    """判断字符是否按全角宽度排版（中文 / 日文 / 韩文 / 全角符号）。"""
    code = ord(ch)
    return (
        0x1100 <= code <= 0x115F
        or 0x2E80 <= code <= 0xA4CF
        or 0xAC00 <= code <= 0xD7A3
        or 0xF900 <= code <= 0xFAFF
        or 0xFE30 <= code <= 0xFE4F
        or 0xFF00 <= code <= 0xFF60
        or 0xFFE0 <= code <= 0xFFE6
    )


def _line_width_pt(line: str, font_pt: float) -> float:
    """按「全角 = 1 字号、半角 = 0.5 字号」估算一行文本的宽度（磅）。"""
    narrow = 0
    wide = 0
    for ch in line:
        if _is_wide(ch):
            wide += 1
        else:
            narrow += 1
    return (wide + narrow * 0.5) * font_pt


def _wrapped_line_count(text: str, inner_width_pt: float,
                        font_pt: float) -> float:
    """估算文本框自动换行后的行数；超长日志按样本外推。"""
    if inner_width_pt <= 0:
        return 0.0
    lines = text.split("\n")
    total = len(lines)
    if total <= 0:
        return 0.0
    sample = lines[:_SIZE_SAMPLE_LINES]
    count = 0.0
    for line in sample:
        if not line:
            count += 1
            continue
        width = _line_width_pt(line, font_pt)
        count += max(1.0, math.ceil(width / inner_width_pt))
    if total > len(sample):
        # 按样本文本的平均行宽外推剩余行，避免逐字扫描超大日志
        sampled_text = "\n".join(sample)
        avg = count / max(1, len(sample))
        rest = total - len(sample)
        rest_chars = len(text) - len(sampled_text)
        if sampled_text:
            char_ratio = rest_chars / float(max(1, len(sampled_text)))
            count += avg * rest * min(1.0, max(char_ratio, 1.0 / avg))
        else:
            count += avg * rest
    return count


def plan_text_box(text: str, max_width_px: int, max_height_px: int,
                  font_min: int = FONT_MIN_PT,
                  font_max: int = FONT_MAX_PT) -> Tuple[int, int, int]:
    """计算文本框的字号与尺寸，返回 ``(字号 pt, 宽 px, 高 px)``。

    宽度取 ``max_width_px``；高度不超过 ``max_height_px``（单元格行高上限）。
    字号在 ``font_min`` ~ ``font_max`` 之间自适应：优先用大字号，放不下时
    逐级缩小；缩到最小字号仍放不下就按 ``max_height_px`` 截断——日志文本
    仍然完整写在文本框里，用户可拖大文本框查看。
    """
    text = text or ""
    width_px = max(80, int(max_width_px or 0))
    height_px = max(40, int(max_height_px or 0))
    for font_pt in range(int(font_max), int(font_min) - 1, -1):
        inner_width_pt = width_px / _PX_PER_PT - 2 * _TEXT_INSET_PT
        line_count = _wrapped_line_count(text, inner_width_pt, font_pt)
        needed_pt = line_count * font_pt * 1.25 + 2 * _TEXT_INSET_PT
        if needed_pt * _PX_PER_PT <= height_px:
            return font_pt, width_px, max(24, int(round(needed_pt * _PX_PER_PT)))
    return int(font_min), width_px, height_px


def _paragraph_xml(line: str, font_pt: int) -> str:
    """把一行日志转成一个 DrawingML 段落。"""
    sz = str(int(round(font_pt * 100)))
    if not line:
        # 空行也要带上字号，否则按主题默认字号（18pt）留出一大段空白
        return (
            '<a:p><a:pPr algn="l"><a:defRPr lang="zh-CN" sz="%s"/></a:pPr>'
            '<a:endParaRPr lang="zh-CN" sz="%s"/></a:p>' % (sz, sz)
        )
    return (
        '<a:p><a:pPr algn="l"><a:defRPr lang="zh-CN" sz="%s">'
        '<a:solidFill><a:srgbClr val="%s"/></a:solidFill>'
        '<a:latin typeface="Consolas"/>'
        '<a:ea typeface="Noto Sans CJK SC"/>'
        '</a:defRPr></a:pPr>'
        '<a:r><a:rPr lang="zh-CN" sz="%s"/>'
        '<a:t xml:space="preserve">%s</a:t></a:r></a:p>'
    ) % (sz, _TEXT_COLOR, sz, escape(line))


def build_anchor_xml(col: int, row: int, x_px: float, y_px: float,
                     width_px: float, height_px: float, text: str,
                     font_pt: int, shape_id: int) -> str:
    """生成一个文本框的 ``<oneCellAnchor>`` 片段（列 / 行从 0 起）。"""
    cx = max(1, int(round(width_px * _EMU_PER_PX)))
    cy = max(1, int(round(height_px * _EMU_PER_PX)))
    off_x = max(0, int(round(x_px * _EMU_PER_PX)))
    off_y = max(0, int(round(y_px * _EMU_PER_PX)))
    lines = sanitize_text(text).split("\n") if text else [""]
    paragraphs = "".join(_paragraph_xml(line, font_pt) for line in lines)
    return (
        '<oneCellAnchor>'
        '<from><col>%d</col><colOff>%d</colOff><row>%d</row><rowOff>%d</rowOff></from>'
        '<ext cx="%d" cy="%d"/>'
        '<sp xmlns:a="%s">'
        '<nvSpPr><cNvPr id="%d" name="%s %d"/><cNvSpPr txBox="1"/></nvSpPr>'
        '<spPr>'
        '<a:xfrm><a:off x="0" y="0"/><a:ext cx="%d" cy="%d"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
        '<a:solidFill><a:srgbClr val="%s"/></a:solidFill>'
        '<a:ln w="9525"><a:solidFill><a:srgbClr val="%s"/></a:solidFill></a:ln>'
        '</spPr>'
        '<txBody>'
        '<a:bodyPr wrap="square" lIns="%d" tIns="%d" rIns="%d" bIns="%d" anchor="t">'
        '<a:noAutofit/></a:bodyPr>'
        '<a:lstStyle/>'
        '%s'
        '</txBody>'
        '</sp>'
        '<clientData/></oneCellAnchor>'
    ) % (
        int(col), off_x, int(row), off_y, cx, cy, _A_NS, shape_id,
        _TEXTBOX_NAME_PREFIX, shape_id, cx, cy, _TEXT_FILL, _TEXT_BORDER,
        _TEXT_INSET_EMU, _TEXT_INSET_EMU, _TEXT_INSET_EMU, _TEXT_INSET_EMU,
        paragraphs,
    )


def _rel_id_number(value: str) -> int:
    match = re.search(r"(\d+)$", value or "")
    return int(match.group(1)) if match else 0


def _resolve_target(base_part: str, target: str) -> str:
    """把关系里的相对 / 绝对 Target 解析成包内路径。"""
    target = (target or "").replace("\\", "/")
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(
        posixpath.join(posixpath.dirname(base_part), target)
    )


def _relative_target(base_part: str, part: str) -> str:
    return posixpath.relpath(part, posixpath.dirname(base_part))


def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _sheet_parts(payload: Mapping[str, bytes]) -> Dict[str, str]:
    """解析工作簿，返回 ``{Sheet 名称: 工作表部件路径}``。"""
    workbook = payload.get("xl/workbook.xml")
    rels = payload.get("xl/_rels/workbook.xml.rels")
    if not workbook or not rels:
        return {}
    try:
        wb_root = ET.fromstring(workbook)
        rel_root = ET.fromstring(rels)
    except ET.ParseError:
        return {}
    targets: Dict[str, str] = {}
    for el in rel_root.iter():
        if _localname(el.tag) != "Relationship":
            continue
        rid = el.get("Id") or ""
        target = el.get("Target") or ""
        if rid and target:
            targets[rid] = _resolve_target("xl/workbook.xml", target)
    mapping: Dict[str, str] = {}
    for el in wb_root.iter():
        if _localname(el.tag) != "sheet":
            continue
        name = el.get("name") or ""
        rid = ""
        for key, value in el.attrib.items():
            if _localname(key) == "id":
                rid = value
        part = targets.get(rid)
        if name and part:
            mapping[name] = part
    return mapping


def _rels_path(part: str) -> str:
    return posixpath.join(
        posixpath.dirname(part), "_rels",
        posixpath.basename(part) + ".rels",
    )


def _drawing_part_number(payload: Mapping[str, bytes]) -> int:
    numbers = [
        int(match.group(1)) for name in payload
        for match in [_DRAWING_PART_RE.match(name)] if match
    ]
    return (max(numbers) + 1) if numbers else 1


def _new_drawing_part(payload: Dict[str, bytes]) -> str:
    """新建一个空的 drawing 部件并登记内容类型，返回部件路径。"""
    part = "xl/drawings/drawing%d.xml" % _drawing_part_number(payload)
    payload[part] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<wsDr xmlns="%s"/>' % _XDR_NS
    ).encode("utf-8")
    _add_content_type_override(payload, part)
    return part


def _parse_rels(raw: bytes) -> Optional[ET.Element]:
    try:
        return ET.fromstring(raw)
    except ET.ParseError:
        return None


def _append_relationship(raw_rels: bytes, rel_type: str, target: str,
                         rid: str) -> bytes:
    """在关系文件的 ``</Relationships>`` 前追加一条关系（保留原有命名空间写法）。"""
    text = (raw_rels or b"").decode("utf-8")
    match = None
    for candidate in re.finditer(
            r"</((?:[\w.-]+:)?)Relationships>", text):
        match = candidate
    if match is None:
        element = '<Relationship Type="%s" Target="%s" Id="%s"/>' % (
            rel_type, escape(target, {'"': "&quot;"}), rid)
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="%s">%s</Relationships>'
            % (_REL_NS, element)
        ).encode("utf-8")
    # 沿用原文件的命名空间前缀（ElementTree 序列化后可能是 ns0: 前缀）
    prefix = match.group(1)
    element = '<%sRelationship Type="%s" Target="%s" Id="%s"/>' % (
        prefix, rel_type, escape(target, {'"': "&quot;"}), rid)
    index = match.start()
    return (text[:index] + element + text[index:]).encode("utf-8")


def _ensure_drawing_part(payload: Dict[str, bytes],
                         sheet_part: str) -> Tuple[str, str]:
    """确保工作表关联了 drawing 部件。

    返回 ``(drawing 部件路径, 需要补进工作表 XML 的关系 Id)``：
    工作表已有 drawing 关系时第二个值为空串（工作表 XML 无需改动）。
    """
    rels_part = _rels_path(sheet_part)
    raw_rels = payload.get(rels_part)
    root = _parse_rels(raw_rels) if raw_rels else None

    drawing_part = ""
    max_rel = 0
    if root is not None:
        for el in root.iter():
            if _localname(el.tag) != "Relationship":
                continue
            max_rel = max(max_rel, _rel_id_number(el.get("Id") or ""))
            if (el.get("Type") or "").endswith("/drawing"):
                drawing_part = _resolve_target(
                    sheet_part, el.get("Target") or "")

    if drawing_part and drawing_part in payload:
        return drawing_part, ""

    if drawing_part:
        # 关系存在但部件缺失：补一个空 drawing，保持既有 rId 不变
        payload[drawing_part] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<wsDr xmlns="%s"/>' % _XDR_NS
        ).encode("utf-8")
        _add_content_type_override(payload, drawing_part)
        return drawing_part, ""

    part = _new_drawing_part(payload)
    rid = "rId%d" % (max_rel + 1)
    payload[rels_part] = _append_relationship(
        raw_rels or b"", _DRAWING_REL_TYPE,
        _relative_target(sheet_part, part), rid,
    )
    return part, rid


def _insert_drawing_element(sheet_xml: str, rid: str) -> str:
    """在工作表 XML 里补一个 ``<drawing r:id="...">`` 引用。"""
    if re.search(r"<(?:(?:[\w.-]+):)?drawing[\s/>]", sheet_xml):
        return sheet_xml
    element = (
        '<drawing xmlns:r="http://schemas.openxmlformats.org/officeDocument/'
        '2006/relationships" r:id="%s"/>' % rid
    )
    # <drawing> 必须排在表格 / 扩展等元素之前（CT_Worksheet 的元素顺序）
    positions = [
        match.start() for match in re.finditer(
            r"<(?:(?:[\w.-]+):)?(?:legacyDrawing|legacyDrawingHF|picture|"
            r"oleObjects|controls|webPublishItems|tableParts|extLst)[\s/>]",
            sheet_xml,
        )
    ]
    if positions:
        index = min(positions)
        return sheet_xml[:index] + element + sheet_xml[index:]
    closing = None
    for match in re.finditer(r"</(?:(?:[\w.-]+):)?worksheet>", sheet_xml):
        closing = match
    if closing is None:
        return sheet_xml + element
    return sheet_xml[:closing.start()] + element + sheet_xml[closing.start():]


def _add_content_type_override(payload: Dict[str, bytes], part: str) -> None:
    raw = payload.get("[Content_Types].xml")
    if raw is None:
        return
    text = raw.decode("utf-8")
    if 'PartName="/%s"' % part in text:
        return
    match = None
    for candidate in re.finditer(r"</((?:[\w.-]+:)?)Types>", text):
        match = candidate
    if match is None:
        return
    prefix = match.group(1)
    override = '<%sOverride PartName="/%s" ContentType="%s"/>' % (
        prefix, part, _DRAWING_CONTENT_TYPE)
    index = match.start()
    payload["[Content_Types].xml"] = (
        text[:index] + override + text[index:]
    ).encode("utf-8")


def _strip_existing_boxes(drawing_xml: str,
                          except_cells: Optional[set] = None) -> str:
    """移除上一次注入的日志文本框（名称以 ``LogBox`` 开头）。

    ``except_cells`` 里的 ``(列, 行)``（从 0 起）保留不动，用于「只覆盖部分
    用例」的下载：未选中用例的日志文本框原样保留，选中用例的旧框被替换。
    """
    def _drop(match: "re.Match[str]") -> str:
        block = match.group(0)
        if 'name="%s' % _TEXTBOX_NAME_PREFIX not in block:
            return block
        if except_cells:
            cell = _anchor_cell(block)
            if cell is not None and cell in except_cells:
                return block
        return ""

    return _ANCHOR_RE.sub(_drop, drawing_xml)


def _drawing_sheet_map(payload: Mapping[str, bytes]) -> Dict[str, str]:
    """返回 ``{drawing 部件路径: Sheet 名称}``。"""
    result: Dict[str, str] = {}
    for name, sheet_part in _sheet_parts(payload).items():
        rels_part = _rels_path(sheet_part)
        raw_rels = payload.get(rels_part)
        if not raw_rels:
            continue
        root = _parse_rels(raw_rels)
        if root is None:
            continue
        for el in root.iter():
            if (
                _localname(el.tag) == "Relationship"
                and (el.get("Type") or "").endswith("/drawing")
            ):
                part = _resolve_target(sheet_part, el.get("Target") or "")
                if part:
                    result[part] = name
    return result


def _anchor_blocks(drawing_xml: str) -> List[str]:
    return _ANCHOR_RE.findall(drawing_xml or "")


def _anchor_cell(block: str) -> Optional[Tuple[int, int]]:
    """从一个 anchor 片段里取 ``(列, 行)``（从 0 起）。"""
    col_match = re.search(r"<col>(\d+)</col>", block)
    row_match = re.search(r"<row>(\d+)</row>", block)
    if not col_match or not row_match:
        return None
    return int(col_match.group(1)), int(row_match.group(1))


def anchor_text(block: str) -> str:
    """按段落还原文本框里的日志文本（保留空行）。"""
    if not block:
        return ""
    body_start = block.find("<txBody")
    body = block[body_start:] if body_start >= 0 else block
    paragraphs = re.findall(r"<a:p>.*?</a:p>", body, re.S)
    if not paragraphs:
        return ""
    lines = [
        "".join(unescape(value) for value in _T_RE.findall(paragraph))
        for paragraph in paragraphs
    ]
    return "\n".join(lines).strip("\n")


def _read_package(xlsx_path: str,
                  wanted) -> Dict[str, bytes]:
    """读取 xlsx 中 ``wanted(name)`` 为真的部件内容。"""
    payload: Dict[str, bytes] = {}
    try:
        with zipfile.ZipFile(xlsx_path) as zin:
            for name in zin.namelist():
                if wanted(name):
                    payload[name] = zin.read(name)
    except (OSError, zipfile.BadZipFile):
        return {}
    return payload


def read_text_boxes(xlsx_path: str,
                    with_xml: bool = False
                    ) -> Dict[Tuple[str, int, int], str]:
    """读取工作簿里的日志文本框，返回 ``{(Sheet, 行号, 列号): 日志文本}``。

    行号 / 列号与 openpyxl 一致，从 1 起。工作簿不存在、没有文本框或
    解析失败时返回空字典（调用方据此跳过恢复）。
    ``with_xml=True`` 时返回原始 ``<oneCellAnchor>`` 片段而不是日志文本，
    供保存后原样还原未参与本次导出的文本框（保留原有位置与字号）。
    """
    if not xlsx_path or not os.path.isfile(xlsx_path):
        return {}
    payload = _read_package(
        xlsx_path,
        lambda name: (
            name in ("xl/workbook.xml", "xl/_rels/workbook.xml.rels")
            or bool(_DRAWING_PART_RE.match(name))
            or name.startswith("xl/worksheets/_rels/")
        ),
    )
    if not payload:
        return {}
    sheet_of_drawing = _drawing_sheet_map(payload)
    boxes: Dict[Tuple[str, int, int], str] = {}
    for part, sheet_name in sheet_of_drawing.items():
        raw = payload.get(part)
        if not raw:
            continue
        for block in _anchor_blocks(raw.decode("utf-8", errors="replace")):
            if 'name="%s' % _TEXTBOX_NAME_PREFIX not in block:
                continue
            cell = _anchor_cell(block)
            if cell is None:
                continue
            text = anchor_text(block)
            if not text.strip():
                continue
            boxes[(sheet_name, cell[1] + 1, cell[0] + 1)] = (
                block if with_xml else text
            )
    return boxes


def _rewrite_package(xlsx_path: str, payload: Dict[str, bytes],
                     infos: List[zipfile.ZipInfo]) -> None:
    """把 ``payload`` 写回 xlsx（保持原始部件顺序，新部件追加在末尾）。"""
    tmp_path = "%s.tmp-%d" % (xlsx_path, os.getpid())
    try:
        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zout:
            added = set()
            for info in infos:
                if info.filename in payload:
                    zout.writestr(info, payload[info.filename])
                    added.add(info.filename)
            for name in sorted(payload):
                if name in added:
                    continue
                zout.writestr(name, payload[name])
                added.add(name)
        os.replace(tmp_path, xlsx_path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def remove_text_boxes(xlsx_path: str,
                      cells: Optional[Mapping[str, Iterable[Tuple[int, int]]]] = None
                      ) -> int:
    """移除工作簿里的日志文本框，返回移除数量。

    ``cells`` 为空时清理全部日志文本框；否则按 ``{Sheet: [(列, 行), ...]}``
    （从 1 起）只清理这些单元格，其它文本框保持原样。
    """
    if not xlsx_path or not os.path.isfile(xlsx_path):
        return 0
    if cells is None:
        targets: Optional[Dict[str, set]] = None
    else:
        targets = {}
        for name, values in cells.items():
            coords = set()
            for value in values or []:
                try:
                    col, row = value
                    coords.add((int(col) - 1, int(row) - 1))
                except (TypeError, ValueError):
                    continue
            if coords:
                targets[str(name)] = coords
        if not targets:
            return 0

    try:
        with zipfile.ZipFile(xlsx_path) as zin:
            infos = zin.infolist()
            payload: Dict[str, bytes] = {
                info.filename: zin.read(info.filename) for info in infos
            }
    except (OSError, zipfile.BadZipFile):
        return 0

    removed = 0
    for part, sheet_name in _drawing_sheet_map(payload).items():
        raw = payload.get(part)
        if not raw:
            continue
        xml = raw.decode("utf-8", errors="replace")
        if targets is None:
            drop_cells = None  # 清理该表全部日志文本框
        else:
            if sheet_name not in targets:
                continue
            drop_cells = targets[sheet_name]
        removed += _count_boxes(xml, drop_cells)
        updated = _strip_boxes_at(xml, drop_cells)
        if updated != xml:
            payload[part] = updated.encode("utf-8")

    if removed:
        _rewrite_package(xlsx_path, payload, infos)
    return removed


def _strip_boxes_at(drawing_xml: str, cells: Optional[set]) -> str:
    """移除日志文本框；``cells`` 为 ``None`` 时移除全部，否则只移除这些单元格。"""
    def _drop(match: "re.Match[str]") -> str:
        block = match.group(0)
        if 'name="%s' % _TEXTBOX_NAME_PREFIX not in block:
            return block
        if cells is None:
            return ""
        cell = _anchor_cell(block)
        if cell is not None and cell in cells:
            return ""
        return block

    return _ANCHOR_RE.sub(_drop, drawing_xml)


def _count_boxes(drawing_xml: str, cells: Optional[set]) -> int:
    count = 0
    for block in _anchor_blocks(drawing_xml):
        if 'name="%s' % _TEXTBOX_NAME_PREFIX not in block:
            continue
        if cells is not None:
            cell = _anchor_cell(block)
            if cell is None or cell not in cells:
                continue
        count += 1
    return count


def _renumber_anchor(block: str, shape_id: int) -> str:
    """把已有文本框片段的 shape id 改成新的编号，避免与本次新增的重复。"""
    return _CNVPR_ID_RE.sub(
        'cNvPr id="%d"' % shape_id, block, count=1)


def inject_text_boxes(xlsx_path: str, specs: Iterable[Mapping]) -> int:
    """把日志文本框写入已保存的 xlsx，返回**新写入**的文本框数量。

    ``specs`` 每项的键：``sheet``（用例表名）、``col`` / ``row``（1 起）、
    ``x_px`` / ``y_px``（相对单元格左上角）、``width_px`` / ``height_px``、
    ``text``、``font_pt``；或 ``xml``（已有文本框的原始片段，原样写回）。

    工作簿里上一次注入的日志文本框会先全部移除再按 ``specs`` 重建，
    因此「下载 → 重新上传 → 再下载」不会叠加，同一单元格只留一个文本框。
    """
    specs = [spec for spec in (specs or []) if isinstance(spec, Mapping)]
    if not specs or not xlsx_path or not os.path.isfile(xlsx_path):
        return 0

    try:
        with zipfile.ZipFile(xlsx_path) as zin:
            infos = zin.infolist()
            payload: Dict[str, bytes] = {
                info.filename: zin.read(info.filename) for info in infos
            }
    except (OSError, zipfile.BadZipFile):
        return 0

    sheet_parts = _sheet_parts(payload)
    by_sheet: Dict[str, List[Mapping]] = {}
    for spec in specs:
        name = str(spec.get("sheet") or "")
        if name in sheet_parts:
            by_sheet.setdefault(name, []).append(spec)
    if not by_sheet:
        return 0

    written = 0
    for sheet_name, sheet_specs in by_sheet.items():
        sheet_part = sheet_parts[sheet_name]
        drawing_part, rid = _ensure_drawing_part(payload, sheet_part)
        if not drawing_part:
            continue
        drawing_xml = payload.get(drawing_part, b"").decode("utf-8")
        if not drawing_xml.strip():
            drawing_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<wsDr xmlns="%s"/>' % _XDR_NS
            )
        # 旧日志文本框全部清掉：openpyxl 保存时已丢弃形状，这里的残留只可能
        # 来自上一次未经 openpyxl 重新保存的注入，统一由本次 specs 重建。
        drawing_xml = _strip_existing_boxes(drawing_xml)
        ids = [int(value) for value in _CNVPR_ID_RE.findall(drawing_xml)]
        next_id = (max(ids) + 1) if ids else 1

        anchors: List[str] = []
        seen: set = set()
        for spec in sheet_specs:
            col = int(spec.get("col") or 0)
            row = int(spec.get("row") or 0)
            if col <= 0 or row <= 0 or (col, row) in seen:
                continue
            seen.add((col, row))
            raw = str(spec.get("xml") or "")
            if raw.strip().startswith("<oneCellAnchor"):
                # 原样写回上一次下载留下的文本框（保留原有位置与字号）
                anchors.append(_renumber_anchor(raw, next_id))
                next_id += 1
                continue
            text = truncate_text(sanitize_text(str(spec.get("text") or "")))
            if not text.strip():
                continue
            anchors.append(build_anchor_xml(
                col=col - 1, row=row - 1,
                x_px=float(spec.get("x_px") or 0),
                y_px=float(spec.get("y_px") or 0),
                width_px=float(spec.get("width_px") or 200),
                height_px=float(spec.get("height_px") or 120),
                text=text,
                font_pt=int(spec.get("font_pt") or 9),
                shape_id=next_id,
            ))
            next_id += 1
            written += 1
        if not anchors:
            continue

        closing = None
        for match in re.finditer(r"</(?:(?:[\w.-]+):)?wsDr>", drawing_xml):
            closing = match
        if closing is None:
            drawing_xml = ('<wsDr xmlns="%s">%s</wsDr>'
                           % (_XDR_NS, "".join(anchors)))
        else:
            drawing_xml = (
                drawing_xml[:closing.start()] + "".join(anchors)
                + drawing_xml[closing.start():]
            )
        payload[drawing_part] = drawing_xml.encode("utf-8")

        if rid:
            sheet_xml = payload[sheet_part].decode("utf-8")
            updated = _insert_drawing_element(sheet_xml, rid)
            if updated != sheet_xml:
                payload[sheet_part] = updated.encode("utf-8")

    if not written:
        return 0
    _rewrite_package(xlsx_path, payload, infos)
    return written
