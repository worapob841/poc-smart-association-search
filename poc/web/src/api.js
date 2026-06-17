import { fetchEventSource } from '@microsoft/fetch-event-source'

// POST {message, history} to /api/chat and stream the SSE events back.
// The server emits one JSON object per `data:` line. Event shapes (deltas the UI appends):
//   {type:"thinking", delta}      {type:"tool", name, args}
//   {type:"observation", preview}   {type:"answer", delta}
//   {type:"final"}                {type:"error", message}
export async function streamChat({ message, history, onEvent, onError, onClose, signal }) {
  class FatalError extends Error {}
  try {
    await fetchEventSource('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message, history }),
      signal,
      openWhenHidden: true,
      async onopen(res) {
        if (res.ok) return
        throw new FatalError(`HTTP ${res.status} ${res.statusText}`)
      },
      onmessage(ev) {
        if (!ev.data) return
        let evt
        try {
          evt = JSON.parse(ev.data)
        } catch {
          return
        }
        onEvent(evt)
      },
      onerror(err) {
        // Throwing stops fetch-event-source's automatic retry loop.
        throw err
      },
      onclose() {
        onClose && onClose()
      },
    })
  } catch (err) {
    if (signal && signal.aborted) return
    onError && onError(err)
  }
}
