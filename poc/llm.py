"""Generic OpenAI-compatible LLM layer (targets llama.cpp `llama-server`).

Both the main chat agent and the video subagent go through here, so they can use different
models/endpoints (e.g. the main gemma model for chat, the same or another VL model for
analyze_video) without duplicating client setup. Endpoint + models come from env.

The server is llama.cpp's OpenAI-compatible API at /v1. Launched with `--jinja
--reasoning-format auto`, the gemma template exposes native tool-calling and a reasoning
("thought") channel. We turn the channel on per-request via
`extra_body={"chat_template_kwargs": {"enable_thinking": True}}`.
"""

from __future__ import annotations

import json
import os

from openai import OpenAI

DEFAULT_BASE_URL = "http://127.0.0.1:8080/v1"  # llama.cpp llama-server default port
DEFAULT_MODEL = "google/gemma-4-26B-A4B-it-qat-q4_0-gguf:Q4_0"

_clients: dict[str, OpenAI] = {}


def base_url() -> str:
    return os.environ.get("LLM_BASE_URL", DEFAULT_BASE_URL)


def get_client(url: str | None = None) -> OpenAI:
    url = url or base_url()
    if url not in _clients:
        # llama.cpp ignores the key, but the SDK requires a non-empty string -> default EMPTY.
        _clients[url] = OpenAI(base_url=url, api_key=os.environ.get("LLM_API_KEY", "EMPTY"))
    return _clients[url]


def get_model(model: str | None = None, env: str = "LLM_MODEL") -> str:
    if model:
        return model
    m = os.environ.get(env)
    if m:
        return m
    try:  # auto-detect whatever the server has loaded
        return get_client().models.list().data[0].id
    except Exception:
        return DEFAULT_MODEL


def _enable_thinking_extra_body() -> dict:
    """Turns on gemma's native reasoning channel (delta.reasoning_content) per request."""
    return {"chat_template_kwargs": {"enable_thinking": True}}


def _resolve_max_tokens(value=None, env: str = "LLM_MAX_TOKENS", default: int = 1024) -> int | None:
    """Resolve the per-call output cap (OpenAI max_tokens -> llama.cpp n_predict).

    Precedence: explicit `value` > env var > `default`. Returns None for "unlimited" (0/-1/blank/
    none/unlimited/inf) — callers then OMIT max_tokens so llama.cpp uses its n_predict=-1 default
    (generate until EOS / the context window).
    """
    if value is None:
        raw = os.environ.get(env)
        value = default if raw is None or raw.strip() == "" else raw
    s = str(value).strip().lower()
    if s in ("0", "-1", "none", "unlimited", "inf", ""):
        return None
    return int(s)


def chat(messages, *, model: str | None = None, base_url: str | None = None,
         temperature: float = 0.2, max_tokens: int | None = None) -> str:
    """Non-streaming completion returning the visible text.

    `messages` may contain multimodal content-part lists (e.g. a video data-URI part for
    analyze_video); they are passed through to the OpenAI-compatible endpoint unchanged.
    `max_tokens` defaults to LLM_MAX_TOKENS (None/unlimited omits the cap).
    """
    client = get_client(base_url)
    kwargs: dict = dict(model=model or get_model(), messages=messages, temperature=temperature)
    mt = _resolve_max_tokens(max_tokens)
    if mt is not None:
        kwargs["max_tokens"] = mt
    resp = client.chat.completions.create(**kwargs)
    msg = resp.choices[0].message
    text = (msg.content or "").strip()
    if not text:  # reasoning-on builds can route the whole reply to the thought channel
        text = (getattr(msg, "reasoning_content", None) or "").strip()
    return text


def chat_stream(messages, *, tools=None, tool_choice="auto", model: str | None = None,
                base_url: str | None = None, temperature: float = 0.3, max_tokens: int | None = None):
    """Yield ("kind", payload) tuples as the model generates, where kind is:
      "reasoning"  — chain-of-thought fragment (delta.reasoning_content); may never appear.
      "content"    — visible answer fragment (delta.content).
      "tool_calls" — emitted ONCE at stream end (finish_reason == "tool_calls") as a list of
                     {"id","name","arguments"} dicts, accumulated from delta.tool_calls by index.

    Pass `tools` (OpenAI tool schemas) + `tool_choice` to enable native function-calling.
    `max_tokens` defaults to LLM_MAX_TOKENS (None/unlimited omits the cap → llama.cpp n_predict -1).
    """
    client = get_client(base_url)
    kwargs: dict = dict(
        model=model or get_model(), messages=messages,
        temperature=temperature, stream=True,
        extra_body=_enable_thinking_extra_body(),
    )
    mt = _resolve_max_tokens(max_tokens)
    if mt is not None:
        kwargs["max_tokens"] = mt
    if tools:
        kwargs["tools"] = tools
        kwargs["tool_choice"] = tool_choice
    stream = client.chat.completions.create(**kwargs)

    # Accumulate streamed tool-call fragments by index: id + name arrive once, arguments stream.
    acc: dict[int, dict] = {}
    finish_reason = None
    for chunk in stream:
        if not chunk.choices:
            continue
        choice = chunk.choices[0]
        if choice.finish_reason:
            finish_reason = choice.finish_reason
        delta = choice.delta
        if delta is None:
            continue
        reasoning = getattr(delta, "reasoning_content", None)  # gemma thought channel; None if off
        if reasoning:
            yield ("reasoning", reasoning)
        if delta.content:
            yield ("content", delta.content)
        for tc in (getattr(delta, "tool_calls", None) or []):
            idx = tc.index if tc.index is not None else 0
            slot = acc.setdefault(idx, {"id": None, "name": None, "arguments": ""})
            if tc.id:
                slot["id"] = tc.id
            fn = getattr(tc, "function", None)
            if fn is not None:
                if getattr(fn, "name", None):
                    slot["name"] = fn.name
                if getattr(fn, "arguments", None):
                    slot["arguments"] += fn.arguments

    # Emit the collected calls when the model finished on tools (or whenever any accumulated,
    # since some builds don't set finish_reason reliably while still streaming tool_calls).
    if acc and (finish_reason == "tool_calls" or any(s["name"] for s in acc.values())):
        calls = [acc[i] for i in sorted(acc) if acc[i].get("name")]
        if calls:
            yield ("tool_calls", calls)


def extract_json(text: str):
    """Parse a single JSON object from a model reply, tolerating code fences / stray prose.

    Still used by video.py to parse the JSON event report from the (non-streaming) video model.
    """
    if not text:
        return None
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        if "\n" in t:
            t = t.split("\n", 1)[1]
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    start = t.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(t)):
            ch = t[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(t[start:i + 1])
                        except json.JSONDecodeError:
                            break
        start = t.find("{", start + 1)
    return None
