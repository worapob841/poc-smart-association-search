# The agent loop, explained from zero

A plain-language guide to how this chat app actually answers your questions. **No prior AI knowledge
assumed** — every technical word is defined the first time it appears, and there's a
[glossary](#glossary) at the end. For the precise, technical version, see
[`01-architecture.md`](01-architecture.md).

> **Runtime in one line.** The model runs on **llama.cpp** (a program that loads and serves the model)
> using a model called **gemma**, and it asks for data using its **built-in (native) tool-calling**
> feature. *(Historical aside: an earlier version of this POC used a hand-rolled "JSON-in-text"
> convention instead of native tool-calling — that is gone, and the rest of this doc describes only the
> current native approach.)*

By the end you'll understand: what an "agent loop" is, why we need one, and exactly what happens between
you typing a question and getting an answer.

---

## 1. The core problem

The app is powered by an **LLM** (Large Language Model — the kind of AI behind chat assistants; ours is a
model called *gemma*). An LLM is, at heart, a **text predictor**: you give it some text, and it produces
the text that should come next. That's *all* it does.

That creates a problem. If you ask *"how many cameras are there?"*, the model has **no way to look inside
the database** — the real answer lives in Postgres (the database), not inside the model. Left alone, the
model would just *guess* a plausible-sounding number. For a real product, guessing is useless (and
dangerous).

The **agent loop** is the solution. It gives the model a way to *fetch real data first*, then answer
based on what came back. It turns a passive text-predictor into something that can take **actions**.

---

## 2. An analogy

Imagine a sharp assistant sitting in a room. They're smart and well-spoken, but they **can't see your
filing cabinets**. What they *can* do is fill out a request slip — *"please bring me the list of
cameras"* — and slide it under the door. A clerk fetches the exact records and slides them back. Now the
assistant reads the real data and writes you a correct answer.

- The **assistant** = the LLM (good at language and decisions, but blind to your data).
- The **clerk + filing cabinets** = the **tools** + the database.
- The **person sliding slips back and forth under the door** = the **agent loop** (our code).

The whole trick is that back-and-forth. That's the loop.

---

## 3. The pattern: think → act → observe → repeat

This back-and-forth has a name: **ReAct** (short for *Reason + Act*). Every round, the model **reasons**
about what it needs, **acts** by requesting a tool, **observes** the result, and repeats until it can
answer.

```
   your question
        │
        ▼
   ┌─────────┐   "I need the camera list"    ┌──────────────┐
   │   LLM   │ ───────────────────────────▶  │   run a TOOL │
   │ (gemma) │                               │ list_cameras │
   └─────────┘ ◀───────────────────────────  └──────────────┘
        │           the result (we call
        │           this an OBSERVATION)
        ▼
   enough info?  ── no ──▶ loop again (ask for another tool)
        │
       yes
        ▼
   write the final answer  ──▶  you
```

- **Think:** the model decides what it needs.
- **Act:** it requests a tool (a small function that fetches data).
- **Observe:** our code runs that tool and feeds the result back to the model.
- **Repeat:** until the model has what it needs, then it writes the answer in plain language.

---

## 4. The three players

| Player | Role | In the code |
|---|---|---|
| **The LLM** (gemma on llama.cpp) | The "brain." Makes decisions and writes the final answer. **Never touches the database directly.** | `poc/llm.py` |
| **Tools** | Small **read-only** functions that fetch real data (list cameras, search detections, get one detection, watch a clip…). There are **9**. | `poc/tools.py` |
| **The loop** (the "orchestrator") | Passes messages between you, the LLM, and the tools, round after round. | `poc/agent.py` → `run_turn()` |

> **Read-only** means the tools can only *look at* data, never change or delete it. That's a hard safety
> guarantee in this app.

The 9 tools are: `describe_schema`, `list_cameras`, `search_detections`, `find_loitering`,
`get_detection`, `find_similar_faces`, `find_recurring_faces`, `run_sql` (a guarded, SELECT-only query),
and `analyze_video` (watch a short clip — see [`03-video-understanding.md`](03-video-understanding.md)).

---

## 5. How a text model "calls" a function — native tool-calling

Here's the clever part. The model can **only output text** — it can't literally reach out and run a
Python function. So how does it "use a tool"?

**Native tool-calling** is the feature that bridges the gap, and it's what this app uses today:

1. **We hand the model a menu of tools.** With every request, our code attaches a list of the 9 tools —
   each one's *name*, a short *description*, and the *inputs* it accepts (for example, `search_detections`
   accepts a camera name, a time range, a gender, colors, and so on). This menu is built in
   `poc/tools.py` (`OPENAI_TOOLS`).
