'use client'

import { useEffect, useState, useCallback } from 'react'
import { Toaster } from 'sonner'
import { AppShell } from '@/components/layout/app-shell'
import { Background } from '@/components/layout/background'
import { useSSE } from '@/hooks/use-sse'
import { getState, getTasks, getIdeas } from '@/lib/api'
import type { AppState, TaskData } from '@/lib/types'

export default function Home() {
  const [currentView, setCurrentView] = useState('jarvis')
  const [state, setState] = useState<AppState | null>(null)
  const [taskData, setTaskData] = useState<TaskData | null>(null)
  const [planData, setPlanData] = useState<any>({ days: [] })
  const [ideasData, setIdeasData] = useState<any[]>([])
  const [toneSamples, setToneSamples] = useState<string[]>([])
  const [loading, setLoading] = useState(true)

  const refreshState = useCallback(async () => {
    try {
      const [s, t, i] = await Promise.all([
        getState(),
        getTasks().catch(() => null),
        getIdeas().catch(() => ({ ideas: [] })),
      ])
      setState(s)
      if (t) setTaskData(t)
      setIdeasData(i.ideas || [])
    } catch (e) {
      console.error('refresh failed:', e)
    }
  }, [])

  const handleSSEEvent = useCallback((type: string, data: any) => {
    switch (type) {
      case 'hello':
        refreshState()
        break
      case 'run':
        setState(prev => prev ? { ...prev, runs: { ...prev.runs, [data.id]: data } } : prev)
        break
      case 'draft':
        setState(prev => prev ? { ...prev, drafts: { ...prev.drafts, [data.id]: data } } : prev)
        break
      case 'hitl':
        setState(prev => prev ? { ...prev, hitl: { ...prev.hitl, [data.request_id]: data } } : prev)
        break
      case 'task':
        getTasks().then(setTaskData).catch(() => {})
        break
      case 'tone':
        setState(prev => prev ? { ...prev, tone_samples: data.count } : prev)
        break
      case 'plan':
        setPlanData(data)
        break
    }
  }, [refreshState])

  useSSE(handleSSEEvent)

  useEffect(() => {
    async function boot() {
      try {
        await refreshState()
      } catch (e) {
        console.error('boot error:', e)
      }
      setLoading(false)
    }
    boot()
  }, [refreshState])

  return (
    <>
      <Background hidden={currentView === 'jarvis'} />
      <AppShell
        currentView={currentView}
        onViewChange={setCurrentView}
        state={state}
        taskData={taskData}
        planData={planData}
        ideasData={ideasData}
        toneSamples={toneSamples}
        setToneSamples={setToneSamples}
        refreshState={refreshState}
        onTaskDataChange={setTaskData}
        onPlanDataChange={setPlanData}
        onIdeasDataChange={setIdeasData}
        loading={loading}
      />
      <Toaster
        position="bottom-right"
        toastOptions={{
          style: {
            background: 'rgba(17, 22, 39, 0.85)',
            backdropFilter: 'blur(24px)',
            border: '1px solid rgba(150, 170, 210, 0.22)',
            borderRadius: '18px',
            color: '#F0F4FF',
            fontSize: '13px',
          },
        }}
      />
    </>
  )
}
