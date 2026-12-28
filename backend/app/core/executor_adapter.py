"""执行器适配器（异步版）。

将原 PyQt 执行逻辑适配为异步，支持 WebSocket 实时推送。
- 命令解析：CommandParser 把测试步骤拆成可执行命令序列，不再整段当一条命令
- 结果判定：仅使用 AI；规则引擎（ExpectedResultParser.match 等）已弃用
- 预期解析：ExpectedResultParser.parse 仅用于文件检查/故障测试等执行前信息
- NA 识别：命中待写入/TBD 等关键字自动标记 NA 并跳过执行
- 工作目录：追踪 cd / 进入调试目录，命令以 ``cd <dir> && <cmd>`` 形式下发
- 非阻塞：SSH 同步调用通过 run_in_executor 移出事件循环，避免长时间执行卡死后端
"""
import asyncio
import json
import os
import re
import shlex
import time
from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional, Tuple
from app.core.test_case import TestCase, TestResult
from app.core.command_parser import CommandParser
from app.core.expected_parser import ExpectedResultParser
from app.core.remarks import build_remark_from_case
from app.core.terminal_log import strip_ansi_sequences


def _nvsipl_has_real_error(output: str, is_fault_test: bool = False) -> bool:
    """判断 nvsipl 输出是否包含真正的错误。

    排除正常统计行中的 "failed" 关键字，如：
      "Frames failed to authenticate: 0"
    这类行在 nvsipl_camera 正常运行时固定出现，不是错误。

    故障测试(is_fault_test=True)时：输出中的 ERROR 是预期行为，
    仅检测 nvsipl 启动失败相关的硬错误（如 "Cannot bind", "Init failed"）。
    """
    # 命令根本没跑起来的硬错误：路径写错、文件不存在、没有执行权限、命令拼错。
    # 这类输出里既没有 ERROR 也没有 failed，若不识别就会被当成「启动成功」，
    # 后续交互步骤只能逐个等满固定超时（gc 20 秒 + q 20 秒 …）。
    hard_error_patterns = [
        r'cannot execute',
        r'No such file or directory',
        r'command not found',
        r'not found',
        r'Permission denied',
        r'Cannot bind',
        r'Init.*failed',
    ]

    if is_fault_test:
        # 故障测试中 ERROR 是正常的，只检测 nvsipl 自身启动失败
        for pat in hard_error_patterns:
            if re.search(pat, output, re.IGNORECASE):
                return True
        return False

    for pat in hard_error_patterns:
        if re.search(pat, output, re.IGNORECASE):
            return True

    if "ERROR" in output:
        return True
    for line in output.split('\n'):
        low = line.lower()
        if "failed" not in low:
            continue
        # 排除 nvsipl 正常统计行（"failed to authenticate: 0" 等）
        if re.search(r'failed\s+to\s+authenticate\s*:\s*0', low):
            continue
        # 排除 "Frames failed to authenticate: 0" 格式的统计行
        if re.search(r'frames\s+failed\s+to\s+authenticate\s*:\s*0', low):
            continue
        # 其他含 failed 的行视为真正错误
        return True
    return False


def _has_real_fps(output: str) -> bool:
    """判断输出中是否包含真实的帧率数值（区分菜单提示行）。

    真实帧率行格式：
        Sensor0_Out0\tFrame rate (fps):\t\t29.999
    菜单提示行格式（不是真实帧率）：
        Frame rate (fps):\t\tEnter 'q' to quit the application
    PTY 缓冲区拼接的混合行（也不是真实帧率）：
        Sensor3_Out0\tFrame rate (fps):\t\tEnter 'el' followed by sensor ID
    """
    return bool(re.search(
        r'Frame rate[^:]*:\s*[\d.]+',
        output
    ))


# stop_pattern：只匹配 "Frame rate" 后面紧跟数字的真实帧率行，
# 不会被菜单提示行（Frame rate 后跟 Enter/文字）误触发。
_REAL_FPS_PATTERN = r"Frame rate[^:]*:\s*[\d.]+"

# 图片/视频产物后缀：执行前清空目录与执行后文件检查共用
_IMAGE_OUTPUT_GLOBS = (
    "*.raw", "*.yuv", "*.png", "*.jpg", "*.jpeg", "*.bmp", "*.h264", "*.hevc",
)

# 用例预期结果中的分辨率标注，例如「yuv图（1920x1536）可正常查看」
# 括号内允许追加像素格式等说明，例如「yuv图（1920x1080, uyvy）」
_RESOLUTION_PATTERN = re.compile(
    r'[（(]\s*(\d{3,5})\s*[xX×]\s*(\d{3,5})\s*[^)）]*[)）]'
)

# 预期结果里可选的像素格式标注 -> yuv2img 支持的格式名
_PIXFMT_ALIASES = {
    "nv12": "nv12",
    "i420": "i420", "yuv420p": "i420", "yv12": "i420",
    "yuyv": "yuyv", "yuy2": "yuyv", "yuyv422": "yuyv",
    "uyvy": "uyvy", "uyvy422": "uyvy", "y422": "uyvy", "uynv": "uyvy",
}
_PIXFMT_PATTERN = re.compile(
    r'(?<![0-9A-Za-z])('
    + '|'.join(sorted(_PIXFMT_ALIASES, key=len, reverse=True))
    + r')(?![0-9A-Za-z])',
    re.IGNORECASE,
)

# 一条 YUV 标注：cam<序号>：（宽x高[, 像素格式]）
#   不带序号：yuv图（1920x1536）             —— 作用于该用例所有 .yuv
#   带序号：  cam0：（1920x1080, uyvy）      —— 只作用于文件名含 cam_0 的 .yuv
#            cam1：（1920x1536, nv12）
# 序号即文件名 ``<前缀>_cam_<序号>_out_<n>.yuv`` 里的 cam 序号，从 0 开始。
# 同时兼容旧的 ``yuv图0（...）`` 写法；冒号可省略。
_YUV_ANNOTATION_PATTERN = re.compile(
    r'(?<![0-9A-Za-z])(?:'
    r'(?:yuv\s*图|yuv)\s*(?:cam_)?\s*(?P<yuv_idx>\d{0,2})'
    r'|(?:camera|cam)(?:_)?\s*(?P<cam_idx>\d{1,2})'
    r')\s*(?:[：:]\s*)?[（(]\s*'
    r'(?P<width>\d{3,5})\s*[xX×]\s*(?P<height>\d{3,5})\s*(?P<inner>[^)）]*)[)）]',
    re.IGNORECASE,
)

# 文件名里的相机序号：``default_cam_10_out_0.yuv`` → 10
_CAM_INDEX_PATTERN = re.compile(r'cam_(\d+)', re.IGNORECASE)

# nvsipl_camera 交互子命令 → (等待的输出特征, 超时秒数)
# 新增子命令只需在这里加一行，统一执行器不需要改动。
# 测试步骤里可用「等待输出：xxx，超时N秒」覆盖本表（超时可选），
# 覆盖项作用于该步骤的最后一个交互子命令。
_NVSIPL_INPUT_EXPECT = {
    "gc": (r"Frame rate[^:]*:\s*[\d.]+|(?-i:ERROR)", 20.0),
    "sr": (r"ROI values|enter two sets|Sucess|Success", 10.0),
    "hs": (r"histogramInfo|Histogram|histogram", 10.0),
    "al": (r"Vertical|horizontal|active_w|active_h|active|pixel|belongs to", 10.0),
    "ro": (r"[Rr]eadout.*\d|readout_time", 10.0),
    "cm": (r"module|available", 10.0),
    "ed": (r"eeprom|data", 10.0),
    "th": (r"[Tt]emp|histogram", 10.0),
    "df": (r"fault|detect|Fault|Detect|error|Error", 10.0),
    "ex": (r"Index|0x[0-9a-fA-F]{2}|Failed|ERROR", 10.0),
    "dl": (r"Link|link|LED", 10.0),
    "elr": (r"Link|link|LED", 10.0),
    "el": (r"Link|link|LED", 10.0),
    "les": (r"Link|link|LED", 10.0),
    "lds": (r"Link|link|LED", 10.0),
}


class ManualConfirmFailed(Exception):
    """人工确认未通过：携带已产生的输出，供调用方写日志后提前结束用例。"""

    def __init__(self, description: str, outputs: list):
        super().__init__(description)
        self.description = description
        self.outputs = list(outputs or [])


# 命令退出码标记：``cmd; echo "__RC7__=$?"`` 的实时清洗规则
_TERM_RC_LINE = re.compile(r"^__RC\d+__=-?\d+;?\s*$")
_TERM_RC_ECHO = re.compile(r'\s*;?\s*echo\s+"?__RC\d+__=\$?"?')

# 实时日志落盘/推送的缓冲参数
_TERM_FLUSH_INTERVAL = 0.15      # 秒：攒批推送间隔，避免逐字符刷屏
_TERM_PARTIAL_IDLE = 0.5         # 秒：无换行的输出静默多久后按整行冲刷
_TERM_LIVE_MAX_CHARS = 400_000   # 单个终端实时缓冲上限（超出只保留尾部）

# 用例执行日志超过上限时附加的截断标记（标记本身计入上限）
_LOG_TRUNCATED_NOTE = "----- [日志过长，前部已截断，仅保留最近输出] -----\n"
# 聚合日志中的终端分段标题，例如 “===== 终端A =====”
_TERMINAL_SECTION_HEADER_RE = re.compile(r"(?m)^=====\s*([^=\n]+?)\s*=====$")


class _TerminalStreamFilter:
    """把 PTY 原始流按行清洗为「板端日志」。

    - 去掉 ``__RCn__=0`` 退出码标记行；
    - 把 ``cmd; echo "__RCn__=$?"`` 回显还原成原命令；
    - 统一 ``\\r`` 换行，避免进度条/交互菜单粘连。
    """

    def __init__(self):
        self._buf = ""

    def feed(self, text: str) -> str:
        if not text:
            return ""
        self._buf += text.replace("\r\n", "\n").replace("\r", "\n")
        if "\n" not in self._buf:
            return ""
        lines = self._buf.split("\n")
        self._buf = lines.pop()
        return self._clean_lines(lines)

    def flush_partial(self) -> str:
        """把尚未以换行结束的残留内容也冲刷出去（结束或静默时使用）。"""
        if not self._buf:
            return ""
        line, self._buf = self._buf, ""
        return self._clean_lines([line])

    @property
    def has_partial(self) -> bool:
        return bool(self._buf)

    @staticmethod
    def _clean_lines(lines: list) -> str:
        cleaned = []
        for line in lines:
            line = strip_ansi_sequences(line)
            if _TERM_RC_LINE.match(line.strip()):
                continue
            match = _TERM_RC_ECHO.search(line)
            if match:
                line = line[:match.start()].rstrip()
            cleaned.append(line)
        if not cleaned:
            return ""
        return "\n".join(cleaned) + "\n"


@dataclass
class _StepWaitResult:
    """「等待N秒」的结果：是否被前台程序提前结束、退出码与回收到的输出。"""

    exited_early: bool = False
    skipped: bool = False
    exit_code: Optional[int] = None
    output: str = ""
    label: str = ""


@dataclass
class _YuvAnnotation:
    """预期结果中的一条 YUV 标注。index 为 None 时作用于所有 .yuv 文件。"""

    index: Optional[int]
    width: int
    height: int
    pixfmt: Optional[str] = None


def _parse_resolution_from_text(text: str) -> Optional[Tuple[int, int]]:
    """从预期结果文本中解析分辨率，如 ``（1920x1536）`` → (1920, 1536)。

    括号内可带其他说明，如 ``（1920x1080, uyvy）``。
    """
    match = _RESOLUTION_PATTERN.search(text or "")
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def _parse_pixfmt_from_text(text: str) -> Optional[str]:
    """从预期结果文本中解析像素格式，如 ``yuv图（1920x1080, uyvy）`` → ``uyvy``。

    未标注时返回 None，由 yuv2img 自动识别。
    """
    match = _PIXFMT_PATTERN.search(text or "")
    if not match:
        return None
    return _PIXFMT_ALIASES[match.group(1).lower()]


def _parse_pixfmt_in_text(text: str) -> Optional[str]:
    """解析一段括号内文本里的像素格式（只在该标注自己的括号里找）。"""
    match = _PIXFMT_PATTERN.search(text or "")
    if not match:
        return None
    return _PIXFMT_ALIASES[match.group(1).lower()]


def _parse_yuv_annotations(text: str) -> List[_YuvAnnotation]:
    """解析预期结果里的全部 YUV 标注（支持多条，按出现顺序、去重）。

    多条标注按序号匹配文件名里的 ``cam_<序号>``；不带序号的标注作为默认
    标注，作用于没有命中序号的 .yuv 文件。为避免中英文对照重复计数，
    有中文标注时只解析含中文的行（与 ExpectedResultParser 的过滤规则一致）。
    """
    if not text:
        return []

    def _parse_lines(lines: List[str]) -> List[_YuvAnnotation]:
        found: List[_YuvAnnotation] = []
        for line in lines:
            for match in _YUV_ANNOTATION_PATTERN.finditer(line):
                index_text = (match.group("cam_idx")
                              or match.group("yuv_idx"))
                annotation = _YuvAnnotation(
                    index=int(index_text) if index_text else None,
                    width=int(match.group("width")),
                    height=int(match.group("height")),
                    pixfmt=_parse_pixfmt_in_text(match.group("inner")),
                )
                if annotation not in found:
                    found.append(annotation)
        return found

    lines = text.splitlines() or [text]
    chinese_lines = [line for line in lines if re.search(r'[一-鿿]', line)]
    annotations = _parse_lines(chinese_lines)
    # 纯英文预期结果（没有中文行）时退化为解析全部行
    if not annotations:
        annotations = _parse_lines(lines)
    return annotations


def _parse_cam_index_from_filename(filename: str) -> Optional[int]:
    """从 .yuv 文件名解析相机序号：``default_cam_10_out_0.yuv`` → 10。"""
    match = _CAM_INDEX_PATTERN.search(filename or "")
    if not match:
        return None
    return int(match.group(1))


def _select_yuv_annotation(
        annotations: List[_YuvAnnotation],
        filename: str) -> Optional[_YuvAnnotation]:
    """按文件名里的 cam 序号选择标注，未命中时回退到不带序号的默认标注。"""
    if not annotations:
        return None
    cam_index = _parse_cam_index_from_filename(filename)
    if cam_index is not None:
        for annotation in annotations:
            if annotation.index == cam_index:
                return annotation
    for annotation in annotations:
        if annotation.index is None:
            return annotation
    return None