2. **The model picks one and fills in the inputs.** Instead of writing the request as ordinary prose, the
   model server (llama.cpp) returns it as a separate, **structured tool request** — a clean object with a
   tool *name* and its *arguments*. Conceptually:

   ```
   tool call → list_cameras
   arguments → { }            (this tool needs no inputs)
   ```

3. **Our loop runs the matching function and hands the result back** to the model as an **observation**
   (see the next sections). The model then either asks for another tool or writes your answer.

The important part: because the tool request comes back as its own structured field (the code reads it
from `tool_calls`), there's **no fragile text-parsing** on our side. The model says *"call this tool with
these inputs,"* and we do exactly that.

> *(Historical aside, one sentence: an earlier build instead asked the model to type a raw
> `{"action": …}` JSON object inside its normal text reply, which our code parsed by hand — that
> convention has been fully replaced by native tool-calling.)*

---

## 6. Worked example A — "How many cameras are there?" (one tool)

Let's trace one full turn.

**Step 1 — we prepare the model's input.** We send it three things stuck together:

- a **system prompt** (the rulebook: how to behave, the menu of tools, and honesty caveats about the
  data),
- any earlier conversation,
- your question: *"How many cameras are there?"*

**Step 2 — the model's first reply is a tool request** (a structured `tool_calls` entry, not prose):

```
tool call → list_cameras
arguments → { }
```

It reasoned: *"to count cameras, I should fetch the camera list."*

**Step 3 — the loop runs the tool.** It calls the real function behind `list_cameras`, which queries
Postgres and returns the actual rows:

```json
{"cameras": [
  {"title": "gunnolab-test",    "active": true},
  {"title": "gunnolab-ui-test", "active": false}
]}
```

**Step 4 — the loop feeds the result back** to the model as an **OBSERVATION** (added to the conversation
as a `tool` message), then asks it to continue.

**Step 5 — the model's second reply has no tool request**, just plain answer text — so the loop knows
this is the final answer and stops. (The app replies in your language; the default is Thai.)

> มีกล้องทั้งหมด 2 ตัว: **gunnolab-test** (กำลังใช้งาน) และ **gunnolab-ui-test** (ปิดอยู่)

That's the whole loop: **one** tool round, then the answer.

---

## 7. Worked example B — when one tool isn't enough (two tools)

Some questions need **several** tools in a row. Take:
*"How many people in a red top did the main camera see on 28 May?"*

The model doesn't actually know the camera's exact name yet, so it looks it up first, then searches.

```
Round 1:  tool call → list_cameras
          arguments → { }
          ↳ OBSERVATION: the active camera is "gunnolab-test"

Round 2:  tool call → search_detections
          arguments → {
            "camera":    "gunnolab-test",
            "start":     "2026-05-28 00:00",
            "end":       "2026-05-28 23:59",
            "top_color": "RED"
          }
          ↳ OBSERVATION: { "count": 12, "detections": [ {"id": 311, ...}, ... ] }

Round 3:  (no tool request — plain answer text)   ← final answer
          "วันที่ 28 พ.ค. กล้อง gunnolab-test พบคนใส่เสื้อสีแดง 12 ครั้ง (เช่น detection #311 ...)"
```

A few things worth noticing:

- **Times are Asia/Bangkok**, and the model passes them in `YYYY-MM-DD HH:MM` form.
- **Colors are an enum** — the database stores `BLACK, BLUE, GRAY, GREEN, ORANGE, PINK, RED, WHITE` (there
  is **no yellow**). Ask for "yellow" and the model answers with the nearest stored color and *flags* that
  it did so, rather than pretending yellow exists.
- Each round, the model sees the **latest** observation and decides the **next** step. That's why it's a
  *loop* and not a single call.

**Safety valve:** the loop is capped at **6 rounds** (`MAX_STEPS = 6` in `poc/agent.py`). If the model
hasn't reached an answer by then, the app stops — so a confused model can never loop forever.

---

## 8. A subtle but important point: the model has no memory

The LLM does **not** remember anything between calls. It only knows what we put in front of it *each
time*. So on every round, the loop **resends the entire conversation so far**: the system prompt, your
question, every tool request the model already made, and every observation that came back.

That growing list of messages **is** the model's working memory for the turn. (After the turn, the app
also keeps your earlier questions and answers as chat history — but it deliberately strips out the
behind-the-scenes tool chatter so the next question starts clean.)

The maximum amount of text a model can "hold in mind" at once is its **context window** (gemma's is very
large here — about 131,000 tokens). Even so, a single tool result can be huge, so the loop **truncates**
each observation to a safe size (`OBSERVATION_CHARS = 6000`) before feeding it back.

