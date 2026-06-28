'use client'

import { useCallback, useEffect, useState } from 'react'
import { motion } from 'framer-motion'
import { toast } from 'sonner'
import { useRefreshSignal } from '@/hooks/use-refresh'
import { getBriefing } from '@/lib/api'
import type { AppState, TaskData, Briefing, CoreTask } from '@/lib/types'
import { getGreeting } from '@/lib/utils'

interface OverviewProps {
  state: AppState | null
  taskData: TaskData | null
  onRefresh: () => Promise<void>
}

export function Overview({ state, taskData, onRefresh }: OverviewProps) {
  const [briefing, setBriefing] = useState<Briefing | null>(null)

  const load = useCallback(async () => {
    try { setBriefing(await getBriefing()) } catch {}
  }, [])
  useEffect(() => { load() }, [load])
  useRefreshSignal(load)

  const pending = Object.values(state?.hitl || {}).filter(h => h.status === 'pending').length
  const activeTasks = taskData?.all_active?.length || 0
  const doneToday = taskData?.kanban?.done?.filter(t =>
    t.completed_at?.startsWith(new Date().toISOString().slice(0, 10))
  ).length || 0

  return (
    <>
      {/* Daily briefing */}
      <motion.div
        initial={{ opacity: 0, y: 16 }}
        animate={{ opacity: 1, y: 0 }}
        className="glass relative overflow-hidden p-6"
      >
        <div className="absolute inset-0 bg-brand-soft opacity-40 pointer-events-none" />
        <div className="relative">
          <div className="flex items-center gap-2 mb-1">
            <span className="text-sm font-medium text-text-secondary">
              {briefing?.greeting || getGreeting()}
            </span>
            <span className="text-[10px] text-text-tertiary">
              {new Date().toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' })}
            </span>
          </div>
          <h2 className="font-display text-2xl font-bold mt-1 mb-2">
            {pending > 0
              ? `${pending} request${pending > 1 ? 's' : ''} need you`
              : 'What should I focus on right now?'}
          </h2>
          <p className="text-text-secondary text-[13px] max-w-[60ch] m-0">
            {pending > 0
              ? 'I am waiting for your input to proceed. Check your Inbox.'
              : briefing?.suggested_next_actions?.[0] || 'You are all caught up. Tell me what you want to work on.'}
          </p>
          {briefing?.suggested_next_actions && briefing.suggested_next_actions.length > 0 && (
            <div className="flex flex-wrap gap-2 mt-3">
              {briefing.suggested_next_actions.slice(0, 3).map((action, i) => (
                <span key={i} className="text-[11px] px-2.5 py-1 rounded-full bg-accent-teal/10 border border-accent-teal/20 text-accent-teal">
                  {action}
                </span>
              ))}
            </div>
          )}
        </div>
      </motion.div>

      {/* Focus metrics */}
      <div className="grid grid-cols-4 gap-3 max-md:grid-cols-2">
        {[
          { label: 'Active Tasks', value: activeTasks, icon: 'M9 16.2L4.8 12l-1.4 1.4L9 19 21 7l-1.4-1.4z', color: 'from-accent-teal/20 to-accent-teal/10 text-accent-teal' },
          { label: 'Done Today', value: doneToday, icon: 'M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm-2 15l-5-5 1.41-1.41L10 14.17l7.59-7.59L19 8l-9 9z', color: 'from-brand-400/20 to-accent-blue/10 text-accent-blue' },
          { label: 'Pending', value: pending, icon: 'M12 2 1 21h22L12 2zm1 15h-2v-2h2v2zm0-4h-2V9h2v4z', color: 'from-accent-amber/20 to-accent-coral/10 text-accent-amber' },
          { label: 'AI Running', value: Object.values(state?.runs || {}).filter(r => r.status === 'running').length, icon: 'M19.4 13a7.8 7.8 0 0 0 0-2l2-1.6-2-3.4-2.4 1a7.6 7.6 0 0 0-1.7-1l-.4-2.6H10l-.4 2.6a7.6 7.6 0 0 0-1.7 1l-2.4-1-2 3.4L3.6 11a7.8 7.8 0 0 0 0 2l-2 1.6 2 3.4 2.4-1c.5.4 1.1.7 1.7 1l.4 2.6h4l.4-2.6c.6-.3 1.2-.6 1.7-1l2.4 1 2-3.4-2-1.6z', color: 'from-accent-violet/20 to-brand-400/10 text-accent-violet' },
        ].map((stat, i) => (
          <motion.div
            key={stat.label}
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: i * 0.06, duration: 0.35 }}
            className="glass p-4 flex items-center gap-3 transition-all duration-300 hover:shadow-glow cursor-default"
          >
            <div className={`w-10 h-10 rounded-xl bg-gradient-to-br ${stat.color} grid place-items-center flex-none`}>
              <svg viewBox="0 0 24 24" className="w-[18px] h-[18px] fill-current"><path d={stat.icon} /></svg>
            </div>
            <div>
              <div className="text-[10px] uppercase tracking-wider text-text-tertiary">{stat.label}</div>
              <div className="font-display text-2xl font-bold">{stat.value}</div>
            </div>
          </motion.div>
        ))}
      </div>

      {/* Priority tasks */}
      <div className="grid grid-cols-2 gap-3 max-md:grid-cols-1">
        <div className="card">
          <div className="card-head">
            <h3 className="card-title">Today's Priorities</h3>
            <span className="chip">focus</span>
          </div>
          {briefing?.top_3 && briefing.top_3.length > 0 ? (
            <div className="flex flex-col gap-1">
              {briefing.top_3.map((t: CoreTask, i: number) => (
                <div key={t.id} className="flex items-center gap-3 py-2 px-2 rounded-lg hover:bg-white/[0.03]">
                  <span className="w-6 h-6 rounded-full bg-brand-soft border border-glass-stroke flex items-center justify-center text-[11px] font-bold text-accent-teal flex-none">
                    {i + 1}
                  </span>
                  <span className="text-[13px] text-text-secondary flex-1 truncate">{t.title}</span>
                  <span className={`text-[9px] font-bold px-1.5 py-0.5 rounded-full uppercase ${t.priority === 'high' ? 'bg-accent-coral/10 text-accent-coral' : t.priority === 'low' ? 'bg-accent-teal/10 text-accent-teal' : 'bg-accent-amber/10 text-accent-amber'}`}>
                    {t.priority}
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-text-tertiary italic text-sm py-2">No priorities set. Ask the AI to help you plan.</p>
          )}
        </div>

        <div className="card">
          <div className="card-head">
            <h3 className="card-title">Upcoming Deadlines</h3>
            <span className="chip">due soon</span>
          </div>
          {briefing?.deadlines && briefing.deadlines.length > 0 ? (
            <div className="flex flex-col gap-1">
              {briefing.deadlines.slice(0, 5).map((t: CoreTask) => (
                <div key={t.id} className="flex items-center gap-3 py-2 px-2 rounded-lg hover:bg-white/[0.03]">
                  <span className="text-accent-coral text-[10px] font-bold flex-none">◷</span>
                  <span className="text-[13px] text-text-secondary flex-1 truncate">{t.title}</span>
                  <span className="text-[11px] text-text-tertiary flex-none">
                    {t.due_date ? new Date(t.due_date).toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) : ''}
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-text-tertiary italic text-sm py-2">No upcoming deadlines.</p>
          )}
        </div>
      </div>

      {/* Blockers and overdue */}
      {briefing?.overdue && briefing.overdue.length > 0 && (
        <div className="card border-accent-coral/20">
          <div className="card-head">
            <h3 className="card-title text-accent-coral">Blockers</h3>
            <span className="pill pill-failed">{briefing.overdue.length} overdue</span>
          </div>
          <div className="flex flex-col gap-1">
            {briefing.overdue.map((t: CoreTask) => (
              <div key={t.id} className="flex items-center gap-3 py-2 px-2 rounded-lg hover:bg-white/[0.03]">
                <span className="text-accent-coral text-[10px]">⚠</span>
                <span className="text-[13px] text-text-secondary flex-1 truncate">{t.title}</span>
                <span className="text-[11px] text-accent-coral/70 flex-none">
                  {t.due_date ? new Date(t.due_date).toLocaleDateString() : ''}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* AI handled section */}
      <div className="card">
        <div className="card-head">
          <h3 className="card-title">Recent Activity</h3>
        </div>
        <div className="feed flex flex-col gap-2">
          {Object.values(state?.runs || {}).length === 0 && Object.values(state?.drafts || {}).length === 0 ? (
            <p className="text-text-tertiary italic text-sm py-2">No activity yet. Ask the AI to do something.</p>
          ) : (
            [...Object.values(state?.runs || {}).map(r => ({ ...r, _type: 'run' as const, _sort: r.updated_at || r.created_at })),
              ...Object.values(state?.drafts || {}).map(d => ({ ...d, _type: 'draft' as const, _sort: d.updated_at || d.created_at })),
            ]
              .filter((x: any) => x._sort)
              .sort((a: any, b: any) => (b._sort || '').localeCompare(a._sort || ''))
              .slice(0, 6)
              .map((item: any, i) => (
                <div key={item.id || i} className="item !p-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[13px] text-text-secondary truncate">
                      {item._type === 'run' ? `Job application: ${item.target_role}` : `Draft: ${item.topic}`}
                    </span>
                    <span className={`pill ${item.status === 'completed' || item.status === 'published' ? 'pill-done' : item.status === 'failed' ? 'pill-failed' : item.status === 'running' ? 'pill-running' : 'pill-queued'}`}>
                      {(item.status || '').replace(/_/g, ' ')}
                    </span>
                  </div>
                  <div className="text-[10px] text-text-tertiary">
                    {new Date(item._sort).toLocaleString()}
                  </div>
                </div>
              ))
          )}
        </div>
      </div>
    </>
  )
}
