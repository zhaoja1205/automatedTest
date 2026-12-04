"""SWE.3 §13 常量/变量：规则抽取（正则），AI 只负责写说明。

被 `swe3_common_scan` 复用：第 13 章自动识别时对用户选中的源文件调用
`extract_from_text` → 得到 name/type/value → 批量交给 AI 补一句中文说明。

为什么规则抽取、AI 只写说明：
  AI 全权识别会漏项、会编造名字；正则能稳定给出 name/type/value，
  把这些「已确定的事实」交给 AI 补一句中文说明，可控且 token 少。
"""
from __future__ import annotations

import logging
import re

from app.core import code_scanner

logger = logging.getLogger(__name__)

# 抽取结果单条：{name, type, value, desc, kind: 'const'|'var', source}
# 对 __free__ 作用域（文件级），owner 为空；类内则填类名。

_MAX_PER_FILE = 400          # 单文件抽太多说明解析器跑偏，截断
_MAX_DESCRIBE_BATCH = 60     # 一次 AI 调用最多写多少条说明


def _clean_value(v: str) -> str:
    """清洗值：去行尾注释、规整空白，但保留多行聚合初始化器的换行。

    第 15 章变量的「值」列会显示 `{ .a = 1, .b = 2 }` 这种多行片段，
    所以这里不再截断到 120 字，只做去注释 + 收尾空白。
    """
    v = (v or "").replace("\r\n", "\n")
    # 去行尾注释（只认不在字符串/括号外的 //，逐行处理即可，C 里很少出现跨行 //）
    lines = []
    for line in v.split("\n"):
        lines.append(re.split(r"\s*//", line, maxsplit=1)[0].rstrip())
    v = "\n".join(lines).strip()
    # 去掉首尾空行
    return v.strip("\n")


# 文件级 #define：逐行匹配。注意不能用 code_scanner._CONST_DEFINE_RE —— 它锚定 '^\s*'，
# 而 '\s' 含换行，连续两行 #define 会被第一行吞掉，漏掉后面的宏。
_FILE_DEFINE_RE = re.compile(
    r"^[ \t]*#[ \t]*define[ \t]+(?P<name>[A-Za-z_]\w+)[ \t]+(?P<value>[^\n/]+)",
    re.MULTILINE,
)

# 文件级 const，名字不强求全大写（namespace 里的 kVendorId 也要）。
# 值可以跨行（聚合初始化器 `= { ... };`），所以值用一条「遇到不在括号/字符串里的 ; 就结束」
# 的形态：`(?P<value>(?:[^;"']|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')*?)`，
# 并在 python 侧用 _scan_decl_value 做括号深度校验（正则不吃深度，需再确认一次）。
_FILE_CONST_RE = re.compile(
    r"^[ \t]*(?:const|constexpr|static\s+const)\s+"
    r"(?P<type>[A-Za-z_][\w:<>,\s*&]*?)\s+"
    r"(?P<name>[A-Za-z_]\w*)\s*"
    r"(?:\[[^\]]*\])?\s*=\s*(?P<value>\{?[^;]+?);",
    re.MULTILINE | re.DOTALL,
)


def _split_decl_value(text: str, start: int) -> tuple[str, int]:
    """从 `=` 之后（start）读到匹配的 `;`，返回 (value, 分号位置)。

    正确处理 {} / () / [] 嵌套与 "…" / '…' 字符串，避免多行聚合初始化器被
    第一个 `;` 截断。
    """
    depth = {"{": 0, "(": 0, "[": 0}
    close = {"}": "{", ")": "(", "]": "["}
    i = start
    n = len(text)
    while i < n:
        c = text[i]
        if c in "\"'":
            q = c
            i += 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == q:
                    break
                i += 1
            i += 1
            continue
        if c in depth:
            depth[c] += 1
        elif c in close:
            depth[close[c]] = max(0, depth[close[c]] - 1)
        elif c == ";" and not any(depth.values()):
            return text[start:i], i
        i += 1
    return text[start:], n


def _doc_for(text: str, pos: int) -> str:
    """取该行上方紧邻的注释（// 或 /* */），作为 AI 的提示。"""
    try:
        lead = code_scanner._grab_leading_doc(text, pos, max_back=400)  # type: ignore[attr-defined]
    except Exception:
        return ""
    return re.sub(r"\s+", " ", lead or "").strip()[:120]


