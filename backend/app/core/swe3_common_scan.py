"""SWE.3 §13 共通定义：从用户选定的文件里自动识别五类内容。

第 13 章在导出时只认 `swe3.common_defs`（arch_generator_swe3._render_common_defs），
所以这里的输出直接就是 `Swe3CommonDefs` 的形状：

    constants     [{seq,name,value,desc}]
    variables     [{seq,name,type,value,desc}]
    enums         [{name, values:[{seq,value,desc}]}]
    structures    [{name, declaration, intro, fields:[{seq,name,type,desc}]}]
    config_files  [{seq, location, function}]

规则负责把名字/类型/取值/字段抠准，AI 只补中文说明（desc / intro / function），
AI 失败时结构照样完整，说明留空由用户手填。

配置文件不靠源码解析：按文件名/内容特征识别（.ini/.json/.xml/.yaml/.cfg/.conf 等，
或 xlsx/csv 参数表），location 取相对路径，function 交给 AI 写。
"""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path

from app.core import code_scanner, engineering_store
from app.core import swe3_const_var as cv

logger = logging.getLogger(__name__)

_MAX_FILES = 200
_MAX_PER_CATEGORY = 400
_MAX_ENUM_VALUES = 120
_MAX_STRUCT_FIELDS = 200
_MAX_FILE_BYTES = 1_500_000

_CONFIG_EXTS = {
    ".ini", ".json", ".xml", ".yaml", ".yml", ".cfg", ".conf", ".config",
    ".properties", ".toml", ".csv", ".xlsx", ".xls", ".db", ".txt",
}
# 常见 C 头文件里也不算"源码文件"的扩展
_SOURCE_EXTS = engineering_store._SOURCE_EXTS
_SKIP_DIRS = {".git", "build", "out", "node_modules", "__pycache__", ".svn"}


# --------------------------------------------------------------------------
# 文件选择
# --------------------------------------------------------------------------

def list_candidate_files(project_id: str, keyword: str = "", limit: int = 300) -> list[dict]:
    """列出工程里可选的文件（供 §13 文件选择器）。

    返回 [{path, kind: 'source'|'config', selected_hint}]，按路径排序。
    keyword 非空时按子串过滤（大小写不敏感）。
    """
    root = engineering_store.engineering_root(project_id)
    if not Path(root).is_dir():
        return []
    out: list[dict] = []
    kw = (keyword or "").strip().lower()
    # 不能用 _walk_source_files：它只走源码扩展，配置文件（.ini/.json…）会被漏掉
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        for name in filenames:
            ext = Path(name).suffix.lower()
            if ext not in _SOURCE_EXTS and ext not in _CONFIG_EXTS:
                continue
            rel = os.path.relpath(os.path.join(dirpath, name), root).replace(os.sep, "/")
            kind = "config" if (ext in _CONFIG_EXTS and ext not in _SOURCE_EXTS) else "source"
            if kw and kw not in rel.lower():
                continue
            out.append({"path": rel, "kind": kind})
            if len(out) >= limit:
                return sorted(out, key=lambda r: r["path"])
    return sorted(out, key=lambda r: r["path"])


def _read_text(project_id: str, rel: str) -> str | None:
    p = Path(engineering_store.engineering_root(project_id)) / rel
    try:
        if p.stat().st_size > _MAX_FILE_BYTES:
            return None
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _is_config_path(rel: str) -> bool:
    ext = Path(rel).suffix.lower()
    return ext in _CONFIG_EXTS and ext not in _SOURCE_EXTS


# --------------------------------------------------------------------------
# 枚举 / 结构体
# --------------------------------------------------------------------------

_ENUM_RE = re.compile(
    r"(?:^|\n)[ \t]*(?:typedef\s+)?enum(?:\s+class)?\s*(?P<name>[A-Za-z_]\w*)?\s*"
    r"(?::\s*[A-Za-z_]\w*(?:\s*::\s*\w+)*)?\s*\{",
)
_STRUCT_RE = re.compile(
    r"(?:^|\n)[ \t]*(?:typedef\s+)?struct\s*(?P<name>[A-Za-z_]\w*)?\s*\{",
)
# typedef struct { ... } Foo; —— 名字在右括号后
_TYPEDEF_TAIL_RE = re.compile(r"\}\s*(?P<name>[A-Za-z_]\w*)\s*;")


