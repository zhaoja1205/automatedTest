"""
ASPICE docx 模板引擎（docxtpl 封装）。

设计原则（和 arch_generator.py 的 1500 行拼装代码彻底分开）：
- 样式、标题编号、字体、页眉页脚全部由模板文件本身承载，Python 不碰
- 这层只做：加载模板 → 渲染 context → 嵌入图片 → 返回 BytesIO
- PlantUML 图片走后端已部署的本地渲染服务（10.10.134.116:8080），env 兜底 cloud
- 友好错误：模板里的 `{{ var }}` 找不到对应 context 时不是抛 Jinja 的裸异常，
  而是明确告诉用户 "模板 X 里 {{ Y }} 在 context 里不存在"

关键依赖：
- docxtpl 0.19.0  — 支持 {{ var }} / {% for %} / {%tr for %} / {%p if %} / InlineImage
- httpx          — 同步/异步下载 PlantUML PNG
- plantuml 编码由前端的 cppFlowchart.ts 完成（统一算法），这里只接收编码后的串
"""

from __future__ import annotations

import io
import logging
import os
import re
import zlib
from pathlib import Path
from typing import Any

import httpx
from docx.shared import Mm
from lxml import etree
from docxtpl import DocxTemplate, InlineImage
from jinja2 import exceptions as jinja_exc

logger = logging.getLogger(__name__)

# ---------------- 模板目录 ----------------
_HERE = Path(__file__).resolve().parent
TEMPLATES_DIR = _HERE.parent / "templates" / "aspice"


def template_path(name: str) -> Path:
    """
    把逻辑名解析成磁盘路径。统一入口便于后续加缓存或热加载。

    name: "swe2_arch" | "swe2_arch_sample" | ...
    """
    p = TEMPLATES_DIR / f"{name}.docx"
    if not p.exists():
        raise FileNotFoundError(f"ASPICE 模板不存在：{p}")
    return p


# ---------------- PlantUML 图 → PNG 下载 ----------------
# 与 app/api/plantuml_routes.py 的 env 保持一致，避免两处硬编码飘移
_PLANTUML_BACKEND = os.getenv("PLANTUML_BACKEND", "local").strip().lower()
_PLANTUML_LOCAL = os.getenv("PLANTUML_LOCAL_URL", "http://10.10.134.116:8080").rstrip("/")
_PLANTUML_CLOUD = "https://www.plantuml.com/plantuml"


def _plantuml_png_url(encoded: str) -> str:
    base = _PLANTUML_LOCAL if _PLANTUML_BACKEND == "local" else _PLANTUML_CLOUD
    return f"{base}/png/{encoded}"


def _fetch_plantuml_png_from(base: str, encoded: str, *, timeout: float) -> bytes:
    url = f"{base}/png/{encoded}"
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        r = client.get(url)
        r.raise_for_status()
        return r.content


def fetch_plantuml_png(encoded: str, *, timeout: float = 20.0) -> bytes:
    """
    用已部署的 PlantUML 服务把编码串渲染成 PNG bytes。
    默认 local 模式失败时自动回退到 plantuml.com（设 PLANTUML_FALLBACK_CLOUD=0 可关闭）。
    全部失败不吃异常 —— 让上层决定是写占位图还是重跑。
    """
    url = _plantuml_png_url(encoded)
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            r = client.get(url)
            r.raise_for_status()
            return r.content
    except Exception as e:  # noqa: BLE001
        if _PLANTUML_BACKEND != "local" or os.getenv("PLANTUML_FALLBACK_CLOUD", "1") == "0":
            raise
        logger.warning("本地 PlantUML 渲染失败，回退云端：%s", e)
        return _fetch_plantuml_png_from(_PLANTUML_CLOUD, encoded, timeout=timeout)


