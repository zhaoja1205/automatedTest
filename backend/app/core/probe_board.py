"""上板探测回填（Phase 3.3）。

**这不是生成，是采集。** 板卡上哪些 mask 位真能起流、每位失败的具体 status
码，只有跑一次才知道。本模块连板执行起流命令，从真实输出里抓组件型号与
起流结果，回填到骨架的 ``★`` 字段，并记录探测时间与原始命令。

连接与命令执行通过 ``runner`` 注入，解析逻辑保持纯函数：给定日志 -> 结果。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Callable, Optional

from app.core.profile_gen import PENDING_MARK, generate_board_skeleton

# mask 位序号（1-based）与 nvsipl 的组对应：第 N 位 → 第 N 组
_MASK_GROUP_RE = re.compile(
    r'-m\s+"?([0-9a-fA-Fx\s]+)"?', re.IGNORECASE)
_STATUS_RE = re.compile(r'status\s*[:=]\s*(\d+)', re.IGNORECASE)
_FAIL_HINTS = (
    r'failed', r'error', r'status\s*[:=]\s*[1-9]', r'cannot', r'timeout',
)
_SUCCESS_HINTS = (
    r'streaming', r'frames?\s*(?:ok|good)', r'started', r'running',
    r'got\s*\d+\s*frames', r'fps',
)
# MAX96712: Revision 5 detected / IMX728 detected
_DETECTED_RE = re.compile(
    r'\b(MAX\d{4,5}|MPQ\d{4,5}|IMX\d{3,4}|ISX\d{3,4}|OX0\d[A-Z0-9]*|OV\d{4})\b'
    r'[^\n]{0,40}?(?:detected|found|revision)',
    re.IGNORECASE,
)


def parse_mask_command(command: str) -> list[str]:
    """从 ``-m "0x0001 0 0x0010 0"`` 里取出各组的非零值。"""
    match = _MASK_GROUP_RE.search(command or "")
    if not match:
        return []
    parts = match.group(1).split()
    return [p for p in parts if p.lower() not in ("0", "0x0", "0x0000")]


def _rebuild_command(stream_cmd: str, positions: list[int], position: int) -> str:
    """把起流命令的 -m 改成只点亮指定组。"""
    groups = ["0", "0", "0", "0"]
    if 1 <= position <= 4:
        groups[position - 1] = "0x0001"
    new_mask = " ".join(groups)
    replacement = f'-m "{new_mask}"'
    # 用 lambda 避免替换串里的字符被当成分组引用解析
    return _MASK_GROUP_RE.sub(lambda _m: replacement, stream_cmd or "", count=1)


def classify_stream_result(output: str) -> tuple[str, str]:
    """判断一次起流的结果：``usable`` / ``failed``，以及说明。"""
    text = output or ""
    lowered = text.lower()
    for pattern in _FAIL_HINTS:
        match = re.search(pattern, lowered)
        if match:
            status = _STATUS_RE.search(text)
            note = f"match={match.group(0)}"
            if status:
                note += f". status: {status.group(1)}"
            return "failed", note
    if any(re.search(p, lowered) for p in _SUCCESS_HINTS):
        return "usable", "输出出现起流成功标志"
    return "unknown", "输出里既没有成功标志也没有失败标志"


def extract_detected_components(output: str) -> list[str]:
    """从日志里抓被识别到的芯片型号（去重保序）。"""
    seen: list[str] = []
    for name in _DETECTED_RE.findall(output or ""):
        upper = name.upper()
        if upper not in seen:
            seen.append(upper)
    return seen


def probe_positions(
    stream_cmd: str,
    runner: Callable[[str], str],
    positions: Optional[list[int]] = None,
) -> dict:
    """逐位探测 mask 可用性。

    ``runner`` 接收一条完整的起流命令，返回板端输出文本。默认探测
    ``positions`` 指定的位，未指定时探测命令里已经点亮的组；命令里也没有
    时就按 1~4 全跑。
    """
    candidates = positions or [
        idx + 1 for idx, val in enumerate(
            (parse_mask_command(stream_cmd) + ["0", "0", "0", "0"])[:4])
    ]
    # parse_mask_command 只返回非零组，位置信息会丢；这里按组序号重建
    if positions is None:
        match = _MASK_GROUP_RE.search(stream_cmd or "")
        groups = match.group(1).split() if match else []
        candidates = [i + 1 for i, v in enumerate(groups[:4])
                      if v.lower() not in ("0", "0x0", "0x0000")] or [1, 2, 3, 4]

    results: dict[int, dict] = {}
    for position in candidates:
        cmd = _rebuild_command(stream_cmd, candidates, position)
        try:
            output = runner(cmd)
        except Exception as exc:  # 单次探测失败不影响其它位
            results[position] = {
                "status": "error", "note": f"探测命令执行失败：{exc}",
                "command": cmd, "output": "",
            }
            continue
        status, note = classify_stream_result(output)
        results[position] = {
            "status": status, "note": note, "command": cmd,
            "output": output or "",
        }
    return results


def make_ssh_runner(ssh_config, workdir: str = "~/cbn", timeout: int = 60):
    """把 SSHManager 包成 ``runner(cmd) -> output`` 的探测函数。

    连不上直接抛错，由 :func:`probe_positions` 记成 ``error``；
    板端命令超时同样以异常形式返回，不会卡住整个探测。
    """
    from app.core.ssh_manager import SSHManager

    manager = SSHManager(ssh_config)
    if not manager.connect():
        manager.disconnect()
        raise RuntimeError(f"SSH 连接失败：{manager.last_error or '未知原因'}")

    def runner(command: str) -> str:
        code, stdout, stderr = manager.execute(
            f"cd {workdir} && {command}", timeout=timeout)
        return f"{stdout or ''}\n{stderr or ''}"

    runner.manager = manager  # type: ignore[attr-defined]
    return runner


def build_probe_report(
    skeleton: dict,
    stream_cmd: str,
    runner: Callable[[str], str],
    positions: Optional[list[int]] = None,
) -> dict:
    """探测并把结果回填到骨架，返回带 ``probe`` 段的骨架副本。

    回填规则：
    - 只有 ``usable`` 的位进入 ``usable_mask_positions``；
    - 每位都写进 ``mask_positions``，失败位保留 ``status: unavailable`` + 原因；
    - 日志里识别到的芯片型号补全 components 里为空的型号。
    """
    import copy

    data = copy.deepcopy(skeleton or {})
    results = probe_positions(stream_cmd, runner, positions)

    usable = sorted(p for p, r in results.items() if r["status"] == "usable")
    stamp = datetime.now().isoformat(timespec="seconds")
    mask_positions: dict = {}
    for position, res in sorted(results.items()):
        entry: dict = {
            "status": "usable" if res["status"] == "usable" else "unavailable",
            "note": res["note"],
            "probed_at": stamp,
        }
        if res["status"] != "usable":
            entry["command"] = res["command"]
        mask_positions[position] = entry

    output_all = "\n".join(r.get("output", "") for r in results.values())
    detected = extract_detected_components(output_all)
    components = data.setdefault("components", {})
    pending = list(data.get("pending_fields") or [])
    for key, prefixes in (
        ("deserializer", ("MAX", "MPQ", "TPS")),
        ("serializer", ("MAX", "MPQ", "TPS")),
    ):
        if components.get(key):
            continue
        hit = next((d for d in detected if d.startswith(prefixes)), "")
        if hit:
            components[key] = hit
            if f"components.{key}" in pending:
                pending.remove(f"components.{key}")
    sensors = [d for d in detected if d[:3] in ("IMX", "ISX", "OX0", "OV0")]
    if sensors and not components.get("sensors_available"):
        components["sensors_available"] = sensors
        if "components.sensors_available" in pending:
            pending.remove("components.sensors_available")

    for key in ("usable_mask_positions", "mask_positions"):
        if key in pending:
            pending.remove(key)
    data["usable_mask_positions"] = usable
    data["mask_positions"] = mask_positions
    data["pending_fields"] = pending

    data["probe"] = {
        "probed_at": stamp,
        "stream_cmd": stream_cmd,
        "skeleton": True,
        "usable": usable,
        "unavailable": sorted(p for p, r in results.items()
                              if r["status"] != "usable"),
        "detected": detected,
    }
    return data
