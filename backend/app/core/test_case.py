"""
测试用例与配置数据模型。

与原 PyQt 版保持字段兼容，使用 dataclass 以便与 ExcelHandler 配合。
"""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional
from pydantic import BaseModel, Field, field_validator, model_validator


@dataclass
class TestResult:
    """
    单次执行产生的结构化结果。
    """
    case_id: str
    status: str = "NT"
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    log_file: str = ""
    match_log_file: str = ""
    actual_output: str = ""
    match_reason: str = ""
    error_msg: str = ""
    # AI 判定详情（供实际结果展示 AI 生成的判断依据）
    ai_judged: bool = False
    ai_status: str = ""
    ai_confidence: float = 0.0
    ai_reason: str = ""
    ai_evidence: List[str] = field(default_factory=list)

    # --- 硬件匹配 / 未决语义（Phase 2）---
    # hardware_match: match / mismatch / unknown；mismatch 照跑但最终状态强制 HwMismatch
    hardware_match: str = ""
    hardware_reason: str = ""
    hardware_suggestions: List[str] = field(default_factory=list)
    # 用例本身无法执行的原因（空 = 可执行）；非空时状态为 Unresolved
    unresolved_reason: str = ""

    @property
    def duration(self) -> float:
        if self.start_time and self.end_time:
            return (self.end_time - self.start_time).total_seconds()
        return 0.0

    def model_dump(self) -> dict:
        return {
            "case_id": self.case_id,
            "status": self.status,
            "start_time": self.start_time.isoformat() if self.start_time else None,
            "end_time": self.end_time.isoformat() if self.end_time else None,
            "log_file": self.log_file,
            "match_log_file": self.match_log_file,
            "actual_output": self.actual_output,
            "match_reason": self.match_reason,
            "error_msg": self.error_msg,
            "ai_judged": self.ai_judged,
            "ai_status": self.ai_status,
            "ai_confidence": self.ai_confidence,
            "ai_reason": self.ai_reason,
            "ai_evidence": self.ai_evidence,
            "hardware_match": self.hardware_match,
            "hardware_reason": self.hardware_reason,
            "hardware_suggestions": self.hardware_suggestions,
            "unresolved_reason": self.unresolved_reason,
            "duration": self.duration,
        }


@dataclass
class TestCase:
    """
    单条测试用例，与 Excel 数据行一一对应。
    """
    # --- 自 Excel 用例区读入 ---
    case_id: str = ""
    test_type: str = ""
    requirement_id: str = ""
    design_method: str = ""
    description: str = ""
    prerequisites: str = ""
    test_steps: str = ""
    expected_result: str = ""
    priority: str = ""

    # --- 执行控制 ---
    case_key: str = ""
    selected: bool = False
    row_number: int = 0
    source_sheet: str = ""

    # --- 执行结果 ---
    actual_result: str = ""
    status: str = "NT"
    # 本次执行耗时（秒）；未执行 / 旧会话数据为 0
    duration_seconds: float = 0.0
    judgment: str = ""  # Excel「BUG」列（AI 判定信息）
    bug_id: str = ""
    log_file: str = ""
    # 归档目录说明（启用「日志归档」时由执行器写入），不参与 Excel 回写
    log_archive_file: str = ""
    tester: str = ""
    test_date: str = ""
    test_version: str = ""
    remarks: str = ""

    # --- AI 判定详情（同步自 TestResult） ---
    ai_judged: bool = False
    ai_status: str = ""
    ai_confidence: float = 0.0
    ai_reason: str = ""
    ai_evidence: List[str] = field(default_factory=list)
    # 用户在日志弹窗中手动选择的高亮行；非空时覆盖 AI 证据
    # manual_evidence 保存选中行的内容快照（用于下载日志图片高亮），
    # manual_evidence_lines 保存按行号选择时的行标识（JSON [终端, 行号]）。
    # 手动高亮只支持按行号选择；content 仅用于兼容旧记录。
    manual_evidence: List[str] = field(default_factory=list)
    manual_evidence_lines: List[str] = field(default_factory=list)
    manual_evidence_mode: str = "line"  # line：按行号匹配；content：旧记录兼容

    # --- AI 生成的 Bug 描述/严重程度（仅失败用例，登记 BugList 时使用） ---
    bug_description: str = ""
    bug_severity: str = ""

    # --- 硬件匹配 / 未决语义（Phase 2） ---
    # hardware_match: match / mismatch / unknown；mismatch 照跑但最终状态强制 HwMismatch
    hardware_match: str = ""
    hardware_reason: str = ""
    hardware_suggestions: List[str] = field(default_factory=list)
    # 用例本身无法执行的原因（空 = 可执行）；非空时状态为 Unresolved
    unresolved_reason: str = ""

    # --- 派生 ---
    expected_keywords: List[str] = field(default_factory=list)

    # --- 运行时内存 ---
    # 本次执行实际写入日志文件的内容。备注/历史记录优先使用这份内容：
    # 旧命名规则下同 case_id 的用例会共用日志文件并互相覆盖，只按 log_file
    # 读文件可能读到别的用例的日志。不参与序列化，补齐默认值以兼容旧数据。
    _remark_log: str = field(default="", repr=False, compare=False)

    def model_dump(self) -> dict:
        """兼容 Pydantic 风格的序列化，供 FastAPI 响应使用"""
        return {
            "case_id": self.case_id,
            "case_key": self.case_key or f"{self.source_sheet}:{self.row_number}:{self.case_id}",
            "test_type": self.test_type,
            "requirement_id": self.requirement_id,
            "design_method": self.design_method,
            "description": self.description,
            "prerequisites": self.prerequisites,
            "test_steps": self.test_steps,
            "expected_result": self.expected_result,
            "priority": self.priority,
            "selected": self.selected,
            "row_number": self.row_number,
            "source_sheet": self.source_sheet,
            "actual_result": self.actual_result,
            "status": self.status,
            "duration_seconds": float(self.duration_seconds or 0.0),
            "judgment": self.judgment,
            "bug_id": self.bug_id,
            "log_file": self.log_file,
            "log_archive_file": self.log_archive_file,
            "tester": self.tester,
            "test_date": self.test_date,
            "test_version": self.test_version,
            "remarks": self.remarks,
            "expected_keywords": self.expected_keywords,
            "ai_judged": self.ai_judged,
            "ai_status": self.ai_status,
            "ai_confidence": self.ai_confidence,
            "ai_reason": self.ai_reason,
            "ai_evidence": self.ai_evidence,
            "manual_evidence": self.manual_evidence,
            "manual_evidence_lines": self.manual_evidence_lines,
            "manual_evidence_mode": self.manual_evidence_mode,
            "bug_description": self.bug_description,
            "bug_severity": self.bug_severity,
            "hardware_match": self.hardware_match,
            "hardware_reason": self.hardware_reason,
            "hardware_suggestions": self.hardware_suggestions,
            "unresolved_reason": self.unresolved_reason,
        }