class ExecutorAdapter:
    def __init__(self, ssh_manager, ws_manager, workspace=None, log_dir="logs",
                 ai_service=None, ai_parsed_steps=None, profile="", board="",
                 image_base="", log_base=""):
        self.ssh = ssh_manager
        self.ws = ws_manager
        self.workspace = workspace
        self.log_dir = log_dir
        # 日志在后端服务器上的基目录（<日志根>/<前端IP>/<测试用例名称>），
        # 由路由层按请求上下文计算后传入；开启「日志归档」时完整日志与多终端
        # 日志写入该目录（与图片下载目录同一套逻辑），为空则不归档
        self.log_base = log_base or ""
        # 图片在后端服务器上的基目录（<根>/<前端IP>/<测试用例名称>），
        # 由路由层按请求上下文计算后传入；为空则跳过图片下载
        self.image_base = image_base or ""
        self._stop = False
        self.profile_path = profile
        self.profile = {}
        # 板卡 profile（项目 test.board 引用）；空 = 不做硬件匹配
        self.board_path = board
        self.board_profile = {}
        self._hardware_verdicts: dict = {}
        try:
            from app.core import test_profile
            if board:
                self.board_profile = test_profile.load_board(board)
            self.profile = test_profile.load_profile(profile)
            threshold = test_profile.keyword_threshold(self.profile)
        except Exception:
            # Profile 只是调参手段，加载失败不能影响执行
            threshold = 0.80
        self.parser = ExpectedResultParser(keyword_threshold=threshold)
        self._image_path_checked = False
        self._ai_service = ai_service  # AI 判定服务（可选）
        self._ai_parsed_steps = ai_parsed_steps or {}  # AI 预解析步骤缓存
        # 当前用例的执行进度上下文（用于推送细分阶段到前端进度条）
        self._progress_current = 0
        self._progress_total = 0
        self._progress_case_id = ""
        self._progress_case_key = ""
        # 当前进度文案与等待倒计时（等待步骤 / 等待输出时推送给前端进度条）
        self._progress_message = ""
        # 进度文案前缀（执行后复位阶段标注「执行后复位」，普通用例为空）
        self._progress_phase = ""
        self._progress_wait_total = 0.0
        self._progress_wait_remaining = 0.0
        self._progress_wait_deadline = 0.0
        # 当前用例使用的持久化终端池；强制停止时同步关闭所有 shell 通道
        self._terminal_pool = None

        # ---- 多终端实时板端日志 ----
        # 每个用例执行期间，按终端标签把 PTY 原始输出实时推送到前端并落盘，
        # 用例结束后可从磁盘重新打开查看（面板支持多终端并列 + 历史回看）。
        self._term_case: Optional[TestCase] = None
        self._term_base = ""              # 日志文件基名（不含扩展名）
        self._term_capturing = False
        self._term_order: list = []       # 终端标签顺序（用于并列展示）
        self._term_filters: dict = {}     # 标签 -> 行清洗器
        self._term_files: dict = {}       # 标签 -> 已打开的文件句柄
        self._term_paths: dict = {}       # 标签 -> 落盘文件路径
        self._term_pending: dict = {}     # 标签 -> 待推送/落盘的原始输出
        self._term_live: dict = {}        # 标签 -> 最近输出（供中途打开页面初始化）
        self._term_last_raw: dict = {}    # 标签 -> 最近收到数据的时间
        self._term_flush_task: Optional[asyncio.Task] = None
        self._term_current_info: dict = {}
        # 本次执行中每条用例的归档文件基名（id(case) → 基名），
        # 同一用例多次写日志时复用，避免归档目录里堆多份副本
        self._archive_stems: dict = {}
        # 每条用例本次执行累计的完整日志（id(case) → 文本），
        # 追加写入时不被内部日志上限截断，归档内容保持完整
        self._archive_buffers: dict = {}
        # 已开启执行复位但未配置复位步骤时，只提示一次
        self._reset_empty_warned = False
        # 最近执行的用例：未显式传参时供等待日志等使用（执行后复位不会覆盖它）
        self._current_case: Optional[TestCase] = None

    async def _send_progress(self, message: str,
                             wait_remaining: Optional[float] = None,
                             wait_total: Optional[float] = None):
        """推送当前用例的细分执行阶段（沿用用例级 current/total）。

        ``wait_remaining`` / ``wait_total`` 非空时表示正在等待，前端进度条
        显示剩余等待时间；不传时清空倒计时。
        """
        self._progress_message = message
        if self._progress_phase and message:
            message = f"{self._progress_phase}{message}"
        if wait_remaining is None:
            self._progress_wait_remaining = 0.0
            self._progress_wait_total = 0.0
            wait_remaining = 0.0
            wait_total = 0.0
        else:
            self._progress_wait_remaining = max(0.0, float(wait_remaining))
            self._progress_wait_total = max(0.0, float(wait_total or 0.0))
        if not self._progress_total:
            return
        await self.ws.send_progress(
            self._progress_current, self._progress_total,
            self._progress_case_id, self._progress_case_key, message,
            wait_total=self._progress_wait_total,
            wait_remaining=self._progress_wait_remaining,
        )

    async def _begin_wait_progress(self, seconds: float, message: str = ""):
        """推送一次等待开始进度：后端只给总时长与剩余秒数，前端本地倒计时。

        不按秒重复推送 WebSocket 消息，避免长时间等待产生大量消息；
        等待结束由调用方调用 :meth:`_clear_wait_progress` 清空倒计时。
        """
        if seconds <= 0:
            return
        msg = message or self._progress_message or "正在等待"
        self._progress_wait_deadline = time.monotonic() + seconds
        self._progress_wait_total = float(seconds)
        await self._send_progress(
            msg, wait_remaining=seconds, wait_total=seconds)

    async def _clear_wait_progress(self, message: str = ""):
        """等待结束后清空倒计时字段，并推送一次不带倒计时的进度。"""
        self._progress_wait_deadline = 0.0
        self._progress_wait_total = 0.0
        self._progress_wait_remaining = 0.0
        text = message or self._progress_message
        if text:
            self._progress_message = text
        if self._progress_total and text:
            await self._send_progress(text)

    async def _with_wait_countdown(self, awaitable, seconds: float,
                                   message: str = ""):
        """等待协程完成期间推送一次等待开始进度；结果返回后清空倒计时。"""
        await self._begin_wait_progress(seconds, message)
        try:
            return await awaitable
        finally:
            await self._clear_wait_progress(message)

    # ------------------------------------------------------------------
    # 多终端实时板端日志：采集 / 落盘 / 实时推送
    # ------------------------------------------------------------------
    def _terminal_log_path(self, label: str) -> str:
        """每个终端一个独立日志文件：``<用例日志基名>.<终端名>.term.log``。"""
        base = self._term_base or os.path.join(self.log_dir, "terminal")
        safe_label = re.sub(
            r'[^0-9A-Za-z_.()\-一-鿿]+', "_", label or "terminal"
        ).strip("_") or "terminal"
        return f"{base}.{safe_label}.term.log"

    async def _begin_terminal_capture(self, case: TestCase, log_file: str,
                                      terminals: list):
        """开始一个用例的多终端日志采集。"""
        if self._term_capturing:
            await self._end_terminal_capture()

        base = (
            os.path.splitext(log_file)[0] if log_file
            else os.path.splitext(self._new_case_log_path(case))[0]
        )
        terminals = [t for t in (terminals or []) if t] or ["终端A"]

        self._term_case = case
        self._term_base = base
        self._term_capturing = True
        self._term_order = list(terminals)
        self._term_filters = {}
        self._term_files = {}
        self._term_paths = {}
        self._term_pending = {}
        self._term_live = {label: "" for label in self._term_order}
        self._term_last_raw = {}
        self._term_flush_task = None
        self._term_current_info = {
            "case_id": case.case_id,
            "case_key": case.case_key or f"{case.source_sheet}:{case.row_number}:{case.case_id}",
            "description": case.description,
            "test_type": case.test_type,
            "priority": case.priority,
            "prerequisites": case.prerequisites,
            "test_steps": case.test_steps,
            "expected_result": case.expected_result,
            "source_sheet": case.source_sheet,
            "terminals": list(self._term_order),
            "log_file": log_file,
            "started_at": datetime.now().isoformat(),
        }
        os.makedirs(self.log_dir, exist_ok=True)

    async def _end_terminal_capture(self):
        """收尾：冲刷缓冲、关闭文件并写出终端清单（供后续回看）。"""
        if not self._term_capturing and not self._term_files:
            return
        self._term_capturing = False
        task = self._term_flush_task
        self._term_flush_task = None
        if task is not None and not task.done():
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
        await self._flush_terminal_outputs(final=True)
        for fh in self._term_files.values():
            try:
                fh.close()
            except Exception:
                pass
        self._term_files = {}

        # 写入终端清单，接口据此按终端顺序读取日志（不依赖文件名解析）
        if self._term_paths and self._term_base:
            manifest = {
                "case_id": self._term_current_info.get("case_id", ""),
                "case_key": self._term_current_info.get("case_key", ""),
                "terminals": [
                    {"label": label, "file": self._term_paths[label]}
                    for label in self._term_order if label in self._term_paths
                ],
            }
            try:
                with open(f"{self._term_base}.terminals.json", "w",
                          encoding="utf-8") as f:
                    json.dump(manifest, f, ensure_ascii=False, indent=2)
            except Exception:
                pass

    async def _on_terminal_output(self, label: str, text: str):
        """PTY 读泵回调：缓冲原始输出，攒批后清洗、落盘并推送前端。"""
        if not text or not self._term_capturing:
            return
        if label not in self._term_order:
            self._term_order.append(label)
            self._term_live.setdefault(label, "")
        self._term_pending[label] = self._term_pending.get(label, "") + text
        self._term_last_raw[label] = time.monotonic()

        # 只调度攒批任务，不在读泵回调里等待 WebSocket 发送，
        # 避免慢连接反向阻塞 PTY 收取。积压过大时循环会持续冲刷。
        task = self._term_flush_task
        if task is None or task.done():
            self._term_flush_task = asyncio.create_task(
                self._terminal_flush_loop())

    async def _terminal_flush_loop(self):
        """定时把缓冲输出推送到前端与磁盘。"""
        try:
            while True:
                await asyncio.sleep(_TERM_FLUSH_INTERVAL)
                await self._flush_terminal_outputs()
                if not self._term_capturing:
                    return
                if not self._term_pending and not self._has_idle_partials():
                    return
        except asyncio.CancelledError:
            raise
        except Exception:
            pass

    def _has_idle_partials(self) -> bool:
        now = time.monotonic()
        for label, stream_filter in self._term_filters.items():
            if stream_filter.has_partial:
                last = self._term_last_raw.get(label, now)
                if now - last >= _TERM_PARTIAL_IDLE:
                    return True
        return False

    async def _flush_terminal_outputs(self, final: bool = False):
        """把待发送的输出按行清洗后写入实时面板、落盘并推送 WebSocket。"""
        pending = self._term_pending
        if pending:
            self._term_pending = {}
            for label, raw in pending.items():
                stream_filter = self._term_filters.setdefault(
                    label, _TerminalStreamFilter())
                cleaned = stream_filter.feed(raw)
                if cleaned:
                    await self._emit_terminal_text(label, cleaned)

        now = time.monotonic()
        for label, stream_filter in list(self._term_filters.items()):
            if not stream_filter.has_partial:
                continue
            if final or now - self._term_last_raw.get(label, now) >= _TERM_PARTIAL_IDLE:
                cleaned = stream_filter.flush_partial()
                if cleaned:
                    await self._emit_terminal_text(label, cleaned)

    async def _emit_terminal_text(self, label: str, text: str):
        """记录单个终端的一段输出：实时缓冲 + 文件 + WebSocket。"""
        if not text:
            return
        live = self._term_live.get(label, "") + text
        if len(live) > _TERM_LIVE_MAX_CHARS:
            live = live[-_TERM_LIVE_MAX_CHARS:]
        self._term_live[label] = live

        fh = self._term_files.get(label)
        if fh is None:
            path = self._terminal_log_path(label)
            try:
                os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
                fh = open(path, "a", encoding="utf-8")
                fh.write(f"===== {label} =====\n")
                self._term_files[label] = fh
                self._term_paths[label] = path
            except Exception:
                fh = None
        if fh is not None:
            try:
                fh.write(text)
                fh.flush()
            except Exception:
                pass

        case = self._term_case
        if case is not None:
            try:
                await self.ws.send_terminal_log(
                    case.case_id, case.case_key, label, text)
            except Exception:
                pass

    def live_terminal_snapshot(self) -> dict:
        """返回当前用例的多终端实时日志快照（供中途打开页面/断线重连初始化）。"""
        info = dict(self._term_current_info)
        case = self._term_case
        return {
            "running": bool(self._term_capturing),
            "case_id": case.case_id if case else info.get("case_id", ""),
            "case_key": case.case_key if case else info.get("case_key", ""),
            "case": info,
            "log_file": info.get("log_file", ""),
            "progress": {
                "current": self._progress_current,
                "total": self._progress_total,
                "case_id": self._progress_case_id,
                "case_key": self._progress_case_key,
                "message": self._progress_message,
                "wait_total": self._progress_wait_total,
                "wait_remaining": (
                    max(0.0, self._progress_wait_deadline - time.monotonic())
                    if self._progress_wait_deadline
                    else self._progress_wait_remaining
                ),
            },
            "terminals": [
                {"label": label, "text": self._term_live.get(label, "")}
                for label in self._term_order
            ],
        }

    @staticmethod
    def _format_wait(seconds: float) -> str:
        """把等待秒数格式化成便于阅读的文案（小时 / 分钟 / 秒可组合）。"""
        if seconds < 60:
            return f"{seconds:g} 秒"
        total = seconds
        hours = int(total // 3600)
        rest = total - hours * 3600
        minutes = int(rest // 60)
        secs = rest - minutes * 60
        parts = []
        if hours:
            parts.append(f"{hours} 小时")
        if minutes:
            parts.append(f"{minutes} 分钟")
        if secs:
            parts.append(f"{secs:g} 秒")
        return " ".join(parts)

    async def _wait_step_delay(self, case: TestCase, step, prefix: str = "",
                               shell=None, shells=None,
                               skip_if_ended: bool = False) -> "_StepWaitResult":
        """执行步骤命令后按「等待N秒」的时长等待（可提前中断）。

        中断条件（任一满足即结束等待）：
        - 用户点停止（``self._stop``）；
        - 被监听的终端上前台程序已经结束（板端故障退出、程序自行跑完）：
          再等下去没有意义，直接进入下一步骤。

        传入 ``shell``（单终端）或 ``shells``（多终端）时，等待期间每 0.5 秒
        检查一次这些终端的前台程序是否还在运行；程序结束时回收其退出码与
        剩余输出，并把该终端标记为不可再交互，后续交互输入步骤会直接跳过。
        ``skip_if_ended`` 表示本步骤启动的前台程序在等待前就已结束
        （启动失败 / 启动窗口内退出），此时直接跳过等待。

        返回 :class:`_StepWaitResult`，调用方负责把 ``output`` 记入执行日志。
        """
        seconds = float(getattr(step, "wait_seconds", 0.0) or 0.0)
        if seconds <= 0 or self._stop:
            return _StepWaitResult()

        watched = [s for s in (shells or []) if s is not None]
        if shell is not None and shell not in watched:
            watched.append(shell)

        # 执行后复位等内部步骤：日志前缀与当前用例的进度上下文保持一致
        case_id = self._current_case.case_id if self._current_case is not None else case.case_id
        log_prefix = self._progress_phase or ""

        # 本步骤启动的前台程序在等待开始前就已结束：等待不再有意义，
        # 直接跳过并提示，避免空等满配置时长。
        if skip_if_ended:
            await self.ws.send_log(
                f"[{case_id}] {log_prefix}{prefix}前台程序已结束，跳过步骤等待"
                f"（{self._format_wait(seconds)}）", "warning")
            return _StepWaitResult(skipped=True,
                                   label=getattr(shell, "label", "") or "")

        await self.ws.send_log(
            f"[{case_id}] {log_prefix}{prefix}等待 {self._format_wait(seconds)}"
            f"（步骤等待）...", "info")
        await self._begin_wait_progress(seconds)
        deadline = self._progress_wait_deadline
        result = _StepWaitResult()
        while not self._stop:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            exited = next(
                (s for s in watched if s.foreground_exited()), None)
            if exited is not None:
                result = await self._reclaim_foreground_output(exited)
                break
            await asyncio.sleep(min(0.5, remaining))
        await self._clear_wait_progress()
        if self._stop:
            await self.ws.send_log(
                f"[{case_id}] {log_prefix}{prefix}步骤等待被用户停止", "warning")
        elif result.exited_early:
            code_text = (
                f"（exit_code={result.exit_code}）"
                if result.exit_code is not None else "")
            await self.ws.send_log(
                f"[{case_id}] {log_prefix}{prefix}[{result.label}] 前台程序已结束"
                f"{code_text}，提前结束步骤等待", "warning")
        return result

    async def _reclaim_foreground_output(self, shell) -> "_StepWaitResult":
        """回收已结束前台程序的退出码与剩余输出，并标记该终端不可再交互。"""
        label = getattr(shell, "label", "") or ""
        was_follow = bool(getattr(shell, "foreground_follow", False))
        exit_code: Optional[int] = None
        output = ""
        try:
            exited, exit_code, output = await shell.wait_foreground_exit(
                timeout=0.2)
            # 兜底对齐终端状态：正常路径由 wait_foreground_exit 自己标记，
            # 但缓冲区已有标记而 0.2 秒窗口没消费到时仍要保持一致，
            # 否则后续交互输入还会发给已经不存在的程序。
            if not exited or shell.pending_marker is not None:
                if exit_code in (None, -1):
                    exit_code = getattr(shell, "foreground_exit_code", None)
                shell.mark_foreground_exited(exit_code)
        except Exception:
            exit_code, output = getattr(shell, "foreground_exit_code", None), ""
            shell.mark_foreground_exited(exit_code)
        if was_follow:
            # 前台跟随命令已自行结束：终端恢复为普通 shell，后续命令可继续执行
            shell.foreground_follow = False
            shell.start_failed = False
        return _StepWaitResult(
            exited_early=True,
            exit_code=exit_code,
            output=output or "",
            label=label,
        )

    @staticmethod
    def _step_progress_message(prefix: str, index: int, total: int, command: str = "") -> str:
        """构造带步骤序号的阶段文案，命令过长时截断。"""
        cmd = " ".join((command or "").split())
        if len(cmd) > 60:
            cmd = cmd[:57] + "..."
        text = f"{prefix} ({index}/{total})"
        return f"{text}: {cmd}" if cmd else text

    def stop(self):
        self._stop = True
        # 立即终止正在执行的 SSH 子进程 / PTY 通道，避免等待命令自然结束
        if self.ssh and hasattr(self.ssh, 'abort'):
            self.ssh.abort()
        # 关闭持久化 shell 会话，让正在等待输出的 read_until 立刻退出
        pool = self._terminal_pool
        if pool is not None:
            try:
                pool.close_now()
            except Exception:
                pass
            self._terminal_pool = None

    async def execute_all(self, cases: list) -> list:
        results = []
        selected = [c for c in cases if c.selected]
        total = len(selected)

        # 可执行性预检：用例内容未完成（占位符 / 无命令 / 故障名缺失）→ Unresolved，
        # 不下发步骤；不可执行的用例也不再参与硬件匹配。
        await self._precheck_unresolved(selected)

        # 硬件匹配预检：mismatch 只警告，用例照跑（评审结论 #3）
        await self._precheck_hardware([c for c in selected if not c.unresolved_reason])

        for idx, case in enumerate(selected, 1):
            if self._stop:
                await self.ws.send_log("执行被用户停止", "warning")
                break

            self._progress_current = idx
            self._progress_total = total
            self._progress_phase = ""
            self._current_case = case
            self._progress_case_id = case.case_id
            self._progress_case_key = case.case_key
            await self._send_progress("正在开始执行用例")
            if case.unresolved_reason:
                result = await self._mark_unresolved(case)
            else:
                result = await self._execute_single(case)
            results.append(result)
            if case.log_archive_file:
                await self.ws.send_log(
                    f"[{case.case_id}] 完整日志{case.log_archive_file}", "info")
            # 用例已执行完，释放该用例的归档累计日志，避免长批次执行占用内存
            self._reset_archive_state(case)
            await self.ws.send_case_complete(
                case.case_id, result.status, result.match_reason,
                case.case_key, case.actual_result, result.log_file or case.log_file,
                build_remark_from_case(case),
                duration_seconds=result.duration,
            )
            # 执行后复位：每执行完一条用例，按工作区配置的复位步骤执行一次
            await self._run_reset_after_case(case)

        return results

    async def _mark_unresolved(self, case: TestCase) -> "TestResult":
        """用例内容未完成：标 Unresolved，不下发任何测试步骤。"""
        now = datetime.now()
        reason = case.unresolved_reason or "用例内容未完成"
        result = TestResult(case_id=case.case_id, start_time=now, end_time=now)
        result.status = "Unresolved"
        result.match_reason = reason
        result.unresolved_reason = reason

        case.status = "Unresolved"
        case.actual_result = reason
        note = f"[Unresolved] {reason}"
        case.judgment = note if not case.judgment else f"{case.judgment}\n{note}"
        case.remarks = note if not case.remarks else f"{case.remarks}\n{note}"
        self._write_case_log(
            case, result,
            f"[Unresolved] {reason}\n\n用例: {case.case_id}\n"
            f"描述: {case.description}\n判定: 用例内容未完成，未执行测试步骤\n",
        )
        await self.ws.send_log(
            f"[{case.case_id}] 标记为 Unresolved：{reason}", "warning")
        return result

    async def _precheck_unresolved(self, cases: list) -> None:
        """标记本身不可执行的用例（Unresolved）；不参与硬件匹配，不执行。"""
        from app.core.unresolved_check import check_unresolved

        blocked = 0
        for case in cases:
            try:
                unresolved, reason = check_unresolved(
                    {
                        "test_steps": case.test_steps,
                        "expected_result": case.expected_result,
                        "prerequisites": case.prerequisites,
                        "description": case.description,
                    }
                )
            except Exception as exc:  # 预检异常不能影响执行
                await self.ws.send_log(
                    f"[{case.case_id}] 可执行性预检异常，按可执行处理：{exc}", "warning")
                continue
            case.unresolved_reason = reason if unresolved else ""
            if unresolved:
                blocked += 1
                await self.ws.send_log(
                    f"[{case.case_id}] 用例未决，跳过执行：{reason}", "warning")
        if blocked:
            await self.ws.send_log(
                f"可执行性预检：{blocked}/{len(cases)} 条用例内容未完成，结果标为 Unresolved",
                "warning")

    async def _precheck_hardware(self, cases: list) -> None:
        """逐条做硬件匹配，结果写进用例/结果上下文；不阻断执行。"""
        board = getattr(self, "board_profile", None) or {}
        if not board:
            return
        from app.core import hardware_match

        mismatched = 0
        for case in cases:
            try:
                verdict = hardware_match.check_hardware_match(
                    {
                        "test_steps": case.test_steps,
                        "expected_result": case.expected_result,
                        "prerequisites": case.prerequisites,
                        "description": case.description,
                    },
                    board,
                )
            except Exception as exc:  # 校验器出错不能影响执行
                await self.ws.send_log(
                    f"[{case.case_id}] 硬件匹配校验异常，按未判定处理：{exc}", "warning")
                continue
            case.hardware_match = verdict["hardware_match"]
            case.hardware_reason = verdict["reason"]
            case.hardware_suggestions = list(verdict.get("suggestions") or [])
            self._hardware_verdicts[case.case_key or case.case_id] = verdict
            if verdict["hardware_match"] == "mismatch":
                mismatched += 1
                pretty = "；".join([verdict["reason"], *verdict.get("suggestions", [])])
                await self.ws.send_log(
                    f"[{case.case_id}] 硬件待确认：{pretty}（照常执行，结论将标为 HwMismatch）",
                    "warning")
        if mismatched:
            await self.ws.send_log(
                f"硬件匹配：{mismatched}/{len(cases)} 条用例与本板不匹配，"
                f"仍会执行，但结果状态标为 HwMismatch", "warning")
        else:
            await self.ws.send_log(
                f"硬件匹配：{len(cases)} 条用例均未发现硬件不匹配", "info")

    async def _run_reset_after_case(self, case: TestCase) -> None:
        """用例执行结束后的复位：开启复位功能时按工作区配置的复位步骤执行一次。

        复位步骤的解析与执行与用例「测试步骤」完全一致；失败 / 异常 / 停止
        只记录日志，不改变本条用例的执行结果，也不中断后续用例。
        """
        if self._stop:
            return
        if not getattr(self.workspace, "reset_enabled", False):
            return
        reset_steps = (getattr(self.workspace, "reset_steps", "") or "").strip()
        if not reset_steps:
            if not self._reset_empty_warned:
                self._reset_empty_warned = True
                await self.ws.send_log(
                    "已开启执行复位，但未配置复位步骤，已跳过复位", "warning")
            return

        await self.ws.send_log(f"[{case.case_id}] 执行后复位...", "info")
        self._progress_phase = "执行后复位 · "
        try:
            await self._execute_reset(case.case_id, reset_steps)
        except Exception as exc:
            await self.ws.send_log(
                f"[{case.case_id}] 执行后复位失败: {type(exc).__name__}: {exc}",
                "warning")
        finally:
            # 阶段前缀保持到收尾进度推送，最后再清除
            try:
                await self._clear_wait_progress(
                    "复位完成" if self._progress_total else "")
            finally:
                self._progress_phase = ""

    async def _execute_reset(self, trigger_case_id: str, reset_steps: str) -> None:
        """按复位步骤文本执行一次复位（不判定结果、不写用例日志 / 归档）。"""
        default_remote_path = getattr(self.workspace, "default_remote_path", "") or ""
        steps = CommandParser.parse(reset_steps, default_remote_path=default_remote_path)
        if not steps:
            await self.ws.send_log(
                f"[{trigger_case_id}] 复位步骤未解析出可执行命令", "warning")
            return
        await self.ws.send_log(
            f"[{trigger_case_id}] 执行复位步骤（共 {len(steps)} 步）", "info")
        reset_case = TestCase(
            case_id=f"{trigger_case_id} 执行后复位",
            case_key=f"reset:{trigger_case_id}",
            description="执行后复位",
            test_steps=reset_steps,
        )
        await self._execute_unified(
            reset_case, steps, default_remote_path, is_fault_test=True,
            log_prefix=f"[{trigger_case_id}] 执行后复位",
        )

    async def _execute_single(self, case: TestCase) -> TestResult:
        result = TestResult(case_id=case.case_id, start_time=datetime.now())
        self._current_case = case
        # 板上文带到结果里，导出时用于 BUG / 备注列
        verdict = self._hardware_verdicts.get(case.case_key or case.case_id) or {}
        result.hardware_match = case.hardware_match or (verdict.get("hardware_match") or "")
        result.hardware_reason = case.hardware_reason or (verdict.get("reason") or "")
        result.hardware_suggestions = list(case.hardware_suggestions or verdict.get("suggestions") or [])
        # 同一条用例重跑时重新开始归档：清掉上一轮的基名与累计日志，
        # 否则新一次执行的日志会覆盖到上一次的归档文件里。
        self._reset_archive_state(case)
        case.log_archive_file = ""

        # NA 自动识别
        is_na, na_reason = CommandParser.should_mark_na(
            case.test_steps, case.expected_result, case.prerequisites, case.description,
        )
        if is_na:
            result.status = "NA"
            result.match_reason = na_reason
            result.end_time = datetime.now()
            case.duration_seconds = result.duration
            case.status = "NA"
            case.actual_result = na_reason
            self._write_case_log(
                case, result,
                f"[NA] {na_reason}\n\n用例: {case.case_id}\n描述: {case.description}\n"
                f"判定: 命中 NA 关键字，未执行测试步骤\n",
            )
            await self.ws.send_log(f"[{case.case_id}] 标记为 NA：{na_reason}", "info")
            return result

        # 前置条件仅作为用例信息记录，不参与执行

        # 执行测试步骤
        await self._send_progress("正在解析测试步骤")
        await self.ws.send_log(f"[{case.case_id}] 执行测试步骤...", "info")
        log_file = self._new_case_log_path(case)
        os.makedirs(self.log_dir, exist_ok=True)

        # 回写 tester / version / date（Bug 9）
        self._fill_execution_meta(case)

        # 检查/创建板端 image 存储路径（只检查一次）
        if not self._image_path_checked:
            await self._ensure_image_storage_path(case.case_id)
            self._image_path_checked = True

        default_remote_path = getattr(self.workspace, "default_remote_path", "") or ""
        steps = CommandParser.parse(case.test_steps, default_remote_path=default_remote_path)

        # 解析出本用例涉及的终端标签，用于「多终端板端日志」面板并列展示
        terminal_labels: list = []
        for step in steps:
            label = getattr(step, "terminal", "") or "终端A"
            if label not in terminal_labels:
                terminal_labels.append(label)

        # 执行测试只使用规则解析结果，不在执行过程中调用步骤解析（AI 或规则补解析）。
        # AI 步骤解析仅用于命令预览与前端展示，由用户在表格中手动触发。

        # 注：不再把 nvsipl_camera 与后续交互输入合并成管道命令。
        # 统一执行器持有多终端持久会话，交互输入按步骤顺序直接发给对应终端，
        # 因此 _merge_nvsipl_interactive 已随旧的三模式分流一起移除。

        combined_outputs = []
        last_exit_code = 0
        last_cmd = ""

        # 早期判断是否为故障测试（预期结果中要求观察 _ERROR/_FAULT 等关键字）
        # 用于后续 _nvsipl_has_real_error 和结果判定时抑制 ERROR 误判
        criteria_early = self.parser.parse(case.expected_result or "")
        is_fault_test = criteria_early.is_fault_test
        if is_fault_test:
            await self.ws.send_log(
                f"[{case.case_id}] 检测到故障测试用例（输出中的 ERROR 为预期行为）", "info")

        # 执行前清空板端图片目录：保证执行后的文件检查只看到本次产物。
        # 仅清空 nvsipl 实际写入的目录（-f 指定目录；未带 -f 时才用当前目录），
        # 避免 -f 已指定出图目录时仍去清空 / 搜索工作目录。
        image_dirs = self._collect_image_dirs(
            steps, default_remote_path, include_work_dir=False)
        if (criteria_early.file_check
                and not self._image_storage_path()
                and not image_dirs):
            image_dirs = self._collect_image_dirs(
                steps, default_remote_path, include_work_dir=True)
        storage_path = self._image_storage_path()
        if storage_path:
            image_dirs.insert(0, storage_path)
        image_cleanup_note = await self._clear_board_images(case.case_id, image_dirs)

        try:
            work_dir = default_remote_path
            # 统一执行器：所有步骤都在「按终端标签复用的持久化 shell」中执行，
            # 不再区分顺序执行 / 持久 Shell / 并行 PTY 三种模式。
            # 返回 (时间序输出, 退出码, 最后命令, 按终端分组的日志)
            #
            # 执行期间同步采集「多终端实时板端日志」：PTY 原始输出实时推送前端，
            # 并按终端分别落盘，结束后可在板端日志页回看。
            await self._begin_terminal_capture(case, log_file, terminal_labels)
            await self.ws.send_case_start(self._term_current_info)
            try:
                (combined_outputs, last_exit_code, last_cmd, terminal_log,
                 exec_stats) = await self._execute_unified(
                    case, steps, default_remote_path, is_fault_test=is_fault_test)
            finally:
                await self._end_terminal_capture()

            combined = "\n".join(combined_outputs)

            # 文件检查的「命令/目录/结果」说明只用于日志与 AI 判定，
            # 不并入规则匹配输入，否则说明文本里的 ".raw" 会让关键字永远命中。
            # 日志保持精简：只记录查找命令与查找结果。
            file_check_notes: list = []
            # 文件检查是否真的执行过：没跑过就不能拿"0 个文件"去否决用例
            file_checked = False
            file_list: list = []

            # 文件类预期检查：执行后在板端查找本次生成的产物
            criteria = criteria_early  # 复用早期解析结果，避免重复 parse
            if criteria.file_check:
                search_dirs = self._resolve_file_search_dirs(
                    steps, default_remote_path, work_dir)
                if search_dirs:
                    file_checked = True
                    for search_dir in search_dirs:
                        file_block, files = await self._check_remote_files(
                            case.case_id, search_dir, criteria.file_check,
                            case.expected_result,
                            source_sheet=case.source_sheet)
                        file_check_notes.append(file_block)
                        for item in files:
                            if item not in file_list:
                                file_list.append(item)
                    if file_list:
                        # 只把真实文件路径并入匹配输入，供关键字检查
                        combined += "\n" + "\n".join(file_list)
                    # 汇总行只进日志/AI 输入，不参与关键字匹配
                    file_check_notes.append(
                        f"[文件检查] 汇总: "
                        f"{'找到 ' + str(len(file_list)) + ' 个' if file_list else '未找到'}"
                        f" {criteria.file_check} 文件")
                    # 文件数量验证（仅当预期结果中明确了数量时）
                    if criteria.file_count > 0:
                        if len(file_list) >= criteria.file_count:
                            combined += (
                                f"\n[文件数量检查] 找到 {len(file_list)} 个文件 "
                                f">= 预期 {criteria.file_count} 个: PASS")
                        else:
                            combined += (
                                f"\n[文件数量检查] 找到 {len(file_list)} 个文件 "
                                f"< 预期 {criteria.file_count} 个: FAIL")
                else:
                    file_check_notes.append(
                        "[文件检查] 未配置远端工作路径/图片存储目录，已跳过文件检查")

            file_check_log = "\n".join(n for n in file_check_notes if n)

            # 两份内容分别面向不同读者：
            # - log_content：按终端分组的日志，便于人工回溯每个终端的完整过程；
            # - combined：按时间顺序的输出，保留跨终端的因果顺序，供 AI 判定。
            log_content = terminal_log or combined
            if file_check_log:
                log_content = f"{log_content}\n{file_check_log}"
            self._write_case_log(case, result, log_content, log_file=log_file)

            # 判定输入：去掉命令回显后的时间序输出 + 文件检查说明
            combined = self._strip_command_echoes(combined)
            if file_check_log:
                combined = f"{combined}\n{file_check_log}"
            result.actual_output = combined

            # ---- 判定：仅使用 AI ----
            # 不再调用 ExpectedResultParser.match / FrameSyncChecker.check /
            # _match_dl_elr_stages 产生 Pass/Fail。以下特殊处理只负责收集原始 log，
            # 供 AI 不可用或 AI 要求人工确认时展示，不产生规则判定。
            await self._send_progress("正在分析执行输出")
            from app.core.frame_sync_checker import FrameSyncChecker

            is_metadata_embedded = (
                FrameSyncChecker.is_metadata_embedded_case(case.expected_result)
                and 'Camera ID:' in combined
                and 'Frame Counter:' in combined
            )
            is_sr_hs_review = (
                FrameSyncChecker.is_sr_hs_review_case(case.expected_result)
                and ('set ROI' in combined or 'histogramInfo' in combined
                     or 'ROI values' in combined or 'Histogram' in combined
                     or 'Please enter' in combined or 'histogram' in combined.lower())
            )
            if is_metadata_embedded:
                result._metadata_log = FrameSyncChecker.extract_metadata_frames(
                    combined, max_frames=10)
                await self.ws.send_log(
                    f"[{case.case_id}] 嵌入行信息检测 — 已截取 metadata log，交由 AI 判定",
                    "info")
            elif is_sr_hs_review:
                result._sr_hs_log = combined
                await self.ws.send_log(
                    f"[{case.case_id}] sr/hs 用例 — 已收集输出，交由 AI 判定",
                    "info")

            # 判据前置校验（oracle_gate）：默认关闭，关闭时这一行等于不存在。
            # 开启后只做否决——确定性判据明确不满足时直接判 Fail，
            # 省掉一次没有意义的 AI 调用；判据满足或本用例没有对应判据则放行。
            gate_verdict = None
            try:
                from app.core import profile_oracle_gate, test_profile
                if test_profile.oracle_gate_enabled(self.profile):
                    gate_verdict = profile_oracle_gate.check(
                        self.profile,
                        case.expected_result or "",
                        duration_seconds=result.duration,
                        loop_rounds=(exec_stats or {}).get("loop_rounds"),
                        file_count=len(file_list) if file_checked else None,
                        actual_fps=profile_oracle_gate.detect_fps(combined),
                        output=combined,
                    )
            except Exception as gate_err:  # 配置问题不能阻断执行
                await self.ws.send_log(
                    f"[{case.case_id}] 判据前置校验异常，已跳过：{gate_err}", "warning")
                gate_verdict = None

            if gate_verdict:
                passed = gate_verdict["passed"]
                reason = gate_verdict["reason"]
                await self.ws.send_log(
                    f"[{case.case_id}] {reason}（判据前置否决，跳过 AI 判定）", "warning")
            else:
                passed, reason, _ = await self._apply_ai_judgment(
                    case=case,
                    result=result,
                    combined=combined,
                    last_exit_code=last_exit_code,
                )
            await self._send_progress("正在生成判定结果")
            result.match_reason = reason
            result.match_log_file = log_file

            # 推送 AI 判定详情到前端日志
            await self.ws.send_log(
                f"[{case.case_id}] === AI 判定 ===", "info")
            expected_preview = (case.expected_result or "(无)").strip()
            if len(expected_preview) > 500:
                expected_preview = expected_preview[:500] + "..."
            await self.ws.send_log(
                f"[{case.case_id}] 预期结果: {expected_preview}", "info")
            for reason_line in reason.split("; "):
                level = "info"
                if "[WARN]" in reason_line:
                    level = "warning"
                elif "FAIL" in reason_line or "Fail" in reason_line or "非0" in reason_line:
                    level = "warning"
                elif "PASS" in reason_line or "Pass" in reason_line or "OK" in reason_line:
                    level = "info"
                await self.ws.send_log(f"[{case.case_id}]   {reason_line}", level)
            if passed is None:
                result.status = "Review"  # 待确认：需人工核对 metadata log
            else:
                result.status = "Pass" if passed else "Fail"

        except ManualConfirmFailed as confirm_err:
            # 人工确认未通过：不再是「异常」，判定为 Fail 并保留已完成步骤的输出
            result.status = "Fail"
            result.error_msg = f"人工确认未通过：{confirm_err.description}"
            result.actual_output = "\n".join(confirm_err.outputs)
            result.match_reason = result.error_msg
            await self.ws.send_log(
                f"[{case.case_id}] {result.error_msg}", "warning")
            fail_log = "\n".join(confirm_err.outputs + [result.error_msg])
            self._write_case_log(case, result, fail_log, log_file=log_file)

        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            result.status = "Fail"
            result.error_msg = f"{type(e).__name__}: {e}"
            result.match_reason = f"执行异常: {type(e).__name__}: {e}"
            await self.ws.send_log(f"[{case.case_id}] 异常: {type(e).__name__}: {e}", "error")
            await self.ws.send_log(f"[{case.case_id}] Traceback:\n{tb}", "error")

            # 检查 SSH 传输层是否仍然存活，如果已断开则尝试重连
            # 确保后续用例不受当前用例异常影响
            try:
                transport = self.ssh.client.get_transport() if self.ssh.client else None
                if transport is None or not transport.is_active():
                    await self.ws.send_log(
                        f"[{case.case_id}] SSH 传输层已断开，尝试重连...", "warning")
                    loop = asyncio.get_event_loop()
                    reconnected = await loop.run_in_executor(None, self.ssh.connect)
                    if reconnected:
                        await self.ws.send_log(
                            f"[{case.case_id}] SSH 重连成功，后续用例可继续执行", "info")
                    else:
                        await self.ws.send_log(
                            f"[{case.case_id}] SSH 重连失败: {self.ssh.last_error}", "error")
            except Exception as reconnect_err:
                await self.ws.send_log(
                    f"[{case.case_id}] SSH 状态检查/重连异常: {reconnect_err}", "error")

            # 保存异常现场（若已写过日志则追加，避免覆盖完整输出）
            log_content = f"[执行异常] {type(e).__name__}: {e}\n{tb}\n"
            if combined_outputs:
                log_content = "\n".join(combined_outputs) + "\n\n" + log_content
            log_exists = bool(result.log_file and os.path.exists(result.log_file))
            self._write_case_log(
                case, result, log_content,
                log_file=result.log_file or log_file,
                append=log_exists,
            )

        result.end_time = datetime.now()
        case.duration_seconds = result.duration
        case.status = result.status
        # 硬件不匹配：照跑，但结论不算数（评审结论 #3）。
        # NA / Unresolved 保持原状；只有真正跑出结论的才被改写，避免污染统计。
        if result.hardware_match == "mismatch" and result.status in ("Pass", "Fail", "Review"):
            result.status = "HwMismatch"
            case.status = "HwMismatch"
            note = f"[HwMismatch] {result.hardware_reason}"
            if result.hardware_suggestions:
                note += "；建议：" + "；".join(result.hardware_suggestions)
            case.judgment = (note if not case.judgment else f"{case.judgment}\n{note}")
            case.remarks = (note if not case.remarks else f"{case.remarks}\n{note}")
        case.hardware_match = result.hardware_match
        case.hardware_reason = result.hardware_reason
        case.hardware_suggestions = list(result.hardware_suggestions or [])
        case.ai_judged = getattr(result, "ai_judged", False)
        case.ai_status = getattr(result, "ai_status", "") or ""
        case.ai_confidence = getattr(result, "ai_confidence", 0.0) or 0.0
        case.ai_reason = getattr(result, "ai_reason", "") or ""
        case.ai_evidence = getattr(result, "ai_evidence", []) or []
        # AI 已给出明确结论时，实际结果统一展示 AI 证据摘要；
        # AI 未参与或要求人工确认时，保留特殊分支的原始 log 供人工核对。
        ai_decided = bool(getattr(result, "ai_judged", False)) and result.status in ("Pass", "Fail")
        if not ai_decided and hasattr(result, '_metadata_log') and result._metadata_log:
            case.actual_result = f"[待确认] 嵌入行信息 metadata log:\n{result._metadata_log}"
        elif not ai_decided and hasattr(result, '_sr_hs_log') and result._sr_hs_log:
            # sr/hs 用例：提取有效输出作为实际结果
            sr_hs_lines = []
            for line in self._strip_command_echoes(result._sr_hs_log).split('\n'):
                stripped = line.strip()
                if not stripped:
                    continue
                if stripped.startswith("Enter '"):
                    continue
                if stripped in ('-', 'Output'):
                    continue
                sr_hs_lines.append(stripped)
            case.actual_result = f"[待确认] sr/hs 输出 log:\n" + "\n".join(sr_hs_lines[:60])
        else:
            summary_passed = None if result.status == "Review" else (result.status == "Pass")
            case.actual_result = self._build_evidence_summary(result, summary_passed, is_fault_test=is_fault_test)
        return result

    async def _apply_ai_judgment(
        self,
        *,
        case: TestCase,
        result: TestResult,
        combined: str,
        last_exit_code: int,
    ) -> Tuple[Optional[bool], str, bool]:
        """AI 是唯一的判定引擎。

        规则引擎（ExpectedResultParser.match / FrameSyncChecker.check /
        _match_dl_elr_stages）已弃用：不产生 Pass/Fail，也不作为 AI 失败时的兜底。
        AI 未启用、调用失败、返回异常状态或 NEED_REVIEW 时统一转人工确认
        （``passed=None`` → Review）。

        返回 ``(passed, reason, ai_judge_attempted)``。
        """
        if not self._ai_service or not self._ai_service.enabled:
            reason = "[AI判定] AI 服务未启用，需人工确认"
            await self.ws.send_log(f"[{case.case_id}] {reason}", "warning")
            return None, reason, False

        await self._send_progress("正在 AI 分析判定结果")
        # 工作区配置的日志上限（KB）：超过时从末尾截取（保留最近输出）
        max_log_kb = int(
            getattr(self.workspace, "judge_log_max_kb", 0) or 0)
        max_log_chars = max_log_kb * 1024 if max_log_kb > 0 else 0
        if max_log_chars > 0 and len(combined) > max_log_chars:
            await self.ws.send_log(
                f"[{case.case_id}] 日志 {len(combined) / 1024:.0f} KB 超过上限 "
                f"{max_log_kb} KB，判定仅使用末尾 {max_log_kb} KB",
                "info")
        await self.ws.send_log(
            f"[{case.case_id}] AI 判定中...", "info")
        try:
            ai_result = await asyncio.wait_for(
                self._ai_service.judge_result(
                    expected_text=case.expected_result,
                    actual_output=combined,  # 完整日志；上限由工作区配置控制
                    case_description=case.description,
                    test_steps=case.test_steps,
                    exit_code=last_exit_code,
                    max_actual_output_chars=max_log_chars,
                ),
                timeout=90,
            )

            ai_error = ai_result.get("_error") if ai_result else None
            if ai_error:
                reason = f"[AI判定] 调用失败({ai_error})，需人工确认"
                await self.ws.send_log(
                    f"[{case.case_id}] AI 判定失败: {ai_error}", "warning")
                return None, reason, True

            if not ai_result:
                reason = "[AI判定] 未返回结果，需人工确认"
                await self.ws.send_log(
                    f"[{case.case_id}] AI 未返回判定结果", "warning")
                return None, reason, True

            ai_status = ai_result.get("status", "")
            ai_conf = ai_result.get("confidence", 0) or 0
            ai_reason_text = ai_result.get("reason", "") or ""

            if ai_status in ("Pass", "Fail"):
                passed = ai_status == "Pass"
                reason = (f"[AI判定] AI: {ai_status} "
                          f"(置信度={ai_conf:.2f}，{ai_reason_text})")
                result.ai_judged = True
                result.ai_status = ai_status
                result.ai_confidence = ai_conf
                result.ai_reason = ai_reason_text
                result.ai_evidence = ai_result.get("evidence") or []
                await self.ws.send_log(
                    f"[{case.case_id}] AI 判定: {ai_status} (置信度={ai_conf:.2f})",
                    "info")
                return passed, reason, True

            if ai_status == "NEED_REVIEW":
                reason = (f"[AI判定] AI: NEED_REVIEW "
                          f"(置信度={ai_conf:.2f}，{ai_reason_text})")
                result.ai_judged = True
                result.ai_status = ai_status
                result.ai_confidence = ai_conf
                result.ai_reason = ai_reason_text
                result.ai_evidence = ai_result.get("evidence") or []
                await self.ws.send_log(
                    f"[{case.case_id}] AI 判定: NEED_REVIEW (置信度={ai_conf:.2f})",
                    "warning")
                return None, reason, True

            reason = f"[AI判定] 返回无法识别的状态({ai_status!r})，需人工确认"
            await self.ws.send_log(
                f"[{case.case_id}] AI 返回状态异常: {ai_status!r}", "warning")
            return None, reason, True
        except Exception as ai_err:
            reason = f"[AI判定] 异常: {ai_err}，需人工确认"
            await self.ws.send_log(
                f"[{case.case_id}] AI 判定异常: {ai_err}", "warning")
            return None, reason, True

    @staticmethod
    def _strip_nvsipl_menu(text: str) -> str:
        """移除 nvsipl_camera 交互菜单提示行，避免菜单在日志中反复出现。

        只清理日志展示内容（如 ``Enter 'les' followed by sensor ID ...``
        以及配套的 ``-`` 分隔行），不影响判定与 AI 分析的输入。
        """
        if not text:
            return text
        kept = []
        for line in text.split("\n"):
            stripped = line.strip()
            if re.match(r"^Enter\s+['\"‘’“”]", stripped, re.IGNORECASE):
                continue
            if stripped == "-":
                continue
            kept.append(line)
        return "\n".join(kept)

    def _case_log_max_chars(self) -> int:
        """用例执行日志上限（字符数）；工作区配置为 0 表示不限制。"""
        kb = int(getattr(self.workspace, "case_log_max_kb", 0) or 0)
        return kb * 1024 if kb > 0 else 0

    @classmethod
    def _cap_log_text(cls, text: str, max_chars: int) -> str:
        """日志超过上限时从后往前截取：只保留末尾（最近输出），前部丢弃。

        聚合日志按 ``===== 终端 =====`` 分段时，预算平均分给各终端，每段保留
        标题和末尾输出。否则整体尾部截断会把靠前终端的标题连同整段丢掉，
        而备注/弹窗是按终端标题解析日志的，结果就只剩最后一个终端。

        截断标记本身计入上限，重复截断时不会叠加多个标记。
        """
        if max_chars <= 0 or len(text) <= max_chars:
            return text
        body = text
        if body.startswith(_LOG_TRUNCATED_NOTE):
            body = body[len(_LOG_TRUNCATED_NOTE):]
        keep = max_chars - len(_LOG_TRUNCATED_NOTE)
        if keep <= 0:
            return _LOG_TRUNCATED_NOTE

        sections = cls._split_terminal_sections(body)
        if not sections:
            return _LOG_TRUNCATED_NOTE + body[-keep:]
        # 段落之间用空行分隔，这部分长度也要计入预算
        budget = (keep - 2 * (len(sections) - 1)) // len(sections)
        # 预算不足以保证每个标题都完整时不分段，退回整体尾部截断
        if budget <= max(len(header) for header, _ in sections):
            return _LOG_TRUNCATED_NOTE + body[-keep:]

        result = "\n\n".join(
            cls._render_log_section(header, section_body, budget)
            for header, section_body in sections
        )
        return _LOG_TRUNCATED_NOTE + result

    @classmethod
    def _split_terminal_sections(cls, text: str):
        """按 ``===== 终端 =====`` 标题拆分日志，返回 [(标题, 正文), ...]。

        第一个标题之前的文本（如有）作为无标题的一段保留；没有标题时返回 []。
        """
        matches = list(_TERMINAL_SECTION_HEADER_RE.finditer(text))
        if not matches:
            return []
        sections = []
        prefix = text[:matches[0].start()]
        if prefix.strip():
            sections.append(("", prefix.strip("\n")))
        for idx, match in enumerate(matches):
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
            sections.append((match.group(0).strip(), text[match.end():end].strip("\n")))
        return sections

    @staticmethod
    def _render_log_section(header: str, body: str, budget: int) -> str:
        """渲染单个终端段：保留标题，正文按预算从末尾保留。"""
        if not header:
            return body[-budget:] if budget > 0 else ""
        room = budget - len(header) - 1
        if room <= 0:
            return header
        tail = body[-room:] if body else ""
        return f"{header}\n{tail}" if tail else header

    @staticmethod
    def _read_log_tail(path: str, max_chars: int) -> str:
        """只读取日志文件的末尾（按字符上限），避免把超大文件整个读入内存。"""
        if max_chars <= 0:
            return ""
        try:
            size = os.path.getsize(path)
        except OSError:
            return ""
        if size <= 0:
            return ""
        # UTF-8 单字符最多 4 字节，读 max_chars*4 字节足够覆盖 max_chars 个字符
        byte_limit = min(size, max_chars * 4)
        try:
            with open(path, "rb") as f:
                f.seek(size - byte_limit)
                data = f.read()
        except OSError:
            return ""
        text = data.decode("utf-8", errors="replace")[-max_chars:]
        if byte_limit < size and "\n" in text:
            # 从文件中段开始读时，丢掉可能被截断的第一行碎片
            text = text.split("\n", 1)[1]
        return text

    def _new_case_log_path(self, case: TestCase) -> str:
        """生成当前用例的聚合日志路径，保证不同用例之间不会重名。

        旧命名只用 ``<case_id>_<秒级时间>``：当两条用例的 ``case_id`` 相同
        （不同 Sheet 的同名 ID，或 Excel 中未填 ID、统一生成的 ``N/A`` 等
        占位 ID）且在同一秒内执行时，后写入的日志会覆盖前一条，导致下载
        结果时一条用例的「备注」里显示的是另一条用例的日志。这里在文件名
        中额外带上来源表与行号，并做存在性兜底去重。
        """
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        parts = []
        for value in (
            (getattr(case, "case_id", "") or "").strip(),
            (getattr(case, "source_sheet", "") or "").strip(),
        ):
            # 文件名中不能带路径分隔符：N/A 这类 ID 会生成 N/A_... 子目录
            safe = re.sub(r'[^0-9A-Za-z_.()\-一-鿿]+', "_", value)
            safe = safe.strip("_")
            if safe:
                parts.append(safe)
        try:
            row = int(getattr(case, "row_number", 0) or 0)
        except (TypeError, ValueError):
            row = 0
        if row > 0:
            parts.append(str(row))
        parts.append(stamp)
        stem = "_".join(parts) or "case"
        path = os.path.join(self.log_dir, f"{stem}.log")
        if os.path.exists(path):
            # 同一条用例在同一秒内重复执行时也不覆盖旧日志
            for index in range(1, 1000):
                candidate = os.path.join(self.log_dir, f"{stem}_{index}.log")
                if not os.path.exists(candidate):
                    return candidate
        return path

    def _write_case_log(self, case: TestCase, result: TestResult, content: str,
                        log_file: str = "", append: bool = False) -> str:
        """保存单个用例的实际执行日志，并同步路径到 TestCase/TestResult。

        工作区配置了 ``case_log_max_kb`` 时，日志超过上限会从后往前截取：
        保留末尾最近输出并在文件开头写截断标记；追加写入同样按合并后的
        总长度计算，保证最终文件不超过上限。

        工作区启用「日志归档」时，另把**未经截断**的完整日志归档到后端按
        「前端 IP + 测试用例名称」自动创建的日志目录
        （``<日志基目录>/<Sheet>/<用例编号>/<执行时间>/``），内部日志的上限只影响
        ``logs/`` 下的文件，不影响归档内容。
        """
        if not log_file:
            log_file = self._new_case_log_path(case)
        full_content = strip_ansi_sequences(
            self._strip_nvsipl_menu(content or ""))
        content = full_content
        try:
            os.makedirs(os.path.dirname(log_file) or ".", exist_ok=True)
            max_chars = self._case_log_max_chars()
            write_mode = "a" if append else "w"
            if max_chars > 0:
                if append and os.path.exists(log_file):
                    # 追加前只读回末尾，合并后统一截掉前部
                    content = self._read_log_tail(log_file, max_chars) + content
                content = self._cap_log_text(content, max_chars)
                # 截断后必须整体重写，不能再追加
                write_mode = "w"
            with open(log_file, write_mode, encoding="utf-8") as f:
                f.write(content or "")
        except Exception as exc:
            # 日志保存失败不应影响测试执行与判定
            print(f"[WARN] 保存用例日志失败 {log_file}: {exc}")
            return ""
        result.log_file = log_file
        case.log_file = log_file
        # 把最终写入的日志内容挂到用例内存里。备注/历史记录优先使用这份内容：
        # 旧命名规则只带 case_id + 秒级时间，同名用例（甚至未填 ID 的 N/A）会
        # 命中同一个文件、后写入者覆盖前者的内容；只按 log_file 读文件会把
        # 别的用例的日志写进备注，内存里的这份才是本用例自己的日志。
        final_log = content or ""
        if write_mode == "a" and final_log:
            final_log = (getattr(case, "_remark_log", "") or "") + final_log
        case._remark_log = final_log
        # 归档使用「本次执行累计的完整日志」：内部文件可能被上限截断、
        # 追加写入只合并了末尾片段，归档始终保留从头开始的全部输出。
        key = id(case)
        archive_content = full_content
        if append and self._archive_buffers.get(key):
            archive_content = f"{self._archive_buffers[key]}\n{full_content}"
        self._archive_buffers[key] = archive_content
        self._archive_case_log(case, archive_content, log_file)
        return log_file

    def _reset_archive_state(self, case: TestCase):
        """重跑用例前清掉上一轮归档状态（基名 / 累计日志）。

        归档基名按 ``id(case)`` 记录，同一进程内重跑同一条用例对象时会命中
        上一轮的基名；不清理就会把本轮日志覆盖到上一轮的文件里。
        """
        key = id(case)
        self._archive_stems.pop(key, None)
        self._archive_buffers.pop(key, None)

    def _archive_case_log(self, case: TestCase, content: str, log_file: str):
        """按工作区配置把完整日志归档到用户指定目录（失败不影响执行）。

        同一用例的多次写入（判定前先写一份、异常时追加一份）复用同一个
        文件基名：第二次归档覆盖同一份文件，目录里仍然只有一条用例的一套
        日志，不会为同一次执行产生多个副本。
        """
        from app.core.log_archive import archive_case_logs

        stem = self._archive_stems.get(id(case), "")
        status, detail, stem = archive_case_logs(
            self.workspace, case,
            log_content=content,
            log_file=log_file,
            terminal_paths=dict(self._term_paths or {}),
            terminal_labels=list(self._term_order or []),
            reuse_stem=stem,
            log_base=self.log_base,
        )
        if status == "ok":
            self._archive_stems[id(case)] = stem
            case.log_archive_file = detail
        elif status == "error":
            print(f"[WARN] {detail}")

    @staticmethod
    def _strip_command_echoes(text: str) -> str:
        """移除日志中的命令回显行（以 ``$ `` 开头）。

        命令回显只用于执行日志展示，不参与预期匹配、证据提取与 AI 判定。
        """
        return "\n".join(
            line for line in text.split("\n") if not line.startswith("$ ")
        )

    def preview_commands(self, case: TestCase, ai_parsed_steps=None) -> dict:
        """预览某条用例将要下发到远端的命令（不连接 SSH、不执行任何命令）。

        解析流程与 _execute_single 保持一致：
        NA 判定 → 规则解析 → AI 缓存替换未识别步骤 → nvsipl 交互合并
        → 执行模式判定 → 命令改写。
        出于安全考虑，展示的命令不包含 sudo 密码，仅标注「执行时自动注入」。
        """
        case_key = case.case_key or f"{case.source_sheet}:{case.row_number}:{case.case_id}"
        result = {
            "case_id": case.case_id,
            "case_key": case_key,
            "description": case.description,
            "na": False,
            "na_reason": "",
            "mode": "",
            "mode_label": "",
            "prerequisites": [],
            "steps": [],
            "unrecognized_count": 0,
            "ai_cache_used": False,
            "notes": [],
            "error": "",
        }

        # NA 用例不会执行任何命令
        is_na, na_reason = CommandParser.should_mark_na(
            case.test_steps, case.expected_result,
            case.prerequisites, case.description,
        )
        if is_na:
            result.update(
                na=True,
                na_reason=na_reason,
                mode="na",
                mode_label="不执行（NA）",
                notes=[f"判定为 NA（{na_reason}），该用例不会下发任何命令。"],
            )
            return result

        # 前置条件仅用于预览展示，执行时不会下发
        for item in (case.prerequisites or "").split(";"):
            item = item.strip()
            if not item:
                continue
            if item.startswith(CommandParser.MANUAL_CONFIRM_PREFIX):
                result["prerequisites"].append({
                    "command": item[len(CommandParser.MANUAL_CONFIRM_PREFIX):].strip(),
                    "manual_confirm": True,
                })
            else:
                result["prerequisites"].append({
                    "command": item,
                    "manual_confirm": False,
                })

        default_remote_path = getattr(self.workspace, "default_remote_path", "") or ""
        steps = CommandParser.parse(case.test_steps, default_remote_path=default_remote_path)

        # AI 兜底：只使用预解析缓存，预览阶段不触发实时 AI 调用
        has_unrecognized = any(
            s.kind == "skip" and "未识别步骤" in s.description for s in steps
        )
        ai_steps = (ai_parsed_steps or {}).get(case_key)
        if has_unrecognized and ai_steps:
            steps = CommandParser.apply_ai_parsed_steps(
                steps, ai_parsed_steps or {}, case_key
            )
            result["ai_cache_used"] = True

        result["unrecognized_count"] = sum(
            1 for s in steps
            if s.kind == "skip" and "未识别步骤" in s.description
        )

        # 统一执行器只有一种模式：多终端持久化 Shell。
        # 终端数量仅用于给用户提示，不再影响执行分支。
        terminals: list = []
        for s in steps:
            label = s.terminal or "终端A"
            if label not in terminals:
                terminals.append(label)
        has_blocking_nvsipl = any(
            s.kind == "command" and CommandParser.is_blocking_nvsipl(s.command)
            for s in steps
        )
        mode = "unified_shell"
        mode_label = "统一执行器（多终端持久化 Shell）"
        result["mode"] = mode
        result["mode_label"] = mode_label
        result["terminals"] = terminals

        notes = [
            f"所有步骤在持久化 Shell 会话中执行，共 {len(terminals)} 个终端："
            + "、".join(terminals) + "。",
            "环境变量、工作目录与 sudo 凭证在各自终端会话内保留，不再拼接 cd 前缀。",
        ]
        if has_blocking_nvsipl:
            notes.append(
                "存在阻塞型 nvsipl 前台程序（无 -r，如 nvsipl_camera / "
                "nvsipl_multicast）：启动后立即返回，后续步骤继续向该终端注入"
                "交互输入，用例结束时统一退出。")
        result["notes"].extend(notes)
        result["notes"].append("前置条件仅用于展示，执行时不会下发。")
        if result["unrecognized_count"] > 0:
            result["notes"].append(
                f"有 {result['unrecognized_count']} 个步骤未识别为命令，执行时会被跳过；"
                "可先用「AI 解析步骤」补充后再预览。"
            )

        def finalize(raw_cmd: str, current_work_dir: str):
            """返回 (实际下发命令, 改写说明, 是否需要 TTY)。"""
            notes = []
            shell_cmd = self._normalize_quotes(raw_cmd)

            before = shell_cmd
            shell_cmd = self._apply_nito_override(shell_cmd)
            if shell_cmd != before:
                notes.append("--nito 路径已按工作区配置覆盖")

            before = shell_cmd
            shell_cmd = self._apply_image_path_override(shell_cmd)
            if shell_cmd != before:
                notes.append("-f 图片路径已按工作区配置覆盖")

            if re.search(r"\bsudo\b", shell_cmd):
                notes.append("执行时自动注入 sudo 密码")

            is_nvsipl_tool = CommandParser.is_nvsipl_tool_command(raw_cmd)
            # needs_tty 表示该命令需要按 nvsipl_camera 规则补充拍照前缀
            is_nvsipl_camera = CommandParser.is_nvsipl_camera_command(raw_cmd)
            if is_nvsipl_tool:
                if CommandParser.is_blocking_nvsipl(raw_cmd):
                    notes.append(
                        "阻塞型 nvsipl（无 -r）：启动后立即返回，"
                        "后续交互输入按步骤发送给该终端")
                else:
                    notes.append("nvsipl 会自动退出，执行后回收退出码")
            # 持久会话内已 cd 过，命令不再拼接 cd 前缀
            return shell_cmd, notes, is_nvsipl_camera

        work_dir = default_remote_path
        capture_idx = 0
        rows = []
        for idx, step in enumerate(steps, 1):
            row = {
                "index": idx,
                "step_num": step.step_num,
                "kind": step.kind,
                "action": "skip",
                "terminal": step.terminal,
                "description": step.description,
                "raw_command": step.command,
                "command": "",
                "notes": [],
                "needs_tty": False,
                "wait_seconds": float(getattr(step, "wait_seconds", 0.0) or 0.0),
            }

            if step.kind == "command":
                command, notes, needs_tty = finalize(step.command, work_dir)
                if needs_tty:
                    injected = self._inject_capture_name(
                        command, capture_idx, ["default", "rotate"]
                    )
                    if injected != command:
                        notes.append("拍照文件名前缀已自动补充")
                    command = injected
                    capture_idx += 1
                force_follow = bool(getattr(step, "force_follow", False))
                if force_follow or CommandParser.is_follow_command(step.command):
                    if force_follow:
                        notes.append(
                            "前台跟随（步骤显式标记）：输出实时显示，"
                            "执行器不等待其结束；该终端后续步骤会跳过")
                    else:
                        notes.append(
                            "前台跟随：输出实时显示，执行器不等待其结束；"
                            "该终端后续步骤会跳过")
                row.update(
                    action="execute", command=command,
                    notes=notes, needs_tty=needs_tty,
                )
            elif step.kind in ("enter_dir", "cd"):
                work_dir = step.command
                row.update(
                    action="change_dir",
                    command=f"cd {step.command}",
                    notes=["后续命令将在该目录下执行"],
                )
            elif step.kind == "wait":
                row.update(
                    action="wait",
                    notes=[f"在此等待 {self._format_wait(step.wait_seconds)}"],
                )
            elif step.kind == "nvsipl_input":
                input_notes = [f"发送给 {step.terminal} 上运行的前台程序"]
                expect_pattern = getattr(step, "expect_pattern", "")
                if not expect_pattern:
                    input_notes.append(
                        "默认发送后立即返回，不等待输出"
                        "（需要等待时在步骤里写 等待输出）")
                else:
                    shown = (
                        f"/{expect_pattern}/"
                        if getattr(step, "expect_is_regex", False)
                        else expect_pattern
                    )
                    suffix = ""
                    expect_timeout = getattr(step, "expect_timeout", None)
                    if expect_timeout is not None:
                        suffix = f"，超时 {float(expect_timeout):g} 秒"
                    input_notes.append(
                        f"等待输出: {shown}{suffix}"
                        "（作用于该步骤最后一个交互子命令）"
                    )
                row.update(
                    action="input",
                    command=step.command,
                    notes=input_notes,
                )
            elif step.kind == "manual":
                row.update(
                    action="manual",
                    notes=["人工操作步骤，不会自动下发"],
                )
            elif step.kind == "confirm":
                row.update(
                    action="confirm",
                    notes=["执行到此步骤时弹出人工确认"],
                )
            elif step.kind in ("repeat", "repeat_stream"):
                row.update(action="repeat")
                if step.kind == "repeat_stream":
                    row["notes"].append(
                        f"反复起流 {step.command} 次"
                        if step.command.isdigit() else "反复起流指令"
                    )
                if step.kind == "repeat":
                    rounds_total = int(getattr(step, "repeat_count", 0) or 2)
                    if rounds_total <= 1:
                        row["notes"].append("重复次数为 1，执行时不会回跳")
                    elif rounds_total == 2:
                        row["notes"].append("执行到此步骤时回跳并再执行一次（共 2 轮）")
                    else:
                        row["notes"].append(
                            f"执行到此步骤时回跳，步骤块共执行 {rounds_total} 轮")
                else:
                    row["notes"].append("执行到此步骤时回到起流命令重新起一轮")
            else:  # skip
                row["notes"].append(step.description or "已跳过")

            # 步骤执行完成后需要等待时，在预览里标注
            if row["kind"] != "wait" and row["wait_seconds"] > 0:
                row["notes"].append(
                    f"执行后等待 {self._format_wait(row['wait_seconds'])}")

            rows.append(row)

        result["steps"] = rows
        return result

    def _fill_execution_meta(self, case: TestCase):
        """把工作区配置的 tester / version / date 回写到用例，供 Excel 保存时写入。"""
        if self.workspace:
            if getattr(self.workspace, "tester_name", "") and not case.tester:
                case.tester = self.workspace.tester_name
            if getattr(self.workspace, "test_version", "") and not case.test_version:
                case.test_version = self.workspace.test_version
        if not case.test_date:
            case.test_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # ------------------------------------------------------------------
    # 统一执行器：多终端持久化 Shell
    # ------------------------------------------------------------------
    async def _execute_unified(self, case, steps, work_dir, is_fault_test=False,
                               log_prefix: str = ""):
        """逐步执行测试步骤，所有命令都跑在按终端标签复用的持久化 shell 里。

        设计要点：
        - 每个终端标签（终端A/终端B/……）一个长期存活的交互式会话，
          环境变量、工作目录、sudo 凭证在会话内自然保留；
        - 阻塞的前台程序（无 -r 的 nvsipl_camera）在 ``launch()`` 后立即返回，
          由后续步骤继续向该终端注入交互输入，最后一个终端收尾时统一退出；
        - 交互输入按 ``_NVSIPL_INPUT_EXPECT`` 表等待特征输出，不在执行器里
          硬编码具体子命令语义；
        - 返回值与旧实现一致：``(combined_outputs, last_exit_code, last_cmd, raw)``，
          其中 log 按 ``parts`` 分段，日志侧按终端汇总。
        - ``log_prefix`` 非空时执行日志使用该前缀（执行后复位复用本方法，
          标注为「[原用例] 执行后复位」）。
        """
        from app.core.terminal_session import TerminalPool

        parts: list = []          # 供日志使用的分段文本
        terminal_logs: dict = {}  # 终端标签 → 该终端的全部输出
        seq_outputs: list = []    # 供判定/AI 使用的按时间序输出
        last_exit_code = 0
        last_cmd = ""
        prefix = log_prefix or f"[{case.case_id}]"

        async def _log(message: str, level: str = "info"):
            await self.ws.send_log(f"{prefix} {message}", level)

        last_seq_label = {"label": None}  # 时间序输出里当前分段对应的终端

        async def _record(label: str, text: str):
            """把某终端的输出追加到日志分段与判定输入。"""
            if not text:
                return
            # 日志与 AI 判定都不需要终端控制序列：
            # bash 在提示符处会输出 ESC[?2004h / ESC[?2004l（括号粘贴模式），
            # ESC 在文本日志中不可见，只剩 "[?2004l"，必须在这里统一剔除。
            text = strip_ansi_sequences(text)
            text = text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
            if not text:
                return
            terminal_logs.setdefault(label, []).append(text)
            # 时间序输出只在终端切换处插入分段标记，避免同一终端反复打断
            if last_seq_label["label"] != label:
                seq_outputs.append(f"----- [{label}] -----")
                last_seq_label["label"] = label
            seq_outputs.append(text)

        async def _wait_foreground_exit(shell, label: str, step,
                                        command: str) -> bool:
            """前台程序仍在占用终端时先等它自行退出；等不到返回 False。

            前台程序（如未带 ``-r`` 的 nvsipl_camera）运行期间会把自己的
            stdin 当成交互输入：此时把 ``export`` / ``source`` / ``cd`` 等
            shell 命令直接写进终端，命令会被它吞掉（不会执行），
            ``__RCn__`` 退出码标记也永远不会回显，只能等满命令超时
            —— 表现为“卡住”，且命令实际并未生效。
            """
            if not shell.busy and shell.pending_marker is None:
                return True
            if getattr(shell, "foreground_follow", False):
                # 前台跟随命令不是交互程序：短等一下，确认它是否已经自行退出；
                # 仍在运行就直接跳过该终端的后续命令，不白等 15 秒超时。
                exited, exit_code, out = await shell.wait_foreground_exit(
                    timeout=0.5)
                await _record(label, out)
                if exited:
                    shell.foreground_follow = False
                    await _log(
                        f"[{label}] 前台跟随命令已退出: exit_code={exit_code}",
                        "info")
                    return True
                await _log(
                    f"[{label}] 前台跟随命令仍占用该终端，跳过后续命令: "
                    f"{command}", "error")
                return False
            timeout = self._foreground_exit_timeout(step)
            await _log(
                f"[{label}] 前台程序仍在运行，等待其退出后再执行"
                f"（最多 {timeout:g} 秒）: {command}", "warning")
            exited, exit_code, out = await self._with_wait_countdown(
                shell.wait_foreground_exit(timeout=timeout),
                timeout,
                f"[{label}] 正在等待前台程序退出",
            )
            await _record(label, out)
            if not exited:
                await _log(
                    f"[{label}] 前台程序未退出，命令无法在该终端执行，已跳过: "
                    f"{command}（需要先发送 q 结束前台程序）", "error")
                return False
            await _log(
                f"[{label}] 前台程序已退出: exit_code={exit_code}", "info")
            return True

        pool = TerminalPool(
            self.ssh,
            work_dir=work_dir,
            # 持久会话内 sudo -n 依赖会话级凭证缓存，建立终端时先缓存一次
            setup_commands=[self._sudo_cache_command()],
            on_log=_log,
            # 板端原始输出（逐终端）实时推送 + 落盘
            on_output=self._on_terminal_output,
        )
        # 暴露给 stop()：强制停止时无需等待当前步骤自然结束，直接关闭所有终端
        self._terminal_pool = pool

        async def _dropdown_nvsipl_cmd() -> None:
            """收尾：长时间前台运行的程序统一尝试正常退出，失败再中断终端。"""
            for label in pool.labels():
                shell = pool.get_existing(label)
                if shell is None or not shell.busy or shell.start_failed:
                    continue
                # 前台跟随命令没有交互菜单，发 q 只会被它忽略并白等 20 秒；
                # 交给关闭 PTY 时的挂断信号处理。
                if getattr(shell, "foreground_follow", False):
                    await _log(
                        f"[{label}] 前台跟随命令仍在运行，关闭会话时自动结束",
                        "info")
                    continue
                try:
                    await shell.send("q")
                    exit_code, out = await shell.wait_exit(timeout=20)
                    await _record(label, out)
                    if exit_code not in (0, -1):
                        await _log(f"[{label}] nvsipl 退出码 {exit_code}", "warning")
                except Exception as exc:
                    await _log(f"[{label}] 退出前台程序失败: {exc}", "warning")
                    await shell.interrupt()

        async def _drain_foreground_follow():
            """把前台跟随命令尚未被读取的输出并回执行日志。

            启动时 ``launch()`` 只读了 1.5 秒启动窗口，之后的输出实时走
            PTY 并写入终端日志，但不会自动进入 ``terminal_logs``（执行日志 /
            AI 判定输入）。收尾时一次性读取缓冲区剩余部分，避免执行日志里
            只有一行命令回显。
            """
            for label in pool.labels():
                shell = pool.get_existing(label)
                if shell is None or not getattr(
                        shell, "foreground_follow", False):
                    continue
                try:
                    out = await shell.read_until(
                        None, timeout=0.2, quiet=0.1)
                    if not out:
                        continue
                    # 程序若在启动窗口之后退出，缓冲区里会带 RC 标记行；
                    # 执行日志不需要这个内部标记。
                    pending = shell.pending_marker
                    if pending:
                        out = re.sub(
                            r'(?m)^\s*' + re.escape(pending) + r'=-?\d+\s*$',
                            '', out)
                    # 与后台模式一致：最多保留末尾 512KB，防止长时间刷屏
                    if len(out) > 524288:
                        out = "（前台跟随输出过长，仅保留末尾部分）\n" + out[-524288:]
                    await _record(
                        label, f"----- [{label}] 前台跟随命令输出 -----")
                    await _record(label, out)
                    await _log(
                        f"[{label}] 已收集前台跟随命令的剩余输出", "info")
                except Exception as exc:
                    await _log(
                        f"[{label}] 收集前台跟随命令输出失败: {exc}", "warning")

        async def _cleanup():
            """用例收尾：先收跟随输出、退出阻塞型 nvsipl，再关闭会话。

            前台跟随命令不做 kill，关闭 PTY 时由板端挂断退出；
            它的输出已经实时推送并落盘。
            """
            try:
                await _drain_foreground_follow()
                await _dropdown_nvsipl_cmd()
            finally:
                await pool.close_all()
                if self._terminal_pool is pool:
                    self._terminal_pool = None

        capture_idx = 0

        async def _apply_step_wait(step, label: str = "", shell=None,
                                   skip_if_ended: bool = False):
            """步骤后按「等待N秒」等待；板端前台程序提前结束时立即返回。

            等待期间若有终端的前台程序（nvsipl_camera 等）已经退出——包括
            板端故障导致的异常退出——不再空等满配置时长：回收其退出码与
            剩余输出，后续交互输入步骤也会因 ``start_failed`` 直接跳过。
            ``skip_if_ended`` 表示本步骤启动的前台程序在等待前就已结束。
            """
            nonlocal last_exit_code
            result = await self._wait_step_delay(
                case, step, shell=shell,
                shells=self._pool_foreground_shells(pool),
                skip_if_ended=skip_if_ended)
            if not result.exited_early:
                return result
            if result.exit_code not in (None, 0):
                last_exit_code = result.exit_code
            if result.output:
                await _record(result.label or label, result.output)
            elif result.label:
                await _record(
                    result.label,
                    f"----- [{result.label}] 前台程序已结束 "
                    f"(exit_code={result.exit_code}) -----")
            return result

        # 循环控制：repeat / repeat_stream 通过回跳 pc 实现，不复制步骤列表。
        # 计数器键为「循环指令自身的位置」，因此回跳后再次到达同一指令时可判断轮数。
        loop_rounds: dict = {}
        stream_rounds: dict = {}
        pc = 0
        total = len(steps)
        while pc < total:
            if self._stop:
                await _log("执行被用户停止", "warning")
                break

            step = steps[pc]
            index = pc + 1
            label = step.terminal or "终端A"

            try:
                if step.kind == "wait":
                    await self._send_progress(self._step_progress_message(
                        "正在等待", index, total))
                    await _apply_step_wait(step)
                    pc += 1
                    continue

                if step.kind == "skip":
                    await _log(step.description, "info")
                    await _apply_step_wait(step)
                    pc += 1
                    continue

                if step.kind == "manual":
                    await _log(f"需人工操作：{step.description}（已跳过自动执行）", "warning")
                    await _apply_step_wait(step)
                    pc += 1
                    continue

                if step.kind in ("enter_dir", "cd"):
                    await self._send_progress(self._step_progress_message(
                        "正在切换目录", index, total, step.command))
                    shell = await pool.get(label)
                    if not await _wait_foreground_exit(
                            shell, label, step, f"cd {step.command}"):
                        last_exit_code = -1
                        await _apply_step_wait(step, label, shell)
                        pc += 1
                        continue
                    exit_code, out = await shell.set_cwd(step.command)
                    await _record(label, out)
                    if exit_code != 0:
                        await _log(
                            f"[{label}] 切换工作目录失败: {step.command}", "warning")
                    else:
                        await _log(f"[{label}] 切换工作目录 -> {step.command}", "info")
                    await _apply_step_wait(step, label, shell)
                    pc += 1
                    continue

                if step.kind == "confirm":
                    ok = await self.ws.request_manual_confirm(step.description)
                    if not ok:
                        raise ManualConfirmFailed(
                            step.description, seq_outputs)
                    await _apply_step_wait(step, label)
                    pc += 1
                    continue

                if step.kind == "repeat":
                    # 「重复2-4步骤」默认再执行一次（共 2 轮）；
                    # 「重复2-4步骤 10次」中的 N 为总轮数（含首次执行），
                    # 与「反复起流N次」的语义保持一致。
                    # 计数器按指令自身位置记录：未达到总轮数时回跳块首，
                    # 达到后顺序越过（不再回跳），避免无限循环。
                    start_num, end_num = self._parse_repeat_range(step.command)
                    rounds_total = int(getattr(step, "repeat_count", 0) or 2)
                    if rounds_total <= 1:
                        await _log(
                            f"重复次数为 {rounds_total}，无需回跳，已按普通步骤执行",
                            "info")
                        pc += 1
                        continue
                    target = self._find_pc_by_step_num(steps, start_num)
                    if target is None or target >= pc:
                        await _log(
                            f"重复指令范围无效（{step.command}），已跳过", "warning")
                        pc += 1
                        continue
                    done = loop_rounds.get(pc, 0)
                    if done >= rounds_total - 1:
                        loop_rounds.pop(pc, None)
                        pc += 1
                        continue
                    loop_rounds[pc] = done + 1
                    if rounds_total == 2:
                        await _log(
                            f"重复执行步骤 {start_num}-{end_num} 一次", "info")
                    else:
                        await _log(
                            f"重复执行步骤 {start_num}-{end_num}"
                            f"（第 {done + 2}/{rounds_total} 轮）", "info")
                    pc = target
                    continue

                if step.kind == "repeat_stream":
                    # 「反复起流 N 次」：回到起流命令重新起流，
                    # 每轮结束后顺序回到本指令判断剩余轮数。
                    count = int(step.command) if step.command.isdigit() else 1
                    target = self._find_previous_nvsipl_pc(steps, pc)
                    if target is None:
                        await _log("反复起流指令前没有可重复的起流命令，已跳过", "warning")
                        pc += 1
                        continue
                    done = stream_rounds.get(pc, 0)
                    if done >= count - 1:
                        stream_rounds.pop(pc, None)
                        pc += 1
                        continue
                    stream_rounds[pc] = done + 1
                    await _log(
                        f"反复起流 第 {done + 2}/{count} 轮", "info")
                    pc = target
                    continue

                if step.kind == "command":
                    await self._send_progress(self._step_progress_message(
                        "正在执行命令", index, total, step.command))
                    shell = await pool.get(label)
                    # 该终端还有前台程序在跑时，命令会被它当成交互输入吞掉，
                    # 退出码标记不会回显（详见 _wait_foreground_exit）。
                    if not await _wait_foreground_exit(
                            shell, label, step, step.command):
                        last_exit_code = -1
                        # 命令未执行（终端被前台程序占用）：仍按步骤配置等待，
                        # 期间前台程序若退出会提前结束等待。
                        await _apply_step_wait(step, label, shell)
                        pc += 1
                        continue
                    shell_cmd = self._prepare_step_command(
                        step.command, capture_idx)
                    is_nvsipl = CommandParser.is_nvsipl_camera_command(step.command)
                    blocking = CommandParser.is_blocking_nvsipl(step.command)
                    if is_nvsipl:
                        # 只有 nvsipl_camera 需要按出图次数区分拍照文件名前缀
                        capture_idx += 1
                    last_cmd = shell_cmd
                    seq_outputs.append(f"$ [{label}] {shell_cmd}")
                    await _log(f"[{label}] 执行: {shell_cmd}", "info")
#                    await _record(label, f"$ {shell_cmd}")

                    # 本步骤启动的前台程序是否在等待开始前就已结束
                    # （启动失败 / 启动窗口内自行跑完）：此时不必再等配置时长。
                    foreground_ended = False

                    if (bool(getattr(step, "force_follow", False))
                            or CommandParser.is_follow_command(step.command)):
                        # 跟随型命令：直接在前台启动，输出实时走 PTY；
                        # 执行器只等一个很短的启动窗口就继续，不跟踪进程。
                        start_exit, out = await shell.launch(
                            shell_cmd, timeout=1.5)
                        await _record(label, out)
                        if start_exit is not None:
                            # 启动窗口内就退出：命令不存在 / 权限不足，或
                            # 跟随条件很快结束（如日志文件不存在）。
                            shell.foreground_follow = False
                            foreground_ended = True
                            if start_exit != 0:
                                last_exit_code = start_exit
                            await _log(
                                f"[{label}] 前台跟随命令已退出: "
                                f"exit_code={start_exit}", "warning")
                        else:
                            shell.foreground_follow = True
                            await _log(
                                f"[{label}] 前台跟随命令已启动，输出实时显示；"
                                f"执行器不等待其结束，该终端后续步骤将跳过",
                                "info")
                    elif blocking:
                        # 该终端可能刚结束前台跟随；即将启动 nvsipl，恢复交互语义
                        shell.foreground_follow = False
                        # 阻塞型前台程序：启动后立即返回，后续步骤继续注入交互
                        start_exit, out = await shell.launch(
                            shell_cmd, timeout=25,
                            stop_pattern=r"Enter\s+'gc|" + _REAL_FPS_PATTERN)
                        await _record(label, out)
                        if start_exit is not None:
                            # 程序在启动窗口内就已退出：命令不存在 / 无执行权限 /
                            # 路径写错等。后续交互输入已无意义，直接标记失败。
                            foreground_ended = True
                            if start_exit != 0:
                                last_exit_code = start_exit
                            elif last_exit_code == 0:
                                last_exit_code = 1
                            await _log(
                                f"[{label}] 前台程序启动失败: exit_code={start_exit}，"
                                f"后续交互步骤将跳过\n{out[-200:]}", "error")
                        elif _nvsipl_has_real_error(out, is_fault_test=is_fault_test):
                            shell.start_failed = True
                            last_exit_code = 1
                            await _log(
                                f"[{label}] nvsipl 启动失败: {out[-200:]}", "error")
                        else:
                            await _log(f"[{label}] 前台程序已启动", "info")
                    else:
                        exit_code, out = await shell.run(
                            shell_cmd, timeout=self._command_timeout(step))
                        last_exit_code = exit_code
                        await _record(label, out)
                        key_lines = self._extract_key_output_lines(out)
                        if key_lines:
                            await _log(f"[{label}] 命令关键输出:\n{key_lines}", "info")
                        if exit_code != 0:
                            await _log(
                                f"[{label}] 命令返回码非0: exit_code={exit_code}",
                                "warning")

                    # 前台程序已结束（启动失败/启动窗口内退出）时不再空等；
                    # 仍在运行时等待期间一旦退出也会提前结束（见 _wait_step_delay）。
                    await _apply_step_wait(
                        step, label, shell, skip_if_ended=foreground_ended)
                    pc += 1
                    continue

                if step.kind == "nvsipl_input":
                    shell = await pool.get(label)
                    if shell.start_failed:
                        # 前台程序已退出（启动失败或自行跑完），交互输入不可能
                        # 有结果，直接跳过，不再逐个等满超时。
                        await _log(
                            f"[{label}] 前台程序未在运行（已退出或启动失败），"
                            f"跳过交互输入: {step.command}", "warning")
                        await _apply_step_wait(step, label)
                        pc += 1
                        continue
                    if getattr(shell, "foreground_follow", False):
                        # 前台跟随命令没有交互菜单，输入会被它当普通 stdin
                        # 吞掉或忽略；直接跳过，避免误发到 slog2info/tail。
                        await _log(
                            f"[{label}] 前台跟随命令占用该终端，"
                            f"跳过交互输入: {step.command}", "warning")
                        await _apply_step_wait(step, label, shell)
                        pc += 1
                        continue
                    sub_cmds = [
                        s.strip() for s in step.command.split(";") if s.strip()
                    ]
                    # 默认所有交互输入发送后只收一小段输出就继续；
                    # 只有步骤里显式写了「等待输出」时才按特征输出/超时阻塞。
                    wait_for_output = bool(getattr(step, "expect_pattern", ""))
                    for sub_index, sub_cmd in enumerate(sub_cmds):
                        await self._send_progress(self._step_progress_message(
                            "正在发送交互输入", index, total, sub_cmd))
                        await _log(f"[{label}] 发送: {sub_cmd}", "info")
                        seq_outputs.append(f"$ [{label}] {sub_cmd}")
#                        await _record(label, f"$ {sub_cmd}")

                        if sub_cmd.lower() == "q":
                            if not shell.busy and shell.pending_marker is None:
                                # 前台程序已不在运行：再发 q 只会被 shell 当成
                                # 命令执行（报错）并白等一段超时，直接忽略。
                                await _log(
                                    f"[{label}] 前台程序未在运行，忽略 q", "warning")
                                continue
                            # 退出前台程序，等待其退出并回收退出码
                            await shell.send("q")
                            exit_code, out = await self._with_wait_countdown(
                                shell.wait_exit(
                                    timeout=20,
                                    stop_pattern=r"Deinit|quit|exit"),
                                20,
                                f"[{label}] 正在等待前台程序退出",
                            )
                            if exit_code not in (0, -1):
                                last_exit_code = exit_code
                            await _record(label, out)
                            continue

                        key = self._nvsipl_input_key(sub_cmd)
                        pattern, timeout_sec = _NVSIPL_INPUT_EXPECT.get(
                            key, (None, 8.0))

                        # 步骤文本里显式写了「等待输出 / 超时」时，覆盖查表默认值。
                        # 仅作用于该步骤的最后一个交互子命令，表示整步的完成条件。
                        if (sub_index == len(sub_cmds) - 1
                                and getattr(step, "expect_pattern", "")):
                            expect_pattern = step.expect_pattern
                            pattern = (
                                expect_pattern
                                if getattr(step, "expect_is_regex", False)
                                else re.escape(expect_pattern)
                            )
                            if getattr(step, "expect_timeout", None) is not None:
                                timeout_sec = float(step.expect_timeout)
                            await _log(
                                f"[{label}] 等待输出: {expect_pattern}"
                                f"（超时 {timeout_sec:g} 秒）", "info")

                        if shell.busy:
                            # 前台程序仍在运行：输入直接写进它的 stdin（不追加 RC 标记）。
                            # 等待条件里并入启动时挂起的 RC 标记：程序若中途退出，
                            # 标记出现就立即返回，不再空等整段超时。
                            pending = shell.pending_marker
                            wait_pattern = pattern
                            if pending:
                                marker_re = re.escape(pending) + r"=-?\d+"
                                wait_pattern = (
                                    f"{marker_re}|{pattern}"
                                    if pattern else marker_re)
                            await shell.send(sub_cmd)
                            if not wait_for_output:
                                # 默认：只收极短的一段输出（约 0.2 秒静默即返回），
                                # 用来捕获立即打印的内容和前台程序的退出标记；
                                # 输出未读完的部分会留给后续步骤读取，不会丢。
                                out = await shell.read_until(
                                    wait_pattern, timeout=0.5, quiet=0.2)
                                await _log(
                                    f"[{label}] 已发送（不等待输出，继续下一步）",
                                    "info")
                            else:
                                out = await self._with_wait_countdown(
                                    shell.read_until(
                                        wait_pattern, timeout=timeout_sec,
                                        quiet=None if pattern else 1.0),
                                    timeout_sec,
                                    f"[{label}] 正在等待输出（最多 "
                                    f"{self._format_wait(timeout_sec)}）",
                                )
                            exited = (
                                re.search(re.escape(pending) + r"=(-?\d+)", out)
                                if pending else None)
                            if exited:
                                exit_code = int(exited.group(1))
                                shell.mark_foreground_exited(exit_code)
                                if exit_code != 0:
                                    last_exit_code = exit_code
                                await _record(label, out)
                                await _log(
                                    f"[{label}] 前台程序已退出: exit_code={exit_code}，"
                                    f"跳过剩余交互输入", "error")
                                break
                        else:
                            # 前台程序已退出（或该终端当前是普通 shell）：
                            # 按普通命令执行，保证退出码可回收
                            exit_code, out = await shell.run(
                                sub_cmd, timeout=timeout_sec)
                            if exit_code != 0:
                                last_exit_code = exit_code
                        await _record(label, out)
                        if key == "gc":
                            if _has_real_fps(out):
                                await _log(f"[{label}] 出帧正常", "info")
                            elif wait_for_output:
                                await _log(
                                    f"[{label}] gc 后未检测到帧率输出", "warning")
                    await _apply_step_wait(step, label, shell)
                    pc += 1
                    continue

                # 未知类型：记录后跳过，不中断用例
                await _log(f"未处理的步骤类型 {step.kind}，已跳过", "warning")
                pc += 1

            except ManualConfirmFailed:
                await _cleanup()
                raise
            except (OSError, EOFError) as exc:
                # 终端断开：重建该终端后继续，避免单点故障拖垮整条用例
                await _log(f"[{label}] 终端异常: {exc}，尝试重建会话", "warning")
                try:
                    await pool.get(label)
                except Exception as rebuild_err:
                    await _log(
                        f"[{label}] 重建会话失败: {rebuild_err}", "error")
                    last_exit_code = -1
                    pc += 1
                    continue
                pc += 1

        await _cleanup()

        # 日志按终端分组，判定输入按时间序（seq_outputs 已带终端标记）
        blocks = []
        for label, chunks in terminal_logs.items():
            blocks.append(f"===== {label} =====\n" + "\n".join(c for c in chunks if c))
        terminal_log = "\n\n".join(blocks)
        seq_raw = "\n".join(seq_outputs)
        # 循环轮数（四种循环指令的最大完成轮数），供判据前置校验（oracle_gate）使用
        loop_total = max(
            [0] + [int(v) + 1 for v in loop_rounds.values()]
            + [int(v) + 1 for v in stream_rounds.values()])
        return (seq_outputs, last_exit_code, last_cmd, terminal_log,
                {"loop_rounds": loop_total or None})

    @staticmethod
    def _pool_foreground_shells(pool) -> list:
        """列出当前仍在前台运行程序的终端（等待期间用于监听提前结束）。

        只包含 ``busy`` 且有挂起退出码标记的会话：这些终端上的程序（如
        nvsipl_camera）随时可能因板端故障退出，等待应立即结束。
        """
        shells = []
        if pool is None:
            return shells
        for label in pool.labels():
            shell = pool.get_existing(label)
            if shell is None or not getattr(shell, "busy", False):
                continue
            if shell.pending_marker is None:
                continue
            shells.append(shell)
        return shells

    @staticmethod
    def _pipeline_uses_grep(cmd: str) -> bool:
        """命令的某个管道段是否以 grep/egrep/fgrep 开头。"""
        return any(
            re.match(r'((?:e|f)?grep)(\s+)', part.lstrip())
            for part in cmd.split("|")
        )

    @classmethod
    def _force_line_buffered(cls, cmd: str) -> str:
        """给每个管道段开头的 grep 注入 ``--line-buffered``。

        只动段首 token，``echo grep``/文件名里的 grep 不会被误改；
        其余文本原样保留（引号内的 ``|`` 不受影响）。
        """
        parts = cmd.split("|")
        for idx, part in enumerate(parts):
            body = part.lstrip()
            match = re.match(r'((?:e|f)?grep)(\s+)', body)
            if not match:
                continue
            lead = part[:len(part) - len(body)]
            parts[idx] = (
                lead + match.group(1) + " --line-buffered"
                + match.group(2) + body[match.end():])
        return "|".join(parts)

    @staticmethod
    def _follow_log_path(case, index: int) -> str:
        """后台跟随命令的板端日志路径（按用例号 + 序号保证唯一）。"""
        base = re.sub(r'[^\w.-]+', '_', getattr(case, "case_id", "") or "case")[:40]
        return f"/tmp/at_follow_{base}_{index}.log"

    @staticmethod
    def _parse_repeat_range(command: str) -> Tuple[int, int]:
        """解析重复指令的步骤范围 ``"2-4"``。"""
        match = re.match(r'(\d+)-(\d+)', (command or "").strip())
        if not match:
            return 0, 0
        return int(match.group(1)), int(match.group(2))

    @staticmethod
    def _find_pc_by_step_num(steps, step_num: int) -> Optional[int]:
        """按原始步骤编号定位程序计数器。"""
        for idx, step in enumerate(steps):
            if step.step_num >= step_num:
                return idx
        return None

    @staticmethod
    def _find_previous_nvsipl_pc(steps, pc: int) -> Optional[int]:
        """找到「反复起流」指令之前最近的起流命令位置。

        nvsipl_camera / nvsipl_multicast 都可能是「反复起流」的目标。
        """
        for idx in range(pc - 1, -1, -1):
            if CommandParser.is_nvsipl_tool_command(steps[idx].command or ""):
                return idx
        return None

    @staticmethod
    def _nvsipl_input_key(sub_cmd: str) -> str:
        """交互子命令的查表键：``gc3`` 按 ``gc`` 处理，数字参数行保留首段。

        nvsipl 菜单里的写法是 ``gc <sensor ID>``；用例里若写成 ``gc3``
        没有空格，仍按 ``gc`` 查等待输出/超时，避免落到默认 8 秒兜底。
        """
        m = re.match(r"[A-Za-z]+", sub_cmd or "")
        if m:
            return m.group(0).lower()
        return (sub_cmd or "").split()[0].lower() if sub_cmd.strip() else ""

    @staticmethod
    def _command_timeout(step) -> float:
        """单条命令的等待上限：按步骤等待时长放宽，最少 60 秒。"""
        wait = float(getattr(step, "wait_seconds", 0.0) or 0.0)
        return max(60.0, wait + 30.0)

    @staticmethod
    def _foreground_exit_timeout(step) -> float:
        """等待前台程序自行退出的上限。

        自退型前台程序（如 ``--writeFrames N``）通常几秒内结束，
        默认 15 秒足够；步骤上标注「等待N秒」时按标注放宽，
        给大批量出帧留出时间。
        """
        wait = float(getattr(step, "wait_seconds", 0.0) or 0.0)
        return max(15.0, wait + 15.0)

    def _sudo_cache_command(self) -> str:
        """生成缓存 sudo 凭证的命令（持久会话内只需执行一次）。"""
        import shlex
        if not self.ssh or not hasattr(self.ssh, "config"):
            return ""
        config = self.ssh.config
        password = (getattr(config, "target_password", "")
                    or getattr(config, "password", ""))
        if not password:
            return ""
        escaped = shlex.quote(password)
        return f"echo {escaped} | sudo -S -v 2>/dev/null; true"

    def _prepare_step_command(self, command: str, capture_idx: int) -> str:
        """命令改写链：引号归一 → 路径覆盖 → sudo 注入 → 拍照命名。"""
        shell_cmd = self._normalize_quotes(command)
        shell_cmd = self._apply_nito_override(shell_cmd)
        shell_cmd = self._apply_image_path_override(shell_cmd)

        # 持久会话中 stdin 仍是 PTY；凭证已在终端建立时缓存过，
        # 这里只把 sudo 换成 sudo -n，避免每条命令都重复注入密码
        shell_cmd = self._apply_sudo_password(shell_cmd, pty_mode=True)
        # pty_mode 会前置「echo <pwd> | sudo -S -v 2>/dev/null; 」缓存凭证，
        # 该动作已由 _sudo_cache_command 在各终端建立时完成，这里去掉重复部分。
        shell_cmd = re.sub(
            r'^echo\s+(?:\'[^\']*\'|"[^"]*"|\S+)\s*\|\s*sudo -S -v 2>/dev/null;\s*',
            '', shell_cmd)
        if CommandParser.is_nvsipl_camera_command(shell_cmd):
            shell_cmd = self._inject_capture_name(
                shell_cmd, capture_idx, ["default", "rotate"])
        return shell_cmd

    @staticmethod
    def _normalize_quotes(cmd: str) -> str:
        """Replace Chinese/fullwidth quotes with ASCII equivalents."""
        cmd = cmd.replace('“', '"').replace('”', '"')
        cmd = cmd.replace('‘', "'").replace('’', "'")
        cmd = cmd.replace('＂', '"')
        cmd = cmd.replace('「', '"').replace('」', '"')
        return cmd

    @staticmethod
    def _build_evidence_summary(result, passed: Optional[bool], is_fault_test: bool = False) -> str:
        """从执行结果和匹配原因中提取关键证据摘要。

        生成格式: [Pass/Fail/待确认] 判定依据 | 关键输出行
        若由 AI 判定，展示 AI 判定状态、理由与证据明细。
        用于前端展示和 Excel 回写，使判定依据一目了然。
        """
        import re

        status_label = "[Pass]" if passed is True else ("[待确认]" if passed is None else "[Fail]")
        # 实际结果文本不展示命令回显（命令仅保留在日志文件中）
        actual = ExecutorAdapter._strip_command_echoes(result.actual_output or "")
        reason = result.match_reason or ""
        error_msg = result.error_msg or ""

        # --- Part 1: 判定依据（AI 优先，其次 match_reason）---
        reason_summary = ""
        ai_judged = getattr(result, "ai_judged", False)
        ai_reason = getattr(result, "ai_reason", "") or ""
        if ai_judged:
            ai_status = getattr(result, "ai_status", "") or ""
            reason_text = ai_reason or "(AI 未提供文字说明)"
            evidence = [
                str(item).strip()
                for item in (getattr(result, "ai_evidence", []) or [])
                if str(item).strip()
            ]
            summary = f"{status_label} [AI判定] {ai_status} 判定依据: {reason_text}"
            if evidence:
                summary += "\nAI证据:\n" + "\n".join(f"- {line}" for line in evidence)
            return summary[:2000]
        elif passed is not True and error_msg:
            # 执行异常直接用 error_msg
            reason_summary = error_msg[:150]
        elif reason:
            reason_items = reason.split("; ")
            key_parts = []
            for item in reason_items:
                # 跳过冗余/无信息量条目
                if "跳过" in item or "已由帧率" in item:
                    continue
                if passed and ("OK" in item or "无严重错误" in item):
                    continue
                # Pass 时跳过"忽略退出码"类降级信息（已通过就不需要展示）
                if passed and "忽略退出码" in item:
                    continue
                # 保留帧同步结果
                if "帧同步检测" in item:
                    key_parts.append(item)
                # 保留帧率相关
                elif "帧率" in item or "Frame rate" in item or "fps" in item.lower():
                    key_parts.append(item)
                # 保留匹配率
                elif "匹配率" in item:
                    key_parts.append(item)
                # 保留错误信息（仅 Fail 时）
                elif not passed and ("错误" in item or "Fail" in item or "非0" in item):
                    key_parts.append(item)
                # 保留匹配成功的关键字列表（Pass 时有意义）
                elif passed and "匹配成功" in item:
                    key_parts.append(item)
            reason_summary = " | ".join(key_parts[:3]) if key_parts else reason_items[0][:100]

        # --- Part 2: 关键输出行（来自 actual_output）---
        evidence_lines = []
        interactive_output_lines = []
        if actual:
            output_lines = actual.split('\n')

            # 检测是否含 nvsipl 交互命令的有效输出（ed/al/ro/cm/th/df 查询结果）
            # 这类输出本身就是完整证据，应尽量保留
            in_interactive_block = False
            for line in output_lines:
                stripped = line.strip()
                if not stripped:
                    continue
                # 跳过 PTY 噪音行
                if stripped.startswith("Enter '") or "Frame rate" in stripped:
                    in_interactive_block = False
                    continue
                if stripped in ('-', 'Output', 'gc 0', 'q'):
                    continue
                # 保留轮次标记
                if re.match(r'^=+\s*第\d+/\d+轮\s*=+$', stripped):
                    interactive_output_lines.append(stripped)
                    continue
                # 识别交互命令输出的起始特征
                if re.search(
                    r'(belongs to|Camera Intrinsic|Serial Number|Module Name|'
                    r'eeprom|EEPROM|Readout|readout_time|'
                    r'Image Width|Image Height|Polynom|RMS ERROR|MAE ERROR|'
                    r'Horizontal|Vertical|active_[wh]|active\s*=|'
                    r'HW Version|OEM Part|Linear\s+[CDE]\b|'
                    r'Center [XY]|Start [XY]|Spec/Meas|Model\s*=|'
                    r'Sensor ID\s+\d+|temperature|histogram|'
                    r'fault|detect|link|Link)',
                    stripped, re.IGNORECASE
                ):
                    in_interactive_block = True
                    interactive_output_lines.append(stripped)
                elif in_interactive_block:
                    # 继续收集同一块内容
                    interactive_output_lines.append(stripped)

            if interactive_output_lines:
                # 有交互命令的有效输出 → 直接作为证据
                # 多轮时保留更多行确保每轮数据都包含
                has_multi_round = any('轮' in l for l in interactive_output_lines[:5])
                max_evidence = 100 if has_multi_round else 50
                evidence_lines = interactive_output_lines[:max_evidence]
            elif is_fault_test:
                # 故障测试：完整截取含 ERROR/FAULT/error 的行作为证据
                # 这些 error 是预期行为，需要在结果中展示
                error_lines = []
                for line in output_lines:
                    stripped = line.strip()
                    if not stripped:
                        continue
                    if stripped.startswith("Enter '") or stripped in ('-', 'Output', 'gc 0', 'q'):
                        continue
                    # 提取含 ERROR/FAULT/fault/error 的行（故障报出证据）
                    if re.search(r'(ERROR|FAULT|error|fault)', stripped, re.IGNORECASE):
                        error_lines.append(stripped)
                    # 也保留帧率行
                    elif re.search(r'rate\s*\(fps\)\s*:\s+[\d.]+', stripped):
                        error_lines.append(stripped)
                if error_lines:
                    evidence_lines = error_lines[:30]  # 故障测试允许更多 error 行
                else:
                    # 没找到 error 行，取输出尾部
                    tail = [l.strip() for l in output_lines[-15:] if l.strip()]
                    evidence_lines = tail[-10:]
            elif passed:
                # Pass: 提取帧率行、像素信息、成功标志、生成文件、Sensor统计
                for line in output_lines:
                    stripped = line.strip()
                    if not stripped:
                        continue
                    # 帧率行（兼容 PTY 截断，如 "e rate (fps): 29.5"）
                    if re.search(r'rate\s*\(fps\)\s*:\s+[\d.]+', stripped):
                        evidence_lines.append(stripped)
                    elif re.search(r'(Vertical|horizontal|active_[wh]|active\s*=|pixel)',
                                   stripped, re.IGNORECASE):
                        evidence_lines.append(stripped)
                    # 生成文件路径
                    elif re.search(r'\.(raw|yuv|png|jpg|bmp|h264|hevc)\b', stripped):
                        evidence_lines.append(stripped)
                    # 成功标志
                    elif re.search(r'(SUCCESS|success|PASSED|streaming started)', stripped):
                        evidence_lines.append(stripped)
                    # Sensor 统计行（Frame captured / drops）
                    elif re.search(r'Frame captured:\s+\d+', stripped):
                        evidence_lines.append(stripped)
                    # 文件检查/文件数量检查结果
                    elif re.search(r'\[文件(?:检查|数量检查)\]', stripped):
                        evidence_lines.append(stripped)
                    if len(evidence_lines) >= 8:
                        break
                # 如果没提取到特征行，取输出的前几行作为证据
                if not evidence_lines:
                    for line in output_lines[:10]:
                        stripped = line.strip()
                        if stripped and not stripped.startswith("Enter '"):
                            evidence_lines.append(stripped)
                            if len(evidence_lines) >= 5:
                                break
            else:
                # Fail: 先提取 fps 行（帧率检测失败时直接展示实际 fps 数据）
                fps_evidence = []
                for line in output_lines:
                    stripped = line.strip()
                    if not stripped:
                        continue
                    if re.search(r'rate\s*\(fps\)\s*:\s+[\d.]+', stripped):
                        fps_evidence.append(stripped)
                if fps_evidence:
                    evidence_lines.extend(fps_evidence[:6])

                # 再提取错误行及上下文
                for idx, line in enumerate(output_lines):
                    stripped = line.strip()
                    if not stripped:
                        continue
                    if re.search(r'(ERROR|FAIL|failed|timeout|crash|abort|异常|失败)',
                                 stripped, re.IGNORECASE):
                        evidence_lines.append(stripped)
                        if idx + 1 < len(output_lines) and output_lines[idx + 1].strip():
                            evidence_lines.append(output_lines[idx + 1].strip())
                        if len(evidence_lines) >= 10:
                            break
                # 如果没找到明显错误行也没有 fps 行，取输出尾部几行
                if not evidence_lines:
                    tail_lines = [l.strip() for l in output_lines[-10:] if l.strip()]
                    evidence_lines = tail_lines[-5:]

        # --- 组装 ---
        parts = []
        # 如果有交互命令有效输出，reason_summary 中仅含"返回码OK"这种通用信息就省略
        if reason_summary:
            is_generic_reason = all(
                k in reason_summary for k in ['OK']
            ) and '帧' not in reason_summary and '匹配' not in reason_summary
            if not (interactive_output_lines and is_generic_reason):
                parts.append(reason_summary)
        if evidence_lines:
            parts.append("\n".join(evidence_lines))

        if parts:
            summary = f"{status_label} {' | '.join(parts)}"
        else:
            # 兜底
            fallback = actual[:300] if actual else reason[:300]
            summary = f"{status_label} {fallback}"

        # 对于含有交互命令有效输出的用例，允许更长的摘要；多轮时更大
        has_multi_round = any('轮' in l for l in interactive_output_lines[:5])
        if has_multi_round:
            max_len = 2000
        elif interactive_output_lines:
            max_len = 1000
        elif is_fault_test:
            max_len = 1500  # 故障测试需要展示完整 error log
        else:
            max_len = 500
        return summary[:max_len]

    def _apply_nito_override(self, cmd: str) -> str:
        """如果启用了 nito 路径覆盖，替换命令中的 --nito 参数路径。

        替换规则：
        - --nito ./ → --nito /configured/path
        - --nito ./some/relative → --nito /configured/path
        - --nito /old/path → --nito /configured/path
        """
        import re
        if not self.workspace:
            return cmd
        if not getattr(self.workspace, "nito_override_enabled", False):
            return cmd
        nito_path = getattr(self.workspace, "nito_override_path", "")
        if not nito_path:
            return cmd
        # 确保路径以 / 结尾（--nito 要求目录路径）
        if not nito_path.endswith('/'):
            nito_path += '/'
        # 替换 --nito 后面的路径参数
        cmd = re.sub(r'--nito\s+\S+', f'--nito {nito_path}', cmd)
        return cmd

    def _apply_image_path_override(self, cmd: str) -> str:
        """如果启用了 image 存储路径，替换命令中 -f 参数后的路径。

        识别 -f ./path/ 或 -f /some/path/ 并替换为配置的 image 存储路径。
        """
        import re
        if not self.workspace:
            return cmd
        if not getattr(self.workspace, "image_storage_enabled", False):
            return cmd
        image_path = getattr(self.workspace, "image_storage_path", "")
        if not image_path:
            return cmd
        # 确保路径以 / 结尾
        if not image_path.endswith("/"):
            image_path += "/"
        # 替换 -f 后面的路径参数
        cmd = re.sub(r'-f\s+\S+', f'-f {image_path}', cmd)
        return cmd

    @staticmethod
    def _inject_capture_name(cmd: str, capture_idx: int, names: list) -> str:
        """在 nvsipl -f 路径末尾补充文件名前缀以区分多次拍照。

        规则：
        - -f /path/dir/  (以 / 结尾，无文件名前缀) → -f /path/dir/default 或 -f /path/dir/rotate
        - -f /path/dir/prefix (已有前缀，不以 / 结尾) → 不修改
        - 无 -f 参数 → 不修改
        """
        import re
        m = re.search(r'-f\s+(\S+)', cmd)
        if not m:
            return cmd
        f_path = m.group(1)
        # 仅当路径以 / 结尾（无前缀）时补充
        if f_path.endswith('/'):
            name = names[capture_idx] if capture_idx < len(names) else f"shot{capture_idx + 1}"
            new_path = f_path + name
            cmd = cmd[:m.start(1)] + new_path + cmd[m.end(1):]
        return cmd

    async def _ensure_image_storage_path(self, case_id: str):
        """执行前检查板端 image 存储路径是否存在，不存在则创建。"""
        if not self.workspace:
            return
        if not getattr(self.workspace, "image_storage_enabled", False):
            return
        image_path = getattr(self.workspace, "image_storage_path", "")
        if not image_path:
            return
        try:
            mkdir_cmd = f"mkdir -p {image_path}"
            exit_code, _, _ = await self._ssh_execute(mkdir_cmd, timeout=10)
            if exit_code == 0:
                await self.ws.send_log(
                    f"[{case_id}] 板端 image 存储路径已就绪: {image_path}", "info")
            else:
                await self.ws.send_log(
                    f"[{case_id}] 创建 image 路径失败，尝试 sudo", "warning")
                sudo_mkdir = f"echo {self._get_sudo_password()} | sudo -S mkdir -p {image_path}"
                await self._ssh_execute(sudo_mkdir, timeout=10)
        except Exception as e:
            await self.ws.send_log(f"[{case_id}] 检查 image 路径异常: {e}", "warning")

    def _get_sudo_password(self) -> str:
        """获取 sudo 密码。"""
        import shlex
        if self.ssh and hasattr(self.ssh, 'config'):
            pwd = getattr(self.ssh.config, 'target_password', '') or getattr(self.ssh.config, 'password', '')
            return shlex.quote(pwd)
        return "''"

    def _apply_sudo_password(self, cmd: str, pty_mode: bool = False) -> str:
        """对含 sudo 的命令自动注入密码。

        策略：
        - pty_mode=True（PTY 交互模式）：先 echo pwd | sudo -S -v 缓存凭证，
          然后 sudo -n <cmd>，这样 cmd 的 stdin 仍是 PTY（可接收交互输入），
          不会因管道 stdin 残留导致 nvsipl 菜单循环打印。
        - 简单命令（无管道到 sudo 前）：echo pwd | sudo -S <cmd>
        - 管道命令（如 { ... } | sudo <cmd>）：用 sudo -S sh -c 包裹整体
        """
        import re
        import shlex
        if not re.search(r'\bsudo\b', cmd):
            return cmd
        password = ""
        if self.ssh and hasattr(self.ssh, 'config'):
            config = self.ssh.config
            password = getattr(config, 'target_password', '') or getattr(config, 'password', '')
        if not password:
            return cmd
        escaped_pwd = shlex.quote(password)

        if pty_mode:
            # PTY 模式：先缓存 sudo 凭证，再用 -n（non-interactive）执行
            # 这样 nvsipl_camera 的 stdin 保持为 PTY，可接收 gc/q 等交互输入
            prefix = f"echo {escaped_pwd} | sudo -S -v 2>/dev/null; "
            cmd = re.sub(r'\bsudo\s+', 'sudo -n ', cmd)
            return prefix + cmd

        # 检测是否为「输入管道 | sudo cmd」的形式（如 { echo ...; } | sudo nvsipl）
        pipe_to_sudo = re.match(r'^(.+\|)\s*sudo\s+(.+)$', cmd)
        if pipe_to_sudo:
            # 管道形式：把 sudo 替换为 sudo -S，并在管道前通过子 shell 注入密码
            # 用 "echo pwd | sudo -S -v" 先缓存凭证，然后用 sudo -n 执行
            prefix = f"echo {escaped_pwd} | sudo -S -v 2>/dev/null; "
            cmd = re.sub(r'\bsudo\s+', 'sudo -n ', cmd)
            return prefix + cmd

        # 普通命令：echo pwd | sudo -S <rest>
        cmd = re.sub(r'\bsudo\s+', f'echo {escaped_pwd} | sudo -S ', cmd)
        return cmd

    @staticmethod
    def _extract_key_output_lines(output: str, max_lines: Optional[int] = None) -> str:
        """Extract key diagnostic lines from command output.

        默认不限制关键行数量；显式传入 ``max_lines`` 时才截断并追加汇总提示。
        """
        import re as _re
        if not output:
            return ""
        key_patterns = [
            r"Frame rate",
            r"SUCCESS",
            r"FAIL",
            r"Error|error|ERROR",
            r"Segmentation fault",
            r"terminate called",
            r"Frame captured",
            r"Frame drops:\s*[1-9]",
            r"Init.*current local time",
            r"Deinit.*current local time",
            r"Cannot bind",
            r"\.raw|\.yuv|\.jpg|\.png",
            r"[Rr]eadout",
            r"[Aa]ction\s*[Ll]ine",
            r"active_w|active_h|pixel",
            r"Disable Link|Enable Link",
        ]
        lines = output.split("\n")
        key_lines = []
        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue
            for pat in key_patterns:
                if _re.search(pat, stripped, _re.IGNORECASE):
                    key_lines.append(stripped)
                    break
            if max_lines is not None and len(key_lines) >= max_lines:
                key_lines.append(f"... (total {len(lines)} lines, showing {max_lines} key lines)")
                break
        result = "\n".join(key_lines) if key_lines else output[-300:].strip()
        # 关键行里也可能残留菜单提示（尤其是兜底的最后 300 字符）
        return ExecutorAdapter._strip_nvsipl_menu(result)

    async def _ssh_execute(self, cmd: str, timeout: int = 60, force_tty: bool = False) -> tuple:
        """把同步阻塞的 SSH 调用放到线程池，避免卡住事件循环。

        如果执行被 abort（用户停止），返回 (-1, '', 'aborted by user')。
        """
        loop = asyncio.get_event_loop()
        try:
            return await loop.run_in_executor(
                None, lambda: self.ssh.execute(cmd, timeout=timeout, force_tty=force_tty),
            )
        except Exception as e:
            if self._stop:
                return (-1, "", "执行被用户中止")
            raise

    def _image_storage_path(self) -> str:
        """返回工作区配置的板端图片存储目录（未启用时为空）。"""
        if not self.workspace:
            return ""
        if not getattr(self.workspace, "image_storage_enabled", False):
            return ""
        return (getattr(self.workspace, "image_storage_path", "") or "").rstrip("/")

    def _resolve_file_search_dirs(self, steps, base_dir: str, work_dir: str) -> list:
        """执行后文件检查目录。

        配置了 image 存储路径时：nvsipl 的 -f 已被强制改写到该目录，
        但未带 -f 的命令仍写当前目录，因此两者都查；
        未配置时只查 nvsipl 实际写入的目录（-f 指定目录；未带 -f 时为当前目录）。
        只有完全没有 nvsipl 出图目录时，才兜底查工作目录。
        """
        dirs = self._collect_image_dirs(steps, base_dir, include_work_dir=False)
        storage = self._image_storage_path()
        if storage:
            dirs.insert(0, storage)
        elif not dirs and work_dir:
            dirs.append(work_dir)

        result: list = []
        for d in dirs:
            if d and d not in result:
                result.append(d)
        return result

    @staticmethod
    def _collect_image_dirs(steps, default_remote_path: str,
                            include_work_dir: bool = True) -> list:
        """收集执行前需要清空的板端图片目录（去重、保序）。

        - nvsipl_camera 命令 ``-f`` 参数指定的出图目录；
        - include_work_dir=True 时补充当前工作目录（未配置 image 存储路径时使用）。

        ``-f`` 是「文件名前缀」而不是目录：相机实际写出
        ``<前缀>_cam_<sensor>_out_<n>.yuv``（例如 ``-f ./picture/default``
        写出 ``/storage/yxy/picture/default_cam_0_out_1.yuv``），文件落在
        前缀所在目录。以 ``/`` 结尾的 ``-f`` 会被执行器补成
        ``<目录>/default``、``<目录>/rotate`` 前缀，目录即 ``-f`` 本身；
        不以 ``/`` 结尾时目录应取前缀的父目录，否则会去搜
        ``/storage/yxy/picture/1`` 这种并不存在的目录而漏掉产物。
        """
        import posixpath

        dirs: list = []

        def _add(path: str, is_prefix: bool = False):
            path = (path or "").strip().strip("'\"")
            if not path:
                return
            path = posixpath.normpath(path)
            if is_prefix:
                # -f 值本身是文件名前缀：产物写在它的父目录
                parent = posixpath.dirname(path)
                if parent:
                    path = posixpath.normpath(parent)
            if path not in dirs:
                dirs.append(path)

        def _resolve(path: str, base: str) -> str:
            path = (path or "").strip().strip("'\"")
            if not path:
                return ""
            if path.startswith("/"):
                return posixpath.normpath(path)
            if not base:
                return posixpath.normpath(path)
            return posixpath.normpath(f"{base.rstrip('/')}/{path}")

        cur = default_remote_path or ""
        for step in steps:
            if step.kind in ("cd", "enter_dir") and step.command:
                cur = step.command
                continue
            if step.kind == "command" and CommandParser.is_nvsipl_camera_command(step.command):
                resolved_any = False
                for m in re.finditer(r'-f\s+([^\s;|&]+)', step.command or ""):
                    raw_f = m.group(1)
                    # 以 / 结尾表示配置了「目录」（执行器会再补 default/rotate
                    # 前缀）；其余写法本身就是文件名前缀，目录取父目录。
                    is_prefix = not raw_f.strip().endswith("/")
                    _add(_resolve(raw_f, cur), is_prefix=is_prefix)
                    resolved_any = True
                # 没有 -f 时 nvsipl 默认写入当前工作目录
                if not resolved_any and cur:
                    _add(cur)

        if include_work_dir and cur:
            _add(cur)
        return dirs

    async def _clear_board_images(self, case_id: str, dirs: list) -> str:
        """执行前清空板端图片产物，返回可写入用例日志的说明文本。"""
        if not dirs:
            return ""

        import shlex

        name_expr = " -o ".join(f"-iname {shlex.quote(p)}" for p in _IMAGE_OUTPUT_GLOBS)
        notes = []
        for directory in dirs:
            quoted = shlex.quote(directory)
            cmd = (
                f"if [ -d {quoted} ]; then "
                f"find {quoted} -maxdepth 1 -type f \\( {name_expr} \\) -print -delete; "
                f"fi"
            )
            deleted = 0
            try:
                exit_code, stdout, _ = await self._ssh_execute(cmd, timeout=15)
                deleted = len([ln for ln in (stdout or "").splitlines() if ln.strip()])
                if exit_code != 0:
                    # 图片可能由 sudo 运行的 nvsipl 生成（root 所有），普通用户删不掉
                    password = ""
                    if self.ssh and hasattr(self.ssh, "config"):
                        config = self.ssh.config
                        password = (getattr(config, "target_password", "")
                                    or getattr(config, "password", ""))
                    if password:
                        sudo_find = (
                            f"echo {shlex.quote(password)} | sudo -S find {quoted} "
                            f"-maxdepth 1 -type f \\( {name_expr} \\) -print -delete"
                        )
                        sudo_cmd = f"if [ -d {quoted} ]; then {sudo_find}; fi"
                        exit_code, stdout, _ = await self._ssh_execute(
                            sudo_cmd, timeout=15)
                        deleted += len([
                            ln for ln in (stdout or "").splitlines() if ln.strip()
                        ])
                    if exit_code != 0:
                        warn = (
                            f"[文件检查] 执行前清空图片目录 {directory} 失败"
                            f"（权限不足？），历史文件可能影响判定")
                        notes.append(warn)
                        await self.ws.send_log(f"[{case_id}] {warn}", "warning")
            except Exception as e:
                await self.ws.send_log(
                    f"[{case_id}] 清空图片目录失败 {directory}: {e}", "warning")
                notes.append(f"[文件检查] 执行前清空图片目录 {directory} 失败: {e}")
                continue

            note = f"[文件检查] 执行前清空图片目录 {directory}: 删除 {deleted} 个历史文件"
            notes.append(note)
            await self.ws.send_log(f"[{case_id}] {note}", "info")
        return "\n".join(notes)

    async def _check_remote_files(self, case_id: str, search_dir: str,
                                  file_ext: str,
                                  expected_text: str = "",
                                  source_sheet: str = "") -> Tuple[str, list]:
        """在板端查找本次执行生成的指定后缀文件。

        返回 ``(记录文本, 文件列表)``。记录文本包含检查命令与查询结果，
        会被写入用例日志，并随 actual_output 一起交给 AI 判定。
        expected_text 用于从预期结果中解析 YUV 分辨率。
        source_sheet 用于把下载目录按 Sheet 分开，避免不同 Sheet 里
        同 case_id 的图片互相串台。
        """
        find_cmd = (
            f"find {search_dir} -maxdepth 1 -name '*{file_ext}' "
            f"2>/dev/null | head -20"
        )
        # 日志只保留「查找命令」与「查找结果」，清空目录/退出码/下载/转换等细节
        # 只走 WebSocket 实时日志，避免用例日志过长。
        lines = [f"[文件检查] 查找: {find_cmd}"]

        try:
            await self._send_progress("正在检查生成文件")
            await self.ws.send_log(f"[{case_id}] 文件检查: {find_cmd}", "info")
            exit_code, stdout, _ = await self._ssh_execute(find_cmd, timeout=15)
        except Exception as e:
            await self.ws.send_log(f"[{case_id}] 检查文件异常: {e}", "warning")
            lines.append(f"[文件检查] 结果: 执行异常: {e}")
            return "\n".join(lines), []

        files = [f.strip() for f in (stdout or "").strip().split("\n") if f.strip()]
        if files:
            await self.ws.send_log(
                f"[{case_id}] 检测到生成文件 ({len(files)} 个): {files[:5]}", "info")
            lines.append(f"[文件检查] 结果: 找到 {len(files)} 个文件:")
            lines.extend(files)
            # 下载到后端服务器 + 删除板端文件（细节只推 WS，不写入用例日志）
            await self._download_and_cleanup_files(
                case_id, files, search_dir, expected_text,
                source_sheet=source_sheet)
        else:
            await self.ws.send_log(
                f"[{case_id}] 未检测到 {file_ext} 文件（{search_dir}）", "warning")
            lines.append("[文件检查] 结果: 未找到匹配文件")

        return "\n".join(lines), files

    async def _download_and_cleanup_files(self, case_id: str, remote_files: list,
                                          work_dir: str,
                                          expected_text: str = "",
                                          source_sheet: str = "") -> str:
        """将板端生成的图片文件 SCP 下载到后端服务器，然后删除板端文件。

        下载回来的 .yuv 会自动转换出同名 .png（首帧），方便直接查看。
        下载/删除/转换的细节只通过 WebSocket 实时日志反馈，不再写入用例日志。
        返回说明文本供调用方按需使用（当前调用方不写入日志）。

        ``source_sheet`` 非空时下载目录带 Sheet 维度
        （``<后端图片基目录>/<Sheet>/<case_id>/``），避免不同 Sheet 里重复的
        case_id 共享同一目录、导致结果 Excel 的图片串台。
        """
        if not self.workspace:
            return ""
        if not getattr(self.workspace, "image_download_enabled", False):
            return ""
        download_path = self.image_base
        if not download_path:
            return ""

        await self._send_progress(f"正在下载图片到后端服务器 ({len(remote_files)} 个文件)")

        import shlex

        from app.core.image_store import case_image_dir

        # 按 Sheet + case_id 创建本地子目录（Sheet 为空时退回旧布局）
        local_dir = case_image_dir(download_path, case_id, source_sheet)
        os.makedirs(local_dir, exist_ok=True)

        # 复用 SSHManager 的传输能力：优先 SFTP（直连/跳板机通用），
        # 必要时回退 scp（自动带跳板机 ProxyCommand）
        if not self.ssh or not hasattr(self.ssh, "download_file"):
            return ""

        downloaded = 0
        downloaded_files: list = []
        loop = asyncio.get_event_loop()
        for remote_file in remote_files:
            filename = os.path.basename(remote_file)
            local_file = os.path.join(local_dir, filename)
            try:
                await loop.run_in_executor(
                    None, lambda r=remote_file, l=local_file: self.ssh.download_file(
                        r, l, timeout=60))
                downloaded += 1
                downloaded_files.append(local_file)
            except Exception as e:
                await self.ws.send_log(
                    f"[{case_id}] 图片下载失败 {filename}: {e}", "warning")

        if downloaded > 0:
            await self.ws.send_log(
                f"[{case_id}] 已下载 {downloaded} 个文件到后端服务器: {local_dir}", "info")

            # .yuv 自动转 PNG（首帧），方便前端直接查看
            png_notes = await self._convert_yuv_to_png(
                case_id, downloaded_files, expected_text)

            # 删除板端文件（防止后续用例误判）
            rm_files = " ".join(shlex.quote(f) for f in remote_files)
            rm_cmd = f"rm -f {rm_files}"
            await self._ssh_execute(rm_cmd, timeout=10)
            await self.ws.send_log(
                f"[{case_id}] 已清理板端文件 ({len(remote_files)} 个)", "info")
            note = (
                f"[文件检查] 已下载 {downloaded} 个文件到后端服务器: {local_dir}\n"
                f"[文件检查] 已删除板端文件 {len(remote_files)} 个"
            )
            if png_notes:
                note += "\n" + "\n".join(png_notes)
            return note

        await self.ws.send_log(
            f"[{case_id}] 文件下载失败，未清理板端文件", "warning")
        return "[文件检查] 文件下载失败，未清理板端文件"

    async def _convert_yuv_to_png(self, case_id: str, local_files: list,
                                  expected_text: str = "") -> list:
        """把已下载到本机的 .yuv 首帧转成同名 .png。

        支持多条标注并按文件名 ``cam_<序号>`` 匹配：
        ``cam0：（1920x1080, uyvy）``、``cam1：（1920x1536）`` 分别作用于
        ``*_cam_0_*.yuv`` / ``*_cam_1_*.yuv``；不带序号的标注作为默认，
        作用于未命中序号的 .yuv。分辨率取标注，取不到时按文件大小推断；
        像素格式取标注，未标注时自动识别，标注格式转换失败会回退自动识别。
        转换模块不可用时只告警，不影响用例判定。
        转换结果只通过 WebSocket 实时日志反馈，不再写入用例日志。
        """
        yuv_files = [p for p in local_files if p.lower().endswith(".yuv")]
        if not yuv_files:
            return []

        try:
            from app.core import yuv2img
        except Exception as exc:
            msg = f"[图片转换] 转换模块不可用，已跳过 YUV->PNG: {exc}"
            await self.ws.send_log(f"[{case_id}] {msg}", "warning")
            return [msg]

        annotations = _parse_yuv_annotations(expected_text)
        if not annotations:
            # 兼容旧写法：预期结果里直接写分辨率括号、没有「yuv图」前缀
            legacy_resolution = _parse_resolution_from_text(expected_text)
            if legacy_resolution:
                annotations = [_YuvAnnotation(
                    index=None,
                    width=legacy_resolution[0],
                    height=legacy_resolution[1],
                    pixfmt=_parse_pixfmt_from_text(expected_text),
                )]
        if annotations:
            indexed = [a for a in annotations if a.index is not None]
            summary = "; ".join(
                (f"cam_{a.index}" if a.index is not None else "默认")
                + f" -> {a.width}x{a.height}"
                + (f" {a.pixfmt}" if a.pixfmt else "")
                for a in annotations
            )
            await self.ws.send_log(
                f"[{case_id}] 按预期结果 YUV 标注转换（{summary}）"
                + ("，按文件名 cam_<序号> 匹配" if indexed else ""),
                "info")
        loop = asyncio.get_event_loop()

        def _convert_all():
            outputs: list = []
            errors: list = []
            fallbacks: list = []
            for path in yuv_files:
                filename = os.path.basename(path)
                annotation = _select_yuv_annotation(annotations, filename)
                resolution = ((annotation.width, annotation.height)
                              if annotation else None)
                pixfmt = annotation.pixfmt if annotation else None
                width, height = (resolution
                                 or yuv2img.infer_resolution(path, pixfmt=pixfmt or "auto")
                                 or (0, 0))
                if not width or not height:
                    errors.append(
                        f"{filename}: 无法确定分辨率，已跳过 PNG 转换")
                    continue
                try:
                    outputs.append(yuv2img.convert_frame_to_png(
                        path, width, height, frame=0, pixfmt=pixfmt or "auto"))
                except Exception as exc:
                    if not pixfmt:
                        errors.append(f"{filename}: {exc}")
                        continue
                    # 标注格式与实际数据不符时回退自动识别，保证仍能出图
                    try:
                        outputs.append(yuv2img.convert_frame_to_png(
                            path, width, height, frame=0))
                        fallbacks.append(
                            f"{filename}: 按 {pixfmt} 转换失败（{exc}），"
                            f"已改用自动识别")
                    except Exception as exc2:
                        errors.append(f"{filename}: {exc2}")
            return outputs, errors, fallbacks

        try:
            outputs, errors, fallbacks = await loop.run_in_executor(None, _convert_all)
        except Exception as exc:
            await self.ws.send_log(f"[{case_id}] YUV->PNG 转换异常: {exc}", "warning")
            return [f"[图片转换] 转换异常: {exc}"]

        notes: list = []
        if outputs:
            names = ", ".join(os.path.basename(p) for p in outputs)
            await self.ws.send_log(
                f"[{case_id}] 已生成 {len(outputs)} 张 PNG: {names}", "info")
            notes.append(f"[图片转换] 已生成 {len(outputs)} 张 PNG: {names}")
        for fb in fallbacks:
            await self.ws.send_log(f"[{case_id}] YUV->PNG 回退: {fb}", "warning")
            notes.append(f"[图片转换] 回退: {fb}")
        for err in errors:
            await self.ws.send_log(f"[{case_id}] YUV->PNG 失败: {err}", "warning")
            notes.append(f"[图片转换] 失败: {err}")
        return notes
