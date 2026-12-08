#!/usr/bin/env python3
"""生成《测试执行管理系统_使用说明.docx》。

内容与排版分离：下面 DEFINITIONS 里的 DOCS 是唯一的正文来源，
本文件末尾的 builder 负责把它渲染成 docx。改内容只改 DOCS。

用法：
    backend/venv/bin/python scripts/gen_user_manual.py [-o 输出路径]

块类型（每个块是一个 (kind, payload) 元组）：
    ("h1", "标题")                 一级标题（自动编号可写在文本里）
    ("h2", "标题")                 二级标题
    ("h3", "标题")                 三级标题
    ("p", "正文")                  正文段落
    ("bullets", [..])              无序列表
    ("steps", [..])                有序步骤
    ("code", "多行文本")           等宽代码块
    ("table", {"cols": [..], "rows": [[..], ..]})
    ("note", "提示")               浅蓝底提示框
    ("pagebreak", None)            分页
"""
from __future__ import annotations

import argparse
import os
import sys

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor, Cm

ACCENT = RGBColor(0x1A, 0x56, 0xDB)
GREY = RGBColor(0x66, 0x66, 0x66)
LIGHT_GREY = RGBColor(0x99, 0x99, 0x99)
CODE_BG = "F4F5F7"
NOTE_BG = "DCEAFB"
HEAD_BG = "EAF1FB"


# ──────────────────────────── 排版辅助 ────────────────────────────

