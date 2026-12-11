import { useState, useEffect } from 'react'
import { useParams, Link } from 'react-router-dom'
import {
  Bell,
  Loader,
  AlertCircle,
  Database,
  Folder,
  VolumeX,
  ThumbsUp,
  ThumbsDown,
  ArrowLeft,
  History,
  Clock,
} from 'lucide-react'
import api from '../api/client'
import RunbookSection from '../components/RunbookSection'

interface Alert {
  id: string
  alertname: string
  status: string
  severity: string
  summary: string | null
  description: string | null
  labels: Record<string, string>
  starts_at: string
  ends_at: string | null
  diagnosis: string | null
  diagnosis_status: string
  diagnosis_cached: boolean
  folder?: string | null
  runbook?: string | null
  resolution_reason?: string | null
  silenced_by?: string | null
  silenced_at?: string | null
}

function formatDuration(startsAt: string, endsAt: string | null): string {
  const start = new Date(startsAt).getTime()
  const end = endsAt ? new Date(endsAt).getTime() : Date.now()
  let ms = end - start
  if (isNaN(ms) || ms < 0) ms = 0
  const totalSeconds = Math.floor(ms / 1000)
  const days = Math.floor(totalSeconds / 86400)
  const hours = Math.floor((totalSeconds % 86400) / 3600)
  const minutes = Math.floor((totalSeconds % 3600) / 60)
  const seconds = totalSeconds % 60
  const parts: string[] = []
  if (days > 0) parts.push(`${days}d`)
  if (hours > 0) parts.push(`${hours}h`)
  if (minutes > 0) parts.push(`${minutes}m`)
  if (seconds > 0 && days === 0 && hours === 0) parts.push(`${seconds}s`)
  return parts.length > 0 ? parts.join(' ') : '<1s'
}

