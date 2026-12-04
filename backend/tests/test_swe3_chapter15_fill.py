"""第 15 章「共通定义」渲染测试（v3 生成器）。

背景：骨架模板 swe3_detail.docx 的 15 章是 imx623 样例死数据，
`_fill_chapter_15_common_defs` 用第 13 章识别出的 `swe3.common_defs` 原地替换。

模板结构（实测）：
  15 常量   L3 + TBL[序号|常量名|值|说明]      + 末行「路径」(gridSpan 3)
  15 变量   L3 + TBL[序号|常量名|类型|值|说明] + 末行「路径」(gridSpan 4)
  15 枚举   L3 + N×(L4「Enum X」+ TBL[序号|枚举值|说明] + 末行「路径」(gridSpan 2))
  15 结构体 L3 + N×(L4「Structure X」+ TBL[结构体声明/结构体介绍/数据|类型|说明/路径])
  15 配置文件 L3 + TBL[序号|位置|功能]（无路径行）
"""
from __future__ import annotations

import copy
import tempfile
from pathlib import Path

from docx.oxml.ns import qn

from app.core.arch_generator_swe3_v3 import _fill_chapter_15_common_defs
from app.core.arch_skeleton_scanner import SkeletonScanner, _heading_level, _text_of_paragraph


def _project(**cd) -> dict:
    return {"aspice": {"swe3": {"common_defs": cd}}}


def _cell_text(tc) -> str:
    """单元格文本，把 <w:br/> 还原成 \\n（Word 的软换行不是 w:t 里的字符）。"""
    parts: list[str] = []
    for node in tc.iter(qn("w:t"), qn("w:br")):
        parts.append("\n" if node.tag == qn("w:br") else (node.text or ""))
    return "".join(parts).strip()


def _rows(tbl) -> list[list[str]]:
    out = []
    for tr in tbl.findall(qn("w:tr")):
        out.append([_cell_text(tc) for tc in tr.findall(qn("w:tc"))])
    return out


def _chapter15(scanner: SkeletonScanner) -> list[tuple]:
    """截取「共通定义」到「系统集成」之间的 (kind, payload) 序列。"""
    return _section(scanner, "共通定义", "系统集成")


def _subsection(scanner: SkeletonScanner, title: str) -> list[tuple]:
    """截取某个 L3 节（如「常量」）到下一个 L≤3 标题之间的 (kind, payload) 序列。"""
    seq: list[tuple] = []
    started = False
    for el in scanner.doc.element.body:
        if el.tag == qn("w:p"):
            lv = _heading_level(el)
            txt = _text_of_paragraph(el)
            if not started:
                if lv == 3 and txt == title:
                    started = True
                continue
            if lv is not None and lv <= 3:
                break
            seq.append(("P", lv, txt))
        elif el.tag == qn("w:tbl") and started:
            seq.append(("TBL", _rows(el)))
    assert started, f"找不到 15.{title} 节"
    return seq


def _section(scanner: SkeletonScanner, start_title: str, end_title: str) -> list[tuple]:
    seq: list[tuple] = []
    started = False
    for el in scanner.doc.element.body:
        if el.tag == qn("w:p"):
            lv = _heading_level(el)
            txt = _text_of_paragraph(el)
            if lv == 2 and start_title in txt:
                started = True
                continue
            if lv == 2 and end_title in txt:
                break
            if started:
                seq.append(("P", lv, txt))
        elif el.tag == qn("w:tbl") and started:
            seq.append(("TBL", _rows(el)))
    return seq


def _tables(seq: list[tuple]) -> list[list[list[str]]]:
    return [p[1] for p in seq if p[0] == "TBL"]


def _fill_and_reload(project: dict) -> SkeletonScanner:
    sc = SkeletonScanner("swe3_detail")
    _fill_chapter_15_common_defs(sc, project)
    out = Path(tempfile.mkdtemp()) / "out.docx"
    sc.save_to(out)
    # 从磁盘回读，验证的是真正写进 docx 的东西
    reloaded = SkeletonScanner.__new__(SkeletonScanner)
    from docx import Document
    reloaded.doc = Document(str(out))
    reloaded._body = reloaded.doc.element.body
    reloaded.path = out
    return reloaded