def plantuml_encode(source: str) -> str:
    """
    把 PlantUML 源码编码成 URL 片段（zlib deflate + PlantUML 的 base64 变种字母表）。
    和前端 cppFlowchart.ts 的 encodePlantUml 必须等价（都遵循官方规范）。
    """
    # zlib raw deflate（无 2 byte header / 4 byte adler32）
    compressed = zlib.compress(source.encode("utf-8"))[2:-4]

    # PlantUML 变种字母表
    alphabet = (
        "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        "abcdefghijklmnopqrstuvwxyz-_"
    )
    out = []
    data = compressed
    b = bytearray(data)
    i = 0
    while i < len(b):
        if i + 2 < len(b):
            b1, b2, b3 = b[i], b[i + 1], b[i + 2]
            out.append(alphabet[(b1 >> 2) & 0x3F])
            out.append(alphabet[((b1 & 0x3) << 4) | ((b2 >> 4) & 0xF)])
            out.append(alphabet[((b2 & 0xF) << 2) | ((b3 >> 6) & 0x3)])
            out.append(alphabet[b3 & 0x3F])
            i += 3
        elif i + 1 < len(b):
            b1, b2 = b[i], b[i + 1]
            out.append(alphabet[(b1 >> 2) & 0x3F])
            out.append(alphabet[((b1 & 0x3) << 4) | ((b2 >> 4) & 0xF)])
            out.append(alphabet[(b2 & 0xF) << 2])
            i += 2
        else:
            b1 = b[i]
            out.append(alphabet[(b1 >> 2) & 0x3F])
            out.append(alphabet[(b1 & 0x3) << 4])
            i += 1
    return "".join(out)


# ---------------- PNG 降采样（防 docx 膨胀） ----------------
_MAX_PNG_SIDE_PX = int(os.getenv("ASPICE_MAX_PNG_SIDE_PX", "1600"))


def _shrink_png_if_huge(png: bytes) -> bytes:
    """长宽任一超 _MAX_PNG_SIDE_PX 时等比缩，并走 optimize 再压。

    - Pillow 不可用 → 直接返回原字节（兜底）
    - 原图已经够小 → 原样返回（省 CPU）
    - 任何异常 → 返回原字节，不影响主流程
    """
    try:
        from io import BytesIO
        from PIL import Image  # type: ignore
    except Exception:
        return png
    try:
        im = Image.open(BytesIO(png))
        w, h = im.size
        longest = max(w, h)
        if longest <= _MAX_PNG_SIDE_PX:
            return png
        im.thumbnail((_MAX_PNG_SIDE_PX, _MAX_PNG_SIDE_PX), Image.Resampling.LANCZOS)
        buf = BytesIO()
        # PNG 的 optimize=True 开 zlib max level，大约再省 10%~30% 字节
        im.save(buf, format="PNG", optimize=True)
        shrunk = buf.getvalue()
        # 极端情况（原图就是优化好的 PNG，缩放后反而变大） → 保留原图
        return shrunk if len(shrunk) < len(png) else png
    except Exception as e:
        logger.warning("PNG 降采样失败，保留原图：%s", e)
        return png