---

## 9. What you see on screen while it runs (streaming)

Instead of freezing until the end, the app shows the loop **live** — this is called **streaming**
(displaying output as it's produced, piece by piece). The frontend builds the assistant's message as an
ordered list of **blocks**, appended in the exact order events arrive, so a multi-step turn reads like a
**timeline**:

- **💭 Thinking** — the model's private reasoning, *if* the server surfaces it. gemma has a native
  thinking channel; when those reasoning tokens come back they fill a collapsible panel (open while it's
  still streaming). On some builds the reasoning may **never appear** — and that's fine; the app never
  invents fake thinking.
- **🔧 Tool step** — one collapsible entry per tool call, showing the tool **name**, the **arguments** the
  model chose, and a short **preview** of the observation that came back.
- **The answer** — streamed in as plain text/Markdown, word by word.

Because the blocks are in arrival order, the panels **interleave chronologically**, e.g.
*think → tool + result → think → tool + result → … → answer*. You can literally watch the model reason,
look something up, reason again, and then write.

**Faces are on-demand.** The timeline and observations contain **no images**. The app shows face
thumbnails **only when you explicitly ask** to see them — in that case the model itself writes a small
image grid into its answer using the picture links the tools returned (it never invents image URLs, and
image thumbnails only work at all if the deployment has set an image base URL).

---

## 10. The honesty rules

The system prompt tells the model the **truth about the data** so it doesn't over-promise. The key
realities (read-only, **faces only**):

- The database has **faces only** — there are **no vehicles, license plates, names/identities,
  watchlists, direction-of-travel, or maps**. If you ask for those, the model says it can't, instead of
  guessing.
- Many attributes are **missing on most records**: gender and age are present on only ~31% of detections;
  a top color on ~74%, a bottom color on ~57%.
- **"No result" can mean "not recorded," not "nobody matched."** Absence of data is not proof of absence
  in the real world, and the model is told to phrase it that way.
- The dataset is small and bounded: ~1,841 detections from 2 cameras, spanning 26 May – 2 Jun 2026
  (Asia/Bangkok).

The model is instructed to **say so** rather than invent data. The full list of caveats lives in
[`01-architecture.md`](01-architecture.md); the bigger picture of what the system can and can't do is in
[`../../plans/pm/03-feature-gap-analysis.md`](../../plans/pm/03-feature-gap-analysis.md).

---

## 11. Where this lives in the code

| You read about… | It's here |
|---|---|
| The loop itself (rounds, tool dispatch, observations, streamed events) | `poc/agent.py` → `run_turn()` |
| The menu of tools and what each does | `poc/tools.py` (`OPENAI_TOOLS`, `dispatch`) |
| Talking to the model (and splitting reasoning vs. answer vs. tool calls) | `poc/llm.py` → `chat_stream()` |
| The precise, technical write-up | [`01-architecture.md`](01-architecture.md) |

---

## Glossary

- **LLM (Large Language Model):** an AI trained to predict and generate text (here, *gemma*). The "brain."
- **Token:** the small chunks of text an LLM reads and writes (roughly a word-piece). Models think in
  tokens.
- **Inference:** one run of the model producing output from an input. Each "round" above is an inference.
- **Prompt:** the text we send the model. It has **roles**: the **system** prompt (rules/setup), the
  **user** messages (your questions), the **assistant** messages (the model's replies), and **tool**
  messages (observations from tools).
- **Context window:** the maximum amount of text (in tokens) a model can consider at once — its
  short-term memory limit. gemma's here is ~131k tokens.
- **Tool / native tool-calling:** the model's built-in ability to request a real function (here, a
  read-only database lookup) as a structured request, instead of guessing.
- **Agent:** an LLM hooked up to tools in a loop so it can take actions, not just chat.
- **ReAct (Reason + Act):** the think → act → observe → repeat pattern this loop follows.
- **Observation:** the result of a tool, fed back to the model so it can decide the next step.
- **llama.cpp / `llama-server`:** the software that *serves* the model — runs it and exposes it over the
  network (OpenAI-compatible) so the app can send prompts to it.
- **OpenAI-compatible API:** a common request/response format for talking to LLM servers; llama.cpp
  speaks it, so the same client code works against many models.
- **Streaming:** showing the model's output progressively as it's generated, instead of waiting for the
  whole thing.
- **Reasoning / chain-of-thought:** a model "thinking out loud" before answering. gemma has a native
  thinking channel; when the server surfaces those tokens, that's what the 💭 Thinking panel shows (and
  on some builds it may not appear at all).