def extract_from_text(path: str, text: str) -> list[dict]:
    """从一个文件文本里抽常量/变量（不做 AI）。

    返回 [{'kind','name','type','value','desc','owner','source'}]。
    常量 = 文件级 #define / const / constexpr；变量 = 类成员 m_xxx / kXxx。
    解析尽量复用 code_scanner 的既有正则，保证和主扫描口径一致。
    """
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    in_class: set[tuple[int, int]] = set()

    def _add(kind: str, name: str, typ: str, value: str, owner: str, pos: int) -> None:
        if (kind, name) in seen:
            return
        seen.add((kind, name))
        out.append({
            "kind": kind,
            "name": name,
            "type": typ,
            "value": _clean_value(value),
            "desc": "",
            "owner": owner,
            "source": path,
            # 原文偏移，扫描层据此换算出 `path:line`（落盘前会剥掉）
            "_pos": pos,
            "_doc": _doc_for(text, pos),
        })

    # 类定义区间，文件级常量从这里排除，避免重复
    class_spans: list[tuple[int, int, str]] = []
    for cm in code_scanner._CLASS_RE.finditer(text):  # type: ignore[attr-defined]
        brace = cm.end() - 1
        end = code_scanner._find_matching_brace(text, brace)  # type: ignore[attr-defined]
        if end < 0:
            continue
        class_spans.append((brace, end, cm.group("name")))

    def _in_class_span(pos: int) -> bool:
        return any(b < pos < e for b, e, _ in class_spans)

    # 文件级 #define：不能用 _CONST_DEFINE_RE（它要求 ^ 后不能有 \n，re.MULTILINE 下
    # 连续两行 #define 会互相吞掉），这里按行扫描。
    for m in _FILE_DEFINE_RE.finditer(text):  # type: ignore[attr-defined]
        _add("const", m.group("name"), "宏", m.group("value"), "", m.start())
    for m in _FILE_CONST_RE.finditer(text):
        if _in_class_span(m.start()):
            continue
        # 正则桥接到的分号可能落在嵌套括号里，这里按括号深度重新切一次真实的声明值
        decl_start = m.start("value")
        raw_value, _end = _split_decl_value(text, decl_start)
        _add("const", m.group("name"), _type_of(m.group(0), m.group("name")),
             raw_value, "", m.start())

    # 类作用域内的成员常量 / 成员变量
    for brace, end, cname in class_spans:
        if brace < 0:
            continue
        body = text[brace:end]
        for m in code_scanner._MEMBER_CONST_RE.finditer(body):  # type: ignore[attr-defined]
            val = m.group("value") or m.group("value2") or ""
            _add("const", m.group("name"),
                 _type_of(m.group(0), m.group("name")), val, cname,
                 brace + m.start())
        const_names = {r["name"] for r in out if r["owner"] == cname and r["kind"] == "const"}
        for m in code_scanner._MEMBER_VAR_RE.finditer(body):  # type: ignore[attr-defined]
            nm = m.group("name")
            if nm in const_names:
                continue
            _add("var", nm, (m.group("type") or "").strip(),
                 m.group("init") or m.group("init2") or "", cname, brace + m.start())
        if len(out) >= _MAX_PER_FILE:
            break
    return out[:_MAX_PER_FILE]


def _type_of(decl: str, name: str) -> str:
    """从声明串里抠类型：'static constexpr uint32_t kMax = 4;' → 'uint32_t'。"""
    head = decl.split("=", 1)[0]
    head = re.sub(r"\b(?:static|constexpr|const|inline|volatile)\b", " ", head)
    idx = head.find(name)
    if idx > 0:
        head = head[:idx]
    head = re.sub(r"#\s*define\s*$", "", head)
    head = re.sub(r"[\s*&\[\]]+$", "", head).strip()
    head = re.sub(r"\s+", " ", head)
    return head[:60]


def strip_internal(rows: list[dict]) -> list[dict]:
    """去掉 `_doc` 这类只给 AI 用的字段，前端/落盘用。"""
    return [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]