def _enum_values(body: str) -> list[str]:
    """把 enum 花括号体切成枚举值名（去掉注释、跳过赋值表达式）。"""
    body = re.sub(r"/\*[\s\S]*?\*/", " ", body)
    body = re.sub(r"//[^\n]*", " ", body)
    names: list[str] = []
    for part in body.split(","):
        part = part.strip()
        if not part:
            continue
        name = re.split(r"[=\[\s]", part, maxsplit=1)[0].strip()
        if re.fullmatch(r"[A-Za-z_]\w*", name or ""):
            names.append(name)
        if len(names) >= _MAX_ENUM_VALUES:
            break
    return names


def _struct_fields(body: str) -> list[dict]:
    """解析 struct 花括号体里的字段：'uint32_t foo;' / 'int a[4];' / 'struct X y;'。"""
    body = re.sub(r"/\*[\s\S]*?\*/", " ", body)
    body = re.sub(r"//[^\n]*", " ", body)
    fields: list[dict] = []
    for stmt in body.split(";"):
        stmt = stmt.strip()
        if not stmt or "(" in stmt:
            continue  # 函数指针成员/方法先跳过
        # 位域 'uint8_t a : 3'
        stmt = stmt.split(":", 1)[0].strip() if re.search(r"\w\s*:\s*\d", stmt) else stmt
        m = re.match(
            r"^(?P<type>[A-Za-z_][\w:<>,\s*&]*?[\s*&])\s*(?P<names>[A-Za-z_]\w*"
            r"(?:\s*\[\s*\w*\s*\])?(?:\s*,\s*\*?[A-Za-z_]\w*(?:\s*\[\s*\w*\s*\])?)*)$",
            stmt,
        )
        if not m:
            continue
        typ = re.sub(r"\s+", " ", m.group("type")).strip()
        for nm in m.group("names").split(","):
            nm = nm.strip().lstrip("*").strip()
            arr = ""
            am = re.match(r"^(?P<n>[A-Za-z_]\w*)\s*\[(?P<a>[^\]]*)\]$", nm)
            if am:
                nm = am.group("n")
                arr = "[" + am.group("a").strip() + "]"
            if not re.fullmatch(r"[A-Za-z_]\w*", nm):
                continue
            fields.append({"name": nm, "type": typ + arr, "desc": ""})
            if len(fields) >= _MAX_STRUCT_FIELDS:
                return fields
    return fields


def _declaration_of(text: str, start: int, enum_or_struct: str, name: str) -> str:
    """给 docx 的「结构体声明」填一行紧凑写法：struct Foo { ...; };（体截断）。"""
    brace = text.find("{", start)
    end = code_scanner._find_matching_brace(text, brace) if brace >= 0 else -1
    if end < 0:
        return ""
    body = text[brace + 1:end]
    # 去掉注释和多余空白，压成一行
    body = re.sub(r"/\*[\s\S]*?\*/", " ", body)
    body = re.sub(r"//[^\n]*", " ", body)
    body = re.sub(r"\s+", " ", body).strip()
    if len(body) > 240:
        body = body[:237] + "..."
    return f"{enum_or_struct} {name} {{ {body} }};" if body else f"{enum_or_struct} {name} {{}};"


def _project_code(text: str) -> str:
    text = re.sub(r"/\*[\s\S]*?\*/", " ", text)
    text = re.sub(r"//[^\n]*", " ", text)
    text = re.sub(r"^[ \t]*#[^\n]*$", " ", text, flags=re.MULTILINE)
    return text


def _split_source(src) -> str:
    """`a/b.h:42` → `a/b.h`（Windows 盘符 `C:/x.h` 不当行号）。"""
    m = re.match(r"^(.*?):(\d+)$", str(src or ""))
    if m and len(m.group(1)) > 1:
        return m.group(1)
    return str(src or "")


def _at(path: str, text: str, pos: int) -> str:
    """来源位置写成 `path:line`，第 15 章「路径」行据此跳到定义处。"""
    if not path or pos <= 0:
        return path
    return f"{path}:{text.count(chr(10), 0, pos) + 1}"


