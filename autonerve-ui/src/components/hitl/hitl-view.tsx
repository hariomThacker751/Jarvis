'use client'

import { useState } from 'react'
import { toast } from 'sonner'
import type { AppState } from '@/lib/types'
import { answerHITL } from '@/lib/api'
import { timeShort, statusLabel } from '@/lib/utils'

interface HITLViewProps {
  state: AppState | null
  onRefresh: () => Promise<void>
}

export function HITLView({ state, onRefresh }: HITLViewProps) {
  const [answers, setAnswers] = useState<Record<string, string>>({})

  const items = Object.values(state?.hitl || {})
    .sort((a, b) => (b.created_at || '').localeCompare(a.created_at || ''))

  const pending = items.filter(h => h.status === 'pending')
  const history = items.filter(h => h.status !== 'pending')

  async function handleAnswer(requestId: string) {
    const answer = (answers[requestId] || '').trim()
    if (!answer) { toast.error('Type an answer first.'); return }
    try {
      await answerHITL(requestId, answer)
      toast.success('Answer sent. The agent will resume.')
      setAnswers(prev => ({ ...prev, [requestId]: '' }))
      await onRefresh()
    } catch (err: any) { toast.error(err.message) }
  }

  return (
    <>
      <div className="card">
        <div className="card-head"><h3 className="card-title">Pending human requests</h3></div>
        <p className="text-text-tertiary text-xs mb-3">
          When the agent hits a captcha, 2FA, or a missing detail it pauses here. Answer to resume it instantly.
        </p>
        <div className="flex flex-col gap-3">
          {pending.length === 0 ? (
            <p className="text-text-tertiary italic">No requests. The agent is not blocked.</p>
          ) : (
            pending.map(h => (
              <div key={h.request_id} className="item">
                <div className="item-top">
                  <span className="item-title">{h.question}</span>
                  <span className={`pill ${h.category === 'captcha' || h.category === 'two_factor' ? 'pill-running' : 'pill-queued'}`}>
                    {(h.category || 'general').replace(/_/g, ' ')}
                  </span>
                </div>
                {h.context && <div className="item-sub">{h.context}</div>}
                <textarea
                  className="w-full min-h-[80px] bg-black/50 border border-glass-stroke rounded-xl p-3.5 text-sm text-text-primary placeholder-text-tertiary resize-y focus:outline-none focus:border-brand-400/50"
                  placeholder="Type the answer the agent should use..."
                  value={answers[h.request_id] || ''}
                  onChange={e => setAnswers(prev => ({ ...prev, [h.request_id]: e.target.value }))}
                />
                <div className="flex gap-2">
                  <button className="btn-primary btn-sm" onClick={() => handleAnswer(h.request_id)}>
                    <span>Send answer</span>
                  </button>
                </div>
              </div>
            ))
          )}
        </div>
      </div>

      {history.length > 0 && (
        <div className="card">
          <div className="card-head"><h3 className="card-title">History</h3></div>
          <div className="flex flex-col gap-3">
            {history.map(h => (
              <div key={h.request_id} className="item">
                <div className="item-top">
                  <span className="item-title">{h.question}</span>
                  <span className={`pill ${h.status === 'answered' ? 'pill-done' : 'pill-failed'}`}>
                    {statusLabel(h.status)}
                  </span>
                </div>
                {h.answer && <div className="item-sub">Answer: {h.answer}</div>}
                <div className="item-sub">{timeShort(h.answered_at || h.created_at)}</div>
              </div>
            ))}
          </div>
        </div>
      )}
    </>
  )
}
