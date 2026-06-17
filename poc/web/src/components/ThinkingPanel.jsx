import { useEffect, useState } from 'react'

// Collapsible "💭 Thinking" panel. Only rendered when reasoning deltas exist.
// Open while streaming; auto-collapse once the turn finishes. User can toggle anytime.
export default function ThinkingPanel({ text, streaming }) {
  const [open, setOpen] = useState(true)

  useEffect(() => {
    setOpen(streaming)
  }, [streaming])

  return (
    <div className={`panel thinking ${open ? 'open' : ''}`}>
      <button className="panel-head" onClick={() => setOpen((o) => !o)} type="button">
        <span className="chev">{open ? '▾' : '▸'}</span>
        <span className="panel-label">💭 Thinking</span>
        {streaming ? <span className="dot-pulse" /> : null}
      </button>
      {open ? <div className="panel-body thinking-body">{text}</div> : null}
    </div>
  )
}
