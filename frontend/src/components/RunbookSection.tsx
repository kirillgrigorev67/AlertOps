import { BookOpen, ExternalLink } from 'lucide-react'

interface Props {
  runbook: string
}

/**
 * Renders a rule's runbook below the AI Diagnosis block.
 * - URL (http:// or https://) -> clickable link opening in a new tab
 * - Otherwise -> plain text with line breaks preserved
 */
export default function RunbookSection({ runbook }: Props) {
  const trimmed = runbook.trim()
  if (!trimmed) return null

  const isUrl = /^https?:\/\//i.test(trimmed)

  return (
    <div
      style={{
        backgroundColor: 'var(--bg-tertiary)',
        padding: '12px',
        borderRadius: 'var(--radius-sm)',
        borderLeft: '3px solid var(--success)',
        marginTop: '8px',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginBottom: '4px' }}>
        <BookOpen size={14} color="var(--success)" />
        <span style={{ fontSize: '12px', fontWeight: 600, color: 'var(--success)' }}>
          Runbook
        </span>
      </div>

      {isUrl ? (
        <a
          href={trimmed}
          target="_blank"
          rel="noopener noreferrer"
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: '6px',
            fontSize: '13px',
            color: 'var(--accent-primary)',
            textDecoration: 'none',
          }}
          onMouseEnter={(e) => (e.currentTarget.style.textDecoration = 'underline')}
          onMouseLeave={(e) => (e.currentTarget.style.textDecoration = 'none')}
        >
          <ExternalLink size={14} />
          View Runbook
        </a>
      ) : (
        <p
          style={{
            fontSize: '13px',
            lineHeight: '1.5',
            whiteSpace: 'pre-wrap',
            wordBreak: 'break-word',
            margin: 0,
          }}
        >
          {trimmed}
        </p>
      )}
    </div>
  )
}
