import { useState, useRef, useCallback } from 'react'
import { Play, Loader, CheckCircle2, XCircle, ChevronDown, ChevronUp } from 'lucide-react'
import api from '../api/client'

export interface TestQueryResult {
  result_count: number
  results: Array<{ labels: Record<string, string>; values: Array<string | number | null> }>
  query_type: string
  execution_time_ms: number
}

interface Props {
  query: string
  queryType: string
  /** Called with true when a successful test completes, false when the query changes */
  onTestedChange?: (tested: boolean) => void
}

export default function TestQueryPanel({ query, queryType, onTestedChange }: Props) {
  const [testing, setTesting] = useState(false)
  const [result, setResult] = useState<TestQueryResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [showPreview, setShowPreview] = useState(false)
  const lastTestAt = useRef(0)
  const lastTestedQuery = useRef<string | null>(null)

  const runTest = useCallback(async () => {
    if (!query.trim() || testing) return

    // Debounce: max 1 test per 2 seconds
    const now = Date.now()
    if (now - lastTestAt.current < 2000) return
    lastTestAt.current = now

    setTesting(true)
    setError(null)
    try {
      const data = await api.post<TestQueryResult>('/rules/test-query', {
        query: query.trim(),
        query_type: queryType,
      })
      setResult(data)
      lastTestedQuery.current = query.trim()
      onTestedChange?.(true)
    } catch (err: any) {
      const msg = err?.message || 'Failed to test query'
      setError(msg)
      setResult(null)
      lastTestedQuery.current = null
      onTestedChange?.(false)
    } finally {
      setTesting(false)
    }
  }, [query, queryType, testing, onTestedChange])

  const formatValue = (v: string | number | null) => {
    if (v === null || v === undefined) return '—'
    if (typeof v === 'number') return String(v)
    // Log lines can be long — truncate
    return v.length > 200 ? v.slice(0, 200) + '…' : v
  }

  return (
    <div>
      <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginTop: '8px' }}>
        <button
          type="button"
          className="btn btn-secondary"
          onClick={runTest}
          disabled={!query.trim() || testing}
          style={{ fontSize: '13px', padding: '6px 12px' }}
        >
          {testing ? <Loader size={14} className="spinner" /> : <Play size={14} />}
          {testing ? 'Testing...' : 'Test Query'}
        </button>

        {testing && (
          <span style={{ fontSize: '13px', color: 'var(--text-muted)' }}>Executing query...</span>
        )}

        {!testing && result && (
          <span style={{ fontSize: '13px', color: 'var(--success)', display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
            <CheckCircle2 size={14} />
            Query returned {result.result_count} result{result.result_count === 1 ? '' : 's'}
            <span style={{ color: 'var(--text-muted)' }}>({result.execution_time_ms}ms)</span>
          </span>
        )}

        {!testing && result && result.result_count > 0 && (
          <button
            type="button"
            onClick={() => setShowPreview(!showPreview)}
            style={{
              background: 'none',
              border: 'none',
              color: 'var(--accent-primary)',
              fontSize: '12px',
              cursor: 'pointer',
              display: 'inline-flex',
              alignItems: 'center',
              gap: '4px',
              padding: 0,
            }}
          >
            {showPreview ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
            {showPreview ? 'Hide sample' : 'View sample'}
          </button>
        )}
      </div>

      {error && (
        <div
          style={{
            marginTop: '8px',
            padding: '10px 12px',
            borderRadius: 'var(--radius-sm)',
            backgroundColor: 'rgba(239, 68, 68, 0.1)',
            border: '1px solid rgba(239, 68, 68, 0.3)',
            color: 'var(--error)',
            fontSize: '13px',
            display: 'flex',
            alignItems: 'flex-start',
            gap: '8px',
          }}
        >
          <XCircle size={16} style={{ flexShrink: 0, marginTop: '1px' }} />
          <span>{error}</span>
        </div>
      )}

      {showPreview && result && result.results.length > 0 && (
        <div
          style={{
            marginTop: '8px',
            border: '1px solid var(--border-color)',
            borderRadius: 'var(--radius-sm)',
            backgroundColor: 'var(--bg-primary)',
            maxHeight: '240px',
            overflow: 'auto',
            padding: '8px',
          }}
        >
          {result.results.slice(0, 5).map((item, idx) => (
            <div
              key={idx}
              style={{
                padding: '8px',
                marginBottom: idx < Math.min(result.results.length, 5) - 1 ? '8px' : 0,
                borderBottom: idx < Math.min(result.results.length, 5) - 1 ? '1px solid var(--border-color)' : 'none',
              }}
            >
              {/* Labels */}
              {Object.keys(item.labels).length > 0 && (
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: '4px', marginBottom: '6px' }}>
                  {Object.entries(item.labels).map(([k, v]) => (
                    <span
                      key={k}
                      style={{
                        fontSize: '11px',
                        padding: '1px 6px',
                        borderRadius: '4px',
                        backgroundColor: 'var(--bg-tertiary)',
                        color: 'var(--text-secondary)',
                        fontFamily: 'monospace',
                      }}
                    >
                      {k}={v}
                    </span>
                  ))}
                </div>
              )}
              {/* Values */}
              {item.values.map((v, vi) => (
                <div
                  key={vi}
                  style={{
                    fontSize: '12px',
                    fontFamily: 'monospace',
                    color: 'var(--text-primary)',
                    whiteSpace: 'pre-wrap',
                    wordBreak: 'break-all',
                  }}
                >
                  {formatValue(v)}
                </div>
              ))}
            </div>
          ))}
          {result.result_count > 5 && (
            <div style={{ fontSize: '11px', color: 'var(--text-muted)', padding: '6px 8px' }}>
              +{result.result_count - 5} more result{result.result_count - 5 === 1 ? '' : 's'} not shown
            </div>
          )}
        </div>
      )}
    </div>
  )
}