def parse_enums(path: str, text: str) -> list[dict]:
    text = _project_code(text)
    out: list[dict] = []
    for m in _ENUM_RE.finditer(text):
        brace = m.end() - 1
        end = code_scanner._find_matching_brace(text, brace)
        if end < 0:
            continue
        name = (m.group("name") or "").strip()
        if not name:
            tail = _TYPEDEF_TAIL_RE.search(text, end)
            name = tail.group("name") if tail else f"anonymous_enum_{m.start()}"
        values = _enum_values(text[brace + 1:end])
        if not values:
            continue
        out.append({
            "name": name,
            "values": [{"seq": str(i + 1), "value": v, "desc": ""}
                       for i, v in enumerate(values)],
            "source": _at(path, text, m.start()),
        })
        if len(out) >= _MAX_PER_CATEGORY:
            break
    return out


def parse_structures(path: str, text: str) -> list[dict]:
    text = _project_code(text)
    out: list[dict] = []
    for m in _STRUCT_RE.finditer(text):
        brace = m.end() - 1
        end = code_scanner._find_matching_brace(text, brace)
        if end < 0:
            continue
        name = (m.group("name") or "").strip()
        if not name:
            tail = _TYPEDEF_TAIL_RE.search(text, end)
            name = tail.group("name") if tail else f"anonymous_struct_{m.start()}"
        fields = _struct_fields(text[brace + 1:end])
        if not fields:
            continue
        for i, f in enumerate(fields):
            f["seq"] = str(i + 1)
        out.append({
            "name": name,
            "declaration": _declaration_of(text, m.start(), "struct", name),
            "intro": "",
            "fields": fields,
            "source": _at(path, text, m.start()),
        })
        if len(out) >= _MAX_PER_CATEGORY:
            break
    return out


# --------------------------------------------------------------------------
# 配置/参数文件
# --------------------------------------------------------------------------

def parse_config_file(path: str, text: str) -> dict | None:
    """把探测到的配置/参数文件转成一条 config_files 记录（function 待 AI 补）。"""
    ext = Path(path).suffix.lower()
    # 只收"看起来像配置"的文件：json/yaml/xml/ini 等；.txt/.csv 要求有键值/表头特征
    if ext in {".txt", ".csv", ".log", ".md"}:
        head = text[:2000]
        if not re.search(r"(\w+\s*[=:]\s*\S|\w+\s*,\s*\w+)", head):
            return None
    # 给出 AI 的摘要：去掉大块二进制/超长行
    lines = [ln.strip() for ln in text.splitlines()[:40] if ln.strip()]
    sample = " | ".join(lines)[:600]
    return {
        "seq": "",
        "location": path,
        "function": "",
        "_sample": sample,
    }


# --------------------------------------------------------------------------
# AI 说明
# --------------------------------------------------------------------------

def _ai_jobs(cd: dict) -> list[dict]:
    """把 common_defs 打成 AI 可批处理的条目列表，返回带写回路径的 job。"""
    jobs: list[dict] = []
    for c in cd["constants"]:
        if not c.get("desc"):
            jobs.append({"kind": "常量", "name": c["name"], "type": c.get("type", ""),
                         "value": c.get("value", ""), "owner": "", "doc": "",
                         "target": ("desc", c),
                         # 重试/重扫时用：让 AI 拿到源文件里的原始注释
                         "_src": (c.get("source"), c["name"])})
    for v in cd["variables"]:
        if not v.get("desc"):
            jobs.append({"kind": "变量", "name": v["name"], "type": v.get("type", ""),
                         "value": v.get("value", ""), "owner": "", "doc": "",
                         "target": ("desc", v),
                         "_src": (v.get("source"), v["name"])})
    for e in cd["enums"]:
        for val in e["values"]:
            if not val.get("desc"):
                jobs.append({"kind": "枚举值", "name": val["value"], "type": e["name"],
                             "value": "", "owner": e["name"], "doc": "",
                             "target": ("desc", val)})
    for s in cd["structures"]:
        if not s.get("intro"):
            jobs.append({"kind": "结构体", "name": s["name"], "type": "",
                         "value": s.get("declaration", ""), "owner": "", "doc": "",
                         "target": ("intro", s),
                         "_src": (s.get("source"), s["name"])})
        for f in s["fields"]:
            if not f.get("desc"):
                jobs.append({"kind": "结构体字段", "name": f["name"], "type": f.get("type", ""),
                             "value": "", "owner": s["name"], "doc": "",
                             "target": ("desc", f),
                             "_src": (s.get("source"), f["name"])})
    for cf in cd["config_files"]:
        if not cf.get("function"):
            jobs.append({"kind": "配置文件", "name": cf["location"], "type": "",
                         "value": cf.get("_sample", ""), "owner": "", "doc": "",
                         "target": ("function", cf)})
    return jobs


