'use client'

import { useCallback, useEffect, useState } from 'react'
import { toast } from 'sonner'
import { getInbox, resolveApproval, answerHITL } from '@/lib/api'
import { useRefreshSignal } from '@/hooks/use-refresh'
import { timeShort } from '@/lib/utils'
import type { InboxData } from '@/lib/types'

export function InboxView() {
  const [data, setData] = useState<InboxData | null>(null)
  const [answers, setAnswers] = useState<Record<string, string>>({})

  const load = useCallback(async () => {
    try { setData(await getInbox()) } catch (e) { console.error(e) }
  }, [])
  useEffect(() => { load() }, [load])
  useRefreshSignal(load)

  const decide = async (id: string, approved: boolean) => {
    try {
      await resolveApproval(id, approved, approved ? 'approved' : 'rejected')
      toast.success(approved ? 'Approved' : 'Rejected'); load()
    } catch (e: any) { toast.error(e?.message || 'failed') }
  }
  const reply = async (rid: string) => {
    const a = (answers[rid] || '').trim()
    if (!a) return
    try {
      await answerHITL(rid, a); toast.success('Sent to the agent')
      setAnswers((p) => ({ ...p, [rid]: '' })); load()
    } catch (e: any) { toast.error(e?.message || 'failed') }
  }

  if (!data) return <div className="card text-text-tertiary italic">Loading inbox…</div>
  const empty = data.approvals.length === 0 && data.hitl.length === 0

  return (
    <>
      <div className="glass flex items-center justify-between p-6 gap-4">
        <div>
          <span className="text-[10px] uppercase tracking-widest text-accent-teal font-semibold">Decisions queue</span>
          <h2 className="font-display text-lg font-bold mt-1">
            {empty ? 'Inbox zero' : `${data.count} item${data.count > 1 ? 's' : ''} need you`}
          </h2>
        </div>
        <div className="flex gap-2">
          <span className="chip">{data.approvals.length} approvals</span>
          <span className="chip">{data.hitl.length} questions</span>
        </div>
      </div>

      {/* Approvals */}
      <div className="card">
        <div className="card-head"><h3 className="card-title">Approvals</h3><span className="badge badge-amber">{data.approvals.length}</span></div>
        {data.approvals.length === 0 ? (
          <p className="text-text-tertiary italic text-sm py-2">Nothing awaiting your approval.</p>
        ) : (
          <div className="flex flex-col gap-2.5">
            {data.approvals.map((a) => (
              <div key={a.id} className="item">
                <div className="item-top">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <span className="chip">{a.category}</span>
                    <span className="item-title truncate">{a.action}</span>
                  </div>
                  <span className="item-sub flex-none">{timeShort(a.created_at)}</span>
                </div>
                {a.question && <div className="item-sub">{a.question}</div>}
                <div className="flex gap-2">
                  <button onClick={() => decide(a.id, true)} className="btn-primary btn-sm">Approve</button>
                  <button onClick={() => decide(a.id, false)} className="btn btn-danger btn-sm">Reject</button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* HITL questions */}
      <div className="card">
        <div className="card-head"><h3 className="card-title">Questions from the agent</h3><span className="badge badge-amber">{data.hitl.length}</span></div>
        {data.hitl.length === 0 ? (
          <p className="text-text-tertiary italic text-sm py-2">No open questions.</p>
        ) : (
          <div className="flex flex-col gap-2.5">
            {data.hitl.map((h) => (
              <div key={h.request_id} className="item">
                <div className="item-title">{h.question}</div>
                {h.context && <div className="item-sub">{h.context}</div>}
                <div className="flex gap-2 max-md:flex-col">
                  <input
                    className="form-input flex-1"
                    placeholder="Type your answer…"
                    value={answers[h.request_id] || ''}
                    onChange={(e) => setAnswers((p) => ({ ...p, [h.request_id]: e.target.value }))}
                    onKeyDown={(e) => { if (e.key === 'Enter') reply(h.request_id) }}
                  />
                  <button onClick={() => reply(h.request_id)} className="btn-primary">Send</button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </>
  )
}