def test_empty_common_defs_keeps_template_sample() -> None:
    """没有识别结果时不动模板样例。"""
    before = _chapter15(SkeletonScanner("swe3_detail"))
    after = _chapter15(_fill_and_reload(_project()))
    assert before == after


def test_constants_replaced_with_path_row() -> None:
    sc = _fill_and_reload(_project(constants=[
        {"seq": "1", "name": "MAX_W", "value": "4096", "desc": "最大宽", "source": "cam/a.h"},
        {"seq": "2", "name": "MAX_H", "value": "3072", "desc": "最大高", "source": "cam/b.h"},
    ]))
    rows = _tables(_subsection(sc, "常量"))[0]
    assert rows[0] == ["序号", "常量名", "值", "说明"]
    assert rows[1] == ["1", "MAX_W", "4096", "最大宽"]
    assert rows[2] == ["2", "MAX_H", "3072", "最大高"]
    # 末行路径：去重、排序、换行
    assert rows[3][0] == "路径"
    assert rows[3][1] == "cam/a.h\ncam/b.h"
    # 模板样例行不得残留
    flat = "\n".join(r[1] for r in rows)
    assert "cdi_imx623.c" not in flat


def test_variables_multiline_value_becomes_line_break() -> None:
    sc = _fill_and_reload(_project(variables=[{
        "seq": "1", "name": "gCfg", "type": "static DeviceParams",
        "value": "{\n  .w = 10,\n  .h = 20,\n}", "desc": "全局配置", "source": "cam/b.c",
    }]))
    tbl = _tables(_subsection(sc, "变量"))[0]
    assert tbl[0] == ["序号", "常量名", "类型", "值", "说明"]
    assert tbl[1][:2] == ["1", "gCfg"]
    assert tbl[1][4] == "全局配置"
    assert tbl[2][0] == "路径"
    assert tbl[2][1] == "cam/b.c"
    # 值列里必须是真的 <w:br/>，不是字面量 \n
    body_xml = sc.doc.element.body.xml
    assert "<w:br/>" in body_xml


def test_enums_each_get_h4_and_table_and_do_not_eat_next_section() -> None:
    sc = _fill_and_reload(_project(
        enums=[
            {"name": "DeviceState", "values": [
                {"seq": "001", "value": "0", "desc": "空闲", "source": "e.h"},
                {"seq": "002", "value": "1", "desc": "运行", "source": "e.h"},
            ]},
            {"name": "LinkMode", "values": [{"seq": "001", "value": "0x0", "desc": "A", "source": "e.h"}]},
        ],
        structures=[{"name": "DeviceParams", "declaration": "typedef struct{} DeviceParams;",
                     "intro": "参数", "source": "s.h",
                     "fields": [{"name": "w", "type": "int", "desc": "宽"}]}],
        constants=[{"seq": "1", "name": "K", "value": "1", "desc": "k", "source": "k.h"}],
        variables=[{"seq": "1", "name": "v", "type": "int", "value": "0", "desc": "v", "source": "v.c"}],
        config_files=[{"seq": "001", "location": "cam/a.json", "function": "设备配置"}],
    ))
    seq = _chapter15(sc)
    h4 = [p[2] for p in seq if p[0] == "P" and p[1] == 4]
    assert h4 == ["Enum DeviceState", "Enum LinkMode", "Structure DeviceParams"]

    # 每个 H4 后面紧跟一张表
    for got in h4:
        i = next(i for i, p in enumerate(seq) if p[0] == "P" and p[2] == got)
        assert seq[i + 1][0] == "TBL", f"{got} 后面不是表"
    # 配置文件节必须还在（之前的分段 bug 会把它吞掉）
    assert "配置文件" in [p[2] for p in seq if p[0] == "P" and p[1] == 3]
    tbls = _tables(seq)
    # 常量 1 + 变量 1 + 枚举 2 + 结构体 1 + 配置文件 1
    assert len(tbls) == 6
    assert tbls[0][0] == ["序号", "常量名", "值", "说明"]
    assert tbls[1][0] == ["序号", "常量名", "类型", "值", "说明"]
    assert tbls[2][0] == ["序号", "枚举值", "说明"]
    assert tbls[2][1][:3] == ["001", "0", "空闲"]
    assert tbls[2][-1][0] == "路径"
    assert tbls[3][0] == ["序号", "枚举值", "说明"]
    assert tbls[4][0][0] == "结构体声明"
    assert tbls[5][0] == ["序号", "位置", "功能"]
    assert tbls[5][1] == ["001", "cam/a.json", "设备配置"]


