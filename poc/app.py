"""Smart Search Chat — Gradio POC.

Type a question in Thai/English; a local LLM (vLLM) drives the read-only search tools and
answers, with face thumbnails when IMAGE_BASE_URL is set. Run from the repo root:

    .venv/bin/python poc/app.py
"""

from __future__ import annotations

import atexit
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
# make sibling modules importable whether launched as `python poc/app.py` or `-m`
sys.path.insert(0, _HERE)

from dotenv import load_dotenv

# poc/.env carries the vLLM/image knobs (LLM_BASE_URL, etc.); the repo-root .env (DB creds) is
# loaded by smart_search.config. Order is irrelevant — the key sets don't overlap and load_dotenv
# never overrides an already-set var.
load_dotenv(os.path.join(_HERE, ".env"))

import gradio as gr

from smart_search import db

import agent
import images
import llm

atexit.register(db.close_pool)

_IMG_TOOLS = ("search_detections", "get_detection", "find_similar_faces", "find_recurring_faces")


def _gallery_html(gallery: list[dict]) -> str:
    if not gallery:
        return ""
    figs = "".join(
        '<figure style="margin:0;text-align:center">'
        f'<img src="{g["url"]}" style="height:130px;border-radius:6px;object-fit:cover" loading="lazy" '
        'onerror="this.style.opacity=0.25"/>'
        f'<figcaption style="font-size:11px;color:#888">{g["caption"]}</figcaption></figure>'
        for g in gallery
    )
    return f'<div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:10px">{figs}</div>'


def _compose_final(answer: str, gallery: list[dict], tools_used: list[str]) -> str:
    parts = [answer or ""]
    html = _gallery_html(gallery)
    if html:
        parts.append(html)
    elif not images.enabled() and any(t in _IMG_TOOLS for t in tools_used):
        parts.append("\n\n_(รูป thumbnail ปิดอยู่ — ตั้งค่า `IMAGE_BASE_URL` + port-forward เพื่อแสดงรูป)_")
    return "\n".join(p for p in parts if p)


_THINK_TITLE = "🤔 Thinking"


def _close_open(bubbles: list) -> None:
    """Mark the last bubble 'done' if it's still a pending step/tool spinner."""
    if bubbles and bubbles[-1].metadata and bubbles[-1].metadata.get("status") == "pending":
        bubbles[-1].metadata["status"] = "done"


def _settle_thinking(bubbles: list, thinking: "gr.ChatMessage | None") -> None:
    """Finish a thinking bubble: keep+collapse it if it streamed tokens, else remove the empty spinner."""
    if thinking is None:
        return
    if thinking.content:
        thinking.metadata["status"] = "done"
    elif thinking in bubbles:
        bubbles.remove(thinking)


def respond(message: str, history: list[dict]):
    """Stream the agent live: 🤔 Thinking (model tokens) → 🔧 tool bubbles → final answer (token-by-token)."""
    bubbles: list[gr.ChatMessage] = []
    gallery: list[dict] = []
    tools_used: list[str] = []
    answer_bubble: gr.ChatMessage | None = None
    thinking: gr.ChatMessage | None = None

    try:
        for ev in agent.run_turn(message, history):
            kind = ev["type"]
            if kind == "step":
                thinking = gr.ChatMessage(content="", metadata={"title": _THINK_TITLE, "status": "pending"})
                bubbles.append(thinking)
            elif kind == "thinking":
                if thinking is not None:  # the model's real chain-of-thought (reasoning_content)
                    thinking.content = ev["text"]
            elif kind == "tool":
                _settle_thinking(bubbles, thinking)
                thinking = None
                tools_used.append(ev["name"])
                bubbles.append(gr.ChatMessage(content="", metadata={"title": f"🔧 {ev['name']}", "status": "pending"}))
            elif kind == "observation":
                _close_open(bubbles)
                gallery.extend(ev.get("gallery") or [])
            elif kind == "answer":
                _settle_thinking(bubbles, thinking)
                thinking = None
                if answer_bubble is None:
                    answer_bubble = gr.ChatMessage(content="", role="assistant")
                    bubbles.append(answer_bubble)
                answer_bubble.content = ev["text"]
            elif kind == "final":
                _settle_thinking(bubbles, thinking)
                thinking = None
                if answer_bubble is None:
                    answer_bubble = gr.ChatMessage(content="", role="assistant")
                    bubbles.append(answer_bubble)
                answer_bubble.content = _compose_final(ev["answer"], gallery, tools_used)
            yield bubbles
    except Exception as e:  # most often: vLLM endpoint not reachable / LLM_BASE_URL unset
        name = type(e).__name__
        if "Connection" in name or "APIConnection" in name:
            msg = (f"⚠️ เชื่อมต่อ LLM (vLLM) ไม่ได้ ({llm.base_url()})\n\n"
                   "โปรดตั้งค่า `LLM_BASE_URL` ให้ชี้ไปยัง endpoint ของ vLLM แล้วลองใหม่ครับ")
        else:
            msg = f"⚠️ เกิดข้อผิดพลาด: {name}: {e}"
        _close_open(bubbles)
        bubbles.append(gr.ChatMessage(content=msg, role="assistant"))
        yield bubbles


EXAMPLES = [
    "มีกล้องอะไรบ้าง และแต่ละตัวมีคนเยอะแค่ไหน",
    "ผู้ชายใส่เสื้อสีส้ม ช่วงวันที่ 28 พ.ค. มีใครบ้าง",
    "หาคนใส่เสื้อสีเหลือง",
    "ช่วงไหนคนเยอะที่สุดที่กล้อง gunnolab-test",
    "ขอรายละเอียดของ detection #1",
]

DESCRIPTION = (
    "ถามเป็นภาษาไทย/อังกฤษเกี่ยวกับข้อมูลใบหน้าจากกล้องวงจรปิด (POC). "
    "ข้อมูลปัจจุบันเป็น **ใบหน้าเท่านั้น** — ยังไม่มีข้อมูลรถ/ทะเบียน/เหตุการณ์/ตัวตน/แผนที่. "
    "เวลาทั้งหมดเป็นเวลากรุงเทพฯ."
)

demo = gr.ChatInterface(
    fn=respond,
    title="Smart Search Chat (POC)",
    description=DESCRIPTION,
    examples=EXAMPLES,
)

if __name__ == "__main__":
    demo.launch(
        server_name=os.environ.get("POC_HOST", "127.0.0.1"),
        server_port=int(os.environ.get("POC_PORT", "7860")),
    )
