import { useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Zap, Loader, X, AlertTriangle } from 'lucide-react'
import { useAuth } from '../components/AuthContext'

export default function Login() {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [showErrorModal, setShowErrorModal] = useState(false)
  const [loading, setLoading] = useState(false)
  const { login, authEnabled } = useAuth()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()

  // Where to go after login: ?next=/alerts/{id} (deep link) or the default home
  const nextPath = searchParams.get('next')
  const redirectTo = nextPath && nextPath.startsWith('/') ? nextPath : '/'

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!username || !password) {
      setError('Please enter username and password')
      setShowErrorModal(true)
      return
    }
    
    setLoading(true)
    setError('')
    
    try {
      await login(username, password)
      navigate(redirectTo, { replace: true })
    } catch (err: any) {
      setError(err.message || 'Login failed. Check your username and password.')
      setShowErrorModal(true)
    } finally {
      setLoading(false)
    }
  }

  // If auth is disabled, redirect to main app
  if (!authEnabled && !loading) {
    navigate(redirectTo, { replace: true })
    return null
  }

  return (
    <div style={{
      minHeight: '100vh',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      background: 'var(--bg-primary)',
    }}>
      <div style={{
        width: '100%',
        maxWidth: '400px',
        padding: '40px',
        background: 'var(--bg-secondary)',
        borderRadius: 'var(--radius-lg)',
        border: '1px solid var(--border-color)',
        boxShadow: '0 4px 24px rgba(0,0,0,0.3)',
      }}>
        <div style={{ textAlign: 'center', marginBottom: '32px' }}>
          <Zap size={40} color="var(--accent-primary)" style={{ marginBottom: '12px' }} />
          <h1 style={{ fontSize: '24px', fontWeight: 700, marginBottom: '8px' }}>AlertOps</h1>
          <p style={{ color: 'var(--text-secondary)', fontSize: '14px' }}>Sign in to continue</p>
        </div>
        
        <form onSubmit={handleSubmit}>
          <div style={{ marginBottom: '16px' }}>
            <label style={{ display: 'block', fontSize: '13px', color: 'var(--text-secondary)', marginBottom: '6px' }}>
              Username
            </label>
            <input
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="admin"
              autoFocus
              style={{
                width: '100%',
                padding: '10px 12px',
                background: 'var(--bg-tertiary)',
                border: '1px solid var(--border-color)',
                borderRadius: 'var(--radius-sm)',
                color: 'var(--text-primary)',
                fontSize: '14px',
                outline: 'none',
              }}
            />
          </div>
          
          <div style={{ marginBottom: '24px' }}>
            <label style={{ display: 'block', fontSize: '13px', color: 'var(--text-secondary)', marginBottom: '6px' }}>
              Password
            </label>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••"
              style={{
                width: '100%',
                padding: '10px 12px',
                background: 'var(--bg-tertiary)',
                border: '1px solid var(--border-color)',
                borderRadius: 'var(--radius-sm)',
                color: 'var(--text-primary)',
                fontSize: '14px',
                outline: 'none',
              }}
            />
          </div>
          
          <button
            type="submit"
            disabled={loading}
            className="btn btn-primary"
            style={{ width: '100%', padding: '12px', fontSize: '14px' }}
          >
            {loading ? (
              <>
                <Loader size={16} className="spinner" /> Signing in...
              </>
            ) : (
              'Sign In'
            )}
          </button>
        </form>
      </div>

      {/* Error Modal */}
      {showErrorModal && (
        <div className="modal-overlay" onClick={() => setShowErrorModal(false)}>
          <div className="modal" onClick={(e: React.MouseEvent) => e.stopPropagation()} style={{ maxWidth: '400px', width: '90%' }}>
            <div className="modal-header">
              <h3 className="modal-title" style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <AlertTriangle size={20} color="var(--error)" />
                Login Failed
              </h3>
              <button onClick={() => setShowErrorModal(false)} className="btn btn-secondary" style={{ padding: '6px' }}>
                <X size={18} />
              </button>
            </div>
            <div className="modal-body">
              <p style={{ color: 'var(--text-secondary)', fontSize: '14px', lineHeight: 1.5 }}>
                {error}
              </p>
            </div>
            <div className="modal-footer">
              <button onClick={() => setShowErrorModal(false)} className="btn btn-primary">OK</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