def test_structure_table_keeps_decl_intro_and_fields() -> None:
    sc = _fill_and_reload(_project(structures=[{
        "name": "DeviceParams",
        "declaration": "typedef struct {\n  int w;\n  int h;\n} DeviceParams;",
        "intro": "设备参数", "source": "s.h",
        "fields": [{"name": "w", "type": "int", "desc": "宽"},
                   {"name": "h", "type": "int", "desc": "高"}],
    }]))
    tbl = _tables(_subsection(sc, "结构体"))[0]
    assert tbl[0][0] == "结构体声明"
    assert tbl[0][1].startswith("typedef struct {")
    assert tbl[0][1].endswith("} DeviceParams;")
    assert tbl[1] == ["结构体介绍", "设备参数"]
    assert tbl[2] == ["数据", "类型", "说明"]
    assert tbl[3] == ["w", "int", "宽"]
    assert tbl[4] == ["h", "int", "高"]
    assert tbl[5] == ["路径", "s.h"]
    # 样例结构体不得残留
    assert "EEPROMRequestHandle" not in [p[2] for p in _chapter15(sc) if p[0] == "P" and p[1] == 4]


def test_source_missing_leaves_empty_path_cell() -> None:
    """没有 source（手工加的常量）时路径行写空，而不是把整行删掉。"""
    sc = _fill_and_reload(_project(constants=[{"seq": "1", "name": "X", "value": "1", "desc": "d"}]))
    rows = _tables(_subsection(sc, "常量"))[0]
    assert rows[-1][0] == "路径"
    assert rows[-1][1] == ""


def test_idempotent_second_pass() -> None:
    """同一份数据渲染两次，结果一致（不依赖模板样例）。"""
    project = _project(
        constants=[{"seq": "1", "name": "A", "value": "1", "desc": "d", "source": "a.h"}],
        enums=[{"name": "E", "values": [{"seq": "1", "value": "0", "desc": "x", "source": "e.h"}]}],
        structures=[{"name": "S", "declaration": "struct S{};", "intro": "s", "source": "s.h", "fields": []}],
    )
    first = _chapter15(_fill_and_reload(copy.deepcopy(project)))
    second = _chapter15(_fill_and_reload(copy.deepcopy(project)))
    assert first == second


def test_enum_path_row_uses_object_source_not_value_source() -> None:
    """枚举的 source 挂在枚举对象上，不在 values 里；路径行必须取对象自己的 source。"""
    sc = _fill_and_reload(_project(enums=[
        {"name": "DeviceState", "source": "devblk/common/ddi/CNvMDevice.hpp",
         "values": [{"seq": "001", "value": "CREATED", "desc": "初始状态"},
                    {"seq": "002", "value": "CONFIGURED", "desc": "配置完成"}]},
        {"name": "LinkMode", "source": "devblk/common/ddi/DeserializerIF/CNvMDeserializer.hpp",
         "values": [{"seq": "001", "value": "LINK_MODE_NONE", "desc": "无链接"}]},
    ]))
    tbls = _tables(_subsection(sc, "枚举"))
    assert len(tbls) == 2
    assert tbls[0][-1] == ["路径", "devblk/common/ddi/CNvMDevice.hpp"]
    assert tbls[1][-1] == ["路径", "devblk/common/ddi/DeserializerIF/CNvMDeserializer.hpp"]
    # 每个枚举各只有一条路径行，且不串到对方
    assert sum(1 for r in tbls[0] if r[0] == "路径") == 1
    assert "CNvMDeserializer" not in tbls[0][-1][1]


