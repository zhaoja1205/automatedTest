"""
AI Service 主入口。

提供统一的 AI 调用接口：结果判定、失败分析、报告生成、测试步骤解析。
按协议选择实现（Anthropic Messages / OpenAI Chat Completions / Ollama），
供应商差异由 base_url、model、api_key 决定。AI 功能关闭或调用失败时安全降级。
"""
from __future__ import annotations

import hashlib
import json
import re
import traceback
from typing import AsyncIterator, Optional

from .cache import AICache
from .providers.base import BaseProvider, LLMResponse, LLMStreamEvent
from .providers.anthropic_provider import AnthropicProvider
from .providers.openai_provider import OpenAIProvider
from .providers.ollama_provider import OllamaProvider
from .prompts import judge as judge_prompt
from .prompts import analyze as analyze_prompt
from .prompts import report as report_prompt
from .prompts import step_parse as step_parse_prompt
from .prompts import step_rewrite as step_rewrite_prompt
from .prompts import req_parse as req_parse_prompt
from .prompts import arch_design as arch_design_prompt
from .prompts import bug_description as bug_description_prompt
from .prompts import statistics as statistics_prompt
from .prompts import func_brief as func_brief_prompt
from .prompts import unit_module_division as unit_module_division_prompt
from app.core.unit_modules import normalize_division

# 兼容旧配置中的供应商名，统一映射到协议
_PROTOCOL_ALIASES = {
    "claude": "anthropic",
    "anthropic": "anthropic",
    "openai": "openai",
    "dgx_spark": "openai",
    "ollama": "ollama",
}


def _normalize_terminal(value) -> str:
    """把 AI 返回的终端标签归一成 ``终端X``（开放标签，允许 C/D/E……）。"""
    from app.core.command_parser import CommandParser
    return CommandParser.normalize_terminal_label(str(value or ""))


