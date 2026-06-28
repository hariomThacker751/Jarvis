'use client'

import { useState } from 'react'
import { toast } from 'sonner'
import type { AppState } from '@/lib/types'
import { startJobRun } from '@/lib/api'
import { timeShort, statusLabel } from '@/lib/utils'

interface JobViewProps {
  state: AppState | null
  onRefresh: () => Promise<void>
}

export function JobView({ state, onRefresh }: JobViewProps) {
  const [role, setRole] = useState('')
  const [loc, setLoc] = useState('')
  const [loading, setLoading] = useState(false)

  const runs = Object.values(state?.runs || {}).filter(r => r.type === 'job_apply')
    .sort((a, b) => (b.created_at || '').localeCompare(a.created_at || ''))

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!role.trim()) return
    setLoading(true)
    try {
      await startJobRun(role.trim(), loc.split(',').map(s => s.trim()).filter(Boolean))
      toast.success('Job run started!')
      setRole(''); setLoc('')
      await onRefresh()
    } catch (err: any) {
      toast.error(err.message)
    }
    setLoading(false)
  }

  return (
    <>
      <div className="card">
        <div className="card-head"><h3 className="card-title">Launch an application run</h3></div>
        <form onSubmit={handleSubmit} className="flex gap-3 items-end flex-wrap">
          <label className="form-label flex-1 min-w-[200px]">
            Target role
            <input className="form-input" placeholder="Deep Learning Engineer" value={role} onChange={e => setRole(e.target.value)} required />
          </label>
          <label className="form-label flex-1 min-w-[200px]">
            Locations
            <input className="form-input" placeholder="Surat, Remote, Bangalore" value={loc} onChange={e => setLoc(e.target.value)} />
          </label>
          <button className="btn-primary" type="submit" disabled={loading}>
            <span>{loading ? 'Starting...' : 'Start run'}</span>
          </button>
        </form>
      </div>

      <div className="card">
        <div className="card-head"><h3 className="card-title">Job runs</h3></div>
        <div className="flex flex-col gap-3">
          {runs.length === 0 ? (
            <p className="text-text-tertiary italic">No runs yet.</p>
          ) : (
            runs.map(r => (
              <div key={r.id} className="item">
                <div className="item-top">
                  <span className="item-title">{r.target_role || 'Job run'}</span>
                  <span className={`pill pill-${r.status === 'completed' ? 'done' : r.status === 'failed' ? 'failed' : r.status === 'running' ? 'running' : 'queued'}`}>
                    {statusLabel(r.status)}
                  </span>
                </div>
                <div className="item-sub">
                  {(r.locations || []).join(', ') || 'any location'} · {timeShort(r.created_at)}
                </div>
                {r.result && <div className="item-body">{r.result}</div>}
                {r.error && <div className="item-body text-accent-coral">Error: {r.error}</div>}
              </div>
            ))
          )}
        </div>
      </div>
    </>
  )
}