# ---------------- 渲染器 ----------------
class TemplateRenderer:
    """
    用法：
        r = TemplateRenderer("swe2_arch_sample")
        r.add_plantuml_image("comp_a001_seq_img", plant_source="@startuml ... @enduml")
        buf = r.render({...context...})
        return StreamingResponse(buf, media_type="application/vnd.openxml...")
    """

    def __init__(self, template_name: str):
        self.template_name = template_name
        self.path = template_path(template_name)
        self.tpl = DocxTemplate(str(self.path))
        self._images: dict[str, bytes] = {}      # key → PNG bytes

    def add_plantuml_image(self, key: str, *, plant_source: str) -> None:
        """
        注册一张 PlantUML 图：模板里用 {{ <key> }} 引用。
        渲染时自动下载 PNG 并嵌入。
        """
        encoded = plantuml_encode(plant_source)
        png = fetch_plantuml_png(encoded)
        self._images[key] = png

    def add_png_bytes(self, key: str, *, png: bytes) -> None:
        """直接塞已有 PNG（场景：cppFlowchart.ts 渲染完得到的字节）."""
        self._images[key] = png

    def auto_embed_plantuml_in_context(
        self,
        context: dict,
        *,
        source_field: str = "plantuml",
        image_field: str = "image",
        max_images: int = 200,
    ) -> dict:
        """递归扫 context，把带 `plantuml` 源码的 dict 节点就地加一个 `image` InlineImage。

        用于 §3/§4 大量 scenario / state_diagram / sequence_diagram 这种"每行一张图"
        的循环结构 —— 模板里直接 `{{ sc.image }}` 就能取到图片，不用预先知道 key。

        - 任一节点下载失败只记 warning，不打断整体渲染（该节点留空图即 image_field 不存在）
        - 兜底 max_images 防爆
        - plantuml 源码会被先清一遍前后空白；留空的节点不渲染
        """
        if not context:
            return context
        import tempfile
        tmp_dir = Path(tempfile.mkdtemp(prefix="aspice_puml_"))
        counter = [0]  # 用 list 规避闭包赋值

        def _walk(node: Any) -> None:
            if counter[0] >= max_images:
                return
            if isinstance(node, dict):
                src = node.get(source_field)
                if isinstance(src, str) and src.strip() and image_field not in node:
                    try:
                        encoded = plantuml_encode(src.strip())
                        png = fetch_plantuml_png(encoded)
                        png = _shrink_png_if_huge(png)
                        fp = tmp_dir / f"puml_{counter[0]}.png"
                        fp.write_bytes(png)
                        node[image_field] = InlineImage(self.tpl, str(fp), width=Mm(140))
                        counter[0] += 1
                    except Exception as e:
                        logger.warning("PlantUML 渲染失败，留空图：%s", e)
                for v in node.values():
                    _walk(v)
            elif isinstance(node, list):
                for item in node:
                    _walk(item)

        _walk(context)
        logger.info("auto_embed_plantuml: 嵌入 %d 张图", counter[0])
        return context

    def _materialize_images(self, context: dict) -> dict:
        """
        在渲染前，把注册的图片转为 InlineImage 对象。
        做法：每张图写到临时文件，构造 InlineImage，挂到 context 里 key 对应的槽位。

        ★ docx 体积兜底：PlantUML 对超长流程会出 11000×6000 这种巨幅 PNG，几 MB
        一张，100+ 张 docx 就奔 50MB 去了。由于 docx 显示宽度被我们锁到 140mm
        (≈ 1600 px @ 288 DPI 已足矣)，这里统一把 PNG 降采样到最长边 ≤ 1600 px，
        用 PNG optimize 二次压缩。实测大图可缩小 10～50 倍，显示效果无感差异。
        """
        if not self._images:
            return context
        import tempfile
        tmp_dir = Path(tempfile.mkdtemp(prefix="aspice_imgs_"))
        enriched = dict(context)
        for key, png in self._images.items():
            fp = tmp_dir / f"{key}.png"
            fp.write_bytes(_shrink_png_if_huge(png))
            enriched[key] = InlineImage(self.tpl, str(fp), width=Mm(140))
        return enriched

    def render(self, context: dict) -> io.BytesIO:
        enriched = self._materialize_images(context)
        try:
            self.tpl.render(enriched)
        except jinja_exc.UndefinedError as e:
            raise ValueError(
                f"模板 {self.template_name} 渲染失败：context 缺字段 — {e.message}"
            ) from e
        except jinja_exc.TemplateSyntaxError as e:
            raise ValueError(
                f"模板 {self.template_name} 语法错误 @ line {e.lineno}: {e.message}"
            ) from e

        buf = io.BytesIO()
        self.tpl.save(buf)
        buf.seek(0)
        return buf


# ---------------- docx 域刷新（目录） ----------------
_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def enable_field_update(docx_bytes: bytes) -> bytes:
    """在 word/settings.xml 里打开 `w:updateFields`，让 Word 打开文档时刷新所有域。

    为什么需要：模板里的目录是 `TOC \\o "1-9"` 域。docxtpl 渲染只改正文，不会重算
    目录 —— Word 打开时看到的是**模板缓存下来的旧条目和旧页码**。章/子节随项目数据
    增减（`{%p if %}` 隐藏整块）后，目录就和正文对不上了。

    有了 `w:updateFields=true`，Word 打开时会自动提示"此文档包含的域可能引用其他
    文件。是否更新?"，点"是"目录即按实际标题与页码重建。

    注意：Word 只在**打开时**读这个标志，所以必须写进出厂的 docx，不能事后补。
    """
    import zipfile

    src = io.BytesIO(docx_bytes)
    dst = io.BytesIO()
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "word/settings.xml":
                data = _with_update_fields(data)
            zout.writestr(item, data)
    dst.seek(0)
    return dst.getvalue()