class SSHConfig(BaseModel):
    """SSH 连接配置"""
    login_mode: str = "direct"
    host: str = ""
    port: int = 22
    username: str = ""
    password: str = ""
    key_path: str = ""
    target_password: str = ""
    timeout: int = 30
    jump_host: str = ""
    jump_port: int = 22
    jump_username: str = ""
    jump_password: str = ""


class SSHStatus(BaseModel):
    """SSH 连接状态"""
    connected: bool = False
    tested: bool = False
    mode: str = "direct"
    message: str = "尚未测试 SSH 连接"


class WorkspaceConfig(BaseModel):
    """工作区配置"""
    tester_name: str = ""
    test_version: str = ""
    # 下载结果时是否把失败用例登记到 BugList统计 页
    generate_bug_list: bool = True
    default_remote_path: str = ""
    nito_override_path: str = ""
    nito_override_enabled: bool = False
    image_storage_path: str = ""
    image_storage_enabled: bool = False
    # 执行后是否把板端生成的图片下载到后端服务器（目录由后端按前端 IP +
    # 测试用例名称自动创建，前端不再配置路径）
    image_download_enabled: bool = False
    # 下载结果时「备注」列的日志呈现方式：image=终端图片 / text=日志文字
    log_remark_mode: str = "image"           # image / text
    log_image_render_width: int = 400        # 图片渲染分辨率宽度（px）
    log_image_display_width: int = 320       # 图片在 Excel 中的显示宽度（px）
    log_image_max_height: int = 520          # 图片最大高度（px），超出后截取关键行
    # 是否渲染完整日志文本（不省略任何行）：开启后图片高度随日志行数增长，
    # 再按 log_image_full_text_scale 缩放到 Excel 单元格内，保证内容完整
    log_image_full_text: bool = False
    # 完整日志图片在 Excel 中的缩放比例（%）：按 Excel 单行行高上限的比例缩小，
    # 100 表示填满单元格高度，数值越小图片越矮，正文字号也随之变小
    log_image_full_text_scale: int = 100
    # 文字版日志文本框的宽度（px）：日志全放进备注单元格的文本框里，
    # 字号按宽度与行数自适应，文本框宽度决定每行能放多少字符
    log_text_box_width: int = 360
    # 备注列日志最多显示的行数：超出时从后往前截取（保留最近输出）；
    # 0 表示不限制。作用于「备注」列的日志图片与日志文本框
    log_remark_max_lines: int = 0
    # 「备注」列图片排版：距单元格四周的留白、同一单元格内多图之间的间距（px）
    remark_image_padding: int = 12           # 上下左右留白（px）
    remark_image_gap: int = 16               # 多张图片之间的间距（px）
    # AI 判定日志上限（KB）：日志超过该大小时从末尾截取；0 表示不限制
    judge_log_max_kb: int = 0
    # 用例执行日志上限（KB）：保存日志超过该大小时从末尾截取（保留最近输出）；0 表示不限制
    case_log_max_kb: int = 2048
    # 测试日志归档：执行时把本次用例的完整日志（不受上面上限截断）
    # 另存一份到后端服务器，目录由后端按前端 IP + 测试用例名称自动创建
    # （与图片下载目录同一套逻辑，前端不再配置路径），结构为
    # <日志基目录>/<Sheet>/<用例编号>/<执行时间>/，过程日志写入 <日志基目录>/执行日志/
    log_archive_enabled: bool = False
    # 执行复位：开启后每执行完一条用例，按 reset_steps 执行一次复位
    # （步骤解析与执行方式与用例「测试步骤」相同）
    reset_enabled: bool = False
    reset_steps: str = ""
    # 单元测试模块：默认测试目录与报告中的「测试环境」默认值
    unit_test_root: str = ""
    unit_test_environment: str = "host gtest + stubs"
    # 配置方案相关：当前生效平台、关联的本地 SSH 配置 id
    active_platform: str = ""
    ssh_profile_id: str = ""
    # 配置方案默认的文件清理策略（切换生效方案时同步到全局清理配置）
    cleanup_enabled: bool = True
    cleanup_retention_days: int = 3
    cleanup_interval_hours: int = 6
    # 配置方案默认的文件推送目标目录（文件推送页作为默认值）
    push_default_remote_path: str = ""
    # 配置方案关联的 AI 配置方案 id（切换生效方案时同步激活）
    ai_profile_id: str = ""


