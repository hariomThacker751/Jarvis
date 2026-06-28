'use client'

import { useCallback, useEffect, useState } from 'react'
import { motion } from 'framer-motion'
import { toast } from 'sonner'
import { getBriefing, dismissNotification, runProactiveScan, markNotificationsSeen } from '@/lib/api'
import { useRefreshSignal } from '@/hooks/use-refresh'
import { priorityColor, formatDate } from '@/lib/utils'
import type { Briefing, CoreTask, Notification } from '@/lib/types'

const STAT_ICONS: Record<string, string> = {
  active: 'M19 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V5a2 2 0 0 0-2-2zm-9 14-5-5 1.4-1.4L10 14.2l7.6-7.6L19 8l-9 9z',
  week: 'M19 4h-1V2h-2v2H8V2H6v2H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2zm0 16H5V10h14v10z',
  needs: 'M12 2 1 21h22L12 2zm1 15h-2v-2h2v2zm0-4h-2V9h2v4z',
  done: 'M9 16.2 4.8 12l-1.4 1.4L9 19 21 7l-1.4-1.4z',
}

function StatTile({ label, value, icon, color, delay }: { label: string; value: number; icon: string; color: string; delay: number }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }}
      transition={{ delay, duration: 0.4, ease: [0.22, 1, 0.36, 1] }}
      className="glass p-4 flex flex-col gap-1.5 hover:shadow-glow transition-all duration-300"
    >
      <div className={`w-9 h-9 rounded-xl bg-gradient-to-br ${color} grid place-items-center mb-1`}>
        <svg viewBox="0 0 24 24" className="w-[18px] h-[18px] fill-current"><path d={icon} /></svg>
      </div>
      <span className="text-[11px] uppercase tracking-wider text-text-tertiary">{label}</span>
      <span className="font-display text-[32px] font-bold leading-none">{value}</span>
    </motion.div>
  )
}

function TaskLine({ t }: { t: CoreTask }) {
  return (
    <div className="flex items-center justify-between gap-3 py-2.5 border-b border-glass-stroke last:border-0">
      <span className="text-sm text-text-secondary truncate">{t.title}</span>
      <div className="flex items-center gap-2 flex-none">
        {t.due_date && <span className="text-[11px] text-text-tertiary">{formatDate(t.due_date)}</span>}
        <span className={`text-[9px] font-bold px-1.5 py-0.5 rounded-full uppercase tracking-wider ${priorityColor(t.priority)}`}>{t.priority}</span>
      </div>
    </div>
  )
}

interface HomeViewProps { onNavigate: (view: string) => void }