def _with_update_fields(settings_xml: bytes) -> bytes:
    """把 `w:updateFields` 插进 settings.xml 的正确位置。

    按 OOXML schema，`w:updateFields` 必须出现在一串有序元素里、且位于
    `w:compat` 之前。这里用"插在 w:compat 前，没有就插在 w:defaultTabStop 后，
    再没有就插在根元素第一子节点前"的降级策略 —— 三档都能被 Word 接受。
    """
    text = settings_xml.decode("utf-8", "ignore")
    if "w:updateFields" in text:
        return settings_xml

    marker = f'<w:updateFields xmlns:w="{_W_NS}" w:val="true"/>'
    anchor_tag = None
    for tag in ("<w:compat>", "<w:compat/>", "<w:defaultTabStop", "<w:zoom"):
        if tag in text:
            anchor_tag = tag
            break

    if anchor_tag is None:
        # 兜底：根元素本身可能自闭合（swe2_arch.docx 就是 140 字节的
        # `<w:settings .../>`）。此时必须展开成成对标签再插入，否则 updateFields
        # 会掉到根元素外面，整份 docx 打不开。
        m = re.search(r"<w:settings\b([^>]*?)(/?)>", text)
        if m is None:
            return settings_xml
        attrs = m.group(1)
        if m.group(2) == "/":
            new_root = f"<w:settings{attrs}>{marker}</w:settings>"
        else:
            new_root = f"<w:settings{attrs}>{marker}"
        return (text[:m.start()] + new_root + text[m.end():]).encode("utf-8")

    pos = text.index(anchor_tag)
    return (text[:pos] + marker + text[pos:]).encode("utf-8")


# ---------------- 目录缓存清理 ----------------
_TOC_PLACEHOLDER = "（目录待更新：在 Word 中打开将自动刷新，或右键 → 更新域）"


def _find_toc_field(content):
    """在一个 sdtContent 里定位 TOC 域，返回 (首段, 尾段, separate 所在段落) 或 None。

    不能简单取"第一个 fldChar begin"：模板的 TOC 域第 1 段里同时嵌着超链接域
    （begin/separate/begin/separate/begin/separate/end/end），第一个 begin
    是超链接的。正确锚点是 instrText 含 "TOC " 的那个 run —— 它的父段落就是
    域首段；域尾段是"以结束域收尾、且后面再没有 TOC 内容"的最后一段缓存段。

    模板结构实测：sdtContent 的 322 个段落里，第 0 段是「目录」标题，
    第 1 段是域首段（含 instrText + 320 条缓存的其中一部分），其余缓存段
    在第 2..321 段，第 321 段末尾是域 end。
    """
    _W = _w("")
    paras = content.findall(_W + "p")
    if not paras:
        return None

    p_begin = None
    for k, p in enumerate(paras):
        for it in p.iter(_W + "instrText"):
            if re.match(r"\s*TOC\b", it.text or ""):
                p_begin = k
                break
        if p_begin is not None:
            break
    if p_begin is None:
        return None

    # 域尾段：从后往前找第一个含 fldChar end 的段落
    p_end = None
    for k in range(len(paras) - 1, p_begin, -1):
        if any(f.get(_W + "fldCharType") == "end"
               for f in paras[k].iter(_W + "fldChar")):
            p_end = k
            break
    if p_end is None:
        # 域不跨段：begin/end 都在首段内
        p_end = p_begin
    return p_begin, p_end


