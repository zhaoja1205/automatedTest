"""
OpenAI API Provider。

优先使用 OpenAI 官方 SDK；未安装 SDK 时使用 httpx 直连，兼容 OpenAI API 格式的第三方服务。
"""
from __future__ import annotations

from typing import AsyncIterator
from urllib.parse import urljoin

import httpx

from .base import BaseProvider, LLMResponse, LLMStreamEvent


class OpenAIProvider(BaseProvider):
    """OpenAI API Provider。"""

    name = "openai"

    DEFAULT_MODEL = "gpt-4o-mini"

    def __init__(
        self,
        api_key: str,
        base_url: str = "",
        default_model: str = "",
        disable_thinking: bool = False,
    ):
        self.api_key = api_key
        self.base_url = base_url or None
        self.default_model = default_model or self.DEFAULT_MODEL
        self.disable_thinking = disable_thinking
        self._client = None

    def _thinking_body(self) -> dict:
        """关闭思考时附带的兼容参数。

        常见 OpenAI 兼容网关分别使用 ``enable_thinking``（Qwen/DashScope）
        或 ``chat_template_kwargs.enable_thinking``（vLLM），两个都带上以覆盖
        不同实现；不支持的网关通常会忽略未知字段。
        """
        if not self.disable_thinking:
            return {}
        return {
            "enable_thinking": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }

    def _get_client(self):
        if self._client is None:
            import openai
            kwargs = {"api_key": self.api_key, "timeout": 180.0}
            if self.base_url:
                kwargs["base_url"] = self.base_url
            self._client = openai.AsyncOpenAI(**kwargs)
        return self._client

    async def _complete_httpx(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        model: str,
        temperature: float,
        max_tokens: int,
    ) -> LLMResponse:
        """openai SDK 未安装时的 OpenAI-compatible HTTP 兜底调用。"""
        base = (self.base_url or "https://api.openai.com/v1").rstrip("/") + "/"
        url = urljoin(base, "chat/completions")
        payload = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            **self._thinking_body(),
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=180.0) as client:
            response = await client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()

        choice = data.get("choices", [{}])[0]
        message = choice.get("message") or {}
        usage = data.get("usage") or {}
        return LLMResponse(
            content=message.get("content") or "",
            model=model,
            input_tokens=usage.get("prompt_tokens", 0),
            output_tokens=usage.get("completion_tokens", 0),
            stop_reason=choice.get("finish_reason") or "",
        )

    async def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        model: str = "",
        temperature: float = 0.3,
        max_tokens: int = 2048,
    ) -> LLMResponse:
        use_model = model or self.default_model
        try:
            client = self._get_client()
            response = await client.chat.completions.create(
                model=use_model,
                max_tokens=max_tokens,
                temperature=temperature,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                extra_body=self._thinking_body() or None,
            )
            choice = response.choices[0] if response.choices else None
            content = choice.message.content if choice else ""
            usage = response.usage
            return LLMResponse(
                content=content or "",
                model=use_model,
                input_tokens=usage.prompt_tokens if usage else 0,
                output_tokens=usage.completion_tokens if usage else 0,
                stop_reason=(choice.finish_reason or "") if choice else "",
            )
        except ImportError:
            try:
                return await self._complete_httpx(
                    system_prompt,
                    user_prompt,
                    model=use_model,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
            except Exception as e:
                return LLMResponse(
                    content="",
                    model=use_model,
                    error=f"OpenAI 兼容 API 调用失败: {type(e).__name__}: {e}",
                )
        except Exception as e:
            return LLMResponse(
                content="",
                model=use_model,
                error=f"OpenAI API 调用失败: {type(e).__name__}: {e}",
            )

    async def stream_complete(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        model: str = "",
        temperature: float = 0.3,
        max_tokens: int = 2048,
    ) -> AsyncIterator[LLMStreamEvent]:
        """OpenAI Chat Completions 原生流式调用。"""
        use_model = model or self.default_model
        emitted = False
        input_tokens = 0
        output_tokens = 0
        try:
            client = self._get_client()
            stream = await client.chat.completions.create(
                model=use_model,
                max_tokens=max_tokens,
                temperature=temperature,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                stream=True,
                extra_body=self._thinking_body() or None,
            )
            finish_reason = ""
            async for chunk in stream:
                # 部分网关即使不传 stream_options 也会在最后一块返回 usage
                usage = getattr(chunk, "usage", None)
                if usage:
                    input_tokens = getattr(usage, "prompt_tokens", 0) or input_tokens
                    output_tokens = getattr(usage, "completion_tokens", 0) or output_tokens
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                if getattr(choice, "finish_reason", None):
                    finish_reason = choice.finish_reason
                delta = getattr(choice, "delta", None)
                # 推理模型（DeepSeek 等）的思考内容字段
                reasoning = (
                    getattr(delta, "reasoning_content", None)
                    or getattr(delta, "reasoning", None)
                ) if delta else None
                if reasoning:
                    if not self.disable_thinking:
                        yield LLMStreamEvent(type="thinking", text=reasoning)
                text = getattr(delta, "content", None) if delta else None
                if text:
                    emitted = True
                    yield LLMStreamEvent(type="delta", text=text)

            yield LLMStreamEvent(
                type="done",
                model=use_model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                stop_reason=finish_reason,
            )
        except ImportError:
            resp = await self._complete_httpx(
                system_prompt, user_prompt,
                model=use_model, temperature=temperature, max_tokens=max_tokens,
            )
            if resp.ok and resp.content:
                yield LLMStreamEvent(type="delta", text=resp.content)
            yield LLMStreamEvent(
                type="done",
                model=resp.model,
                input_tokens=resp.input_tokens,
                output_tokens=resp.output_tokens,
                stop_reason=resp.stop_reason,
                error=resp.error,
            )
        except Exception as e:
            if emitted:
                yield LLMStreamEvent(
                    type="done",
                    model=use_model,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    error=f"OpenAI 流式调用中断: {type(e).__name__}: {e}",
                )
                return
            resp = await self.complete(
                system_prompt, user_prompt,
                model=model, temperature=temperature, max_tokens=max_tokens,
            )
            if resp.ok and resp.content:
                yield LLMStreamEvent(type="delta", text=resp.content)
            yield LLMStreamEvent(
                type="done",
                model=resp.model,
                input_tokens=resp.input_tokens,
                output_tokens=resp.output_tokens,
                stop_reason=resp.stop_reason,
                error=resp.error,
            )

    async def test_connection(self) -> tuple[bool, str]:
        try:
            resp = await self.complete(
                system_prompt="You are a test assistant.",
                user_prompt="Reply with exactly: OK",
                max_tokens=10,
            )
            if resp.ok:
                return True, f"OpenAI 连接成功 (model: {resp.model})"
            return False, resp.error or "未知错误"
        except Exception as e:
            return False, f"OpenAI 连接失败: {e}"