export default function AlertDetail() {
  const { id } = useParams<{ id: string }>()
  const [alert, setAlert] = useState<Alert | null>(null)
  const [loading, setLoading] = useState(true)
  const [notFound, setNotFound] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [feedback, setFeedback] = useState<'helpful' | 'not_helpful' | null>(null)
  const [feedbackLoading, setFeedbackLoading] = useState(false)

  useEffect(() => {
    let cancelled = false

    const loadAlert = async () => {
      try {
        const data = await api.get<Alert>(`/alerts/${id}`)
        if (cancelled) return
        setAlert(data)
        setError(null)
      } catch (err: any) {
        if (cancelled) return
        if (err.message?.includes('404')) {
          setNotFound(true)
        } else {
          setError('Failed to load alert')
        }
      } finally {
        if (!cancelled) setLoading(false)
      }
    }

    loadAlert()
    const interval = setInterval(loadAlert, 5000)
    return () => {
      cancelled = true
      clearInterval(interval)
    }
  }, [id])

  const submitFeedback = async (helpful: boolean) => {
    if (feedback || !alert) return
    setFeedbackLoading(true)
    try {
      await api.post(`/alerts/${alert.id}/feedback`, { helpful })
      setFeedback(helpful ? 'helpful' : 'not_helpful')
    } catch {
      // Silently fail — don't disrupt UX
    } finally {
      setFeedbackLoading(false)
    }
  }

  const getSeverityBadge = (severity: string) => {
    switch (severity) {
      case 'critical': return 'badge-critical'
      case 'warning': return 'badge-warning'
      default: return 'badge-info'
    }
  }

  const getStatusBadge = (status: string) => {
    switch (status) {
      case 'resolved': return 'badge-success'
      case 'resolving': return 'badge-warning'
      case 'acknowledged': return 'badge-info'
      default: return 'badge-critical'
    }
  }

  if (loading && !alert) {
    return (
      <div className="loading-state">
        <div className="spinner" />
        Loading alert...
      </div>
    )
  }

  if (notFound) {
    return (
      <div className="empty-state">
        <Bell size={48} style={{ marginBottom: '16px', color: 'var(--text-muted)' }} />
        <p style={{ fontSize: '16px', fontWeight: 600, marginBottom: '8px' }}>Alert not found</p>
        <p style={{ fontSize: '14px', marginBottom: '24px' }}>
          This alert may have been deleted or the link is outdated.
        </p>
        <Link to="/history" className="btn btn-primary">
          <History size={16} style={{ marginRight: '6px' }} />
          View Alert History
        </Link>
      </div>
    )
  }

  if (error) {
    return <div className="error-state">{error}</div>
  }

  if (!alert) return null

  const isResolved = alert.status === 'resolved'

  return (
    <div>
      <div className="header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
        <h1 className="page-title">
          <Bell size={28} style={{ verticalAlign: 'middle', marginRight: '8px' }} />
          Alert Detail
        </h1>
        <Link to="/alerts" className="btn btn-secondary" style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
          <ArrowLeft size={16} />
          Back to Active Alerts
        </Link>
      </div>

      <div className="card" style={{ padding: '20px' }}>
        {/* Title + badges */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap', marginBottom: '8px' }}>
          <h2 style={{ fontSize: '20px', fontWeight: 600, margin: 0 }}>{alert.alertname}</h2>
          <span className={`badge ${getSeverityBadge(alert.severity)}`}>{alert.severity}</span>
          <span className={`badge ${getStatusBadge(alert.status)}`}>{alert.status}</span>
          {alert.folder && (
            <span className="badge" style={{ background: 'var(--bg-tertiary)', color: 'var(--text-muted)' }}>
              <Folder size={10} style={{ verticalAlign: 'middle', marginRight: '2px' }} />
              {alert.folder}
            </span>
          )}
        </div>

        {(alert.summary || alert.description) && (alert.summary !== alert.alertname) && (
          <p style={{ color: 'var(--text-secondary)', fontSize: '14px', marginBottom: '16px' }}>
            {alert.summary || alert.description}
          </p>
        )}

        {/* Timeline */}
        <div style={{
          display: 'flex',
          gap: '24px',
          flexWrap: 'wrap',
          padding: '12px',
          backgroundColor: 'var(--bg-tertiary)',
          borderRadius: 'var(--radius-sm)',
          marginBottom: '16px',
          fontSize: '13px',
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
            <Clock size={14} color="var(--text-muted)" />
            <span style={{ color: 'var(--text-muted)' }}>Started:</span>
            <span style={{ fontWeight: 500 }}>{new Date(alert.starts_at).toLocaleString()}</span>
          </div>
          {alert.ends_at ? (
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
              <span style={{ color: 'var(--success)' }}>✅</span>
              <span style={{ color: 'var(--text-muted)' }}>Resolved:</span>
              <span style={{ fontWeight: 500 }}>{new Date(alert.ends_at).toLocaleString()}</span>
            </div>
          ) : (
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
              <span className="status-dot status-pending" />
              <span style={{ color: 'var(--text-muted)' }}>Duration:</span>
              <span style={{ fontWeight: 500 }}>{formatDuration(alert.starts_at, alert.ends_at)}</span>
            </div>
          )}
          {alert.resolution_reason && (
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
              <span style={{ color: 'var(--text-muted)' }}>Reason:</span>
              <span style={{ fontWeight: 500 }}>{alert.resolution_reason.replace(/_/g, ' ')}</span>
            </div>
          )}
        </div>

        {/* Labels */}
        <div style={{ marginBottom: '16px' }}>
          <strong style={{ color: 'var(--text-secondary)', fontSize: '13px' }}>Labels:</strong>
          <div style={{ display: 'flex', gap: '8px', marginTop: '6px', flexWrap: 'wrap' }}>
            {Object.entries(alert.labels).map(([key, value]) => (
              <span key={key} style={{
                backgroundColor: 'var(--bg-tertiary)',
                padding: '2px 8px',
                borderRadius: 'var(--radius-sm)',
                fontSize: '12px',
              }}>
                {key}={value}
              </span>
            ))}
          </div>
        </div>

        {/* Silence info */}
        {alert.silenced_by && (
          <div style={{
            backgroundColor: 'rgba(245, 158, 11, 0.08)',
            padding: '12px',
            borderRadius: 'var(--radius-sm)',
            borderLeft: '3px solid #f59e0b',
            marginBottom: '16px',
          }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginBottom: '4px' }}>
              <VolumeX size={14} color="#f59e0b" />
              <span style={{ fontSize: '12px', fontWeight: 600, color: '#f59e0b' }}>Silenced</span>
            </div>
            <p style={{ fontSize: '13px', lineHeight: '1.5', color: 'var(--text-secondary)', margin: 0 }}>
              This alert was silenced via {alert.silenced_by.startsWith('folder:') ? 'folder' : 'rule'}{' '}
              <strong>{alert.silenced_by.split(':')[1]}</strong>
              {alert.silenced_at && (
                <span> at {new Date(alert.silenced_at).toLocaleString()}</span>
              )}
            </p>
          </div>
        )}

        {/* AI Diagnosis */}
        {alert.diagnosis ? (
          <div style={{
            backgroundColor: 'var(--bg-tertiary)',
            padding: '12px',
            borderRadius: 'var(--radius-sm)',
            borderLeft: '3px solid var(--accent-primary)',
            marginBottom: '12px',
          }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '4px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                <AlertCircle size={14} color="var(--accent-primary)" />
                <span style={{ fontSize: '12px', fontWeight: 600, color: 'var(--accent-primary)' }}>
                  AI Diagnosis
                </span>
                {alert.diagnosis_cached && (
                  <span
                    title="This diagnosis was retrieved from cache (identical alert + logs seen before)"
                    style={{
                      fontSize: '10px',
                      fontWeight: 500,
                      color: 'var(--text-muted)',
                      backgroundColor: 'var(--bg-secondary)',
                      padding: '1px 6px',
                      borderRadius: 'var(--radius-sm)',
                      display: 'flex',
                      alignItems: 'center',
                      gap: '3px',
                      cursor: 'help',
                    }}
                  >
                    <Database size={10} />
                    cached
                  </span>
                )}
              </div>
              <div style={{ display: 'flex', gap: '4px' }}>
                <button
                  onClick={() => submitFeedback(true)}
                  disabled={!!feedback || feedbackLoading}
                  title="Was this diagnosis helpful?"
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: '4px',
                    padding: '3px 8px',
                    borderRadius: 'var(--radius-sm)',
                    border: feedback === 'helpful' ? '1.5px solid var(--success)' : '1px solid var(--border)',
                    backgroundColor: feedback === 'helpful' ? 'rgba(34, 197, 94, 0.12)' : 'transparent',
                    color: feedback === 'helpful' ? 'var(--success)' : 'var(--text-muted)',
                    cursor: feedback ? 'default' : 'pointer',
                    fontSize: '12px',
                    transition: 'all 0.2s ease',
                    opacity: feedbackLoading ? 0.5 : 1,
                  }}
                  onMouseEnter={(e) => {
                    if (!feedback) {
                      e.currentTarget.style.backgroundColor = 'var(--bg-tertiary)'
                      e.currentTarget.style.color = 'var(--text-secondary)'
                    }
                  }}
                  onMouseLeave={(e) => {
                    if (!feedback) {
                      e.currentTarget.style.backgroundColor = 'transparent'
                      e.currentTarget.style.color = 'var(--text-muted)'
                    }
                  }}
                >
                  <ThumbsUp size={14} />
                </button>
                <button
                  onClick={() => submitFeedback(false)}
                  disabled={!!feedback || feedbackLoading}
                  title="Was this diagnosis not helpful?"
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: '4px',
                    padding: '3px 8px',
                    borderRadius: 'var(--radius-sm)',
                    border: feedback === 'not_helpful' ? '1.5px solid var(--error)' : '1px solid var(--border)',
                    backgroundColor: feedback === 'not_helpful' ? 'rgba(239, 68, 68, 0.12)' : 'transparent',
                    color: feedback === 'not_helpful' ? 'var(--error)' : 'var(--text-muted)',
                    cursor: feedback ? 'default' : 'pointer',
                    fontSize: '12px',
                    transition: 'all 0.2s ease',
                    opacity: feedbackLoading ? 0.5 : 1,
                  }}
                  onMouseEnter={(e) => {
                    if (!feedback) {
                      e.currentTarget.style.backgroundColor = 'var(--bg-tertiary)'
                      e.currentTarget.style.color = 'var(--text-secondary)'
                    }
                  }}
                  onMouseLeave={(e) => {
                    if (!feedback) {
                      e.currentTarget.style.backgroundColor = 'transparent'
                      e.currentTarget.style.color = 'var(--text-muted)'
                    }
                  }}
                >
                  <ThumbsDown size={14} />
                </button>
              </div>
            </div>
            <p style={{ fontSize: '13px', lineHeight: '1.5', margin: 0, whiteSpace: 'pre-wrap' }}>{alert.diagnosis}</p>
          </div>
        ) : alert.diagnosis_status === 'pending' || alert.diagnosis_status === 'analyzing' ? (
          <div style={{
            display: 'flex',
            alignItems: 'center',
            gap: '8px',
            color: 'var(--text-secondary)',
            fontSize: '13px',
            marginBottom: '12px',
          }}>
            <Loader size={14} className="spinner" />
            {alert.diagnosis_status === 'analyzing' ? 'Analyzing...' : 'Waiting for diagnosis...'}
          </div>
        ) : alert.diagnosis_status === 'failed' ? (
          <div style={{ color: 'var(--text-secondary)', fontSize: '13px', marginBottom: '12px' }}>
            Diagnosis unavailable
          </div>
        ) : null}

        {/* Runbook */}
        {alert.runbook && <RunbookSection runbook={alert.runbook} />}

        {/* Resolved note */}
        {isResolved && (
          <div style={{
            marginTop: '16px',
            padding: '12px',
            backgroundColor: 'rgba(34, 197, 94, 0.08)',
            borderRadius: 'var(--radius-sm)',
            borderLeft: '3px solid var(--success)',
            fontSize: '13px',
            color: 'var(--text-secondary)',
          }}>
            This alert has been resolved.{' '}
            <Link to="/history" style={{ color: 'var(--accent-primary)', textDecoration: 'none' }}>
              View full history →
            </Link>
          </div>
        )}
      </div>
    </div>
  )
}