def _attach_docs(project_id: str, jobs: list[dict]) -> None:
    """给 AI job 补上源文件里的原始注释（job["doc"]）。

    job["_src"] = (source 相对路径, 标识符)。按文件缓存文本，同一文件只读一次。
    """
    if not project_id:
        for job in jobs:
            job.pop("_src", None)
        return
    texts: dict[str, str] = {}
    for job in jobs:
        src = job.pop("_src", None)
        if job.get("doc") or not src or not src[0]:
            continue
        # source 可能是 `path:line`，读文件时要去掉行号
        rel, ident = _split_source(src[0]), src[1]
        if rel not in texts:
            texts[rel] = _read_text(project_id, rel) or ""
        text = texts[rel]
        if not text or not ident:
            continue
        m = re.search(rf"\b{re.escape(ident)}\b", text)
        if m:
            job["doc"] = cv._doc_for(text, m.start())


async def describe(cd: dict, project_id: str = "") -> bool:
    """用 AI 补全 cd 里所有空说明。返回是否至少一次 AI 成功。"""
    from app.core.swe3_ai import Swe3AI

    jobs = _ai_jobs(cd)
    if not jobs:
        return False
    # 落盘数据只剩 source（文件路径），这里回读源文件把声明上方的注释补进 doc，
    # AI 写说明时能参考原始注释
    _attach_docs(project_id, jobs)
    try:
        from app.api.aspice_routes import _get_ai_service  # 延迟 import，避免环
    except Exception:  # noqa: BLE001
        return False
    svc = Swe3AI(_get_ai_service())
    ok = False
    batch = cv._MAX_DESCRIBE_BATCH
    for start in range(0, len(jobs), batch):
        chunk = jobs[start:start + batch]
        try:
            descs = await svc.generate_const_var_descs([{k: v for k, v in j.items() if k != "target"} for j in chunk])
        except Exception as e:  # noqa: BLE001
            logger.warning("§13 AI 说明失败: %s", e)
            descs = []
        if not descs:
            continue
        ok = True
        for job, d in zip(chunk, descs):
            if d:
                field, obj = job["target"]
                obj[field] = d
    return ok


# --------------------------------------------------------------------------
# 主入口
# --------------------------------------------------------------------------

def _renumber(items: list[dict], key: str = "seq") -> None:
    for i, it in enumerate(items):
        it[key] = str(i + 1)


def scan_files(project_id: str, paths: list[str]) -> dict:
    """规则识别五类内容，返回 common_defs 形状 + 命中/跳过文件清单。"""
    paths = [p for p in paths if p][:_MAX_FILES]
    constants: list[dict] = []
    variables: list[dict] = []
    enums: list[dict] = []
    structures: list[dict] = []
    configs: list[dict] = []
    scanned: list[str] = []
    skipped: list[dict] = []

    for rel in paths:
        text = _read_text(project_id, rel)
        if text is None:
            skipped.append({"path": rel, "reason": "读不到或文件过大"})
            continue

        if _is_config_path(rel):
            cfg = parse_config_file(rel, text)
            if cfg:
                configs.append(cfg)
                scanned.append(rel)
            else:
                skipped.append({"path": rel, "reason": "不像是配置/参数文件"})
            continue

        enums.extend(parse_enums(rel, text))
        structures.extend(parse_structures(rel, text))
        for r in cv.extract_from_text(rel, text):
            row = {
                "seq": "", "name": r["name"], "value": r.get("value", ""),
                "desc": "", "type": r.get("type", ""),
                # 来源文件:行号：第 15 章常量/变量表底的「路径」行要用
                "source": _at(rel, text, r["_pos"]) if r.get("_pos") else (r.get("source") or rel),
            }
            (constants if r.get("kind") == "const" else variables).append(row)
        scanned.append(rel)

    # 去重（同名取第一个），并截断
    def _dedupe(rows: list[dict], key: str = "name") -> list[dict]:
        seen: set[str] = set()
        out: list[dict] = []
        for r in rows:
            k = r.get(key, "")
            if k in seen:
                continue
            seen.add(k)
            out.append(r)
            if len(out) >= _MAX_PER_CATEGORY:
                break
        return out

    constants = _dedupe(constants)
    variables = _dedupe(variables)
    enums = _dedupe(enums)
    structures = _dedupe(structures)
    configs = _dedupe(configs, "location")

    for cat in (constants, variables, configs):
        _renumber(cat)
    cd = {
        "constants": constants,
        "variables": variables,
        "enums": enums,
        "structures": structures,
        "config_files": configs,
    }
    return {"common_defs": cd, "scanned": scanned, "skipped": skipped}


