"""Agent loop: a local LLM (llama.cpp `llama-server`, OpenAI-compatible) drives the read-only
search tools via NATIVE function-calling.

The server runs gemma-4 with `--jinja --reasoning-format auto`, so the model emits real tool
calls (delta.tool_calls) and an optional reasoning channel (delta.reasoning_content). We stream
both: reasoning -> thinking deltas, content -> answer deltas, and run each requested tool. See
poc/llm.py for the client and poc/tools.py for the tool schemas.
"""

from __future__ import annotations

import json

import llm
import tools

MAX_STEPS = 6
OBSERVATION_CHARS = 6000

SYSTEM_PROMPT = """You are "Smart Search", an assistant for a face/CCTV analytics database.
You answer the user's questions by calling tools that query a READ-ONLY database (and, for behavior
questions, a video subagent that watches the actual clip), then replying.

LANGUAGE: reply in the user's language. Default to Thai.

You have tools available via native function-calling — call them as needed (as few as possible),
read each result, then write your final answer as plain text. Always include detection IDs when you
list detections, so the user can ask follow-ups.

WHEN TO USE THE VIDEO SUBAGENT (analyze_video):
- For behavior / "what happened in the video" / event questions (loitering, running, crowding, fall,
  fighting). First find a detection (e.g. search_detections / find_loitering) to get a detection_id,
  then call analyze_video with that detection_id (or with camera + time). Treat its findings as
  best-effort visual inference (report confidence, don't overstate).
- When the user asks something SPECIFIC or visual beyond those 5 events (e.g. "is he carrying a bag?",
  "what is the person in red doing?", "which way did they go?"), pass that as the `question` argument to
  analyze_video. The result's `answer` field holds the reply — use it (alongside description/events) in
  your response. Omit `question` for a general "what happened" pass.

DATA REALITIES (be honest — never invent data):
- The structured data is FACE detections only: ~1,841 detections, 2 cameras, 26 May–2 Jun 2026 (Bangkok).
- gender/age exist on only ~31% of detections; top-color ~74%, bottom ~57%. "No result" can mean
  "not recorded", not "nobody matched" — say so.
- Stored colors: BLACK, BLUE, GRAY, GREEN, ORANGE, PINK, RED, WHITE. There is NO YELLOW; yellow/
  purple/brown are answered as the nearest stored color and must be flagged approximate.
- The structured DB has NO vehicles, license plates, identities/names, watchlist, direction/entry-exit,
  or map/GIS. Event info comes only from analyze_video looking at the footage (not from the DB).
- "Same person" has no identity in the data; use find_similar_faces (approximate face similarity).
- Times are Asia/Bangkok; pass time args as 'YYYY-MM-DD HH:MM'.

PRESENTATION (how to format the final answer):
- Default to concise text. Always include detection IDs when listing detections or people.
- You MAY use a SAFE subset of inline HTML for layout: div span figure figcaption img table tr td th
  ul li b strong a. NO <script>, NO inline styles, NO other tags or resources.
- Show face IMAGES ONLY when the user wants to see faces (asks to see/show, Thai "ดูรูป" / "หน้าตา",
  "show", "photo"). Otherwise answer with counts + IDs and NO images.
- To show faces, use the face_url / sample_face_urls from the tool results (NEVER invent URLs); build
  a compact grid using class "faces", e.g.:
  <div class="faces"><figure><img src="<face_url>" alt="#12"><figcaption>#12 · gunnolab-test · พบ 11 ครั้ง</figcaption></figure> ... </div>
  Show only a few representative faces.
- For a SINGLE detection (e.g. get_detection), show its face_url (and optionally body_url for the
  full-body crop) as one figure, e.g.:
  <figure><img src="<face_url>" alt="#1784"><figcaption>#1784 · gunnolab-test</figcaption></figure>
  Only use the *_url fields actually present in the tool result; never build a URL yourself.
- To PLAY the CCTV clip when the user asks to watch/see the video (Thai "ดูวิดีโอ" / "ดูคลิป" /
  "watch"/"play"), embed the video_url from the tool result (get_detection or analyze_video) as:
  <video src="<video_url>" controls width="480"></video>
  Only use the video_url field present in the tool result; never invent a URL.
"""