export function HomeView({ onNavigate }: HomeViewProps) {
  const [b, setB] = useState<Briefing | null>(null)

  const load = useCallback(async () => {
    try { setB(await getBriefing()) } catch (e) { console.error(e) }
  }, [])
  useEffect(() => { load(); markNotificationsSeen().catch(() => {}) }, [load])
  useRefreshSignal(load)

  const scan = async () => {
    try {
      const r = await runProactiveScan()
      toast.success(r.paused ? 'Paused — nothing surfaced' : `Surfaced ${r.surfaced} item(s)`)
      load()
    } catch (e: any) { toast.error(e?.message || 'scan failed') }
  }
  const dismiss = async (id: string) => { try { await dismissNotification(id); load() } catch {} }

  if (!b) return <div className="card text-text-tertiary italic">Loading your briefing…</div>

  const c = b.counts || {}
  return (
    <>
      {/* Hero */}
      <div className="glass relative flex items-center gap-7 p-7 overflow-hidden">
        <div className="absolute inset-0 bg-brand-soft opacity-50 pointer-events-none" />
        <div className="flex-none relative">
          <div className="orb3d">
            <div className="orb-sphere" />
            <span className="orb-ring orb-ring-or1" />
            <span className="orb-ring orb-ring-or2" />
            <span className="orb-ring orb-ring-or3" />
            <div className="orb-glow" />
          </div>
        </div>
        <div className="relative">
          <span className="text-[10px] uppercase tracking-widest text-accent-teal font-semibold">Morning briefing · {b.date}</span>
          <h2 className="font-display text-2xl font-bold mt-1.5 mb-2">{b.greeting}</h2>
          <p className="text-text-secondary text-[13px] max-w-[56ch] m-0">
            {(c.needs_you ?? 0) > 0
              ? `${c.needs_you} decision${c.needs_you! > 1 ? 's' : ''} waiting on you, ${c.due_this_week ?? 0} due this week.`
              : `You're clear of approvals. ${c.due_this_week ?? 0} task${(c.due_this_week ?? 0) === 1 ? '' : 's'} due this week.`}
          </p>
          <div className="flex gap-2 mt-3.5 flex-wrap">
            <button onClick={() => onNavigate('plan')} className="chip cursor-pointer hover:text-white">Open Plan</button>
            <button onClick={() => onNavigate('inbox')} className="chip cursor-pointer hover:text-white">Open Inbox</button>
          </div>
        </div>
      </div>

      {/* Stats */}
      <div className="grid grid-cols-4 gap-4 max-md:grid-cols-2">
        <StatTile label="Active tasks" value={c.active_tasks ?? 0} icon={STAT_ICONS.active} color="from-accent-blue/20 to-brand-400/10 text-accent-blue" delay={0} />
        <StatTile label="Due this week" value={c.due_this_week ?? 0} icon={STAT_ICONS.week} color="from-accent-violet/20 to-brand-400/10 text-accent-violet" delay={0.08} />
        <StatTile label="Needs you" value={c.needs_you ?? 0} icon={STAT_ICONS.needs} color="from-accent-amber/20 to-accent-coral/10 text-accent-amber" delay={0.16} />
        <StatTile label="Done today" value={c.completed_today ?? 0} icon={STAT_ICONS.done} color="from-accent-teal/20 to-accent-teal/10 text-accent-teal" delay={0.24} />
      </div>

      {/* Top 3 + suggestions */}
      <div className="grid grid-cols-2 gap-4 max-md:grid-cols-1">
        <div className="card">
          <div className="card-head">
            <h3 className="card-title">Top 3 for you</h3>
            <button onClick={() => onNavigate('plan')} className="chip cursor-pointer hover:text-white">Plan</button>
          </div>
          {b.top_3.length ? b.top_3.map(t => <TaskLine key={t.id} t={t} />)
            : <p className="text-text-tertiary italic text-sm py-3">Nothing urgent. You're ahead.</p>}
        </div>
        <div className="card">
          <div className="card-head"><h3 className="card-title">Suggested next actions</h3></div>
          <ul className="flex flex-col gap-2.5">
            {b.suggested_next_actions.map((s, i) => (
              <li key={i} className="flex gap-2.5 text-[13px] text-text-secondary">
                <span className="text-accent-teal font-bold">›</span><span>{s}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>

      {/* What I surfaced */}
      <div className="card">
        <div className="card-head">
          <h3 className="card-title">What I surfaced for you</h3>
          <button onClick={scan} className="btn btn-sm">Scan now</button>
        </div>
        {(b.notifications && b.notifications.length) ? (
          <div className="flex flex-col gap-2.5">
            {b.notifications.map((n: Notification) => (
              <div key={n.id} className="item">
                <div className="item-top">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <span className={`pill ${n.priority === 'high' ? 'pill-pending' : 'pill-running'}`}>{n.kind}</span>
                    <span className="item-title truncate">{n.title}</span>
                  </div>
                  <button onClick={() => dismiss(n.id)} className="btn btn-ghost btn-sm flex-none">Dismiss</button>
                </div>
                {n.body && <div className="item-sub">{n.body}</div>}
              </div>
            ))}
          </div>
        ) : <p className="text-text-tertiary italic text-sm py-2">No proactive alerts right now. The engine scans on a schedule.</p>}
      </div>

      {/* Handled */}
      <div className="card">
        <div className="card-head"><h3 className="card-title">Handled today</h3></div>
        <p className="text-text-secondary text-sm m-0">
          {b.handled.tasks_completed_today.length} task(s) completed
          {' · '}{b.handled.delegations_done.length} delegation(s) finished.
        </p>
      </div>
    </>
  )
}
