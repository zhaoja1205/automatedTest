"""SWE.3 docx 目录（TOC）回归测试。

背景：swe3_detail.docx 的目录是 Word「Table of Contents」内容控件（w:sdt），
里面藏着 `TOC \\o "1-9" \\h \\u` 域，域内缓存了 320 条旧条目（超链接 + 页码）。
docxtpl 渲染只改正文，缓存条目原样保留 —— 用户打开文档 refresh 域后，
新目录插入 + 旧缓存还留着，就出现"目录章节号与正文对不上"的错位。

修法：导出前把域内的缓存条目清空，只保留 `fldChar begin / instrText TOC /
fldChar separate / 提示语 / fldChar end` 的骨架，让 Word 打开时从头重建。

覆盖点：
1. _collapse_toc_cache 对真实骨架是幂等的（跑两次只清一次、不报错）
2. 清完之后 TOC 域的三个 fldChar 都在（begin/separate/end），instrText 是 TOC
3. 清完之后 sdt 内不再有 HYPERLINK 缓存条目
4. "目录"标题段落保留
5. export_swe3 产出的 docx 满足 2~4，且带 updateFields
"""
from __future__ import annotations

import zipfile

import pytest
from lxml import etree

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _load_template_body():
    from docx import Document

    from app.core.template_engine import template_path

    d = Document(str(template_path("swe3_detail")))
    return d.element.body


def _toc_sdt(body):
    for ch in body:
        if ch.tag == W + "sdt":
            gallery = ch.find(f"{W}sdtPr/{W}docPartObj/{W}docPartGallery")
            if gallery is not None and "Table of Contents" in (gallery.get(W + "val") or ""):
                return ch
    return None


def _count_instr(content, needle: str) -> int:
    return sum(needle in (t.text or "") for t in content.iter(W + "instrText"))


def test_template_actually_has_cached_toc_entries():
    """守门：若哪天模板换掉了目录实现，这条会先炸，提醒改测试。"""
    body = _load_template_body()
    sdt = _toc_sdt(body)
    assert sdt is not None, "swe3_detail.docx 里找不到 Table of Contents 内容控件"
    content = sdt.find(W + "sdtContent")
    assert _count_instr(content, "TOC \\o") == 1
    assert _count_instr(content, "HYPERLINK") >= 300


def test_collapse_toc_cache_clears_entries_keeps_field():
    from app.core.template_engine import _collapse_toc_cache

    body = _load_template_body()
    sdt = _toc_sdt(body)
    assert _collapse_toc_cache(body) is True

    content = sdt.find(W + "sdtContent")
    # 域还在，缓存没了
    assert _count_instr(content, "TOC \\o") == 1
    assert _count_instr(content, "HYPERLINK") == 0
    assert _count_instr(content, " PAGEREF ") == 0

    # 三个 fldChar 齐活
    kinds = [f.get(W + "fldCharType") for f in content.iter(W + "fldChar")]
    assert kinds[0] == "begin"
    assert kinds[-1] == "end"
    assert "separate" in kinds

    # "目录" 标题段保留
    texts = ["".join(t.text or "" for t in p.iter(W + "t")) for p in content.findall(W + "p")]
    assert "目录" in texts


def test_collapse_toc_cache_is_idempotent():
    from app.core.template_engine import _collapse_toc_cache

    body = _load_template_body()
    assert _collapse_toc_cache(body) is True
    assert _collapse_toc_cache(body) is False  # 第二次无事可做


def test_collapse_toc_cache_noop_without_sdt():
    """没有目录内容控件的文档不该被改动，也不该抛异常。"""
    from app.core.template_engine import _collapse_toc_cache

    xml = (
        f'<w:document xmlns:w="http://schemas.openxmlformats.org/'
        f'wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>没有目录</w:t>'
        f"</w:r></w:p></w:body></w:document>"
    )
    body = etree.fromstring(xml.encode())[0]
    assert _collapse_toc_cache(body) is False


def test_export_swe3_docx_toc_is_clean(tmp_path):
    """端到端：导出的 docx 里目录域干净、带 updateFields。"""
    from app.core import arch_generator_swe3_v3

    project = {
        "name": "TocProj",
        "aspice": {
            "project_code": "TocProj",
            "swe3": {
                "modules": [
                    {"id": "A001", "name": "Serializer", "classes": [], "functions": []},
                    {"id": "A002", "name": "Deserializer", "classes": [], "functions": []},
                ]
            },
        },
    }
    project["aspice"]["swe3"]["modules"][0]["classes"] = []

    out = arch_generator_swe3_v3.export_swe3(project, tmp_path, project_root=tmp_path)
    docx = tmp_path / out["docx"]
    assert docx.exists()

    with zipfile.ZipFile(docx) as z:
        doc_xml = z.read("word/document.xml").decode("utf-8")
        settings = z.read("word/settings.xml").decode("utf-8")

    assert 'TOC \\o "1-9"' in doc_xml
    assert "HYPERLINK \\l _Toc" not in doc_xml
    assert "updateFields" in settings
