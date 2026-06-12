# What Data We Have (for PM)

> *Engineering source: [`../01-database-schema.md`](../01-database-schema.md). This is the PM-facing
> translation — the realities below shape what the product can and can't answer.*

## What's captured

The data flows like this:

```
Cameras  →  Video clips  →  Face detections  →  per-detection attributes
```

A **face detection** is the core record: one moment a face was seen on camera. Each detection can
carry optional attributes — **gender, age, clothing color (top & bottom), and whether the person
had glasses / a hat / a mask / a backpack.**

There are **2 cameras** in this dataset:

| Camera | Status | Detections |
|---|---|---|
| `gunnolab-test` (cam 1) | active | ~1,069 |
| `gunnolab-ui-test` (cam 2) | inactive | ~772 |

The demo data covers roughly **26 May → 2 June 2026** — demo questions should target those dates.

## Coverage realities a PM must know

These are the honest gaps in the data. They shape **every** answer, so the product surfaces them
rather than hiding them:

- **Attributes are only partly filled in.**
  - Gender / age are recorded on only **~31%** of detections.
  - Top-clothing color on **~74%**, bottom-clothing color on **~57%**.
  - → "No results" can mean *"the attribute wasn't recorded,"* not *"nobody matched."* The tool
    reports coverage so this isn't mistaken for "nobody was there."

- **There is no YELLOW in the recorded colors.** The system only stores black, blue, gray, green,
  orange, pink, red, and white. → A question about a *yellow* shirt is answered as a **best-effort
  closest-color match**, clearly flagged as approximate.

- **Faces have no identity / names attached.** There's no link from a detection to a named person.
  → "Is this the same person?" is answered by **face-similarity matching** (how alike two faces
  look), which is an approximation — not a confirmed identity.

- **No direction, no entry/exit, no "front door."** The cameras don't record which way someone was
  walking or label doors. → "walked in the front door" becomes **"seen at this camera during this
  time window."** Location phrases map to a specific camera, or the tool offers the camera list to
  pick from.

- **A watchlist exists but is empty.** There's no usable reference data to match faces against a
  watchlist today, so **watchlist matching is out of scope** until that data is populated.

## Why this matters for the product

The tool is deliberately built to **what the data actually contains**, not to the literal wording
of a question. When a question asks for something the data can't give precisely (yellow, identity,
direction), the answer is honest best-effort with a clear note — which is what keeps users from
over-trusting the result.

For how each of these is turned into an actual capability, see
[`02-design.md`](./02-design.md).