def test_struct_path_row_has_source() -> None:
    sc = _fill_and_reload(_project(structures=[
        {"name": "DeviceParams", "declaration": "struct DeviceParams{};", "intro": "参数",
         "source": "devblk/common/ddi/CNvMDevice.hpp",
         "fields": [{"name": "w", "type": "int", "desc": "宽"}]},
        {"name": "Version", "declaration": "struct Version{};", "intro": "版本",
         "source": "devblk/common/ddi/ModuleIF/CNvMCameraModule.hpp",
         "fields": [{"name": "v", "type": "int", "desc": "版本号"}]},
    ]))
    tbls = _tables(_subsection(sc, "结构体"))
    assert len(tbls) == 2
    assert tbls[0][-1] == ["路径", "devblk/common/ddi/CNvMDevice.hpp"]
    assert tbls[1][-1] == ["路径", "devblk/common/ddi/ModuleIF/CNvMCameraModule.hpp"]


def test_struct_path_falls_back_to_include_in_declaration() -> None:
    """结构体没 source 时，从声明串里的 #include 抠头文件名兜底。"""
    sc = _fill_and_reload(_project(structures=[
        {"name": "S", "declaration": '#include "devblk/common/ddi/Foo.hpp"\nstruct S{};',
         "intro": "s", "fields": []},
    ]))
    tbl = _tables(_subsection(sc, "结构体"))[0]
    assert tbl[-1] == ["路径", "devblk/common/ddi/Foo.hpp"]


def test_path_row_keeps_line_number() -> None:
    """扫描写出的 `path:line` 原样进路径行，排序按路径+行号。"""
    sc = _fill_and_reload(_project(
        constants=[
            {"seq": "1", "name": "B", "value": "2", "desc": "b", "source": "cam/a.h:40"},
            {"seq": "2", "name": "A", "value": "1", "desc": "a", "source": "cam/a.h:9"},
        ],
        enums=[{"name": "E", "source": "cam/e.h:3",
                "values": [{"seq": "1", "value": "0", "desc": "x"}]}],
    ))
    rows = _tables(_subsection(sc, "常量"))[0]
    assert rows[-1] == ["路径", "cam/a.h:9\ncam/a.h:40"]
    tbl = _tables(_subsection(sc, "枚举"))[0]
    assert tbl[-1] == ["路径", "cam/e.h:3"]


def test_split_src_does_not_mistake_drive_letter_for_line() -> None:
    from app.core.arch_generator_swe3_v3 import _split_src
    assert _split_src("a/b.h:42") == ("a/b.h", 42)
    assert _split_src("a/b.h") == ("a/b.h", 0)
    assert _split_src("C:/x.h") == ("C:/x.h", 0)


def test_config_files_drops_duplicate_template_table() -> None:
    """模板「配置文件」下有两张表，填充后只留一张，样例 imx623 不得残留。"""
    sc = _fill_and_reload(_project(config_files=[
        {"seq": "1", "location": "cfg/a.json", "function": "设备配置"},
        {"seq": "2", "location": "cfg/b.json", "function": "平台配置"},
    ]))
    seq = _subsection(sc, "配置文件")
    tbls = _tables(seq)
    assert len(tbls) == 1
    assert tbls[0] == [["序号", "位置", "功能"],
                       ["1", "cfg/a.json", "设备配置"],
                       ["2", "cfg/b.json", "平台配置"]]
    # 表上方样例文案换成通用说明
    paras = [p[2] for p in seq if p[0] == "P" and p[1] is None]
    assert not any("imx623" in p.lower() for p in paras)
    assert any("配置文件" in p for p in paras)
