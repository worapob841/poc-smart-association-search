import { useEffect, useRef, useState } from 'react'
import Message from './components/Message.jsx'
import { streamChat } from './api.js'

function makeAssistant() {
  // `blocks` is an ordered timeline of the turn: thinking / tool / answer segments in arrival order.
  return {
    role: 'assistant',
    blocks: [],
    streaming: true,
    error: null,
  }
}

// Prior completed turns -> [{role, content}] for the backend. In-flight + empty turns are skipped.
// An assistant turn's content is the concatenation of its 'answer' blocks.
function buildHistory(messages) {
  const out = []
  for (const m of messages) {
    if (m.role === 'user') {
      out.push({ role: 'user', content: m.content })
    } else if (m.role === 'assistant' && !m.streaming) {
      const content = (m.blocks || [])
        .filter((b) => b.type === 'answer')
        .map((b) => b.text)
        .join('')
      if (content) out.push({ role: 'assistant', content })
    }
  }
  return out
}

export default function App() {
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const abortRef = useRef(null)
  const endRef = useRef(null)
  const messagesRef = useRef(messages)
  messagesRef.current = messages

  useEffect(() => {
    if (endRef.current) endRef.current.scrollIntoView({ block: 'end' })
  }, [messages])

  // Apply one SSE event to the in-flight (last) assistant message, building `blocks` in arrival
  // order so thinking and tool logs interleave chronologically. All updates are immutable.
  const handleEvent = (evt) => {
    setMessages((prev) => {
      if (!prev.length) return prev
      const next = prev.slice()
      const i = next.length - 1
      const m = { ...next[i] }
      const blocks = m.blocks.slice()
      const last = blocks[blocks.length - 1]
      switch (evt.type) {
        case 'thinking':
          if (!evt.delta) return prev
          // Extend the current thinking segment, or start a new one.
          if (last && last.type === 'thinking') {
            blocks[blocks.length - 1] = { ...last, text: last.text + (evt.delta || '') }
          } else {
            blocks.push({ type: 'thinking', text: evt.delta || '' })
          }
          break
        case 'tool':
          // Starting a tool block ends the current thinking segment -> interleave.
          blocks.push({ type: 'tool', name: evt.name, args: evt.args || {}, observation: null })
          break
        case 'observation':
          // Attach to the most recent tool block that has no observation yet.
          for (let k = blocks.length - 1; k >= 0; k--) {
            if (blocks[k].type === 'tool' && blocks[k].observation === null) {
              blocks[k] = { ...blocks[k], observation: { preview: evt.preview || '' } }
              break
            }
          }
          break
        case 'answer':
          if (!evt.delta) return prev
          // Extend the current answer segment, or start a new one.
          if (last && last.type === 'answer') {
            blocks[blocks.length - 1] = { ...last, text: last.text + (evt.delta || '') }
          } else {
            blocks.push({ type: 'answer', text: evt.delta || '' })
          }
          break
        case 'final':
          m.streaming = false
          break
        case 'error':
          m.error = evt.message || 'เกิดข้อผิดพลาด'
          m.streaming = false
          break
        default:
          return prev
      }
      m.blocks = blocks
      next[i] = m
      return next
    })
  }

  const finishStreaming = () => {
    setMessages((prev) => {
      if (!prev.length) return prev
      const next = prev.slice()
      const i = next.length - 1
      if (next[i].role === 'assistant' && next[i].streaming) {
        next[i] = { ...next[i], streaming: false }
      }
      return next
    })
  }

  const send = async () => {
    const text = input.trim()
    if (!text || busy) return
    const history = buildHistory(messagesRef.current)
    setInput('')
    setMessages((prev) => [...prev, { role: 'user', content: text }, makeAssistant()])
    setBusy(true)
    const ctrl = new AbortController()
    abortRef.current = ctrl
    await streamChat({
      message: text,
      history,
      signal: ctrl.signal,
      onEvent: handleEvent,
      onError: (err) => {
        setMessages((prev) => {
          if (!prev.length) return prev
          const next = prev.slice()
          const i = next.length - 1
          next[i] = { ...next[i], error: String(err.message || err), streaming: false }
          return next
        })
      },
    })
    finishStreaming()
    setBusy(false)
    abortRef.current = null
  }

  const stop = () => {
    if (abortRef.current) abortRef.current.abort()
  }

  const onKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      send()
    }
  }

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="logo">🔎</span>
          <span className="title">Smart Search</span>
        </div>
        <div className="sub">face / CCTV analytics · read-only</div>
      </header>

      <main className="chat">
        {messages.length === 0 ? (
          <div className="empty">
            <div className="empty-title">ถามเกี่ยวกับกล้องและการตรวจจับใบหน้าได้เลย</div>
            <ul className="examples">
              <li>มีกล้องกี่ตัว</li>
              <li>หาคนที่ใส่เสื้อสีแดงเมื่อวานนี้</li>
              <li>มีใครเดินวนอยู่หน้ากล้องบ้างไหม</li>
            </ul>
          </div>
        ) : (
          messages.map((m, i) => <Message key={i} message={m} />)
        )}
        <div ref={endRef} />
      </main>

      <footer className="composer">
        <textarea
          className="input"
          rows={1}
          placeholder="พิมพ์คำถาม… (Enter ส่ง, Shift+Enter ขึ้นบรรทัดใหม่)"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={onKeyDown}
          disabled={busy}
        />
        {busy ? (
          <button className="btn stop" onClick={stop}>
            หยุด
          </button>
        ) : (
          <button className="btn send" onClick={send} disabled={!input.trim()}>
            ส่ง
          </button>
        )}
      </footer>
    </div>
  )
}
