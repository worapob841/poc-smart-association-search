import { useState } from 'react'

function formatArgs(args) {
  const entries = Object.entries(args || {})
  if (!entries.length) return ''
  return entries
    .map(([k, v]) => `${k}=${v && typeof v === 'object' ? JSON.stringify(v) : v}`)
    .join(', ')
}

// Collapsible "🔧 name(args)" card with the observation preview.
export default function ToolStep({ step }) {
  const [open, setOpen] = useState(true)
  const { name, args, observation } = step

  return (
    <div className={`panel tool ${open ? 'open' : ''}`}>
      <button className="panel-head" onClick={() => setOpen((o) => !o)} type="button">
        <span className="chev">{open ? '▾' : '▸'}</span>
        <span className="tool-name">🔧 {name}</span>
        <span className="tool-args">({formatArgs(args)})</span>
      </button>
      {open ? (
        <div className="panel-body tool-body">
          {observation ? (
            observation.preview ? <pre className="preview">{observation.preview}</pre> : null
          ) : (
            <div className="running">กำลังเรียกใช้งาน…</div>
          )}
        </div>
      ) : null}
    </div>
  )
}
