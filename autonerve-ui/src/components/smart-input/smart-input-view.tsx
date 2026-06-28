'use client'

import { useState } from 'react'
import { toast } from 'sonner'
import { parseText, addTask } from '@/lib/api'

interface SmartInputViewProps {
  onTaskRefresh: () => Promise<void>
}

export function SmartInputView({ onTaskRefresh }: SmartInputViewProps) {
  const [text, setText] = useState('')
  const [loading, setLoading] = useState(false)
  const [result, setResult] = useState<{ summary: string; tasks: any[]; dates: any[] } | null>(null)

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!text.trim()) return
    setLoading(true)
    try {
      const data = await parseText(text.trim())
      setResult(data)

      // Auto-save tasks
      let addedCount = 0
      if (data.tasks?.length) {
        for (const t of data.tasks) {
          try {
            await addTask({ task: t.task, due_date: t.due_date || undefined, priority: t.priority || 'medium' })
            addedCount++
          } catch {}
        }
        await onTaskRefresh()
        toast.success(`Extracted and saved ${addedCount} tasks`)
      } else {
        toast.success('Extracted dates, no tasks found')
      }
    } catch (err: any) {
      toast.error(err.message)
    }
    setLoading(false)
  }

  return (
    <>
      <div className="card">
        <div className="card-head">
          <h3 className="card-title">Smart text parser</h3>
          <span className="chip">extract tasks & dates</span>
        </div>
        <form onSubmit={handleSubmit} className="flex flex-col gap-3.5">
          <label className="form-label">
            Paste any text (messages, notes, emails, plans)
            <textarea
              className="form-textarea min-h-[150px]"
              rows={6}
              placeholder="Meeting with Prof. Sharma on 28th June at 3pm about the NTIRE paper revision. Need to submit camera-ready by July 5."
              value={text}
              onChange={e => setText(e.target.value)}
            />
          </label>
          <button className="btn-primary self-start" type="submit" disabled={loading}>
            <span>{loading ? 'Parsing...' : 'Extract tasks & dates'}</span>
          </button>
        </form>
      </div>

      {result && (
        <div className="card">
          <div className="card-head"><h3 className="card-title">Extracted</h3></div>
          <div className="p-3 bg-brand-400/8 border border-glass-stroke rounded-xl mb-3 text-text-secondary font-medium text-sm">
            {result.summary}
          </div>

          {result.tasks?.length > 0 && (
            <>
              <h4 className="text-xs font-semibold text-text-tertiary uppercase tracking-wider mb-2">Tasks</h4>
              <div className="flex flex-col gap-2 mb-4">
                {result.tasks.map((t: any, i: number) => (
                  <div key={i} className="flex items-center gap-2.5 p-2.5 bg-white/[0.03] border border-glass-stroke rounded-xl">
                    <span className={`text-[9px] font-bold px-1.5 py-0.5 rounded-full uppercase ${
                      t.priority === 'high' ? 'bg-accent-coral/15 text-accent-coral' :
                      t.priority === 'medium' ? 'bg-accent-amber/15 text-accent-amber' :
                      'bg-accent-teal/15 text-accent-teal'
                    }`}>{t.priority || 'medium'}</span>
                    <span className="flex-1 text-sm">{t.task}</span>
                    {t.due_date && <span className="text-xs text-text-tertiary">{t.due_date}</span>}
                  </div>
                ))}
              </div>
            </>
          )}

          {result.dates?.length > 0 && (
            <>
              <h4 className="text-xs font-semibold text-text-tertiary uppercase tracking-wider mb-2">Dates</h4>
              <div className="flex flex-col gap-2">
                {result.dates.map((d: any, i: number) => (
                  <div key={i} className="flex items-center gap-2.5 p-2.5 bg-white/[0.03] border border-glass-stroke rounded-xl">
                    <b className="text-sm">{d.date}</b>
                    <span className="text-text-secondary text-sm">— {d.description}</span>
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
      )}
    </>
  )
}
