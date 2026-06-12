# smart-search — Product Overview (for PM)

> *Engineering source: [`../00-overview.md`](../00-overview.md). This is the PM-facing translation.*

## In one line

A tool that lets someone **ask a security-camera / face database questions in plain Thai or
English and get answers back** — through an AI assistant, with no SQL and no dashboards.

## The problem it solves

The platform records a lot of face/video-analytics data, but getting answers out of it normally
means writing database queries. This tool removes that step: an analyst or operator types a normal
question and the AI assistant turns it into the right lookup automatically.

## The kind of questions it can answer

- **"ผู้ชายใส่เสื้อสีเหลืองเดินเข้าประตูหน้าเวลา 9 โมง"** — *a man in a yellow shirt entering the
  front door at 9am.* → who matches that description, at that camera, around that time.
- **"มีใครมีพฤติกรรมแปลกๆ ในช่วงเวลานี้ของทุกวันไหม เช่น มาเดินเตร่ที่หน้ากล้องตัวเดิมเป็น pattern"**
  — *is anyone loitering / showing a recurring pattern at the same camera?* → busy time windows and
  repeat appearances.

## Key product decisions (in plain terms)

| Decision | What it means for the product |
|---|---|
| **Read-only by design** | The tool can **only look up and report** data. It can never change, add, or delete anything — safe to point at the real database. |
| **The AI assistant does the language understanding** | There's no separate AI model to license or host inside this tool. The assistant the user is already talking to (e.g. Claude) interprets the question and calls the tool. |
| **Answers Thai and English** | Including Thai color words and Thai time phrases ("9 โมง", "ช่วงเช้า"). |
| **Times shown in Bangkok** | Users ask and read times in local Bangkok time; the conversion is handled for them. |
| **Honest about the data** | Where the data can't answer a question precisely, the tool gives a best-effort answer **and says so**, rather than pretending. (See [`01-database-schema.md`](./01-database-schema.md) for the gaps that drive this.) |

## Status

Built and verified end-to-end against the live database. One rollout step remains — connecting the
tool to the assistant. See [`task.md`](./task.md).
