# smart-search — Status / Progress (for PM)

> *Engineering source: [`../task.md`](../task.md). This is the PM-facing status view.*
> `[x]` = done · `[]` = remaining.

## Where it stands

**Built and verified end-to-end.** One rollout step remains, and it's the user's call.

## Milestones

### Design — done
- [x] Decisions locked (approach, language support, read-only safety, Bangkok time).
- [x] Design documented and reviewed.

### Build — done
- [x] All capabilities implemented (camera list, attribute search, busy-times/loitering,
      similar-faces, recurring-person, detection detail, free-form query, data guide).
- [x] Read-only safety built in at multiple layers; results capped and time-limited.

### Verification — done
Tested against the **live database**, and the results matched expectations:
- [x] Camera list — both cameras with correct counts (~1,069 active / ~772 inactive).
- [x] Attribute search — e.g. "man in an orange shirt" returned the right detection, with a coverage note.
- [x] Yellow → closest-color fallback worked and was clearly flagged as approximate.
- [x] Busy-times / loitering — identified the busiest windows for a camera.
- [x] Similar-faces / recurring-person — produced sensible matches.
- [x] Safety — attempts to modify or delete data were rejected; oversized results were capped.
- [x] Also verified running inside a container reaching the database.

### Rollout — remaining
- [] **Connect the tool to the AI assistant** — owner: **user's call** (which assistant / scope).

## Out of scope (noted, not blocking)
- [] **Watchlist face-matching** — no usable reference data exists yet; revisit if that data is populated.