def _collapse_toc_cache(body) -> bool:
    """清空「Table of Contents」内容控件里的缓存条目，只保留 TOC 域骨架。

    为什么要清：Word 把目录存成 `w:sdt`（内容控件），里面是
    `fldChar begin → instrText "TOC \\o ..." → fldChar separate → 一堆缓存段落
    → fldChar end`。缓存段落**不是域**，Word 刷新目录时按 fldChar 结构重建；
    但 WPS 或"不刷新"的情况下，模板里缓存的旧条目原样留在文档里，于是和新目录
    的章节号错位（用户看到的"目录 4.x 对不上正文 4.x"）。

    做法：找到 sdtContent 里的 TOC 域，把域首段 separate 之后的 run 全删掉，
    删掉中间所有缓存段，把域 end 接到首段末尾，并在里面放一行占位提示。
    之后 `_build_toc_entries` 会把占位换成真正的目录条目。

    返回 True 表示确实做了清理；False 表示没有目录控件或已经清过（幂等）。
    """
    _W = _w("")
    sdt = None
    for ch in body.iter(_W + "sdt"):
        gallery = ch.find(f"{_W}sdtPr/{_W}docPartObj/{_W}docPartGallery")
        if gallery is not None and "Table of Contents" in (gallery.get(_W + "val") or ""):
            sdt = ch
            break
    if sdt is None:
        return False
    content = sdt.find(_W + "sdtContent")
    if content is None:
        return False

    field = _find_toc_field(content)
    if field is None:
        return False
    p_begin, p_end = field
    paras = content.findall(_W + "p")

    # 幂等：首段之后紧跟的就是域尾段，且首段里已有占位文字 → 已清过
    if p_end - p_begin <= 1 and _TOC_PLACEHOLDER in _para_text(paras[p_begin]):
        return False

    # 1) 只留 TOC 域自己的 begin / instrText / separate 三个 run。
    #
    #    坑：首段里第一个 separate 之后还有若干个 fldChar —— 它们属于模板缓存
    #    条目里的嵌套域（HYPERLINK、PAGEREF），域尾在更后面的段落里。只"从第一个
    #    separate 往后删"会留下这些孤儿 separate，Word 打开时报"域的括号不匹配"。
    #    更麻烦的是：TOC 域自己的 "TOC \o ..." instrText 排在第一个 separate 之后
    #    （模板里顺序是 begin, HYPERLINK begin, sep, HYPERLINK sep, begin, sep,
    #    instrText "TOC ...", ...），所以不能拿"第一个 separate"当界。
    #
    #    做法：保留第一个 begin 的 run、承载 instrText 的 run、紧跟 instrText 的
    #    那个 separate 的 run；其余 run 一律删。
    p_begin_el = paras[p_begin]
    runs = list(p_begin_el.findall(_W + "r"))
    keep: set = set()
    instr_idx = None
    for i, r in enumerate(runs):
        if any(re.match(r"\s*TOC\b", it.text or "") for it in r.findall(_W + "instrText")):
            instr_idx = i
            keep.add(id(r))
            break
    if instr_idx is None:
        return False
    # instrText 之前的最后一个 begin
    for r in runs[:instr_idx]:
        fld = r.find(_W + "fldChar")
        if fld is not None and fld.get(_W + "fldCharType") == "begin":
            keep.add(id(r))
    # instrText 之后第一个 separate
    for r in runs[instr_idx + 1:]:
        fld = r.find(_W + "fldChar")
        if fld is not None and fld.get(_W + "fldCharType") == "separate":
            keep.add(id(r))
            break
    for r in runs:
        if id(r) not in keep:
            p_begin_el.remove(r)

    # 2) 删掉中间缓存段（p_begin+1 .. p_end）
    for k in range(p_begin + 1, p_end + 1):
        if paras[k] is not p_begin_el:
            content.remove(paras[k])

    # 3) 首段末尾：占位文字 + TOC 域 end
    ph = etree.SubElement(p_begin_el, _W + "r")
    ph_t = etree.SubElement(ph, _W + "t")
    ph_t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    ph_t.text = _TOC_PLACEHOLDER
    end = etree.SubElement(p_begin_el, _W + "r")
    end_fld = etree.SubElement(end, _W + "fldChar")
    end_fld.set(_W + "fldCharType", "end")
    return True


# ---------------- 目录条目重建（下载即为成品目录） ----------------
# 为什么不用 LibreOffice 重算：LO 能算页码，但存回 docx 时会把所有自定义
# 样式 id 换成英文名（模板的 "2"/"3" 变 Heading1/…）、重写 numbering.xml、
# 并把中文字截断（"统⼀" 这类字形在 LO 里就坏）。实测目录能算出来、正文却
# 坏了，不能接受。
#
# 所以目录条目由我们自己按正文标题生成：编号用 numbering.xml 的多级 lvlText
# 展开，标题文字取正文段落，超链接锚点取标题段里的 _Toc 书签。页码不写——
# 写死会错（正文长度随数据变化），交给 Word 打开时按 `w:updateFields` 刷新。
# 这样下载下来的文档「打开即见完整目录」，不需要用户右键更新域。


def _w(ns: str) -> str:
    return "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}" + ns


