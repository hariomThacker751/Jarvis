'use client'

import { useCallback, useEffect, useState } from 'react'
import { toast } from 'sonner'
import { getDelegations, getDelegation, createDelegation, cancelDelegation } from '@/lib/api'
import { useRefreshSignal } from '@/hooks/use-refresh'
import { pill, statusLabel, timeShort } from '@/lib/utils'
import type { Delegation } from '@/lib/types'

const ACTIVE = ['pending', 'running', 'needs_approval']

export function DelegationsView() {
  const [items, setItems] = useState<Delegation[]>([])
  const [openId, setOpenId] = useState<string | null>(null)
  const [detail, setDetail] = useState<Delegation | null>(null)
  const [goal, setGoal] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try { setItems((await getDelegations()).delegations) } catch (e) { console.error(e) }
  }, [])
  useEffect(() => { load() }, [load])
  useRefreshSignal(load)

  const open = async (id: string) => {
    if (openId === id) { setOpenId(null); setDetail(null); return }
    setOpenId(id); setDetail(null)
    try { setDetail(await getDelegation(id)) } catch { setDetail(null) }
  }

  const create = async (e: React.FormEvent) => {
    e.preventDefault()
    const g = goal.trim()
    if (!g) return
    setBusy(true)
    try { await createDelegation(g, 'general'); setGoal(''); toast.success('Delegation created'); load() }
    catch (err: any) { toast.error(err?.message || 'failed') }
    setBusy(false)
  }

  const cancel = async (id: string) => {
    try { await cancelDelegation(id); toast.success('Cancelled'); load() }
    catch (e: any) { toast.error(e?.message || 'failed') }
  }

  const active = items.filter(d => ACTIVE.includes(d.status))

  return (
    <>
      {/* Hand off work */}
      <div className="card">
        <div className="card-head">
          <h3 className="card-title">Hand off work</h3>
          <span className="chip">{active.length} active</span>
        </div>
        <form onSubmit={create} className="flex gap-3 max-md:flex-col">
          <input
            className="form-input flex-1"
            placeholder="Describe a goal to delegate — research, draft, automate…"
            value={goal}
            onChange={(e) => setGoal(e.target.value)}
          />
          <button type="submit" className="btn-primary" disabled={busy}>
            <span>{busy ? 'Creating…' : 'Delegate'}</span>
          </button>
        </form>
      </div>

      {/* List */}
      <div className="card">
        <div className="card-head"><h3 className="card-title">All delegations</h3><span className="badge badge-teal">{items.length}</span></div>
        {items.length === 0 ? (
          <p className="text-text-tertiary italic text-sm py-3">No delegations yet. Hand off your first task above.</p>
        ) : (
          <div className="flex flex-col gap-2.5">
            {items.map((d) => (
              <div key={d.id} className="item !p-0 overflow-hidden">
                <button onClick={() => open(d.id)} className="w-full flex items-center justify-between gap-3 px-4 py-3.5 text-left hover:bg-white/[0.03] transition-colors">
                  <div className="min-w-0">
                    <div className="item-title truncate">{d.goal}</div>
                    <div className="item-sub">{d.type} · {timeShort(d.updated_at || d.created_at)}</div>
                  </div>
                  <span className={`pill ${pill(d.status)} flex-none`}>{statusLabel(d.status)}</span>
                </button>
                {openId === d.id && (
                  <div className="px-4 pb-4 border-t border-glass-stroke pt-3">
                    {!detail && <p className="text-text-tertiary text-xs italic">Loading…</p>}
                    {detail?.final_answer && <div className="item-body mb-2">{detail.final_answer}</div>}
                    {detail?.error && <div className="item-body mb-2 !text-accent-coral">{detail.error}</div>}
                    {detail?.steps && detail.steps.length > 0 ? (
                      <div className="flex flex-col gap-1.5">
                        {detail.steps.map((s) => (
                          <div key={s.n} className="text-[11.5px] leading-relaxed">
                            <span className="text-accent-teal font-semibold">#{s.n} {s.tool}</span>
                            <span className="text-text-tertiary"> — {s.observation?.slice(0, 200)}</span>
                          </div>
                        ))}
                      </div>
                    ) : detail && <p className="text-text-tertiary text-xs italic">No steps recorded yet.</p>}
                    {ACTIVE.includes(d.status) && (
                      <button onClick={() => cancel(d.id)} className="btn btn-danger btn-sm mt-3">Cancel delegation</button>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </>
  )
}
