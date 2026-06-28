'use client'

import { useCallback, useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { Sidebar } from './sidebar'
import { AIChat } from '@/components/chat/ai-chat'
import { JarvisView } from '@/components/jarvis/jarvis-view'
import { Overview } from '@/components/dashboard/overview'
import { PlanView } from '@/components/plan/plan-view'
import { TaskView } from '@/components/tasks/task-view'
import { CalendarView } from '@/components/calendar/calendar-view'
import { MemoryView } from '@/components/memory/memory-view'
import { InboxView } from '@/components/inbox/inbox-view'
import { DelegationsView } from '@/components/delegations/delegations-view'
import { BrowserView } from '@/components/browser/browser-view'
import { AutomationsView } from '@/components/automations/automations-view'
import { ConsoleView } from '@/components/console/console-view'
import { SystemView } from '@/components/system/system-view'
import { IntegrationsView } from '@/components/integrations/integrations-view'
import { WorkspaceView } from '@/components/workspace/workspace-view'
import { HomeView } from '@/components/home/home-view'
import { JobView } from '@/components/jobs/job-view'
import { SocialView } from '@/components/social/social-view'
import { SmartInputView } from '@/components/smart-input/smart-input-view'
import { ToneView } from '@/components/tone/tone-view'
import { IdeasView } from '@/components/ideas/ideas-view'
import { HITLView } from '@/components/hitl/hitl-view'
import { TodayView } from '@/components/tasks/today-view'
import { CommandPalette } from '@/components/command/command-palette'
import { getTasks, getPlan, regeneratePlan, pauseSystem, resumeSystem, getState } from '@/lib/api'
import { toast } from 'sonner'
import type { AppState, TaskData } from '@/lib/types'

const VIEW_META: Record<string, [string, string]> = {
  jarvis: ['Jarvis', 'Your AI Chief of Staff — natural conversations, autonomous execution.'],
  chat: ['AI Assistant', 'Your AI Chief of Staff — ask anything, manage everything.'],
  dashboard: ['Executive Dashboard', 'What matters, what needs you, and what I handled.'],
  plan: ['Smart Plan', 'Day, week, month, and horizon — continuously scheduled.'],
  tasks: ['Tasks', 'Deadlines, priorities, and progress. Drag, drop, command.'],
  memory: ['Memory Center', 'Everything I know about you. Manage, organize, control.'],
  inbox: ['Inbox', 'Decisions I need from you.'],
  delegations: ['Delegations', 'Work you handed off.'],
  calendar: ['Calendar', 'Your schedule at a glance.'],
  browser: ['Browser', 'Drive your browser with natural language.'],
  automations: ['Automations', 'Saved trigger-action recipes.'],
  system: ['System', 'Audit trail, backup, and controls.'],
  home: ['Home', 'Quick start and overview.'],
  workspace: ['Workspace', 'Agent workspace and permissions.'],
  today: ["Today's Focus", 'What you need to ship today.'],
  jobs: ['Job Applier', 'Autonomous job application runs.'],
  socials: ['Social Posts', 'Ghostwrite and publish content.'],
  smartinput: ['Smart Input', 'Extract tasks and dates from text.'],
  tone: ['My Tone', 'Writing samples for your AI voice.'],
  ideas: ['Ideas', 'Parking lot for things to build.'],
  hitl: ['Human Requests', 'Resolve agent blocks.'],
  logs: ['Live Console', 'Real-time server log stream.'],
}

interface AppShellProps {
  currentView: string
  onViewChange: (view: string) => void
  state: AppState | null
  taskData: TaskData | null
  planData: any
  ideasData: any[]
  toneSamples: string[]
  setToneSamples: (s: string[]) => void
  refreshState: () => Promise<void>
  onTaskDataChange: (d: TaskData | null) => void
  onPlanDataChange: (d: any) => void
  onIdeasDataChange: (d: any[]) => void
  loading: boolean
}

export function AppShell({
  currentView, onViewChange, state, taskData, planData,
  ideasData, toneSamples, setToneSamples,
  refreshState, onTaskDataChange, onPlanDataChange, onIdeasDataChange, loading,
}: AppShellProps) {
  const [connected, setConnected] = useState(false)
  const [logs, setLogs] = useState<any[]>([])
  const [paletteOpen, setPaletteOpen] = useState(false)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null
      const typing = el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.isContentEditable)
      if ((e.key === '/' && !typing) || ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k')) {
        e.preventDefault()
        setPaletteOpen(true)
      }
      if ((e.metaKey || e.ctrlKey) && e.key >= '1' && e.key <= '5') {
        e.preventDefault()
        const views = ['jarvis', 'chat', 'dashboard', 'plan', 'tasks']
        onViewChange(views[parseInt(e.key) - 1])
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onViewChange])

  const togglePause = useCallback(async () => {
    try {
      if (state?.paused) { await resumeSystem(); toast.success('Autonomy resumed') }
      else { await pauseSystem(); toast('Paused — all autonomous activity stopped') }
      await refreshState()
    } catch (e: any) { toast.error(e?.message || 'failed') }
  }, [state?.paused, refreshState])

  useEffect(() => {
    let mounted = true
    const es = new EventSource('/api/events')
    es.onopen = () => { if (mounted) setConnected(true) }
    es.onerror = () => { if (mounted) setConnected(false) }
    es.onmessage = (ev) => {
      if (!mounted) return
      try {
        const msg = JSON.parse(ev.data)
        if (msg.type === 'log') {
          setLogs(prev => [...prev.slice(-200), msg.data])
        }
      } catch {}
    }
    return () => { mounted = false; es.close() }
  }, [])

  const handleTaskRefresh = useCallback(async () => {
    try {
      const t = await getTasks()
      onTaskDataChange(t)
    } catch {}
  }, [onTaskDataChange])

  const pendingCount = state
    ? Object.values(state.hitl).filter(h => h.status === 'pending').length
    : 0

  const title = VIEW_META[currentView]?.[0] || currentView
  const subtitle = VIEW_META[currentView]?.[1] || ''

  const renderView = () => {
    switch (currentView) {
      case 'jarvis':
        return (
          <div className="flex-1 flex flex-col h-full" style={{ maxHeight: 'calc(100vh - 36px)' }}>
            <JarvisView />
          </div>
        )
      case 'chat':
        return (
          <div className="flex-1 flex flex-col h-full" style={{ maxHeight: 'calc(100vh - 36px)' }}>
            <AIChat onNavigate={onViewChange} />
          </div>
        )
      case 'dashboard':
        return <Overview state={state} taskData={taskData} onRefresh={refreshState} />
      case 'plan':
        return <PlanView />
      case 'tasks':
        return (
          <TaskView
            taskData={taskData}
            planData={planData}
            onRefresh={handleTaskRefresh}
            onPlanRefresh={async () => {
              const p = await regeneratePlan().catch(() => getPlan())
              onPlanDataChange(p)
            }}
            onPlanChange={onPlanDataChange}
          />
        )
      case 'memory':
        return <MemoryView />
      case 'inbox':
        return <InboxView />
      case 'delegations':
        return <DelegationsView />
      case 'calendar':
        return <CalendarView taskData={taskData} />
      case 'browser':
        return <BrowserView />
      case 'automations':
        return <AutomationsView />
      case 'integrations':
        return <IntegrationsView />
      case 'system':
        return <SystemView />
      case 'home':
        return <HomeView onNavigate={onViewChange} />
      case 'workspace':
        return <WorkspaceView state={state} />
      case 'today':
        return <TodayView taskData={taskData} onRefresh={handleTaskRefresh} />
      case 'jobs':
        return <JobView state={state} onRefresh={refreshState} />
      case 'socials':
        return <SocialView state={state} onRefresh={refreshState} />
      case 'smartinput':
        return <SmartInputView onTaskRefresh={handleTaskRefresh} />
      case 'tone':
        return <ToneView samples={toneSamples} onSamplesChange={setToneSamples} />
      case 'ideas':
        return <IdeasView ideas={ideasData} onChange={onIdeasDataChange} />
      case 'hitl':
        return <HITLView state={state} onRefresh={refreshState} />
      case 'logs':
        return <ConsoleView logs={logs} />
      default:
        return <AIChat onNavigate={onViewChange} />
    }
  }

  return (
    <div className="relative z-10 grid h-screen gap-0" style={{ gridTemplateColumns: 'auto 1fr' }}>
      <div className="flex flex-col px-2 py-2">
        <Sidebar
          currentView={currentView}
          onViewChange={onViewChange}
          pendingCount={pendingCount}
          llmProvider={state?.llm_provider}
          connected={connected}
          paused={state?.paused}
          onTogglePause={togglePause}
        />
      </div>

      <main className="flex flex-col overflow-hidden pr-3 py-3">
        {currentView !== 'chat' && currentView !== 'jarvis' && (
          <header className="flex items-start justify-between mb-4 flex-none px-1">
            <div>
              <h1 className="font-display text-[24px] font-bold tracking-tight m-0">{title}</h1>
              <p className="text-text-tertiary text-[12px] mt-0.5 m-0">{subtitle}</p>
            </div>
          </header>
        )}

        <div className="flex-1 overflow-y-auto scroll-area px-1">
          <AnimatePresence mode="wait">
            <motion.div
              key={currentView}
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              transition={{ duration: 0.25, ease: [0.22, 1, 0.36, 1] }}
              className={currentView === 'chat' ? 'h-full flex flex-col' : 'flex flex-col gap-[14px]'}
            >
              {loading && currentView !== 'chat' ? (
                <div className="flex flex-col gap-4">
                  {[1, 2, 3].map(i => (
                    <div key={i} className="glass p-5">
                      <div className="skeleton h-4 w-1/3 mb-4 rounded" />
                      <div className="skeleton h-16 w-full rounded-lg" />
                    </div>
                  ))}
                </div>
              ) : (
                renderView()
              )}
            </motion.div>
          </AnimatePresence>
        </div>
      </main>

      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} />
      <button
        onClick={() => setPaletteOpen(true)}
        className="fixed bottom-5 right-5 z-40 glass px-3.5 py-2 text-[12px] text-text-secondary hover:text-white flex items-center gap-2 shadow-lg"
        title="Open command palette (press /)"
      >
        <span className="text-accent-teal font-bold">⌘</span> Command
        <kbd className="text-text-tertiary text-[10px] border border-glass-stroke rounded px-1">/</kbd>
      </button>
    </div>
  )
}
