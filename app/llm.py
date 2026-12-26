"""A tiny streaming client for any OpenAI-compatible chat API with tool calling."""
import asyncio
import json
from collections.abc import AsyncIterator

import httpx

from . import config


class LLMError(Exception):
    pass


async def stream_chat(messages: list[dict], tools: list[dict]) -> AsyncIterator[tuple[str, object]]:
    """Same as _stream_chat, but network failures become an LLMError the chat can show."""
    try:
        async for event in _stream_chat(messages, tools):
            yield event
    except httpx.TimeoutException as exc:
        raise LLMError("The model took too long to answer. Please try again.") from exc
    except httpx.HTTPError as exc:
        raise LLMError(f"Network error: {type(exc).__name__}") from exc


async def _stream_chat(messages: list[dict], tools: list[dict]) -> AsyncIterator[tuple[str, object]]:
    """Yields ("text", piece) while streaming, then ("done", (assistant_message, usage))."""
    if not config.LLM_API_KEY:
        raise LLMError("LLM_API_KEY is not set on the server.")
    body = {"model": config.LLM_MODEL, "messages": messages, "tools": tools, "temperature": 0.2,
            "stream": True, "stream_options": {"include_usage": True}}
    headers = {"Authorization": f"Bearer {config.LLM_API_KEY}"}
    async with httpx.AsyncClient(timeout=httpx.Timeout(120, connect=15)) as client:
        for attempt in range(4):
            async with client.stream("POST", f"{config.LLM_BASE_URL}/chat/completions",
                                     json=body, headers=headers) as response:
                if response.status_code in (429, 500, 503) and attempt < 3:
                    await asyncio.sleep(5 * (attempt + 1))        # free tiers rate-limit often
                    continue
                if response.status_code != 200:
                    detail = (await response.aread()).decode()[:300]
                    raise LLMError(f"LLM request failed ({response.status_code}): {detail}")
                text, calls, usage = "", [], {}
                async for line in response.aiter_lines():
                    if not line.startswith("data:") or line.endswith("[DONE]"):
                        continue
                    chunk = json.loads(line[5:])
                    usage = chunk.get("usage") or usage
                    if not chunk.get("choices"):
                        continue
                    delta = chunk["choices"][0].get("delta") or {}
                    if delta.get("content"):
                        text += delta["content"]
                        yield "text", delta["content"]
                    for part in delta.get("tool_calls") or []:
                        _merge(calls, part)
                message = {"role": "assistant", "content": text}
                if calls:
                    message["tool_calls"] = calls
                yield "done", (message, usage)
                return


def _merge(calls: list[dict], part: dict) -> None:
    """Tool calls arrive in fragments; stitch them back together."""
    index = part.get("index")
    if index is None:                                   # some providers send whole calls without an index
        index = len(calls) if part.get("id") else max(len(calls) - 1, 0)
    while len(calls) <= index:
        calls.append({"id": f"call_{len(calls)}", "type": "function", "function": {"name": "", "arguments": ""}})
    call = calls[index]
    if part.get("id"):
        call["id"] = part["id"]
    if part.get("extra_content"):                       # Gemini needs its thought signature echoed back
        call["extra_content"] = part["extra_content"]
    function = part.get("function") or {}
    call["function"]["name"] += function.get("name") or ""
    call["function"]["arguments"] += function.get("arguments") or ""