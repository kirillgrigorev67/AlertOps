import { useState, useEffect, useMemo } from 'react'
import { Activity, X, AlertTriangle } from 'lucide-react'
import api from '../api/client'
import QueryChart from '../components/QueryChart'

interface RuleStats {
  total_rules: number
  rules_by_severity: Record<string, number>
  rules_by_folder: Record<string, number>
  silenced_rules: number
  active_alerts_count: number
}

interface FirePoint {
  timestamp: string
  status: string
}

interface RuleHealthItem {
  rule_id: string
  rule_name: string
  folder: string | null
  severity: string
  last_fired: string | null
  fire_count_7d: number
  avg_duration_minutes: number
  current_status: string | null
  health_score: number
}

interface RuleHealthDetail extends RuleHealthItem {
  fire_history: FirePoint[]
}

type SortKey = 'rule_name' | 'folder' | 'severity' | 'current_status' | 'fire_count_7d' | 'avg_duration_minutes' | 'health_score'

function getHealthBadge(score: number) {
  if (score >= 80) return { bg: '#14532d', color: '#86efac', label: 'Healthy' }
  if (score >= 50) return { bg: '#713f12', color: '#fde047', label: 'Needs attention' }
  return { bg: '#7f1d1d', color: '#fca5a5', label: 'Critical' }
}

function formatDuration(minutes: number): string {
  if (minutes <= 0) return '—'
  if (minutes < 60) return `${Math.round(minutes)}m`
  const h = Math.floor(minutes / 60)
  const m = Math.round(minutes % 60)
  return m > 0 ? `${h}h ${m}m` : `${h}h`
}

function formatDate(iso: string | null): string {
  if (!iso) return 'Never'
  try {
    const d = new Date(iso)
    return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) + ' ' +
      d.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit' })
  } catch {
    return iso
  }
}