def _style_level_map(styles_root) -> dict[str, int]:
    """styleId → 标题层级(1..9)。模板里标题 styleId 是裸数字 "2".."6"，
    style 名是 heading 1..5；按 outlineLvl 判级最稳。"""
    out: dict[str, int] = {}
    if styles_root is None:
        return out
    for st in styles_root.iter(_w("style")):
        sid = st.get(_w("styleId")) or ""
        ppr = st.find(_w("pPr"))
        lvl = None
        if ppr is not None:
            ol = ppr.find(_w("outlineLvl"))
            if ol is not None and ol.get(_w("val")) is not None:
                try:
                    lvl = int(ol.get(_w("val"))) + 1
                except ValueError:
                    lvl = None
        if lvl is None:
            name_el = st.find(_w("name"))
            name = (name_el.get(_w("val")) or "") if name_el is not None else ""
            m = re.match(r"^(?:heading|标题)\s*(\d+)$", name.strip(), re.I)
            if m:
                lvl = int(m.group(1))
        if lvl and 1 <= lvl <= 9:
            out[sid] = lvl
    return out


def _style_num_binding(styles_root) -> dict[str, tuple[str, int]]:
    """styleId → (numId, ilvl)：标题样式上的多级编号绑定。"""
    out: dict[str, tuple[str, int]] = {}
    if styles_root is None:
        return out
    for st in styles_root.iter(_w("style")):
        sid = st.get(_w("styleId")) or ""
        ppr = st.find(_w("pPr"))
        if ppr is None:
            continue
        numpr = ppr.find(_w("numPr"))
        if numpr is None:
            continue
        ilvl = numpr.find(_w("ilvl"))
        numid = numpr.find(_w("numId"))
        if numid is not None and numid.get(_w("val")):
            out[sid] = (
                numid.get(_w("val")),
                int(ilvl.get(_w("val")) or 0) if ilvl is not None else 0,
            )
    return out


def _numbering_lvltext(numbering_root, num_id: str, ilvl: int) -> str | None:
    """numId + ilvl → lvlText（如 "%1.%2"）。模板是多级列表，lvlText 绑 pStyle。"""
    if numbering_root is None:
        return None
    abs_id = None
    for num in numbering_root.iter(_w("num")):
        if num.get(_w("numId")) == num_id:
            ref = num.find(_w("abstractNumId"))
            if ref is not None:
                abs_id = ref.get(_w("val"))
            break
    if abs_id is None:
        return None
    for an in numbering_root.iter(_w("abstractNum")):
        if an.get(_w("abstractNumId")) != abs_id:
            continue
        for lvl in an.iter(_w("lvl")):
            if lvl.get(_w("ilvl")) == str(ilvl):
                t = lvl.find(_w("lvlText"))
                return t.get(_w("val")) if t is not None else None
    return None


def _para_text(p) -> str:
    return "".join(t.text or "" for t in p.iter(_w("t")))


def _load_styles_from_zip(z: zipfile.ZipFile):
    try:
        return etree.fromstring(z.read("word/styles.xml"))
    except KeyError:
        return None


def _load_numbering_from_zip(z: zipfile.ZipFile):
    try:
        return etree.fromstring(z.read("word/numbering.xml"))
    except KeyError:
        return None


def _run_with_text(text: str):
    r = etree.Element(_w("r"))
    t = etree.SubElement(r, _w("t"))
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t.text = text
    return r


def _run_with_tab():
    r = etree.Element(_w("r"))
    etree.SubElement(r, _w("tab"))
    return r


def _run_with_text_t(text: str):
    r = etree.Element(_w("r"))
    t = etree.SubElement(r, _w("t"))
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t.text = text
    return r


def _heading_anchor(p, body=None) -> str | None:
    """标题段里的 _Toc 书签（Word 自动目录的锚点）。取第一个即可。

    克隆出来的章（如 `模块PMIC详细设计`）是 docxtpl 复制出来的，段落里没有
    _Toc 书签 —— 条目会变成不可点击的纯文本。给这类段落现补一个 `_TocNNN`
    书签（id 取现有最大值 +1），保证目录条目都能跳转。
    """
    _W = _w("")
    for bs in p.iter(_W + "bookmarkStart"):
        name = bs.get(_W + "name") or ""
        if name.startswith("_Toc"):
            return name
    if body is None:
        return None
    used_ids = []
    used_names = set()
    for bs in body.iter(_W + "bookmarkStart"):
        try:
            used_ids.append(int(bs.get(_W + "id") or "0"))
        except ValueError:
            pass
        used_names.add(bs.get(_W + "name") or "")
    nid = (max(used_ids) if used_ids else 0) + 1
    while f"_Toc{nid}" in used_names:
        nid += 1
    name = f"_Toc{nid}"
    start = etree.Element(_W + "bookmarkStart")
    start.set(_W + "id", str(nid))
    start.set(_W + "name", name)
    end = etree.Element(_W + "bookmarkEnd")
    end.set(_W + "id", str(nid))
    # 书签必须包住段内文字：放到第一个 run 前、段尾（pPr 之后）
    ppr = p.find(_W + "pPr")
    idx = 1 if ppr is not None else 0
    p.insert(idx, start)
    p.append(end)
    return name