class AIService:
    """AI 功能统一入口。

    使用方式:
        service = AIService(config)
        result = await service.judge_result(expected, actual, ...)
        analysis = await service.analyze_failure(case_id, ...)
        report = await service.generate_report(summary, results)
    """

    def __init__(self, config: dict):
        """初始化 AI Service。

        config 字段:
            ai_enabled: bool          AI 总开关
            ai_protocol: str          anthropic / openai / ollama
            ai_api_key: str           API Key
            ai_model: str             默认模型
            ai_base_url: str          自定义 URL（Ollama/自定义端点）
            ai_auto_analyze: bool     自动分析所有 Fail
            ai_cache_ttl_hours: int   缓存 TTL
            ai_system_prompts: dict   各功能的自定义系统提示词（留空用内置默认）
        """
        self.config = config
        self.enabled = config.get("ai_enabled", False)
        self._provider: Optional[BaseProvider] = None
        self._cache = AICache(
            ttl_hours=config.get("ai_cache_ttl_hours", 24)
        )

    def _system_prompt(self, key: str, default: str) -> str:
        """返回功能的系统提示词：配置中有非空自定义值则使用，否则用内置默认。"""
        prompts = self.config.get("ai_system_prompts") or {}
        if isinstance(prompts, dict):
            custom = prompts.get(key)
            if isinstance(custom, str) and custom.strip():
                return custom.strip()
        return default

    def _prompt_cache_tag(self, key: str, default: str) -> str:
        """提示词指纹，拼入缓存键，保证修改提示词后不会命中旧结果。"""
        prompt = self._system_prompt(key, default)
        return hashlib.sha1(prompt.encode("utf-8")).hexdigest()[:12]

    @property
    def provider(self) -> Optional[BaseProvider]:
        """延迟初始化 Provider。"""
        if self._provider is not None:
            return self._provider
        if not self.enabled:
            return None

        # 只按协议选择实现；base_url / model 决定实际接入哪个供应商
        protocol = self.config.get("ai_protocol") or self.config.get("ai_provider", "anthropic")
        protocol = _PROTOCOL_ALIASES.get(protocol, protocol)
        api_key = self.config.get("ai_api_key", "")
        base_url = self.config.get("ai_base_url", "")
        model = self.config.get("ai_model", "")

        if protocol == "anthropic":
            if not api_key:
                return None
            self._provider = AnthropicProvider(
                api_key=api_key, base_url=base_url, default_model=model
            )
        elif protocol == "openai":
            if not api_key:
                return None
            self._provider = OpenAIProvider(
                api_key=api_key, base_url=base_url, default_model=model
            )
        elif protocol == "ollama":
            self._provider = OllamaProvider(
                base_url=base_url, default_model=model
            )
        else:
            return None

        return self._provider

    def update_config(self, config: dict):
        """更新配置并重置 Provider（下次调用时重新初始化）。"""
        self.config = config
        self.enabled = config.get("ai_enabled", False)
        self._provider = None

    async def test_connection(self) -> dict:
        """测试 AI Provider 连通性。"""
        if not self.enabled:
            return {"ok": False, "message": "AI 功能未启用"}
        if self.provider is None:
            return {"ok": False, "message": "Provider 配置不完整（缺少 API Key？）"}
        ok, msg = await self.provider.test_connection()
        return {"ok": ok, "message": msg}

    # ------------------------------------------------------------------
    # 结果判定
    # ------------------------------------------------------------------
    async def judge_result(
        self,
        expected_text: str,
        actual_output: str,
        case_description: str = "",
        test_steps: str = "",
        exit_code: int = 0,
        max_actual_output_chars: int = 0,
    ) -> Optional[dict]:
        """AI 结果判定。

        不做缓存：每次判定都真实调用 AI，避免相同/相似输出命中旧结论。

        ``max_actual_output_chars`` > 0 时，日志超过该长度会从末尾截取，
        即保留最近的内容；<= 0 时不限制。

        返回: {status, confidence, reason, evidence} 或 None（降级）
        如果调用失败，返回 {"_error": "原因"} 供调用方区分。
        """
        if not self.enabled:
            return {"_error": "AI 功能未启用"}
        if self.provider is None:
            return {"_error": "Provider 未就绪（缺少 API Key？）"}

        if max_actual_output_chars > 0 and len(actual_output) > max_actual_output_chars:
            actual_output = actual_output[-max_actual_output_chars:]

        system_prompt = self._system_prompt("judge", judge_prompt.SYSTEM_PROMPT)

        user_msg = judge_prompt.build_judge_prompt(
            expected_text=expected_text,
            actual_output=actual_output,
            case_description=case_description,
            test_steps=test_steps,
            exit_code=exit_code,
        )

        resp = await self.provider.complete(
            system_prompt=system_prompt,
            user_prompt=user_msg,
            temperature=0.2,
            max_tokens=4096,
        )

        if not resp.ok:
            return {"_error": f"API 调用失败: {resp.error}"}

        result = self._parse_json_response(resp.content)
        if result is None:
            return {"_error": f"JSON 解析失败，原始内容: {resp.content[:200]}"}

        # 标记来源
        result["_source"] = "ai"
        result["_model"] = resp.model
        result["_tokens"] = resp.input_tokens + resp.output_tokens

        return result

    # ------------------------------------------------------------------
    # 失败分析
    # ------------------------------------------------------------------
    async def analyze_failure(
        self,
        case_id: str,
        description: str,
        test_steps: str,
        expected_result: str,
        actual_output: str,
        match_reason: str = "",
        error_msg: str = "",
        force_refresh: bool = False,
    ) -> Optional[dict]:
        """AI 失败分析。

        返回: {root_cause_category, root_cause_summary, evidence[], explanation,
               suggestion[], confidence, is_likely_real_bug}；
        失败时返回 {"_error": "原因"} 供调用方区分。

        force_refresh=True 时跳过缓存，强制重新调用 AI（用户点"重新分析"）。
        """
        if not self.enabled or self.provider is None:
            return None

        system_prompt = self._system_prompt("analyze", analyze_prompt.SYSTEM_PROMPT)

        # 检查缓存
        error_sig = error_msg[:100] if error_msg else match_reason[:100]
        cache_key_parts = (
            "analyze",
            case_id,
            error_sig,
            self._prompt_cache_tag("analyze", analyze_prompt.SYSTEM_PROMPT),
        )
        cached = None if force_refresh else self._cache.get(*cache_key_parts)
        if cached:
            cached["_from_cache"] = True
            return cached

        user_msg = analyze_prompt.build_analyze_prompt(
            case_id=case_id,
            description=description,
            test_steps=test_steps,
            expected_result=expected_result,
            actual_output=actual_output,
            match_reason=match_reason,
            error_msg=error_msg,
        )

        resp = await self.provider.complete(
            system_prompt=system_prompt,
            user_prompt=user_msg,
            temperature=0.3,
            # 思考型模型会先消耗大量 token 做 reasoning，给足预算避免 JSON 被截断
            max_tokens=8192,
        )

        if not resp.ok:
            return {"_error": f"API 调用失败: {resp.error}"}

        result = self._parse_json_response(resp.content)
        if result is None:
            suffix = "（输出达到 max_tokens 被截断）" if resp.truncated else ""
            return {
                "_error": f"AI 返回内容无法解析为 JSON{suffix}: {resp.content[:200]}"
            }

        result["case_id"] = case_id
        result["_source"] = "ai"
        result["_model"] = resp.model
        result["_tokens"] = resp.input_tokens + resp.output_tokens

        self._cache.set(*cache_key_parts, value=result)

        return result

    async def stream_analyze_failure(
        self,
        case_id: str,
        description: str,
        test_steps: str,
        expected_result: str,
        actual_output: str,
        match_reason: str = "",
        error_msg: str = "",
        force_refresh: bool = False,
    ) -> AsyncIterator[dict]:
        """AI 失败分析（流式）。

        依次产出:
        - {"type": "thinking", "text": "..."} 思考过程增量（可选）
        - {"type": "delta", "text": "..."}  模型正式输出的增量文本
        - {"type": "done", "analysis": {...}} 解析完成的完整分析
        - {"type": "error", "message": "..."} 失败原因
        """
        if not self.enabled or self.provider is None:
            yield {
                "type": "error",
                "message": "AI 功能未启用或 Provider 未就绪（缺少 API Key？）",
            }
            return

        system_prompt = self._system_prompt("analyze", analyze_prompt.SYSTEM_PROMPT)

        # 检查缓存
        error_sig = error_msg[:100] if error_msg else match_reason[:100]
        cache_key_parts = (
            "analyze",
            case_id,
            error_sig,
            self._prompt_cache_tag("analyze", analyze_prompt.SYSTEM_PROMPT),
        )
        cached = None if force_refresh else self._cache.get(*cache_key_parts)
        if cached:
            cached["_from_cache"] = True
            yield {"type": "done", "analysis": cached}
            return

        user_msg = analyze_prompt.build_analyze_prompt(
            case_id=case_id,
            description=description,
            test_steps=test_steps,
            expected_result=expected_result,
            actual_output=actual_output,
            match_reason=match_reason,
            error_msg=error_msg,
        )

        chunks: list[str] = []
        final: Optional[LLMStreamEvent] = None
        async for event in self.provider.stream_complete(
            system_prompt=system_prompt,
            user_prompt=user_msg,
            temperature=0.3,
            max_tokens=8192,
        ):
            if event.type == "delta":
                if event.text:
                    chunks.append(event.text)
                    yield {"type": "delta", "text": event.text}
            elif event.type == "thinking":
                if event.text:
                    yield {"type": "thinking", "text": event.text}
            elif event.type == "done":
                final = event

        content = "".join(chunks)
        result = self._parse_json_response(content)
        if result is None:
            if final is not None and final.error:
                message = f"API 调用失败: {final.error}"
            elif not content and final is not None and final.truncated:
                message = (
                    "模型输出被截断：thinking 占用了全部输出预算，未返回文本。"
                    "请增大 max_tokens 或关闭 thinking"
                )
            else:
                suffix = "（输出达到 max_tokens 被截断）" if final and final.truncated else ""
                message = f"AI 返回内容无法解析为 JSON{suffix}: {content[:200]}"
            yield {"type": "error", "message": message}
            return

        result["case_id"] = case_id
        result["_source"] = "ai"
        result["_model"] = final.model if final else ""
        result["_tokens"] = ((final.input_tokens + final.output_tokens) if final else 0)

        self._cache.set(*cache_key_parts, value=result)

        yield {"type": "done", "analysis": result}

    # ------------------------------------------------------------------
    # 报告生成
    # ------------------------------------------------------------------
    async def generate_report(
        self,
        execution_summary: dict,
        results: list[dict],
        analyses: list[dict] | None = None,
        format: str = "markdown",
    ) -> Optional[dict]:
        """AI 报告生成。

        返回: {report, highlights[]} 或 None（降级）
        """
        if not self.enabled or self.provider is None:
            return None

        user_msg = report_prompt.build_report_prompt(
            execution_summary=execution_summary,
            results=results,
            analyses=analyses,
        )

        # 报告生成需要更多 token
        resp = await self.provider.complete(
            system_prompt=self._system_prompt("report", report_prompt.SYSTEM_PROMPT),
            user_prompt=user_msg,
            temperature=0.4,
            max_tokens=4096,
        )

        if not resp.ok:
            return None

        # 报告内容直接使用 LLM 输出（Markdown 格式）
        report_content = resp.content.strip()

        # 尝试提取 highlights（如果 LLM 在尾部输出了 JSON）
        highlights = []
        json_match = re.search(
            r'```json\s*(\[.*?\])\s*```',
            report_content,
            re.DOTALL,
        )
        if json_match:
            try:
                highlights = json.loads(json_match.group(1))
                # 去掉报告中的 JSON 块
                report_content = report_content[:json_match.start()].strip()
            except json.JSONDecodeError:
                pass

        return {
            "report": report_content,
            "highlights": highlights,
            "_model": resp.model,
            "_tokens": resp.input_tokens + resp.output_tokens,
        }

    # ------------------------------------------------------------------
    # 测试步骤解析
    # ------------------------------------------------------------------
    async def parse_steps(
        self,
        step_text: str,
        context: str = "",
        force_refresh: bool = False,
    ) -> Optional[dict]:
        """AI 测试步骤解析。

        将中文测试步骤描述解析为可执行命令序列。
        force_refresh=True 时跳过缓存，强制真实调用 AI（供手动「AI 解析」按钮使用）。
        返回: {parsed_steps: [...], total, ai_recognized, _model, _tokens}
               或 {"_error": "原因"}（降级）
        """
        if not self.enabled:
            return {"_error": "AI 功能未启用"}
        if self.provider is None:
            return {"_error": "Provider 未就绪（缺少 API Key？）"}
        if not step_text or not step_text.strip():
            return {"_error": "步骤文本为空", "parsed_steps": [], "total": 0, "ai_recognized": 0}

        system_prompt = self._system_prompt(
            "step_parse", step_parse_prompt.SYSTEM_PROMPT
        )

        # 检查缓存
        cache_key_parts = (
            "step_parse",
            step_text[:500],
            context[:200],
            self._prompt_cache_tag("step_parse", step_parse_prompt.SYSTEM_PROMPT),
        )
        cached = None if force_refresh else self._cache.get(*cache_key_parts)
        if cached:
            cached["_from_cache"] = True
            return cached

        user_msg = step_parse_prompt.build_step_parse_prompt(
            step_text=step_text,
            context=context,
        )

        resp = await self.provider.complete(
            system_prompt=system_prompt,
            user_prompt=user_msg,
            temperature=0.2,
            max_tokens=8192,
        )

        if not resp.ok:
            return {"_error": f"API 调用失败: {resp.error}"}

        parsed_list = self._parse_json_array_response(resp.content)
        if parsed_list is None:
            return {"_error": f"JSON 解析失败，原始内容: {resp.content[:200]}"}

        # 校验并补全每项必填字段
        valid_kinds = {"command", "cd", "nvsipl_input", "manual", "skip"}
        cleaned = []
        for item in parsed_list:
            if not isinstance(item, dict):
                continue
            kind = item.get("kind", "skip")
            if kind not in valid_kinds:
                kind = "command" if item.get("command") else "skip"
            cleaned.append({
                "command": str(item.get("command", "")),
                "description": str(item.get("description", "")),
                "kind": kind,
                "terminal": _normalize_terminal(item.get("terminal")),
                "confidence": float(item.get("confidence", 0.5)),
                "step_num": int(item.get("step_num", 0)),
            })

        ai_recognized = sum(1 for s in cleaned if s["kind"] != "skip")

        result = {
            "parsed_steps": cleaned,
            "total": len(cleaned),
            "ai_recognized": ai_recognized,
            "_source": "ai",
            "_model": resp.model,
            "_tokens": resp.input_tokens + resp.output_tokens,
        }

        # 写入缓存
        self._cache.set(*cache_key_parts, value=result)

        return result

    # ------------------------------------------------------------------
    # 测试步骤重写（规范化为程序可识别的写法）
    # ------------------------------------------------------------------
    async def rewrite_steps(
        self,
        step_text: str,
        context: str = "",
        force_refresh: bool = False,
    ) -> Optional[dict]:
        """AI 重写测试步骤文本。

        把口语化 / 格式不统一的测试步骤改写为 CommandParser 能稳定识别的
        编号步骤。只改写表达方式，不改命令与执行顺序；返回原文与改写文，
        由前端展示 diff 并让用户决定是否替换。

        返回: {original_steps, rewritten_steps, summary, changes, changed,
               _model, _tokens} 或 {"_error": "原因"}（降级）
        """
        if not self.enabled:
            return {"_error": "AI 功能未启用"}
        if self.provider is None:
            return {"_error": "Provider 未就绪（缺少 API Key？）"}
        if not step_text or not step_text.strip():
            return {"_error": "步骤文本为空"}

        system_prompt = self._system_prompt(
            "step_rewrite", step_rewrite_prompt.SYSTEM_PROMPT
        )

        cache_key_parts = (
            "step_rewrite",
            step_text[:800],
            context[:200],
            self._prompt_cache_tag("step_rewrite", step_rewrite_prompt.SYSTEM_PROMPT),
        )
        cached = None if force_refresh else self._cache.get(*cache_key_parts)
        if cached:
            cached["_from_cache"] = True
            return cached

        user_msg = step_rewrite_prompt.build_step_rewrite_prompt(
            step_text=step_text,
            context=context,
        )

        resp = await self.provider.complete(
            system_prompt=system_prompt,
            user_prompt=user_msg,
            temperature=0.1,
            max_tokens=8192,
        )

        if not resp.ok:
            return {"_error": f"API 调用失败: {resp.error}"}

        parsed = self._parse_json_response(resp.content)
        summary = ""
        changes: list[str] = []

        if isinstance(parsed, dict):
            rewritten = (
                parsed.get("rewritten_steps")
                or parsed.get("rewritten")
                or parsed.get("steps")
                or ""
            )
            if isinstance(rewritten, list):
                rewritten = "\n".join(str(item) for item in rewritten)
            summary = str(parsed.get("summary") or "").strip()
            raw_changes = parsed.get("changes")
            if isinstance(raw_changes, list):
                changes = [str(item).strip() for item in raw_changes if str(item).strip()]
        else:
            # 兜底：模型直接返回了步骤文本（未按 JSON 结构输出）
            rewritten = resp.content

        rewritten = self._normalize_rewritten_steps(str(rewritten or ""))
        if not rewritten:
            return {
                "_error": f"AI 未返回可用的重写步骤，原始内容: {resp.content[:200]}"
            }

        original = self._normalize_rewritten_steps(step_text)
        max_chars = getattr(step_rewrite_prompt, "MAX_STEP_CHARS", 8000)
        result = {
            "original_steps": original,
            "rewritten_steps": rewritten,
            "summary": summary,
            "changes": changes,
            "changed": rewritten.strip() != original.strip(),
            # 原文过长时模型只见到前 max_chars 个字符，禁止直接替换以免丢步骤
            "input_truncated": len(step_text) > max_chars,
            "_source": "ai",
            "_model": resp.model,
            "_tokens": resp.input_tokens + resp.output_tokens,
        }

        self._cache.set(*cache_key_parts, value=result)
        return result

    @staticmethod
    def _normalize_rewritten_steps(text: str) -> str:
        """清理模型返回的步骤文本：去代码围栏、统一换行、去首尾空行。"""
        if not text:
            return ""
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        # 去掉 ```...``` 围栏
        text = re.sub(r"^\s*```(?:text|plain|markdown)?\s*\n?", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\n```\s*$", "", text)
        # 模型偶尔会输出 JSON 字符串里的转义换行
        if "\n" not in text and "\\n" in text:
            text = text.replace("\\n", "\n")
        return text.strip("\n").strip()

    # ------------------------------------------------------------------
    # ASPICE 需求解析 & 架构生成
    # ------------------------------------------------------------------
    async def parse_requirements(
        self,
        raw_text: str,
        project_code: str,
    ) -> Optional[dict]:
        """AI 解析客户原始需求 → 结构化需求项列表。

        返回 {requirements: [...], _model, _tokens} 或 {_error}。
        """
        if not self.enabled:
            return {"_error": "AI 功能未启用"}
        if self.provider is None:
            return {"_error": "Provider 未就绪（缺少 API Key？）"}
        if not raw_text or not raw_text.strip():
            return {"_error": "需求文本为空"}

        system_prompt = self._system_prompt("req_parse", req_parse_prompt.SYSTEM_PROMPT)

        cache_key_parts = (
            "req_parse",
            project_code,
            raw_text[:500],
            self._prompt_cache_tag("req_parse", req_parse_prompt.SYSTEM_PROMPT),
        )
        cached = self._cache.get(*cache_key_parts)
        if cached:
            cached["_from_cache"] = True
            return cached

        user_msg = req_parse_prompt.build_req_parse_prompt(raw_text, project_code)
        resp = await self.provider.complete(
            system_prompt=system_prompt,
            user_prompt=user_msg,
            temperature=0.2,
            max_tokens=4096,
        )
        if not resp.ok:
            return {"_error": f"API 调用失败: {resp.error}"}

        parsed_list = self._parse_json_array_response(resp.content)
        if parsed_list is None:
            return {"_error": f"JSON 解析失败: {resp.content[:200]}"}

        result = {
            "requirements": parsed_list,
            "_source": "ai",
            "_model": resp.model,
            "_tokens": resp.input_tokens + resp.output_tokens,
        }
        self._cache.set(*cache_key_parts, value=result)
        return result

    async def generate_arch_draft(
        self,
        requirements: list[dict],
    ) -> Optional[dict]:
        """AI 生成架构映射建议 → 每需求落到哪些组件 + 接口描述。

        返回 {mappings: [...], _model, _tokens} 或 {_error}。
        """
        if not self.enabled:
            return {"_error": "AI 功能未启用"}
        if self.provider is None:
            return {"_error": "Provider 未就绪（缺少 API Key？）"}
        if not requirements:
            return {"_error": "需求列表为空"}

        # 缓存键用需求项的 req_id 列表
        key_text = ",".join(r.get("req_id", "") for r in requirements)
        system_prompt = self._system_prompt(
            "arch_design", arch_design_prompt.SYSTEM_PROMPT
        )

        cache_key_parts = (
            "arch_design",
            key_text[:500],
            self._prompt_cache_tag("arch_design", arch_design_prompt.SYSTEM_PROMPT),
        )
        cached = self._cache.get(*cache_key_parts)
        if cached:
            cached["_from_cache"] = True
            return cached

        user_msg = arch_design_prompt.build_arch_design_prompt(requirements)
        resp = await self.provider.complete(
            system_prompt=system_prompt,
            user_prompt=user_msg,
            temperature=0.3,
            max_tokens=4096,
        )
        if not resp.ok:
            return {"_error": f"API 调用失败: {resp.error}"}

        parsed_list = self._parse_json_array_response(resp.content)
        if parsed_list is None:
            return {"_error": f"JSON 解析失败: {resp.content[:200]}"}

        result = {
            "mappings": parsed_list,
            "_source": "ai",
            "_model": resp.model,
            "_tokens": resp.input_tokens + resp.output_tokens,
        }
        self._cache.set(*cache_key_parts, value=result)
        return result

    # ------------------------------------------------------------------
    # SWE.2 接口说明列 AI 补全：函数一句话功能简介
    # ------------------------------------------------------------------
    async def generate_func_briefs(
        self,
        targets: list[dict],
        *,
        batch_size: int = 10,
    ) -> dict:
        """为一批函数签名生成一句话中文功能简介。

        targets: [{"idx": int, "function": str, "returns": str,
                   "params": str, "source_path": str}, ...]
        返回: {briefs: {idx: brief, ...}, _model, _tokens} 或 {_error: ...}

        实现要点：
        - 按 batch_size 切片，LLM 每批最多返回 batch_size 条，防止长回复截断
        - 单批失败不影响其他批；整批解析失败记一次 error 但继续
        - 走 AICache：key = sha1(function + returns + params)，命中直接复用
          避免用户点多次按钮重复烧钱
        """
        if not self.enabled:
            return {"_error": "AI 功能未启用"}
        if self.provider is None:
            return {"_error": "Provider 未就绪（缺少 API Key？）"}
        if not targets:
            return {"briefs": {}, "_error": "目标列表为空"}

        system_prompt = self._system_prompt(
            "func_brief", func_brief_prompt.SYSTEM_PROMPT
        )
        cache_tag = self._prompt_cache_tag(
            "func_brief", func_brief_prompt.SYSTEM_PROMPT
        )

        briefs: dict[int, str] = {}
        total_tokens = 0
        model_name = ""
        cache_hits = 0
        errors: list[str] = []

        # 1) 先过一遍缓存
        remaining: list[dict] = []
        for t in targets:
            k = hashlib.sha1(
                f"{t.get('function','')}|{t.get('returns','')}|"
                f"{t.get('params','')}".encode("utf-8")
            ).hexdigest()
            cached = self._cache.get("func_brief_item", k, cache_tag)
            if cached and isinstance(cached, dict) and cached.get("brief"):
                briefs[int(t.get("idx", 0))] = cached["brief"]
                cache_hits += 1
            else:
                remaining.append({**t, "_cache_key": k})

        # 2) 剩下的按 batch 调 LLM
        for i in range(0, len(remaining), batch_size):
            batch = remaining[i:i + batch_size]
            user_msg = func_brief_prompt.build_func_brief_prompt(
                [{k: v for k, v in b.items() if k != "_cache_key"}
                 for b in batch]
            )
            resp = await self.provider.complete(
                system_prompt=system_prompt,
                user_prompt=user_msg,
                temperature=0.2,
                max_tokens=2048,
            )
            if not resp.ok:
                errors.append(f"batch {i}: {resp.error}")
                continue
            parsed = self._parse_json_array_response(resp.content)
            if parsed is None:
                errors.append(f"batch {i}: JSON 解析失败")
                continue
            total_tokens += resp.input_tokens + resp.output_tokens
            model_name = resp.model or model_name
            # 回填 + 写 cache
            # LLM 可能换顺序，用 idx 对齐
            idx2brief = {int(item.get("idx", -1)): (item.get("brief") or "").strip()
                         for item in parsed if isinstance(item, dict)}
            for b in batch:
                idx = int(b.get("idx", 0))
                brief = idx2brief.get(idx, "")
                if brief:
                    briefs[idx] = brief
                    self._cache.set(
                        "func_brief_item", b["_cache_key"], cache_tag,
                        value={"brief": brief},
                    )

        result: dict = {
            "briefs": briefs,
            "_source": "ai",
            "_model": model_name,
            "_tokens": total_tokens,
            "_cache_hits": cache_hits,
            "_total": len(targets),
        }
        if errors:
            result["_errors"] = errors
        return result

    # ------------------------------------------------------------------
    # 单元测试用例：AI 划分三级 Module
    # ------------------------------------------------------------------
    async def divide_unit_modules(
        self,
        files: list[dict],
        *,
        force_refresh: bool = False,
    ) -> dict:
        """把被测代码文件划分成「类别 → 器件 → 文件」三级结构。

        files: [{"relative_path": str, "name": str, "language": str}, ...]
        返回 ``{"modules": [...], "unassigned_files": [...], _model, _tokens}``；
        AI 不可用或调用失败时返回 ``{"_error": "原因"}``。
        ``force_refresh=True`` 时跳过缓存（用户点击「重新划分」）。
        """
        if not self.enabled:
            return {"_error": "AI 功能未启用"}
        if self.provider is None:
            return {"_error": "Provider 未就绪（缺少 API Key？）"}
        if not files:
            return {"_error": "文件列表为空"}

        system_prompt = self._system_prompt(
            "unit_module_division", unit_module_division_prompt.SYSTEM_PROMPT
        )

        paths = sorted(str(file.get("relative_path") or "") for file in files)
        cache_key_parts = (
            "unit_module_division_v1",
            hashlib.sha1(
                json.dumps(paths, ensure_ascii=False).encode("utf-8")
            ).hexdigest(),
            self._prompt_cache_tag(
                "unit_module_division", unit_module_division_prompt.SYSTEM_PROMPT
            ),
        )
        if not force_refresh:
            cached = self._cache.get(*cache_key_parts)
            if cached:
                cached["_from_cache"] = True
                return cached

        user_msg = unit_module_division_prompt.build_division_prompt(files)
        # 文件越多输出越长；按文件数估算输出预算，上限 8192
        max_tokens = min(8192, max(2048, 1024 + len(files) * 24))
        resp = await self.provider.complete(
            system_prompt=system_prompt,
            user_prompt=user_msg,
            temperature=0.1,
            max_tokens=max_tokens,
        )
        if not resp.ok:
            return {"_error": f"API 调用失败: {resp.error}"}

        parsed = self._parse_json_response(resp.content)
        if not parsed:
            return {"_error": f"JSON 解析失败，原始内容: {resp.content[:200]}"}

        normalized = normalize_division(parsed, [f["relative_path"] for f in files])
        if not normalized["modules"]:
            return {"_error": "AI 未能划分出任何 Module，请重试或改用手动划分"}

        result = {
            **normalized,
            "_source": "ai",
            "_model": resp.model,
            "_tokens": resp.input_tokens + resp.output_tokens,
        }
        self._cache.set(*cache_key_parts, value=result)
        return result

    # ------------------------------------------------------------------
    # 失败用例 Bug 描述生成
    # ------------------------------------------------------------------
    async def generate_bug_description(
        self,
        *,
        case_id: str,
        case_description: str,
        expected_result: str = "",
        actual_result: str = "",
        test_steps: str = "",
        match_reason: str = "",
        ai_reason: str = "",
        evidence: list | None = None,
    ) -> Optional[dict]:
        """根据失败用例的执行信息生成 BugList 描述与严重程度。

        返回 ``{description, severity, _model, _tokens}``；``severity`` 为
        「致命/严重/一般/轻微」之一，无法识别时为空串。AI 不可用或调用失败时
        返回 ``{"_error": "原因"}`` 或 ``None``，调用方回退到判定理由/默认等级。
        """
        if not self.enabled:
            return {"_error": "AI 功能未启用"}
        if self.provider is None:
            return {"_error": "Provider 未就绪（缺少 API Key？）"}

        system_prompt = self._system_prompt(
            "bug_description", bug_description_prompt.SYSTEM_PROMPT
        )

        # 缓存键带版本号：旧缓存只有 description，加入 severity 后需重新生成
        cache_key_parts = (
            "bug_description_v2",
            case_id,
            (ai_reason or match_reason or actual_result)[:300],
            self._prompt_cache_tag(
                "bug_description", bug_description_prompt.SYSTEM_PROMPT
            ),
        )
        cached = self._cache.get(*cache_key_parts)
        if cached:
            cached["_from_cache"] = True
            return cached

        user_msg = bug_description_prompt.build_bug_description_prompt(
            case_id=case_id,
            case_description=case_description,
            test_steps=test_steps,
            expected_result=expected_result,
            actual_result=actual_result,
            match_reason=match_reason,
            ai_reason=ai_reason,
            evidence=evidence,
        )

        resp = await self.provider.complete(
            system_prompt=system_prompt,
            user_prompt=user_msg,
            temperature=0.2,
            # 描述很短，但思考型模型需要足够的输出预算
            max_tokens=2048,
        )
        if not resp.ok:
            return {"_error": f"API 调用失败: {resp.error}"}

        parsed = self._parse_json_response(resp.content)
        if not parsed:
            return {"_error": f"JSON 解析失败，原始内容: {resp.content[:200]}"}

        description = str(parsed.get("description", "")).strip()
        severity = bug_description_prompt.normalize_severity(
            parsed.get("severity", "")
        )
        if not description and not severity:
            return {"_error": "AI 未返回 description/severity 字段"}

        # Excel 单元格内保持单行，避免多行描述影响 BugList 阅读
        description = " ".join(description.split())
        if len(description) > 300:
            description = description[:300] + "..."

        result = {
            "description": description,
            "severity": severity,
            "_source": "ai",
            "_model": resp.model,
            "_tokens": resp.input_tokens + resp.output_tokens,
        }
        self._cache.set(*cache_key_parts, value=result)
        return result

    # ------------------------------------------------------------------
    # 数据统计页文案生成
    # ------------------------------------------------------------------
    async def generate_test_statistics(
        self, statistics_data: dict, force_refresh: bool = False
    ) -> Optional[dict]:
        """生成「数据统计」页的测试基本信息、质量/效率目标与测试总结。

        ``force_refresh=True`` 时跳过结果缓存，始终调用模型重新生成；
        返回 ``{basic_info, quality_goal, summary, _model, _tokens}``；
        AI 不可用或调用失败时返回 ``{"_error": "原因"}`` 或 ``None``。
        """
        if not self.enabled:
            return {"_error": "AI 功能未启用"}
        if self.provider is None:
            return {"_error": "Provider 未就绪（缺少 API Key？）"}

        cache_payload = json.dumps(
            statistics_data, ensure_ascii=False, sort_keys=True, default=str
        )
        system_prompt = self._system_prompt(
            "statistics", statistics_prompt.SYSTEM_PROMPT
        )
        cache_key_parts = (
            "test_statistics_v1",
            cache_payload,
            self._prompt_cache_tag("statistics", statistics_prompt.SYSTEM_PROMPT),
        )
        if not force_refresh:
            cached = self._cache.get(*cache_key_parts)
            if cached:
                cached["_from_cache"] = True
                return cached

        user_msg = statistics_prompt.build_statistics_prompt(statistics_data)
        resp = await self.provider.complete(
            system_prompt=system_prompt,
            user_prompt=user_msg,
            temperature=0.3,
            max_tokens=2048,
        )
        if not resp.ok:
            return {"_error": f"API 调用失败: {resp.error}"}

        parsed = self._parse_json_response(resp.content)
        if not parsed:
            return {"_error": f"JSON 解析失败，原始内容: {resp.content[:200]}"}

        result = {}
        for key in ("basic_info", "quality_goal", "summary"):
            value = parsed.get(key, "")
            if isinstance(value, (list, tuple)):
                value = "\n".join(str(item) for item in value)
            text = str(value or "").strip()
            if text:
                result[key] = text
        if not result:
            return {"_error": "AI 未返回数据统计页文案字段"}

        result.update({
            "_source": "ai",
            "_model": resp.model,
            "_tokens": resp.input_tokens + resp.output_tokens,
        })
        self._cache.set(*cache_key_parts, value=result)
        return result

    # ------------------------------------------------------------------
    # 工具方法
    # ------------------------------------------------------------------
    @staticmethod
    def _parse_json_response(content: str) -> Optional[dict]:
        """从 LLM 响应中提取 JSON。

        支持:
        - 纯 JSON
        - ```json ... ``` 包裹
        - 前后有说明文字的 JSON 块
        """
        if not content:
            return None

        content = content.strip()

        # 尝试直接解析
        try:
            result = json.loads(content)
            if isinstance(result, dict):
                return result
        except json.JSONDecodeError:
            pass

        # 去掉 ``` 围栏后解析
        fenced = re.sub(r'^```(?:json)?\s*|\s*```$', '', content, flags=re.IGNORECASE).strip()
        if fenced != content:
            try:
                result = json.loads(fenced)
                if isinstance(result, dict):
                    return result
            except json.JSONDecodeError:
                pass

        # 扫描第一个完整的 {...}（支持嵌套）
        obj = AIService._extract_balanced(content, '{', '}')
        if obj:
            try:
                result = json.loads(obj)
                if isinstance(result, dict):
                    return result
            except json.JSONDecodeError:
                pass

        # 输出被截断时尝试补齐引号/括号
        return AIService._repair_truncated_json(content)

    @staticmethod
    def _extract_balanced(text: str, open_ch: str, close_ch: str) -> Optional[str]:
        """提取第一个括号配对完整的片段（忽略字符串内的括号）。"""
        start = text.find(open_ch)
        while start != -1:
            depth = 0
            in_str = False
            esc = False
            for i in range(start, len(text)):
                ch = text[i]
                if in_str:
                    if esc:
                        esc = False
                    elif ch == '\\':
                        esc = True
                    elif ch == '"':
                        in_str = False
                    continue
                if ch == '"':
                    in_str = True
                elif ch == open_ch:
                    depth += 1
                elif ch == close_ch:
                    depth -= 1
                    if depth == 0:
                        return text[start:i + 1]
            start = text.find(open_ch, start + 1)
        return None

    @staticmethod
    def _repair_truncated_json(text: str) -> Optional[dict]:
        """尝试补全被截断的 JSON 对象（如 max_tokens 截断）。"""
        start = text.find('{')
        if start == -1:
            return None
        s = text[start:]
        for _ in range(5):
            candidate = s.rstrip()
            if candidate.endswith(','):
                candidate = candidate[:-1]

            stack = []
            in_str = False
            esc = False
            for ch in candidate:
                if in_str:
                    if esc:
                        esc = False
                    elif ch == '\\':
                        esc = True
                    elif ch == '"':
                        in_str = False
                    continue
                if ch == '"':
                    in_str = True
                elif ch in '{[':
                    stack.append('}' if ch == '{' else ']')
                elif ch in '}]':
                    if stack:
                        stack.pop()

            if in_str:
                candidate += '"'
            candidate += ''.join(reversed(stack))

            try:
                result = json.loads(candidate)
                if isinstance(result, dict):
                    return result
            except json.JSONDecodeError:
                pass

            # 回退到最后一个逗号，丢弃不完整的尾部再试
            idx = s.rfind(',')
            if idx == -1:
                return None
            s = s[:idx]

        return None

    @staticmethod
    def _parse_json_array_response(content: str) -> Optional[list]:
        """从 LLM 响应中提取 JSON 数组。

        支持:
        - 纯 JSON 数组
        - ```json ... ``` 包裹的数组
        - 前后有说明文字的 JSON 数组
        """
        if not content:
            return None

        content = content.strip()

        # 尝试 ```json ... ``` 块
        json_match = re.search(r'```(?:json)?\s*(\[.*?\])\s*```', content, re.DOTALL)
        if json_match:
            try:
                result = json.loads(json_match.group(1))
                if isinstance(result, list):
                    return result
            except json.JSONDecodeError:
                pass

        # 尝试找到第一个 [ ... ] 块（贪婪匹配最外层）
        bracket_start = content.find('[')
        bracket_end = content.rfind(']')
        if bracket_start != -1 and bracket_end > bracket_start:
            try:
                result = json.loads(content[bracket_start:bracket_end + 1])
                if isinstance(result, list):
                    return result
            except json.JSONDecodeError:
                pass

        # 尝试直接解析
        try:
            result = json.loads(content)
            if isinstance(result, list):
                return result
        except json.JSONDecodeError:
            pass

        return None
