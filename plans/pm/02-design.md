# How It Works & What It Can Do (for PM)

> *Engineering source: [`../02-design.md`](../02-design.md). This is the PM-facing translation —
> capabilities, safety, and limits, without the implementation detail.*

## What it can do today (capabilities)

The tool exposes a set of focused capabilities. The AI assistant picks the right one for each
question:

| Capability | The question it answers |
|---|---|
| **List cameras** | "What cameras are there, and how busy is each one?" (also used to disambiguate vague locations) |
| **Search detections** | "Find people matching these attributes (gender, age, clothing color, glasses/hat/mask/backpack) at this camera, in this time window." |
| **Find busy times / loitering** | "When was this camera busiest?" — surfaces crowding and loitering windows. |
| **Find similar faces** | "Show other detections that look like this one" — the approximate "same person" view. |
| **Find recurring person** | "Did the same approximate person show up repeatedly here?" — a recurring-pattern check. |
| **Detection detail** | "Tell me everything about this one detection." |
| **Free-form query** | A safe escape hatch for novel questions the fixed capabilities don't cover. |
| **Data guide** | A built-in reference the assistant reads first, so it knows what the data contains and its limits. |

## How natural language works

There's **no separate AI model inside this tool.** The flow is:

1. The user asks a question in Thai or English.
2. The **AI assistant** (e.g. Claude) interprets it and calls the right capability.
3. The **tool** does the deterministic work: translating Thai/English color words, converting times
   to/from Bangkok local time, looking up the data, and returning clean results.

So the "intelligence" lives in the assistant; the tool is the reliable, safe data layer.

## Safety story (plain terms)

- **Read-only.** The tool can only read. It cannot modify, add, or delete data — enforced at
  multiple layers, so even an unexpected request can't change the database.
- **Result sizes are capped** so a question can't pull back an unbounded amount of data.
- **Queries are time-limited** so a heavy request can't hang the system.
- **Times are shown in Bangkok local time**, matching how users ask.

## Honest approximations (set expectations)

These are intentional, communicated in the answers themselves:

- **Yellow → closest available color.** No yellow is stored, so the tool returns the nearest match
  and labels it approximate.
- **"Same person" → face-similarity match.** There are no identities, so similarity is a best-guess,
  not a confirmation.
- **"Loitering / walked in" → busy time windows at a camera.** No direction data, so behavior is
  inferred from where and when people were seen.

## Risks / caveats (don't over-promise)

1. **Color matching is noisy** — the stored color data is imperfect, so color search is always
   best-effort.
2. **Attribute coverage is low** (see [`01-database-schema.md`](./01-database-schema.md)) — always
   read "no results" as possibly "not recorded."
3. **No watchlist / identity matching yet** — out of scope until the underlying data exists.
4. **No direction or entry/exit tracking** — "walking in" is an approximation.

## Deployment, briefly

The tool runs alongside the AI assistant (started on demand, not a always-on service) and can be
packaged in a container for portability. No standing infrastructure or open network ports are
required — so this is a light operational footprint, not an infra commitment.