def _heading_text(p) -> str:
    """标题段的文字：只取直接子 run 的 w:t，避开段落里嵌的表格文字。"""
    out = []
    for r in p.findall(_w("r")):
        for t in r.findall(_w("t")):
            out.append(t.text or "")
    return "".join(out).strip()


def count_toc_lines(docx_bytes: bytes) -> int:
    """统计正文里标题段的数量（= 目录需要几行）。"""
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as z:
        doc = etree.fromstring(z.read("word/document.xml"))
        levels = _style_level_map(_load_styles_from_zip(z))
    body = doc.find(_w("body"))
    n = 0
    for p in body.iter(_w("p")):
        ppr = p.find(_w("pPr"))
        if ppr is None:
            continue
        ps = ppr.find(_w("pStyle"))
        if ps is not None and levels.get(ps.get(_w("val"))) is not None:
            n += 1
    return n


def _build_toc_entries(body, *, styles_root=None, numbering_root=None) -> int:
    """把目录内容控件里的占位段换成真正的目录条目。

    每条：`<w:hyperlink w:anchor="_Toc…">`（可点击跳转，锚点取自标题段书签）
    里放 `编号<TAB>标题<TAB>`。编号按 numbering.xml 的 lvlText 用正文标题顺序
    展开（与 Word 自动编号一致）；页码留空，由 `w:updateFields` 在 Word 打开时
    补上并整体刷新。

    返回写入的条目数（0 = 没有目录控件/占位段/标题，调用方保留占位段）。
    """
    _W = _w("")
    sdt = None
    for ch in body.iter(_W + "sdt"):
        gallery = ch.find(f"{_W}sdtPr/{_W}docPartObj/{_W}docPartGallery")
        if gallery is not None and "Table of Contents" in (gallery.get(_W + "val") or ""):
            sdt = ch
            break
    if sdt is None:
        return 0
    content = sdt.find(_W + "sdtContent")
    if content is None:
        return 0

    # 目录骨架：TOC 域的 begin/instrText/separate 在首段，end 在最后一段，
    # 条目插在两者之间。已经展开过的文档（没有占位段）直接跳过，保持幂等。
    toc_all_paras = content.findall(_W + "p")
    if not toc_all_paras:
        return 0
    ph_para = next(
        (p for p in toc_all_paras if "目录待更新" in _para_text(p)), None)
    if ph_para is None:
        return 0

    # 含有 "TOC \o ..." instrText 的段落 = 域首段
    t0 = None
    for p in toc_all_paras:
        if any(re.match(r"\s*TOC\b", it.text or "")
               for it in p.iter(_W + "instrText")):
            t0 = p
            break
    if t0 is None:
        return 0

    # 首段里：保留 instrText 之前的 begin run、instrText run、其后的 separate run
    t0_runs = list(t0.findall(_W + "r"))
    instr_idx = next(
        (i for i, r in enumerate(t0_runs)
         if any(re.match(r"\s*TOC\b", it.text or "")
                for it in r.findall(_W + "instrText"))), None)
    if instr_idx is None:
        return 0
    sep_idx = None
    for i in range(instr_idx + 1, len(t0_runs)):
        fld = t0_runs[i].find(_W + "fldChar")
        if fld is not None and fld.get(_W + "fldCharType") == "separate":
            sep_idx = i
            break
    if sep_idx is None:
        return 0
    # 幂等：separate 之后的文字除了占位提示之外还有别的内容 → 已展开过
    for r in t0_runs[sep_idx + 1:]:
        txt = "".join(t.text or "" for t in r.iter(_W + "t")).strip()
        if txt and "目录待更新" not in txt:
            return 0

    levels = _style_level_map(styles_root)
    binding = _style_num_binding(styles_root)

    # 正文标题：注意 body.iter 会把 sdt 里的段落也算进来，先排除。
    toc_sdts = set()
    for ch in body.iter(_W + "sdt"):
        toc_sdts.update(ch.iter(_W + "p"))
    body_paras = [p for p in body.iter(_W + "p") if p not in toc_sdts]

    counters = [0] * 10
    entries: list[tuple[int, str, str, str | None]] = []  # (层级, 编号, 标题, 锚点)
    for p in body_paras:
        ppr = p.find(_W + "pPr")
        ps = ppr.find(_W + "pStyle") if ppr is not None else None
        sid = ps.get(_W + "val") if ps is not None else None
        lvl = levels.get(sid) if sid is not None else None
        if lvl is None:
            continue
        text = _heading_text(p)
        if not text:
            continue
        counters[lvl] += 1
        for d in range(lvl + 1, 10):
            counters[d] = 0

        num_id, ilvl = binding.get(sid, ("1", lvl - 1))
        tpl = _numbering_lvltext(numbering_root, num_id, ilvl)
        if tpl:
            num = re.sub(
                r"%([1-9])",
                lambda m: str(counters[int(m.group(1))]),
                tpl,
            ).strip()
        elif lvl > 1:
            num = ".".join(str(counters[k]) for k in range(1, lvl + 1))
        else:
            num = str(counters[1])
        entries.append((lvl, num, text, _heading_anchor(p, body)))
    if not entries:
        return 0

    toc_styles = {1: "27", 2: "31", 3: "19"}  # 模板自带 toc 1/2/3 样式

    # 结构：[首段(begin/instrText/separate)] + [条目段…] + [收尾段(separate/end)]
    parent = t0.getparent()
    pos = list(parent).index(t0)

    for k, (lvl, num, text, anchor) in enumerate(entries):
        np_ = etree.Element(_W + "p")
        ppr = etree.SubElement(np_, _W + "pPr")
        ps = etree.SubElement(ppr, _W + "pStyle")
        ps.set(_W + "val", toc_styles.get(lvl, "27"))

        body_parent = np_
        if anchor:
            link = etree.SubElement(np_, _W + "hyperlink")
            link.set(_W + "anchor", anchor)
            link.set(_W + "history", "1")
            body_parent = link

        if num:
            body_parent.append(_run_with_text(num + " "))
        body_parent.append(_run_with_text(text))
        body_parent.append(_run_with_tab())
        parent.insert(pos + k + 1, np_)

    # 收尾段：若占位段里已有 TOC 域 end，就清掉提示文字、只留 end；
    # 否则把 end 挪到占位段末尾。两种情况都保证"首段 + 条目 + 收尾"三段连续。
    end_run = None
    for r in list(ph_para.findall(_W + "r")):
        fld = r.find(_W + "fldChar")
        if fld is not None and fld.get(_W + "fldCharType") == "end":
            end_run = r
        else:
            has_text = "".join(t.text or "" for t in r.iter(_W + "t")).strip()
            if has_text:
                ph_para.remove(r)
    if end_run is None:
        end_run = etree.SubElement(ph_para, _W + "r")
        end_fld = etree.SubElement(end_run, _W + "fldChar")
        end_fld.set(_W + "fldCharType", "end")
    if ph_para is t0:
        # 占位段就是首段（旧结构）：条目插在它和 end 之后也不对，重建收尾段
        ph_para = etree.Element(_W + "p")
        ph_para.append(end_run)
        parent.insert(pos + len(entries) + 1, ph_para)
    ph_style = ph_para.find(_W + "pPr")
    if ph_style is None:
        ppr = etree.Element(_W + "pPr")
        ph_para.insert(0, ppr)
        ph_style = ppr
    ps = ph_style.find(_W + "pStyle")
    if ps is None:
        ps = etree.SubElement(ph_style, _W + "pStyle")
    ps.set(_W + "val", "27")
    return len(entries)


# ---------------- 覆盖检查工具 ----------------
def extract_template_variables(template_name: str) -> set[str]:
    """
    扫模板里用到的 Jinja2 变量名（顶层 identifier）。用于：
    - CI 检查：模板里引用的变量是否都在 schema 里定义了
    - 调试：quick sanity check
    """
    p = template_path(template_name)
    tpl = DocxTemplate(str(p))
    # init_docx 会把内部 .docx 填好，之后 get_undeclared_template_variables 才能跑
    tpl.init_docx()
    return set(tpl.get_undeclared_template_variables())


__all__ = [
    "TemplateRenderer",
    "template_path",
    "extract_template_variables",
    "enable_field_update",
    "fetch_plantuml_png",
    "plantuml_encode",
    "TEMPLATES_DIR",
]
