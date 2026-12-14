#!/usr/bin/env python3
"""test-platform skill 的薄封装：业务逻辑全在 app/core/，这里只做参数解析与输出。

子命令：
    check         校验一份 profile 文件，输出逐字段结论
    diff          合并预览 defaults → board → project，列出每个叶子键的来源层
    probe         连板逐位探测 mask，回填 ★ 字段（需要能 SSH 到板子）
    gen-criteria  从用例库统计判据类型，生成 criterion_mapping 草稿

都可加 ``--json`` 输出原始结构，供其它脚本消费。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

# 让脚本能在任意工作目录下跑：backend/ 加入 sys.path
_BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

PENDING_MARK = "<★需实测>"


def _emit(payload: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return
    printer = _PRINTERS.get(payload.get("_cmd"))
    if printer:
        printer(payload)
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


# ---------- check ----------

def _print_check(payload: dict) -> None:
    v = payload["validation"]
    head = "OK" if v["ok"] else "FAILED"
    print(f"[{head}] {v['layer']}/{v['name']}  {payload['profile']}")
    if not v["issues"]:
        print("  无问题")
        return
    for issue in v["issues"]:
        mark = {"error": "✗", "warning": "!", "info": "·"}.get(issue["level"], "?")
        print(f"  {mark} {issue['code']}: {issue['message']}")
        if issue.get("path"):
            print(f"      at {issue['path']}")


def cmd_check(args) -> dict:
    from app.core import profile_schema

    validation = profile_schema.validate_file(args.profile)
    pending = _pending_fields(validation.get("data") or {})
    return {"_cmd": "check", "profile": args.profile, "validation": validation,
            "pending_fields": pending}


def _pending_fields(node, prefix: str = "") -> list[str]:
    """递归找出仍是 ★ 占位的字段路径。"""
    out: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            out.extend(_pending_fields(value, f"{prefix}.{key}" if prefix else key))
    elif isinstance(node, list):
        for idx, value in enumerate(node):
            out.extend(_pending_fields(value, f"{prefix}[{idx}]"))
    elif node == PENDING_MARK:
        out.append(prefix)
    return out


# ---------- diff ----------

def _print_diff(payload: dict) -> None:
    print(f"层：{' → '.join(payload['layers']) or '（无）'}")
    for path, origin in payload["origins"].items():
        print(f"  {path}  ⟵  {origin}")
    for skip in payload["skipped"]:
        print(f"  ! 跳过 {skip['path']}: {skip['reason']}")


def cmd_diff(args) -> dict:
    from app.core import profile_schema

    resolved = profile_schema.resolve_preview(args.profile, args.board or "")
    return {"_cmd": "diff", **resolved}


# ---------- probe ----------

def _print_probe(payload: dict) -> None:
    usable = payload.get("usable_mask_positions") or []
    print(f"可用位：{', '.join(str(p) for p in usable) if usable else '无'}")
    for pos, result in (payload.get("mask_positions") or {}).items():
        status = result.get("status")
        note = result.get("note") or ""
        print(f"  第 {pos} 位  {status}  {note}")
    draft = payload.get("draft")
    if draft:
        print(f"草稿：{draft.get('path')}")


def cmd_probe(args) -> dict:
    from app.core import profile_gen, probe_board

    if args.skeleton:
        from app.core.test_profile import _read_yaml  # noqa: SLF001 — 同包内复用
        skeleton = _read_yaml(args.skeleton) or {}
    else:
        skeleton = profile_gen.generate_board_skeleton({}, name=args.name or "draft",
                                                       host=args.host or "")
    runner = probe_board.make_ssh_runner(
        {"host": args.host, "password": args.password or ""},
        workdir=args.workdir, timeout=args.timeout,
    )
    report = probe_board.build_probe_report(skeleton, args.stream_cmd, runner)
    if args.save:
        report["draft"] = profile_gen.save_draft(report, layer="boards",
                                                 name=args.name or "probe")
    else:
        report["draft"] = None
    return {"_cmd": "probe", **report}


# ---------- gen-criteria ----------

def _print_gen_criteria(payload: dict) -> None:
    draft = payload["draft"]
    print(f"判据类型 {len(draft.get('criterion_mapping') or {})} 种")
    for crit, spec in (draft.get("criterion_mapping") or {}).items():
        print(f"  {crit}: {json.dumps(spec, ensure_ascii=False)}")
    for warn in payload.get("warnings") or []:
        print(f"  ! {warn}")
    if payload.get("draft_ref"):
        print(f"草稿：{payload['draft_ref'].get('path')}")


def cmd_gen_criteria(args) -> dict:
    from app.core import profile_gen

    draft = profile_gen.generate_criterion_draft(files=args.cases)
    draft_ref = None
    if args.save:
        draft_ref = profile_gen.save_draft(draft, layer="projects",
                                           name=args.name or "criteria")
    return {"_cmd": "gen-criteria", "draft": draft,
            "warnings": draft.get("warnings") or [], "draft_ref": draft_ref}


_PRINTERS = {
    "check": _print_check,
    "diff": _print_diff,
    "probe": _print_probe,
    "gen-criteria": _print_gen_criteria,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="test_platform_cli", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("check", help="校验一份 profile")
    p.add_argument("--profile", required=True, help="如 projects/chery.yaml")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("diff", help="合并预览并列出每个键的来源层")
    p.add_argument("--profile", required=True)
    p.add_argument("--board", default="")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_diff)

    p = sub.add_parser("probe", help="连板逐位探测 mask（需要板子在线）")
    p.add_argument("--stream-cmd", required=True, help="含 -m mask 组的起流命令")
    p.add_argument("--skeleton", default="", help="已有骨架 yaml；不给则新建")
    p.add_argument("--name", default="")
    p.add_argument("--host", default="")
    p.add_argument("--password", default="")
    p.add_argument("--workdir", default="~/cbn")
    p.add_argument("--timeout", type=int, default=60)
    p.add_argument("--save", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_probe)

    p = sub.add_parser("gen-criteria", help="从用例库统计判据类型")
    p.add_argument("--cases", nargs="*", default=[], help="用例 xlsx/json 路径")
    p.add_argument("--name", default="")
    p.add_argument("--save", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_gen_criteria)

    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        payload = args.func(args)
    except (FileNotFoundError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    _emit(payload, args.json)
    if args.command == "check" and not payload["validation"]["ok"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