export default function RuleHealth() {
  const [stats, setStats] = useState<RuleStats | null>(null)
  const [rules, setRules] = useState<RuleHealthItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  
  // Filters
  const [severityFilter, setSeverityFilter] = useState('')
  const [folderFilter, setFolderFilter] = useState('')
  
  // Sort
  const [sortKey, setSortKey] = useState<SortKey>('health_score')
  const [sortAsc, setSortAsc] = useState(true)
  
  // Detail modal
  const [selectedRule, setSelectedRule] = useState<RuleHealthDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)

  useEffect(() => {
    loadData()
  }, [])

  const loadData = async () => {
    try {
      const [statsData, rulesData] = await Promise.all([
        api.get<RuleStats>('/rules/stats'),
        api.get<RuleHealthItem[]>('/rules/health/list'),
      ])
      setStats(statsData)
      setRules(rulesData)
      setError(null)
    } catch (err) {
      setError('Failed to load rule health data')
    } finally {
      setLoading(false)
    }
  }

  const openDetail = async (ruleId: string) => {
    setDetailLoading(true)
    setSelectedRule(null)
    try {
      const data = await api.get<RuleHealthDetail>(`/rules/${ruleId}/health`)
      setSelectedRule(data)
    } catch {
      setError('Failed to load rule details')
    } finally {
      setDetailLoading(false)
    }
  }

  const toggleSort = (key: SortKey) => {
    if (sortKey === key) {
      setSortAsc(!sortAsc)
    } else {
      setSortKey(key)
      setSortAsc(key === 'rule_name' || key === 'folder')
    }
  }

  const filteredRules = useMemo(() => {
    let result = [...rules]
    
    if (severityFilter) {
      result = result.filter(r => r.severity === severityFilter)
    }
    if (folderFilter) {
      result = result.filter(r => (r.folder || 'Uncategorized') === folderFilter)
    }
    
    result.sort((a, b) => {
      let cmp = 0
      if (sortKey === 'rule_name') cmp = a.rule_name.localeCompare(b.rule_name)
      else if (sortKey === 'folder') cmp = (a.folder || '').localeCompare(b.folder || '')
      else if (sortKey === 'severity') cmp = a.severity.localeCompare(b.severity)
      else if (sortKey === 'current_status') cmp = (a.current_status || '').localeCompare(b.current_status || '')
      else if (sortKey === 'fire_count_7d') cmp = a.fire_count_7d - b.fire_count_7d
      else if (sortKey === 'avg_duration_minutes') cmp = a.avg_duration_minutes - b.avg_duration_minutes
      else if (sortKey === 'health_score') cmp = a.health_score - b.health_score
      
      return sortAsc ? cmp : -cmp
    })
    
    return result
  }, [rules, severityFilter, folderFilter, sortKey, sortAsc])

  const folders = useMemo(() => {
    const set = new Set<string>()
    rules.forEach(r => set.add(r.folder || 'Uncategorized'))
    return Array.from(set).sort()
  }, [rules])

  const severities = useMemo(() => {
    const set = new Set<string>()
    rules.forEach(r => set.add(r.severity))
    return Array.from(set).sort()
  }, [rules])

  // Build chart series for fire history (count of fires per day over last 30 days)
  const fireChartSeries = useMemo(() => {
    if (!selectedRule?.fire_history?.length) return []
    
    const now = new Date()
    const thirtyDaysAgo = new Date(now.getTime() - 30 * 24 * 60 * 60 * 1000)
    
    // Count fires per day
    const dailyCounts: Map<number, number> = new Map()
    for (let i = 0; i <= 30; i++) {
      dailyCounts.set(i, 0)
    }
    
    selectedRule.fire_history.forEach(point => {
      const ts = new Date(point.timestamp).getTime()
      const dayDiff = Math.floor((ts - thirtyDaysAgo.getTime()) / (24 * 60 * 60 * 1000))
      if (dayDiff >= 0 && dayDiff <= 30) {
        dailyCounts.set(dayDiff, (dailyCounts.get(dayDiff) || 0) + 1)
      }
    })
    
    const values: Array<[number, number]> = []
    for (let i = 0; i <= 30; i++) {
      const dayTs = thirtyDaysAgo.getTime() + i * 24 * 60 * 60 * 1000
      values.push([dayTs / 1000, dailyCounts.get(i) || 0])
    }
    
    return [{ metric: { name: 'Fires per day' }, values }]
  }, [selectedRule])

  const SortIcon = ({ col }: { col: SortKey }) => {
    if (sortKey !== col) return null
    return <span style={{ marginLeft: '4px', fontSize: '10px' }}>{sortAsc ? '▲' : '▼'}</span>
  }

  if (loading) {
    return (
      <div className="loading-state">
        <div className="spinner" />
        Loading rule health...
      </div>
    )
  }

  if (error && !stats) {
    return (
      <div style={{ padding: '40px', textAlign: 'center', color: 'var(--error)' }}>
        <AlertTriangle size={32} style={{ margin: '0 auto 16px' }} />
        {error}
      </div>
    )
  }

  return (
    <div>
      {/* Header */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '24px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <Activity size={24} color="var(--accent-primary)" />
          <h1 style={{ fontSize: '20px', fontWeight: 700, margin: 0 }}>Rule Health Dashboard</h1>
        </div>
      </div>

      {/* Stats cards */}
      {stats && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '12px', marginBottom: '24px' }}>
          <div style={{ backgroundColor: 'var(--bg-tertiary)', borderRadius: 'var(--radius-sm)', padding: '16px' }}>
            <div style={{ fontSize: '12px', color: 'var(--text-muted)', marginBottom: '4px' }}>Total Rules</div>
            <div style={{ fontSize: '24px', fontWeight: 700 }}>{stats.total_rules}</div>
          </div>
          <div style={{ backgroundColor: 'var(--bg-tertiary)', borderRadius: 'var(--radius-sm)', padding: '16px' }}>
            <div style={{ fontSize: '12px', color: 'var(--text-muted)', marginBottom: '4px' }}>Active Alerts</div>
            <div style={{ fontSize: '24px', fontWeight: 700, color: stats.active_alerts_count > 0 ? '#ef4444' : 'var(--text-primary)' }}>
              {stats.active_alerts_count}
            </div>
          </div>
          <div style={{ backgroundColor: 'var(--bg-tertiary)', borderRadius: 'var(--radius-sm)', padding: '16px' }}>
            <div style={{ fontSize: '12px', color: 'var(--text-muted)', marginBottom: '4px' }}>Silenced Rules</div>
            <div style={{ fontSize: '24px', fontWeight: 700, color: stats.silenced_rules > 0 ? '#f59e0b' : 'var(--text-primary)' }}>
              {stats.silenced_rules}
            </div>
          </div>
          <div style={{ backgroundColor: 'var(--bg-tertiary)', borderRadius: 'var(--radius-sm)', padding: '16px' }}>
            <div style={{ fontSize: '12px', color: 'var(--text-muted)', marginBottom: '4px' }}>By Severity</div>
            <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
              {Object.entries(stats.rules_by_severity).map(([sev, count]) => (
                <span key={sev} style={{ fontSize: '13px', color: sev === 'critical' ? '#ef4444' : sev === 'warning' ? '#f59e0b' : '#3b82f6' }}>
                  {sev}: {count}
                </span>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Filters */}
      <div style={{ display: 'flex', gap: '12px', marginBottom: '16px', flexWrap: 'wrap' }}>
        <select
          value={severityFilter}
          onChange={(e) => setSeverityFilter(e.target.value)}
          style={{
            padding: '6px 12px',
            borderRadius: 'var(--radius-sm)',
            border: '1px solid var(--border-color)',
            backgroundColor: 'var(--bg-secondary)',
            color: 'var(--text-primary)',
            fontSize: '13px',
          }}
        >
          <option value="">All Severities</option>
          {severities.map(s => (
            <option key={s} value={s}>{s}</option>
          ))}
        </select>
        <select
          value={folderFilter}
          onChange={(e) => setFolderFilter(e.target.value)}
          style={{
            padding: '6px 12px',
            borderRadius: 'var(--radius-sm)',
            border: '1px solid var(--border-color)',
            backgroundColor: 'var(--bg-secondary)',
            color: 'var(--text-primary)',
            fontSize: '13px',
          }}
        >
          <option value="">All Folders</option>
          {folders.map(f => (
            <option key={f} value={f}>{f}</option>
          ))}
        </select>
      </div>

      {/* Table */}
      <div style={{ overflowX: 'auto', borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-color)' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '13px' }}>
          <thead>
            <tr style={{ borderBottom: '1px solid var(--border-color)', backgroundColor: 'var(--bg-tertiary)' }}>
              {[
                { key: 'rule_name' as SortKey, label: 'Name' },
                { key: 'folder' as SortKey, label: 'Folder' },
                { key: 'severity' as SortKey, label: 'Severity' },
                { key: 'current_status' as SortKey, label: 'Status' },
                { key: 'fire_count_7d' as SortKey, label: 'Fires (7d)' },
                { key: 'avg_duration_minutes' as SortKey, label: 'Avg Duration' },
                { key: 'health_score' as SortKey, label: 'Health Score' },
              ].map(col => (
                <th
                  key={col.key}
                  onClick={() => toggleSort(col.key)}
                  title={col.key === 'health_score' ? 'Score based on fire frequency, incident duration, silence status, and staleness. Lower = worse.' : undefined}
                  style={{
                    padding: '10px 12px',
                    textAlign: 'left',
                    fontWeight: 600,
                    color: 'var(--text-secondary)',
                    cursor: 'pointer',
                    userSelect: 'none',
                    whiteSpace: 'nowrap',
                  }}
                >
                  {col.label}<SortIcon col={col.key} />
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {filteredRules.length === 0 && (
              <tr>
                <td colSpan={7} style={{ padding: '24px', textAlign: 'center', color: 'var(--text-muted)' }}>
                  No rules found
                </td>
              </tr>
            )}
            {filteredRules.map(rule => {
              const badge = getHealthBadge(rule.health_score)
              return (
                <tr
                  key={rule.rule_id}
                  onClick={() => openDetail(rule.rule_id)}
                  style={{
                    borderBottom: '1px solid var(--border-color)',
                    cursor: 'pointer',
                    transition: 'background-color 0.1s',
                  }}
                  onMouseEnter={(e) => {
                    (e.currentTarget as HTMLTableRowElement).style.backgroundColor = 'var(--bg-tertiary)'
                  }}
                  onMouseLeave={(e) => {
                    (e.currentTarget as HTMLTableRowElement).style.backgroundColor = ''
                  }}
                >
                  <td style={{ padding: '10px 12px', fontWeight: 500 }}>{rule.rule_name}</td>
                  <td style={{ padding: '10px 12px', color: 'var(--text-muted)' }}>{rule.folder || 'Uncategorized'}</td>
                  <td style={{ padding: '10px 12px' }}>
                    <span style={{
                      padding: '2px 8px',
                      borderRadius: '9999px',
                      fontSize: '11px',
                      fontWeight: 600,
                      backgroundColor: rule.severity === 'critical' ? '#7f1d1d' : rule.severity === 'warning' ? '#713f12' : '#1e3a5f',
                      color: rule.severity === 'critical' ? '#fca5a5' : rule.severity === 'warning' ? '#fde047' : '#93c5fd',
                    }}>
                      {rule.severity}
                    </span>
                  </td>
                  <td style={{ padding: '10px 12px' }}>
                    {rule.current_status === 'firing' ? (
                      <span style={{ color: '#ef4444', fontWeight: 600, display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                        <span style={{ width: '6px', height: '6px', borderRadius: '50%', backgroundColor: '#ef4444', display: 'inline-block' }} />
                        Firing
                      </span>
                    ) : (
                      <span style={{ color: 'var(--text-muted)' }}>—</span>
                    )}
                  </td>
                  <td style={{ padding: '10px 12px', fontWeight: 600, color: rule.fire_count_7d > 20 ? '#ef4444' : rule.fire_count_7d > 5 ? '#f59e0b' : 'var(--text-primary)' }}>
                    {rule.fire_count_7d}
                  </td>
                  <td style={{ padding: '10px 12px' }}>{formatDuration(rule.avg_duration_minutes)}</td>
                  <td style={{ padding: '10px 12px' }}>
                    <span style={{
                      padding: '3px 10px',
                      borderRadius: '9999px',
                      fontSize: '12px',
                      fontWeight: 700,
                      backgroundColor: badge.bg,
                      color: badge.color,
                    }}>
                      {rule.health_score}
                    </span>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      {/* Detail Modal */}
      {(selectedRule || detailLoading) && (
        <div
          onClick={() => setSelectedRule(null)}
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'rgba(0,0,0,0.6)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
          }}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            style={{
              backgroundColor: 'var(--bg-secondary)',
              borderRadius: 'var(--radius-md)',
              width: '90%',
              maxWidth: '700px',
              maxHeight: '85vh',
              overflowY: 'auto',
              boxShadow: '0 20px 60px rgba(0,0,0,0.5)',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '16px 20px', borderBottom: '1px solid var(--border-color)' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                <Activity size={20} color="var(--accent-primary)" />
                <h2 style={{ fontSize: '16px', fontWeight: 700, margin: 0 }}>
                  {selectedRule?.rule_name || 'Loading...'}
                </h2>
              </div>
              <button
                onClick={() => setSelectedRule(null)}
                style={{ background: 'none', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', padding: '4px' }}
              >
                <X size={20} />
              </button>
            </div>

            {detailLoading && (
              <div style={{ padding: '40px', textAlign: 'center', color: 'var(--text-muted)' }}>
                <div className="spinner" style={{ margin: '0 auto 12px' }} />
                Loading details...
              </div>
            )}

            {selectedRule && !detailLoading && (
              <div style={{ padding: '20px' }}>
                {/* Metrics row */}
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: '12px', marginBottom: '20px' }}>
                  <div style={{ backgroundColor: 'var(--bg-tertiary)', borderRadius: 'var(--radius-sm)', padding: '12px' }}>
                    <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginBottom: '4px' }}>Health Score</div>
                    <div style={{ fontSize: '22px', fontWeight: 700, color: getHealthBadge(selectedRule.health_score).color }}>
                      {selectedRule.health_score}
                    </div>
                  </div>
                  <div style={{ backgroundColor: 'var(--bg-tertiary)', borderRadius: 'var(--radius-sm)', padding: '12px' }}>
                    <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginBottom: '4px' }}>Fires (7d)</div>
                    <div style={{ fontSize: '22px', fontWeight: 700 }}>{selectedRule.fire_count_7d}</div>
                  </div>
                  <div style={{ backgroundColor: 'var(--bg-tertiary)', borderRadius: 'var(--radius-sm)', padding: '12px' }}>
                    <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginBottom: '4px' }}>Avg Duration</div>
                    <div style={{ fontSize: '22px', fontWeight: 700 }}>{formatDuration(selectedRule.avg_duration_minutes)}</div>
                  </div>
                  <div style={{ backgroundColor: 'var(--bg-tertiary)', borderRadius: 'var(--radius-sm)', padding: '12px' }}>
                    <div style={{ fontSize: '11px', color: 'var(--text-muted)', marginBottom: '4px' }}>Last Fired</div>
                    <div style={{ fontSize: '14px', fontWeight: 600 }}>{formatDate(selectedRule.last_fired)}</div>
                  </div>
                </div>

                {/* Info row */}
                <div style={{ display: 'flex', gap: '16px', marginBottom: '20px', fontSize: '13px', color: 'var(--text-secondary)' }}>
                  <span><strong>Severity:</strong> {selectedRule.severity}</span>
                  <span><strong>Folder:</strong> {selectedRule.folder || 'Uncategorized'}</span>
                  <span><strong>Status:</strong> {selectedRule.current_status || 'No active alerts'}</span>
                </div>

                {/* Fires over time chart */}
                <div style={{ marginBottom: '8px' }}>
                  <h3 style={{ fontSize: '14px', fontWeight: 600, marginBottom: '12px' }}>Fires Over Time (last 30 days)</h3>
                  {fireChartSeries.length > 0 ? (
                    <QueryChart series={fireChartSeries} height={200} />
                  ) : (
                    <div style={{
                      padding: '30px',
                      textAlign: 'center',
                      color: 'var(--text-muted)',
                      backgroundColor: 'var(--bg-tertiary)',
                      borderRadius: 'var(--radius-sm)',
                    }}>
                      No fire events in the last 30 days
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