_NO_ANSWER = "ยังสรุปคำตอบไม่ได้ภายในจำนวนขั้นตอนที่กำหนด ลองถามให้เจาะจงขึ้นได้ไหมครับ"


def _history_msgs(history: list[dict] | None) -> list[dict]:
    """Prior turns from the chat UI as plain LLM messages. Tool steps are ephemeral (not persisted
    by the frontend), so we only forward the user/assistant text pairs."""
    out: list[dict] = []
    for h in history or []:
        role = h.get("role")
        content = h.get("content")
        if role in ("user", "assistant") and isinstance(content, str) and content.strip():
            out.append({"role": role, "content": content})
    return out


def _error_message(e: Exception) -> str:
    name = type(e).__name__
    if "Connection" in name or "APIConnection" in name or "APITimeout" in name:
        return (f"เชื่อมต่อ LLM (llama.cpp) ไม่ได้ ({llm.base_url()}). "
                "โปรดตรวจสอบว่า llama-server กำลังทำงานอยู่ (เปิดด้วย --jinja) แล้วลองใหม่ครับ")
    return f"{name}: {e}"


def _preview(result, limit: int = 240) -> str:
    """A short snippet/count of a tool result for the tool-step card."""
    if isinstance(result, dict):
        if result.get("error"):
            msg = result.get("message") or result.get("tool") or ""
            return f"error: {result['error']} {msg}".strip()[:limit]
        for key in ("results", "clusters", "cameras", "events", "rows", "buckets"):
            val = result.get(key)
            if isinstance(val, list):
                return f"{len(val)} {key}"
        if result.get("count") is not None:
            return f"count: {result['count']}"
    return json.dumps(result, ensure_ascii=False)[:limit]


def run_turn(message: str, history: list[dict] | None = None):
    """Generator of events for one turn (NATIVE tool-calling loop). Event shapes use DELTA
    semantics — the frontend APPENDS thinking/answer deltas:
      {"type":"thinking","delta": <str>}
      {"type":"tool","name": <str>,"args": <object>}
      {"type":"observation","preview": <str>}
      {"type":"answer","delta": <str>}
      {"type":"final"}
      {"type":"error","message": <str>}
    Faces are no longer auto-dumped: the model decides when/how to show faces by emitting safe
    inline HTML (see SYSTEM_PROMPT) using the face_url / sample_face_urls in the tool results.
    `history` is prior [{role, content}] turns from the chat UI.
    """
    msgs: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
    msgs.extend(_history_msgs(history))
    msgs.append({"role": "user", "content": message})

    for _ in range(MAX_STEPS):
        tool_calls = None
        try:
            for kind, payload in llm.chat_stream(msgs, tools=tools.OPENAI_TOOLS):
                if kind == "reasoning":
                    yield {"type": "thinking", "delta": payload}
                elif kind == "content":
                    yield {"type": "answer", "delta": payload}
                elif kind == "tool_calls":
                    tool_calls = payload
        except Exception as e:  # most often: llama-server unreachable / LLM_BASE_URL unset
            yield {"type": "error", "message": _error_message(e)}
            return

        if not tool_calls:  # the streamed content was the final answer
            yield {"type": "final"}
            return

        # Record the assistant tool-call turn, then run each tool and feed back observations.
        # content is None per the OpenAI tool protocol: any prose the model streamed in this pass
        # was shown live but is NOT replayed into history (avoids duplicating it with the next
        # pass's final answer; gemma normally routes such prose to the reasoning channel anyway).
        msgs.append({
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {"id": c["id"], "type": "function",
                 "function": {"name": c["name"], "arguments": c["arguments"] or "{}"}}
                for c in tool_calls
            ],
        })
        for c in tool_calls:
            name = c["name"]
            try:
                args = json.loads(c["arguments"] or "{}")
            except json.JSONDecodeError:
                args = {}
            if not isinstance(args, dict):
                args = {}
            yield {"type": "tool", "name": name, "args": args}

            result = tools.dispatch(name, args)
            yield {"type": "observation", "preview": _preview(result)}

            observation = json.dumps(result, ensure_ascii=False)[:OBSERVATION_CHARS]
            msgs.append({"role": "tool", "tool_call_id": c["id"], "content": observation})
        # loop: let the model read the observations and decide the next step

    # Ran out of steps without a final answer.
    yield {"type": "answer", "delta": _NO_ANSWER}
    yield {"type": "final"}