# 旧版按供应商配置的值 → 协议（兼容已持久化的 ai_provider）
_PROVIDER_TO_PROTOCOL = {
    "claude": "anthropic",
    "anthropic": "anthropic",
    "openai": "openai",
    "dgx_spark": "openai",   # DGX Spark 使用 OpenAI 兼容协议
    "ollama": "ollama",
}


class AIConfig(BaseModel):
    """AI 功能配置（只区分协议，不区分供应商）"""
    ai_enabled: bool = True
    ai_protocol: str = "anthropic"       # anthropic / openai / ollama
    ai_api_key: str = ""
    ai_model: str = "ts-pri-auto"        # 默认中智网关自动路由
    ai_base_url: str = "https://llm.thundersoft.com"  # 默认接入地址
    ai_auto_analyze: bool = False        # 自动分析所有 Fail
    ai_auto_parse_steps: bool = True     # 上传后自动 AI 识别测试步骤
    # 关闭思考型模型的 reasoning/thinking：减少等待时间与 token 消耗。
    # 各协议按各自参数尽量关闭；模型本身不支持关闭时，至少不再透传思考内容。
    ai_disable_thinking: bool = False
    # 已弃用：结果判定始终走 AI，不再使用规则引擎；
    # 保留该字段仅用于兼容旧配置与旧前端请求。
    ai_judge_mode: str = "always"
    # 各 AI 功能的自定义系统提示词，键为功能标识（见 app.ai.prompts.registry）；
    # 留空或未配置时使用 prompts 目录中内置的默认提示词。
    ai_system_prompts: Dict[str, str] = Field(default_factory=dict)

    @field_validator("ai_system_prompts")
    @classmethod
    def _clean_system_prompts(cls, value: Dict[str, str]) -> Dict[str, str]:
        """去掉空白提示词和首尾空白；空值统一表示使用内置默认。"""
        return {
            key: prompt.strip()
            for key, prompt in value.items()
            if isinstance(prompt, str) and prompt.strip()
        }

    @model_validator(mode="before")
    @classmethod
    def _migrate_judge_flag(cls, data):
        """向后兼容：旧配置含 ai_judge_uncertain 时自动迁移为 ai_judge_mode。"""
        if isinstance(data, dict) and "ai_judge_uncertain" in data:
            data = dict(data)
            flag = data.pop("ai_judge_uncertain")
            if "ai_judge_mode" not in data:
                data["ai_judge_mode"] = "uncertain" if flag else "off"
        return data

    @model_validator(mode="before")
    @classmethod
    def _migrate_provider_to_protocol(cls, data):
        """向后兼容：旧配置的 ai_provider 迁移为 ai_protocol。"""
        if not isinstance(data, dict):
            return data
        if "ai_provider" in data or "ai_protocol" in data:
            data = dict(data)
            legacy = data.pop("ai_provider", None)
            protocol = data.get("ai_protocol") or legacy
            data["ai_protocol"] = _PROVIDER_TO_PROTOCOL.get(protocol, "anthropic")
        return data


class CleanupConfig(BaseModel):
    """上传文件自动清理配置"""
    enabled: bool = True                # 是否启用自动清理
    retention_days: int = 3             # 文件保留天数（默认 3 天）
    check_interval_hours: int = 6       # 检查间隔（小时）