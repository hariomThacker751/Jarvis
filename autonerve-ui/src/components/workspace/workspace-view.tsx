'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { useSSE } from '@/hooks/use-sse'
import { getDelegations } from '@/lib/api'
import { useRefreshSignal } from '@/hooks/use-refresh'
import { pill, statusLabel, timeShort } from '@/lib/utils'
import type { Delegation, AppState } from '@/lib/types'

interface FeedItem { id: number; ts: string; channel: string; text: string }

interface WorkspaceViewProps { state: AppState | null }

const ACTIVE = ['pending', 'running', 'needs_approval']

export function WorkspaceView({ state }: WorkspaceViewProps) {
  const [feed, setFeed] = useState<FeedItem[]>([])
  const [delegations, setDelegations] = useState<Delegation[]>([])
  const counter = useRef(0)

  const load = useCallback(async () => {
    try { setDelegations((await getDelegations()).delegations) } catch {}
  }, [])
  useEffect(() => { load() }, [load])
  useRefreshSignal(load)

  const onEvent = useCallback((type: string, data: any) => {
    if (!['agent', 'agent_step', 'delegation', 'automation', 'notification', 'browser'].includes(type)) return
    let text = ''
    if (type === 'agent_step') text = `step ${data.step ?? ''} · ${data.tool ?? ''} — ${(data.observation || data.thought || '').slice(0, 120)}`
    else if (type === 'agent') text = `run ${(data.run_id || '').slice(0, 8)} · ${data.status}`
    else if (type === 'delegation') text = `delegation ${(data.id || '').slice(0, 8)} · ${data.status || data.action}`
    else if (type === 'automation') text = `automation fired · ${data.name || data.action}`
    else if (type === 'notification') text = `surfaced · ${data.title}`
    else if (type === 'browser') text = `browser · ${data.action || ''} ${data.url || data.command || ''}`
    counter.current += 1
    setFeed(prev => [{ id: counter.current, ts: new Date().toISOString(), channel: type, text }, ...prev].slice(0, 60))
    if (type === 'delegation') load()
  }, [load])
  useSSE(onEvent)

  const active = delegations.filter(d => ACTIVE.includes(d.status))

  return (
    <>
      <div className="glass flex items-center justify-between p-6 gap-4">
        <div>
          <span className="text-[10px] uppercase tracking-widest text-accent-teal font-semibold">Live workspace</span>
          <h2 className="font-display text-lg font-bold mt-1">What the assistant is doing</h2>
        </div>
        <div className="flex gap-2">
          <span className="chip">{active.length} active</span>
          <span className={`pill ${state?.paused ? 'pill-failed' : 'pill-done'}`}>
            {state?.paused ? 'autonomy paused' : 'autonomy active'}
          </span>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-4 max-md:grid-cols-1">
        {/* Live activity */}
        <div className="card">
          <div className="card-head"><h3 className="card-title">Live activity</h3><span className="chip">SSE</span></div>
          <div className="flex flex-col gap-1.5 max-h-[420px] scroll-area font-mono text-[11.5px]">
            {feed.length === 0 ? (
              <p className="text-text-tertiary italic text-sm">Idle. Run a delegation or command to see the agent work here in real time.</p>
            ) : feed.map(f => (
              <div key={f.id} className="flex gap-2 py-0.5 border-b border-glass-stroke/40 last:border-0">
                <span className="text-text-tertiary flex-none">{timeShort(f.ts)}</span>
                <span className="text-accent-teal flex-none">{f.channel}</span>
                <span className="text-text-secondary truncate">{f.text}</span>
              </div>
            ))}
          </div>
        </div>

        {/* Active delegations */}
        <div className="card">
          <div className="card-head"><h3 className="card-title">Running now</h3><span className="badge badge-teal">{active.length}</span></div>
          {active.length === 0 ? (
            <p className="text-text-tertiary italic text-sm">No active delegations.</p>
          ) : (
            <div className="flex flex-col gap-2">
              {active.map(d => (
                <div key={d.id} className="item">
                  <div className="item-top">
                    <span className="item-title truncate">{d.goal}</span>
                    <span className={`pill ${pill(d.status)} flex-none`}>{statusLabel(d.status)}</span>
                  </div>
                  <div className="item-sub">{d.type} · started {timeShort(d.created_at)}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Trust posture */}
      <div className="card">
        <div className="card-head"><h3 className="card-title">Permissions &amp; trust</h3></div>
        <div className="grid grid-cols-3 gap-3 max-md:grid-cols-1 text-[13px]">
          <div className="item-body">Reads (browse, search, files) run <b className="text-accent-teal">automatically</b>.</div>
          <div className="item-body">Side-effects (publish, apply, message, shell) <b className="text-accent-amber">pause for your approval</b> in the Inbox.</div>
          <div className="item-body">Destructive shell commands are <b className="text-accent-coral">always blocked</b>. Every action is in the audit log.</div>
        </div>
      </div>
    </>
  )
}
