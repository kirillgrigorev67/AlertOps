import { useState, useEffect, useMemo } from 'react'
import { Activity, X } from 'lucide-react'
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
  if (score >= 80) return { bg: 'rgba(34, 197, 94, 0.2)', color: 'var(--success)' }
  if (score >= 50) return { bg: 'rgba(245, 158, 11, 0.2)', color: 'var(--warning)' }
  return { bg: 'rgba(239, 68, 68, 0.2)', color: 'var(--error)' }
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
    return <div className="error-state">{error}</div>
  }

  return (
    <div>
      {/* Header */}
      <div className="header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
        <h1 className="page-title">
          <Activity size={28} style={{ verticalAlign: 'middle', marginRight: '8px' }} />
          Rule Health Dashboard
        </h1>
        <span style={{ color: 'var(--text-secondary)', fontSize: '14px', whiteSpace: 'nowrap' }}>
          {rules.length} rules
        </span>
      </div>

      {/* Summary cards */}
      {stats && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '16px', marginBottom: '24px' }}>
          <div className="card" style={{ textAlign: 'center' }}>
            <div style={{ fontSize: '32px', fontWeight: 700, color: 'var(--text-primary)' }}>{stats.total_rules}</div>
            <div style={{ fontSize: '13px', color: 'var(--text-secondary)', marginTop: '4px' }}>Total Rules</div>
          </div>
          <div className="card" style={{ textAlign: 'center' }}>
            <div style={{ fontSize: '32px', fontWeight: 700, color: stats.active_alerts_count > 0 ? 'var(--error)' : 'var(--success)' }}>
              {stats.active_alerts_count}
            </div>
            <div style={{ fontSize: '13px', color: 'var(--text-secondary)', marginTop: '4px' }}>Active Alerts</div>
          </div>
          <div className="card" style={{ textAlign: 'center' }}>
            <div style={{ fontSize: '32px', fontWeight: 700, color: stats.silenced_rules > 0 ? 'var(--warning)' : 'var(--text-primary)' }}>
              {stats.silenced_rules}
            </div>
            <div style={{ fontSize: '13px', color: 'var(--text-secondary)', marginTop: '4px' }}>Silenced Rules</div>
          </div>
          <div className="card" style={{ textAlign: 'center' }}>
            <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', justifyContent: 'center' }}>
              {Object.entries(stats.rules_by_severity).map(([sev, count]) => (
                <span key={sev} className={`badge badge-${sev === 'critical' ? 'critical' : sev === 'warning' ? 'warning' : 'info'}`}>
                  {sev}: {count}
                </span>
              ))}
            </div>
            <div style={{ fontSize: '13px', color: 'var(--text-secondary)', marginTop: '8px' }}>By Severity</div>
          </div>
        </div>
      )}

      {/* Filters */}
      <div style={{ display: 'flex', gap: '12px', marginBottom: '16px', flexWrap: 'wrap', alignItems: 'center' }}>
        <select
          value={severityFilter}
          onChange={(e) => setSeverityFilter(e.target.value)}
          style={{
            width: 'fit-content',
            minWidth: '140px',
            padding: '8px 28px 8px 12px',
            borderRadius: 'var(--radius-sm)',
            border: '1px solid var(--border-color)',
            background: 'var(--bg-secondary)',
            color: 'var(--text-primary)',
            fontSize: '14px',
            cursor: 'pointer',
            appearance: 'none',
            backgroundImage: `url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='%236b7280' stroke-width='2'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E")`,
            backgroundRepeat: 'no-repeat',
            backgroundPosition: 'right 6px center',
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
            width: 'fit-content',
            minWidth: '140px',
            padding: '8px 28px 8px 12px',
            borderRadius: 'var(--radius-sm)',
            border: '1px solid var(--border-color)',
            background: 'var(--bg-secondary)',
            color: 'var(--text-primary)',
            fontSize: '14px',
            cursor: 'pointer',
            appearance: 'none',
            backgroundImage: `url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='%236b7280' stroke-width='2'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E")`,
            backgroundRepeat: 'no-repeat',
            backgroundPosition: 'right 6px center',
          }}
        >
          <option value="">All Folders</option>
          {folders.map(f => (
            <option key={f} value={f}>{f}</option>
          ))}
        </select>
      </div>

      {/* Count */}
      <div style={{ marginBottom: '16px', color: 'var(--text-muted)', fontSize: '14px' }}>
        {filteredRules.length} {filteredRules.length === 1 ? 'rule' : 'rules'}
        {(severityFilter || folderFilter) && ` (filtered from ${rules.length})`}
      </div>

      {/* Table */}
      <div className="card" style={{ padding: 0, overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '14px' }}>
          <thead>
            <tr style={{ borderBottom: '1px solid var(--border-color)' }}>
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
                    padding: '12px 16px',
                    textAlign: 'left',
                    fontWeight: 500,
                    color: 'var(--text-secondary)',
                    cursor: 'pointer',
                    userSelect: 'none',
                    whiteSpace: 'nowrap',
                    fontSize: '13px',
                    textTransform: 'uppercase',
                    letterSpacing: '0.3px',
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
                <td colSpan={7} style={{ padding: '32px', textAlign: 'center', color: 'var(--text-muted)' }}>
                  No rules found
                </td>
              </tr>
            )}
            {filteredRules.map((rule, idx) => {
              const badge = getHealthBadge(rule.health_score)
              return (
                <tr
                  key={rule.rule_id}
                  onClick={() => openDetail(rule.rule_id)}
                  style={{
                    borderBottom: idx < filteredRules.length - 1 ? '1px solid var(--border-color)' : 'none',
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
                  <td style={{ padding: '12px 16px', fontWeight: 500 }}>{rule.rule_name}</td>
                  <td style={{ padding: '12px 16px', color: 'var(--text-muted)' }}>{rule.folder || 'Uncategorized'}</td>
                  <td style={{ padding: '12px 16px' }}>
                    <span className={`badge badge-${rule.severity === 'critical' ? 'critical' : rule.severity === 'warning' ? 'warning' : 'info'}`}>
                      {rule.severity}
                    </span>
                  </td>
                  <td style={{ padding: '12px 16px' }}>
                    {rule.current_status === 'firing' ? (
                      <span style={{ color: 'var(--error)', fontWeight: 600, display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                        <span style={{ width: '6px', height: '6px', borderRadius: '50%', backgroundColor: 'var(--error)', display: 'inline-block' }} />
                        Firing
                      </span>
                    ) : (
                      <span style={{ color: 'var(--text-muted)' }}>—</span>
                    )}
                  </td>
                  <td style={{ padding: '12px 16px', fontWeight: 600, color: rule.fire_count_7d > 20 ? 'var(--error)' : rule.fire_count_7d > 5 ? 'var(--warning)' : 'var(--text-primary)' }}>
                    {rule.fire_count_7d}
                  </td>
                  <td style={{ padding: '12px 16px' }}>{formatDuration(rule.avg_duration_minutes)}</td>
                  <td style={{ padding: '12px 16px' }}>
                    <span style={{
                      padding: '2px 10px',
                      borderRadius: 'var(--radius-sm)',
                      fontSize: '13px',
                      fontWeight: 600,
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
          className="modal-overlay"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="modal"
            style={{ width: '700px' }}
          >
            <div className="modal-header">
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                <Activity size={20} color="var(--accent-primary)" />
                <h2 className="modal-title">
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
              <div className="loading-state">
                <div className="spinner" />
                Loading details...
              </div>
            )}

            {selectedRule && !detailLoading && (
              <div className="modal-body">
                {/* Metrics row */}
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: '12px', marginBottom: '20px' }}>
                  <div className="card" style={{ textAlign: 'center' }}>
                    <div style={{ fontSize: '28px', fontWeight: 700, color: getHealthBadge(selectedRule.health_score).color }}>
                      {selectedRule.health_score}
                    </div>
                    <div style={{ fontSize: '12px', color: 'var(--text-secondary)', marginTop: '4px' }}>Health Score</div>
                  </div>
                  <div className="card" style={{ textAlign: 'center' }}>
                    <div style={{ fontSize: '28px', fontWeight: 700 }}>{selectedRule.fire_count_7d}</div>
                    <div style={{ fontSize: '12px', color: 'var(--text-secondary)', marginTop: '4px' }}>Fires (7d)</div>
                  </div>
                  <div className="card" style={{ textAlign: 'center' }}>
                    <div style={{ fontSize: '28px', fontWeight: 700 }}>{formatDuration(selectedRule.avg_duration_minutes)}</div>
                    <div style={{ fontSize: '12px', color: 'var(--text-secondary)', marginTop: '4px' }}>Avg Duration</div>
                  </div>
                  <div className="card" style={{ textAlign: 'center' }}>
                    <div style={{ fontSize: '14px', fontWeight: 600 }}>{formatDate(selectedRule.last_fired)}</div>
                    <div style={{ fontSize: '12px', color: 'var(--text-secondary)', marginTop: '4px' }}>Last Fired</div>
                  </div>
                </div>

                {/* Info row */}
                <div style={{ display: 'flex', gap: '16px', marginBottom: '20px', fontSize: '14px', color: 'var(--text-secondary)', flexWrap: 'wrap' }}>
                  <span><strong>Severity:</strong> {selectedRule.severity}</span>
                  <span><strong>Folder:</strong> {selectedRule.folder || 'Uncategorized'}</span>
                  <span><strong>Status:</strong> {selectedRule.current_status || 'No active alerts'}</span>
                </div>

                {/* Fires over time chart */}
                <div>
                  <h3 style={{ fontSize: '15px', fontWeight: 600, marginBottom: '12px' }}>Fires Over Time (last 30 days)</h3>
                  {fireChartSeries.length > 0 ? (
                    <QueryChart series={fireChartSeries} height={200} />
                  ) : (
                    <div className="empty-state" style={{ padding: '32px' }}>
                      <p>No fire events in the last 30 days</p>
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
