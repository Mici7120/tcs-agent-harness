"""OpenAI-compatible provider supporting OpenAI, Ollama, vLLM, DeepSeek, and OpenRouter."""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator
from typing import Any

import httpx

from tcs_harness.types import Message, ModelResponse, Role, TokenUsage, ToolCall, ToolSpec


class OpenAICompatibleProvider:
    """Unified Chat Completions adapter for OpenAI and local/compatible servers."""

    def __init__(
        self,
        model_name: str = "gpt-4.1",
        api_key: str | None = None,
        base_url: str | None = None,
        require_api_key: bool = True,
    ) -> None:
        self.model_name = model_name
        self._api_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        self._base_url = (
            base_url or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1"
        ).rstrip("/")
        self._require_api_key = require_api_key

    def _format_messages(
        self, messages: list[Message], system_prompt: str
    ) -> list[dict[str, Any]]:
        formatted: list[dict[str, Any]] = []
        extra_sys = [m.content for m in messages if m.role == Role.SYSTEM and m.content]
        full_system = "\n\n".join(p for p in [system_prompt, *extra_sys] if p).strip()
        if full_system:
            formatted.append({"role": "system", "content": full_system})

        for msg in messages:
            if msg.role == Role.SYSTEM:
                continue
            if msg.role == Role.USER:
                formatted.append({"role": "user", "content": msg.content})
            elif msg.role == Role.ASSISTANT:
                entry: dict[str, Any] = {"role": "assistant", "content": msg.content or None}
                if msg.tool_calls:
                    entry["tool_calls"] = [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                            },
                        }
                        for tc in msg.tool_calls
                    ]
                formatted.append(entry)
            elif msg.role == Role.TOOL:
                formatted.append(
                    {
                        "role": "tool",
                        "tool_call_id": msg.tool_call_id or "",
                        "name": msg.name or "tool",
                        "content": msg.content,
                    }
                )
        return formatted

    async def generate(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
        system_prompt: str = "",
        temperature: float = 0.1,
    ) -> ModelResponse:
        if self._require_api_key and not self._api_key:
            raise RuntimeError("OPENAI_API_KEY is not set.")

        payload: dict[str, Any] = {
            "model": self.model_name,
            "temperature": temperature,
            "messages": self._format_messages(messages, system_prompt),
        }
        if tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters,
                    },
                }
                for t in tools
            ]

        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(
                f"{self._base_url}/chat/completions", headers=headers, json=payload
            )
            resp.raise_for_status()
            data = resp.json()

        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        content = message.get("content") or ""

        tool_calls: list[ToolCall] = []
        for raw_tc in message.get("tool_calls") or []:
            fn = raw_tc.get("function") or {}
            raw_args = fn.get("arguments") or "{}"
            try:
                parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            except json.JSONDecodeError:
                parsed_args = {"_raw": raw_args}
            tool_calls.append(
                ToolCall(
                    id=raw_tc.get("id", ""),
                    name=fn.get("name", ""),
                    arguments=parsed_args,
                )
            )

        usage_raw = data.get("usage") or {}
        return ModelResponse(
            content=content,
            tool_calls=tool_calls,
            usage=TokenUsage(
                input_tokens=usage_raw.get("prompt_tokens", 0),
                output_tokens=usage_raw.get("completion_tokens", 0),
            ),
            model=data.get("model", self.model_name),
            stop_reason=choice.get("finish_reason") or "stop",
        )

    async def generate_stream(
        self,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
        system_prompt: str = "",
        temperature: float = 0.1,
    ) -> AsyncIterator[str | ModelResponse]:
        if self._require_api_key and not self._api_key:
            raise RuntimeError("OPENAI_API_KEY is not set.")

        payload: dict[str, Any] = {
            "model": self.model_name,
            "temperature": temperature,
            "stream": True,
            "messages": self._format_messages(messages, system_prompt),
        }
        if tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters,
                    },
                }
                for t in tools
            ]

        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        text_chunks: list[str] = []
        tc_accum: dict[int, dict[str, str]] = {}
        finish_reason = "stop"
        usage = TokenUsage()

        async with (
            httpx.AsyncClient(timeout=120.0) as client,
            client.stream(
                "POST", f"{self._base_url}/chat/completions", headers=headers, json=payload
            ) as resp,
        ):
            resp.raise_for_status()
            async for raw_line in resp.aiter_lines():
                line = raw_line.strip()
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                event = json.loads(data_str)
                if event.get("usage"):
                    u = event["usage"]
                    usage = TokenUsage(
                        input_tokens=u.get("prompt_tokens", 0),
                        output_tokens=u.get("completion_tokens", 0),
                    )
                choices = event.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                if choices[0].get("finish_reason"):
                    finish_reason = choices[0]["finish_reason"]
                if delta.get("content"):
                    piece = str(delta["content"])
                    text_chunks.append(piece)
                    yield piece
                for tc_delta in delta.get("tool_calls") or []:
                    idx = int(tc_delta.get("index", 0))
                    slot = tc_accum.setdefault(idx, {"id": "", "name": "", "args": ""})
                    if tc_delta.get("id"):
                        slot["id"] = tc_delta["id"]
                    fn = tc_delta.get("function") or {}
                    if fn.get("name"):
                        slot["name"] += fn["name"]
                    if fn.get("arguments"):
                        slot["args"] += fn["arguments"]

        tool_calls: list[ToolCall] = []
        for idx in sorted(tc_accum):
            slot = tc_accum[idx]
            try:
                parsed = json.loads(slot["args"]) if slot["args"] else {}
            except json.JSONDecodeError:
                parsed = {"_raw": slot["args"]}
            tool_calls.append(ToolCall(id=slot["id"] or f"tc_{idx}", name=slot["name"], arguments=parsed))

        yield ModelResponse(
            content="".join(text_chunks),
            tool_calls=tool_calls,
            usage=usage,
            model=self.model_name,
            stop_reason=finish_reason,
        )