# 只给 AI / 规则内部用的字段，落盘和前端不需要
_PRIVATE_KEYS = {"_doc", "_sample", "_source", "_confidence", "_pos"}


def strip_private(cd: dict) -> dict:
    """去掉 `_doc` / `_sample` 这类内部字段。

    注意：`source`（来源文件）是公开字段，要保留 —— 第 15 章常量/变量表底的
    「路径」行、以及前端「来源」列都靠它。
    """
    def _clean(rows: list[dict]) -> list[dict]:
        return [{k: v for k, v in r.items() if k not in _PRIVATE_KEYS} for r in rows]
    return {
        "constants": _clean(cd.get("constants") or []),
        "variables": _clean(cd.get("variables") or []),
        "enums": _clean(cd.get("enums") or []),
        "structures": _clean(cd.get("structures") or []),
        "config_files": _clean(cd.get("config_files") or []),
    }


def merge_defs(existing: dict, incoming: dict) -> dict:
    """把扫描结果并入已有 common_defs：同名覆盖（保留非空说明），新条目追加。

    这样重新扫描不会把用户在复核表里改过的说明冲掉，也不会重复堆条目。

    用户可能只勾了一部分源文件重扫：没扫到的旧条目保留，说明也保留，
    但 source 一律以本次结果为准 —— 新扫描里有就刷新（带行号），
    没有就清空，避免留下旧格式或过期位置的路径。
    """
    def _merge(rows_a: list[dict], rows_b: list[dict], key: str = "name") -> list[dict]:
        by_key: dict[str, dict] = {}
        order: list[str] = []
        for r in rows_a or []:
            k = r.get(key, "")
            if k not in by_key:
                order.append(k)
            by_key[k] = dict(r)
        for r in rows_b or []:
            k = r.get(key, "")
            if k in by_key:
                old = by_key[k]
                merged = {**old, **{kk: vv for kk, vv in r.items() if vv not in ("", [], None)}}
                # source 是定位信息而非用户内容：只认本次扫描结果，
                # 否则早期没写 source 的记录、或别的文件里的同名条目会一直挂着错误的路径
                if key == "location":
                    merged["location"] = r.get("location") or old.get("location", "")
                else:
                    merged["source"] = r.get("source") or ""
                # 说明以已有非空为准
                if (old.get("desc") or old.get("intro") or "").strip():
                    if "desc" in old:
                        merged["desc"] = old["desc"]
                    if "intro" in old:
                        merged["intro"] = old["intro"]
                    if "function" in old:
                        merged["function"] = old["function"]
                by_key[k] = merged
            else:
                order.append(k)
                by_key[k] = dict(r)
        return [by_key[k] for k in order]

    out = {}
    cfg_key = "location"
    out["constants"] = _merge(existing.get("constants"), incoming.get("constants"))
    out["variables"] = _merge(existing.get("variables"), incoming.get("variables"))
    out["enums"] = _merge(existing.get("enums"), incoming.get("enums"))
    out["structures"] = _merge(existing.get("structures"), incoming.get("structures"))
    out["config_files"] = _merge(existing.get("config_files"), incoming.get("config_files"), cfg_key)
    return out
