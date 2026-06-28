'use client'

import { useCallback, useEffect, useState } from 'react'
import { getUnifiedPlan } from '@/lib/api'
import { useRefreshSignal } from '@/hooks/use-refresh'
import { priorityColor, formatDate, isToday } from '@/lib/utils'
import type { UnifiedPlan, CoreTask, CalendarEvent } from '@/lib/types'

function TaskLine({ t }: { t: CoreTask }) {
  return (
    <div className="flex items-center justify-between gap-2 py-2 border-b border-glass-stroke last:border-0">
      <span className="text-[13px] text-text-secondary truncate">{t.title}</span>
      <span className={`text-[9px] font-bold px-1.5 py-0.5 rounded-full uppercase tracking-wider flex-none ${priorityColor(t.priority)}`}>{t.priority}</span>
    </div>
  )
}

export function PlanView() {
  const [p, setP] = useState<UnifiedPlan | null>(null)
  const load = useCallback(async () => {
    try { setP(await getUnifiedPlan()) } catch (e) { console.error(e) }
  }, [])
  useEffect(() => { load() }, [load])
  useRefreshSignal(load)

  if (!p) return <div className="card text-text-tertiary italic">Building your plan…</div>
  const c = p.counts || {}

  return (
    <>
      {/* Header */}
      <div className="glass flex items-center justify-between p-6 gap-6 flex-wrap">
        <div>
          <span className="text-[10px] uppercase tracking-widest text-accent-teal font-semibold">Continuously scheduled</span>
          <h2 className="font-display text-lg font-bold mt-1">
            {new Date().toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' })}
          </h2>
        </div>
        <div className="flex gap-2 flex-wrap">
          <span className="chip">{c.active_tasks ?? 0} active</span>
          {(c.overdue ?? 0) > 0 && <span className="pill pill-failed">{c.overdue} overdue</span>}
          <span className="chip">{c.events ?? 0} events</span>
        </div>
      </div>

      {/* Today */}
      <div className="grid grid-cols-2 gap-4 max-md:grid-cols-1">
        <div className="card">
          <div className="card-head"><h3 className="card-title">Today · tasks</h3><span className="badge badge-teal">{p.day.tasks.length}</span></div>
          {p.day.tasks.length ? p.day.tasks.map(t => <TaskLine key={t.id} t={t} />)
            : <p className="text-text-tertiary italic text-sm py-2">Nothing due today — you're ahead.</p>}
        </div>
        <div className="card">
          <div className="card-head"><h3 className="card-title">Today · events</h3><span className="badge badge-teal">{p.day.events.length}</span></div>
          {p.day.events.length ? p.day.events.map((e: CalendarEvent) => (
            <div key={e.id} className="flex items-center gap-2 py-2 border-b border-glass-stroke last:border-0">
              <span className="text-accent-teal">◷</span>
              <span className="text-[13px] text-text-secondary truncate">{e.title}</span>
            </div>
          )) : <p className="text-text-tertiary italic text-sm py-2">No events scheduled.</p>}
        </div>
      </div>

      {/* Week */}
      <div className="card">
        <div className="card-head"><h3 className="card-title">This week</h3></div>
        <div className="grid grid-cols-7 gap-2 max-md:grid-cols-2">
          {p.week.map((d) => (
            <div key={d.date} className={`flex flex-col gap-1.5 rounded-xl p-2.5 border min-h-[130px]
              ${isToday(d.date) ? 'border-accent-teal/50 bg-accent-teal/[0.04]' : 'border-glass-stroke bg-white/[0.02]'}`}>
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-semibold text-text-secondary">{d.weekday}</span>
                <span className="text-[10px] text-text-tertiary">{d.date.slice(5)}</span>
              </div>
              {d.tasks.map(t => (
                <div key={t.id} className="text-[10.5px] text-text-secondary truncate flex items-center gap-1" title={t.title}>
                  <span className={`w-1.5 h-1.5 rounded-full flex-none ${t.priority === 'high' ? 'bg-accent-coral' : t.priority === 'low' ? 'bg-accent-teal' : 'bg-accent-amber'}`} />
                  {t.title}
                </div>
              ))}
              {d.events.map(e => (
                <div key={e.id} className="text-[10.5px] text-accent-teal truncate" title={e.title}>◷ {e.title}</div>
              ))}
              {d.tasks.length === 0 && d.events.length === 0 && (
                <span className="text-[10px] text-text-tertiary/60 mt-1">—</span>
              )}
            </div>
          ))}
        </div>
      </div>

      {/* Horizon + backlog */}
      <div className="grid grid-cols-2 gap-4 max-md:grid-cols-1">
        <div className="card">
          <div className="card-head"><h3 className="card-title">Horizon · next 15 days</h3><span className="badge badge-teal">{p.horizon.length}</span></div>
          {p.horizon.length ? p.horizon.map(t => (
            <div key={t.id} className="flex items-center justify-between gap-2 py-2 border-b border-glass-stroke last:border-0">
              <span className="text-[13px] text-text-secondary truncate">{t.title}</span>
              <span className="text-[11px] text-text-tertiary flex-none">{formatDate(t.due_date || undefined)}</span>
            </div>
          )) : <p className="text-text-tertiary italic text-sm py-2">Nothing scheduled further out.</p>}
        </div>
        <div className="card">
          <div className="card-head"><h3 className="card-title">Backlog · no date</h3><span className="badge badge-teal">{p.backlog.length}</span></div>
          {p.backlog.length ? p.backlog.map(t => <TaskLine key={t.id} t={t} />)
            : <p className="text-text-tertiary italic text-sm py-2">Empty backlog.</p>}
        </div>
      </div>
    </>
  )
}