def _set_cell_shading(cell, hex_color: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tc_pr.append(shd)


def _para_shading(paragraph, hex_color: str) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    p_pr.append(shd)


def _para_border(paragraph, side: str = "left", color: str = "2563EB", size: int = 18) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    borders = p_pr.find(qn("w:pBdr"))
    if borders is None:
        borders = OxmlElement("w:pBdr")
        p_pr.append(borders)
    el = OxmlElement(f"w:{side}")
    el.set(qn("w:val"), "single")
    el.set(qn("w:sz"), str(size))
    el.set(qn("w:space"), "8")
    el.set(qn("w:color"), color)
    borders.append(el)


def _set_east_asia(run, font: str = "微软雅黑") -> None:
    run.font.name = font
    r_pr = run._element.get_or_add_rPr()
    r_fonts = r_pr.find(qn("w:rFonts"))
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.append(r_fonts)
    r_fonts.set(qn("w:eastAsia"), font)


class ManualBuilder:
    def __init__(self) -> None:
        self.doc = Document()
        self._setup_page()
        self._setup_styles()
        self.toc_entries: list[tuple[int, str]] = []

    # — 页面与样式 —
    def _setup_page(self) -> None:
        sec = self.doc.sections[0]
        sec.page_width = Cm(21.0)
        sec.page_height = Cm(29.7)
        sec.left_margin = Cm(2.5)
        sec.right_margin = Cm(2.5)
        sec.top_margin = Cm(2.5)
        sec.bottom_margin = Cm(2.2)

    def _setup_styles(self) -> None:
        normal = self.doc.styles["Normal"]
        normal.font.size = Pt(10.5)
        normal.font.name = "Calibri"
        normal.element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
        normal.paragraph_format.line_spacing = 1.45
        normal.paragraph_format.space_after = Pt(4)

        specs = {
            "Heading 1": (17, True, ACCENT, 16, 8),
            "Heading 2": (13.5, True, RGBColor(0x1F, 0x29, 0x37), 12, 5),
            "Heading 3": (11.5, True, RGBColor(0x37, 0x41, 0x51), 9, 4),
        }
        for name, (size, bold, color, before, after) in specs.items():
            st = self.doc.styles[name]
            st.font.size = Pt(size)
            st.font.bold = bold
            st.font.color.rgb = color
            st.font.name = "Calibri"
            rpr = st.element.get_or_add_rPr()
            rfonts = rpr.find(qn("w:rFonts"))
            if rfonts is None:
                rfonts = OxmlElement("w:rFonts")
                rpr.append(rfonts)
            rfonts.set(qn("w:eastAsia"), "微软雅黑")
            st.paragraph_format.space_before = Pt(before)
            st.paragraph_format.space_after = Pt(after)
            st.paragraph_format.keep_with_next = True

        for name in ("List Bullet", "List Number"):
            st = self.doc.styles[name]
            st.font.size = Pt(10.5)
            st.paragraph_format.space_after = Pt(2)
            st.paragraph_format.line_spacing = 1.4

    # — 基础块 —
    def title_page(self, title: str, subtitle: str, version: str, date: str) -> None:
        for _ in range(5):
            self.doc.add_paragraph()
        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(title)
        _set_east_asia(r, "微软雅黑")
        r.font.size = Pt(28)
        r.font.bold = True
        r.font.color.rgb = ACCENT
        p.paragraph_format.space_after = Pt(6)

        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(subtitle)
        r.font.size = Pt(16)
        r.font.color.rgb = GREY
        p.paragraph_format.space_after = Pt(24)

        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(f"版本 {version}   |   {date}")
        r.font.size = Pt(11)
        r.font.color.rgb = LIGHT_GREY
        self.doc.add_page_break()

    def h1(self, text: str) -> None:
        self.doc.add_heading(text, level=1)
        self.toc_entries.append((1, text))

    def h2(self, text: str) -> None:
        self.doc.add_heading(text, level=2)
        self.toc_entries.append((2, text))

    def h3(self, text: str) -> None:
        self.doc.add_heading(text, level=3)

    def p(self, text: str) -> None:
        para = self.doc.add_paragraph()
        self._add_rich_runs(para, text)

    def _add_rich_runs(self, para, text: str) -> None:
        """支持 **加粗** 与 `等宽` 两种行内标记。"""
        import re
        pattern = re.compile(r"(\*\*.+?\*\*|`.+?`)")
        for chunk in pattern.split(text):
            if not chunk:
                continue
            if chunk.startswith("**") and chunk.endswith("**"):
                r = para.add_run(chunk[2:-2])
                r.font.bold = True
            elif chunk.startswith("`") and chunk.endswith("`"):
                r = para.add_run(chunk[1:-1])
                r.font.name = "Consolas"
                r.font.size = Pt(9.5)
                r.font.color.rgb = RGBColor(0xB9, 0x1C, 0x1C)
            else:
                r = para.add_run(chunk)

    def bullets(self, items: list[str]) -> None:
        for it in items:
            para = self.doc.add_paragraph(style="List Bullet")
            self._add_rich_runs(para, it)

    def steps(self, items: list[str]) -> None:
        for i, it in enumerate(items, 1):
            para = self.doc.add_paragraph()
            para.paragraph_format.left_indent = Cm(0.9)
            para.paragraph_format.first_line_indent = Cm(-0.55)
            r = para.add_run(f"{i}. ")
            r.font.bold = True
            r.font.color.rgb = ACCENT
            self._add_rich_runs(para, it)

    def code(self, text: str) -> None:
        for line in text.split("\n"):
            para = self.doc.add_paragraph()
            para.paragraph_format.left_indent = Cm(0.5)
            para.paragraph_format.space_after = Pt(0)
            para.paragraph_format.line_spacing = 1.15
            _para_shading(para, CODE_BG)
            r = para.add_run(line if line else " ")
            r.font.name = "Consolas"
            r.font.size = Pt(9)
        self.doc.add_paragraph().paragraph_format.space_after = Pt(2)

    def note(self, text: str) -> None:
        para = self.doc.add_paragraph()
        para.paragraph_format.left_indent = Cm(0.3)
        para.paragraph_format.space_before = Pt(6)
        para.paragraph_format.space_after = Pt(8)
        _para_shading(para, NOTE_BG)
        _para_border(para, "left")
        r = para.add_run("提示  ")
        r.font.bold = True
        r.font.size = Pt(9.5)
        r.font.color.rgb = ACCENT
        self._add_rich_runs(para, text)

    def table(self, spec: dict) -> None:
        cols = spec["cols"]
        rows = spec["rows"]
        t = self.doc.add_table(rows=1, cols=len(cols))
        t.style = "Table Grid"
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        t.autofit = True

        for i, c in enumerate(t.rows[0].cells):
            c.text = ""
            para = c.paragraphs[0]
            r = para.add_run(cols[i])
            r.font.bold = True
            r.font.size = Pt(9.5)
            _set_cell_shading(c, HEAD_BG)

        for row in rows:
            cells = t.add_row().cells
            for i, val in enumerate(row):
                cells[i].text = ""
                para = cells[i].paragraphs[0]
                para.paragraph_format.space_after = Pt(0)
                self._add_rich_runs(para, "" if val is None else str(val))
                for r in para.runs:
                    if r.font.size is None:
                        r.font.size = Pt(9.5)
        # 表后留白
        sp = self.doc.add_paragraph()
        sp.paragraph_format.space_after = Pt(0)

    def pagebreak(self) -> None:
        self.doc.add_page_break()

    # — 目录 —
    def build_toc(self) -> None:
        """在文档开头插入静态目录（无域，导出后即可读）。"""
        self.doc.add_heading("目录", level=1)
        for level, text in self.toc_entries:
            para = self.doc.add_paragraph()
            para.paragraph_format.left_indent = Cm(0.0 if level == 1 else 0.8)
            para.paragraph_format.space_after = Pt(1)
            para.paragraph_format.line_spacing = 1.2
            r = para.add_run(text)
            r.font.size = Pt(10.5 if level == 1 else 10)
            r.font.bold = level == 1
            if level == 2:
                r.font.color.rgb = GREY
        self.doc.add_page_break()

    def render(self, blocks: list[tuple]) -> None:
        for kind, payload in blocks:
            if kind == "h1":
                self.h1(payload)
            elif kind == "h2":
                self.h2(payload)
            elif kind == "h3":
                self.h3(payload)
            elif kind == "p":
                self.p(payload)
            elif kind == "bullets":
                self.bullets(payload)
            elif kind == "steps":
                self.steps(payload)
            elif kind == "code":
                self.code(payload)
            elif kind == "table":
                self.table(payload)
            elif kind == "note":
                self.note(payload)
            elif kind == "pagebreak":
                self.pagebreak()
            else:
                raise ValueError(f"未知块类型: {kind}")

    def save(self, path: str) -> None:
        self.doc.save(path)


# ──────────────────────────── 主流程 ────────────────────────────

def main(argv: list[str]) -> int:
    here = os.path.dirname(os.path.abspath(__file__))
    default_out = os.path.join(os.path.dirname(here), "docs", "测试执行管理系统_使用说明.docx")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("-o", "--out", default=default_out)
    args = ap.parse_args(argv)

    sys.path.insert(0, here)
    from user_manual_content import (  # noqa: WPS433
        BODY, DOC_DATE, DOC_TITLE, DOC_SUBTITLE, DOC_VERSION,
    )

    b = ManualBuilder()
    b.title_page(DOC_TITLE, DOC_SUBTITLE, DOC_VERSION, DOC_DATE)
    # 先渲染正文收集标题，再回插目录
    b.render(BODY)
    toc_marker = b.toc_entries
    b.save(args.out + ".tmp")

    # 第二遍：目录在前
    b2 = ManualBuilder()
    b2.title_page(DOC_TITLE, DOC_SUBTITLE, DOC_VERSION, DOC_DATE)
    b2.toc_entries = toc_marker
    b2.build_toc()
    b2.render(BODY)
    b2.save(args.out)

    if os.path.exists(args.out + ".tmp"):
        os.remove(args.out + ".tmp")
    print(f"已生成: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
