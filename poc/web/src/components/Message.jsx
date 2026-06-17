import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import rehypeRaw from 'rehype-raw'
import rehypeSanitize, { defaultSchema } from 'rehype-sanitize'
import ThinkingPanel from './ThinkingPanel.jsx'
import ToolStep from './ToolStep.jsx'

// Sanitization allowlist: extend rehype-sanitize's defaults so the model can emit a SAFE
// inline-HTML subset (layout + face grids). defaultSchema already strips script/style/on*/iframe
// and allows table, a, lists, headings, strong/em.
const schema = {
  ...defaultSchema,
  tagNames: [...(defaultSchema.tagNames || []), 'figure', 'figcaption', 'img', 'video', 'source', 'div', 'span'],
  attributes: {
    ...defaultSchema.attributes,
    img: ['src', 'alt', 'title', 'loading', 'width', 'height', 'className'],
    video: ['src', 'controls', 'width', 'height', 'preload', 'poster', 'muted', 'loop', 'playsInline', 'className'],
    source: ['src', 'type'],
    '*': [...((defaultSchema.attributes && defaultSchema.attributes['*']) || []), 'className'],
  },
  protocols: { ...defaultSchema.protocols, src: ['http', 'https'] },
}

// Open links in a new tab; render images as inline thumbnails.
const mdComponents = {
  a: (props) => <a {...props} target="_blank" rel="noopener noreferrer" />,
  // eslint-disable-next-line no-unused-vars
  img: ({ node, ...props }) => <img className="inline-thumb" loading="lazy" {...props} />,
}

export default function Message({ message }) {
  if (message.role === 'user') {
    return (
      <div className="msg msg-user">
        <div className="bubble">{message.content}</div>
      </div>
    )
  }

  const { blocks, streaming, error } = message
  const nothingYet = streaming && !(blocks && blocks.length) && !error

  return (
    <div className="msg msg-assistant">
      <div className="bubble">
        {blocks &&
          blocks.map((b, i) => {
            // Only the currently-growing (last) thinking segment stays open/live; earlier ones
            // collapse once a tool/answer block follows them.
            const isLastBlock = i === blocks.length - 1
            if (b.type === 'thinking') {
              return (
                <ThinkingPanel key={i} text={b.text} streaming={streaming && isLastBlock} />
              )
            }
            if (b.type === 'tool') {
              return (
                <ToolStep
                  key={i}
                  step={{ name: b.name, args: b.args, observation: b.observation }}
                />
              )
            }
            if (b.type === 'answer') {
              return (
                <div className="answer" key={i}>
                  <ReactMarkdown
                    remarkPlugins={[remarkGfm]}
                    rehypePlugins={[rehypeRaw, [rehypeSanitize, schema]]}
                    components={mdComponents}
                  >
                    {b.text}
                  </ReactMarkdown>
                </div>
              )
            }
            return null
          })}

        {error ? <div className="error">⚠ {error}</div> : null}

        {nothingYet ? (
          <div className="typing">
            <span />
            <span />
            <span />
          </div>
        ) : null}
      </div>
    </div>
  )
}
