'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { toast } from 'sonner'
import {
  Terminal, Globe, Search, FileText,
  Mic, Loader2, AlertCircle, Power, Trash2,
  Shield, Wifi, Cpu, SendHorizonal,
} from 'lucide-react'
import { JarvisCore3D } from './jarvis-core-3d'
import { ActivityTimeline, type Activity } from './activity-timeline'
import { jarvisChat, getJarvisState } from '@/lib/api'
import { getTimestamp, type ConvState } from '@/lib/conversation'
import { geminiVoice } from '@/lib/gemini-voice'

interface ToolStep {
  tool: string
  thought: string
  ok: boolean
}

interface Execution {
  id: string
  command: string
  timestamp: string
  status: 'pending' | 'planning' | 'researching' | 'executing' | 'awaiting_approval' | 'completed' | 'failed'
  plan?: string[]
  tools: ToolStep[]
  result?: string
  error?: string
  responseText?: string
}

interface SystemMetrics {
  cpu: string
  ram: string
  temp: string
  uptime: string
}

const glassPanel = 'bg-black/40 backdrop-blur-xl border border-emerald-500/10 rounded-2xl shadow-[0_0_30px_rgba(0,0,0,0.5)]'

const QUICK_ACTIONS = [
  { icon: Search, label: 'Research', action: 'Research the latest trends in AI agents' },
  { icon: Globe, label: 'Browse', action: 'Open browser and navigate to my GitHub' },
  { icon: Terminal, label: 'Terminal', action: 'Run npm update for all packages' },
  { icon: FileText, label: 'Compose', action: 'Compose a professional email about project status' },
]

const STATUS_LABELS: Record<string, string> = {
  idle: 'STANDING BY',
  greeting: 'GREETING',
  listening: 'LISTENING...',
  planning: 'PLANNING',
  thinking: 'ANALYZING',
  executing: 'EXECUTING',
  speaking: 'SPEAKING',
  completed: 'DONE',
}

let activityIdCounter = 0
function nextId() { return `act-${Date.now()}-${++activityIdCounter}` }

function prepareSpeechText(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, ' I have included the code in the conversation. ')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/[*#>|_~-]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 2400)
}

export function JarvisView() {
  const [coreState, setCoreState] = useState<ConvState>('idle')
  const [executions, setExecutions] = useState<Execution[]>([])
  const [activities, setActivities] = useState<Activity[]>([])
  const [input, setInput] = useState('')
  const [isExecuting, setIsExecuting] = useState(false)
  const [convId, setConvId] = useState<string | null>(null)
  const [backendOnline, setBackendOnline] = useState<boolean | null>(null)
  const [systemMetrics, setSystemMetrics] = useState<SystemMetrics>({ cpu: '--', ram: '--', temp: '--', uptime: '--' })
  const feedRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const abortRef = useRef<AbortController | null>(null)
  const activeAudioRef = useRef<HTMLAudioElement | null>(null)
  const activeUtteranceRef = useRef<SpeechSynthesisUtterance | null>(null)
  const speechAbortRef = useRef<AbortController | null>(null)
  const currentExecIdRef = useRef<string | null>(null)
  const conversationBusyRef = useRef(false)
  const thinkingTimerRef = useRef<any>(null)
  const convLoopRef = useRef(false)
  const voiceResponseRef = useRef('')

  useEffect(() => { inputRef.current?.focus() }, [])

  useEffect(() => {
    if (feedRef.current) feedRef.current.scrollTop = feedRef.current.scrollHeight
  }, [executions])

  const checkHealthRef = useRef<(() => Promise<void>) | null>(null)
  useEffect(() => {
    let mounted = true
    let healthTimer: ReturnType<typeof setInterval> | null = null
    let checkRunning = false
    const check = async () => {
      if (checkRunning) return
      checkRunning = true
      const endpoints = ['/api/jarvis/state', '/health']
      for (const url of endpoints) {
        try {
          const ac = new AbortController()
          const t = setTimeout(() => ac.abort(), 8000)
          const res = await fetch(url, { signal: ac.signal, cache: 'no-store' })
          clearTimeout(t)
          if (res.ok) {
            if (mounted) setBackendOnline(true)
            checkRunning = false
            return
          }
        } catch { }
      }
      if (mounted) setBackendOnline(false)
      checkRunning = false
    }
    checkHealthRef.current = check
    check()
    healthTimer = setInterval(check, 10000)
    return () => { mounted = false; if (healthTimer) clearInterval(healthTimer) }
  }, [])

  useEffect(() => {
    geminiVoice.setCallbacks({
      onTranscript: (text) => {
        voiceResponseRef.current += text
      },
      onStatusChange: (status) => {
        if (status === 'connecting') setCoreState('listening')
        else if (status === 'connected') setCoreState('listening')
        else if (status === 'disconnected') setCoreState('idle')
        else if (status === 'speaking') setCoreState('speaking')
        else if (status === 'response-complete') {
          const text = voiceResponseRef.current
          if (text) {
            setExecutions(prev => [...prev, {
              id: `voice-${Date.now()}`,
              command: '🎤 Voice input',
              timestamp: 'just now',
              status: 'completed' as const,
              tools: [],
              responseText: text,
            }])
            voiceResponseRef.current = ''
          }
          setCoreState('listening')
        }
        else if (status === 'mic-error') {
          toast.error('Microphone access denied')
          setCoreState('idle')
        }
      },
    })
  }, [])

  useEffect(() => {
    getJarvisState().then(() => setBackendOnline(true)).catch(() => {})
    const fetchMetrics = async () => {
      try {
        const res = await fetch('/api/system/status')
        if (res.ok) {
          const data = await res.json()
          setSystemMetrics({
            cpu: data.cpu || '--',
            ram: data.ram || '--',
            temp: data.temp || '--',
            uptime: data.uptime || '--',
          })
        }
      } catch {}
    }
    fetchMetrics()
    const interval = setInterval(fetchMetrics, 15000)
    return () => clearInterval(interval)
  }, [])

  useEffect(() => {
    const es = new EventSource('/api/events')
    es.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data)
        if (msg.type === 'hello') {
          setActivities(prev => [{
            id: nextId(), title: 'Connected to Jarvis backend',
            meta: getTimestamp(), type: 'info',
          }, ...prev.slice(0, 29)])
          return
        }
        if (msg.type === 'run') {
          const run = msg.data
          if (run.tool) {
            setActivities(prev => [{
              id: nextId(),
              title: `Tool: ${run.tool}${run.ok !== undefined ? (run.ok ? ' ✓' : ' ✗') : ''}`,
              meta: getTimestamp(),
              type: run.ok !== false ? 'info' : 'warning',
            }, ...prev.slice(0, 29)])
          }
          return
        }
      } catch {}
    }
    return () => es.close()
  }, [])

  const addActivity = useCallback((title: string, type: Activity['type'] = 'default') => {
    setActivities(prev => [{ id: nextId(), title, meta: getTimestamp(), type }, ...prev].slice(0, 30))
  }, [])

  const audioCtxRef = useRef<AudioContext | null>(null)

  const playWavBytes = useCallback(async (wavBytes: Uint8Array, text: string, controller: AbortController): Promise<void> => {
    let ctx = audioCtxRef.current
    if (!ctx || ctx.state === 'closed') {
      ctx = new AudioContext()
      audioCtxRef.current = ctx
    }
    if (ctx.state === 'suspended') await ctx.resume()
    const buffer = await ctx.decodeAudioData(wavBytes.buffer as ArrayBuffer)
    const source = ctx.createBufferSource()
    source.buffer = buffer
    source.connect(ctx.destination)
    source.start(0)
    const timeout = window.setTimeout(() => {
      source.stop()
      throw new Error('Audio playback timed out')
    }, Math.max(30000, Math.min(180000, text.length * 140)))
    return new Promise<void>((resolve, reject) => {
      source.onended = () => { clearTimeout(timeout); resolve() }
      controller.signal.addEventListener('abort', () => {
        clearTimeout(timeout)
        try { source.stop() } catch {}
        resolve()
      }, { once: true })
    })
  }, [])

  const cancelSpeech = useCallback(() => {
    speechAbortRef.current?.abort()
    speechAbortRef.current = null
    if (activeAudioRef.current) {
      activeAudioRef.current.pause()
      activeAudioRef.current.src = ''
      activeAudioRef.current = null
    }
    if (activeUtteranceRef.current) {
      speechSynthesis.cancel()
      activeUtteranceRef.current = null
    }
  }, [])

  const speak = useCallback(async (rawText: string): Promise<void> => {
    const text = prepareSpeechText(rawText)
    if (!text) return
    cancelSpeech()
    const speechController = new AbortController()
    speechAbortRef.current = speechController
    try {
      const res = await fetch('/api/jarvis/voice/speak', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text }),
        signal: speechController.signal,
      })
      if (!res.ok) throw new Error(`TTS API failed (${res.status})`)
      const data = await res.json()
      const binary = atob(data.audio)
      const bytes = new Uint8Array(binary.length)
      for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i)
      await playWavBytes(bytes, text, speechController)
      return
    } catch (e) {
      if (speechController.signal.aborted) return
    }
    try {
      const utterance = new SpeechSynthesisUtterance(text)
      const voices = speechSynthesis.getVoices()
      utterance.voice = voices.find(v =>
        /ravi|david|daniel|male/i.test(v.name) && /^en/i.test(v.lang)
      ) || voices.find(v => /^en-IN$/i.test(v.lang)) || null
      utterance.lang = utterance.voice?.lang || 'en-IN'
      utterance.rate = 1.02
      utterance.pitch = 0.88
      activeUtteranceRef.current = utterance
      await new Promise<void>((resolve, reject) => {
        const timeout = window.setTimeout(() => {
          speechSynthesis.cancel()
          reject(new Error('Browser speech timed out'))
        }, Math.max(30000, Math.min(180000, text.length * 140)))
        utterance.onend = () => { clearTimeout(timeout); resolve() }
        utterance.onerror = (event) => {
          clearTimeout(timeout)
          if (event.error === 'canceled' || event.error === 'interrupted') resolve()
          else reject(new Error(event.error))
        }
        speechSynthesis.speak(utterance)
      })
    } catch {}
  }, [cancelSpeech])

  useEffect(() => () => cancelSpeech(), [cancelSpeech])

  const processTranscript = useCallback(async (text: string, _fromVoice = false) => {
    if (!text.trim() || conversationBusyRef.current) return
    conversationBusyRef.current = true

    const shouldVoiceReply = _fromVoice || convLoopRef.current
    setInput('')
    setCoreState('thinking')

    const id = `exec-${Date.now()}`
    currentExecIdRef.current = id
    setExecutions(prev => [...prev, {
      id, command: text.trim(), timestamp: 'just now', status: 'pending', tools: [],
    }])
    setIsExecuting(true)

    const abortController = new AbortController()
    abortRef.current = abortController

    try {
      const response = await jarvisChat(text, convId || undefined, abortController.signal)
      if (!response.ok) {
        const errData = await response.json().catch(() => ({ detail: `HTTP ${response.status}` }))
        throw new Error(errData.detail || `Request failed (${response.status})`)
      }
      if (!response.body) throw new Error('Response body is null')

      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      let assembledText = ''
      let currentConvId = convId
      let toolsUsed: ToolStep[] = []

      setCoreState('executing')

      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() || ''
        for (const line of lines) {
          if (!line.startsWith('data: ')) continue
          const jsonStr = line.slice(6).trim()
          if (!jsonStr) continue
          try {
            const event = JSON.parse(jsonStr)
            switch (event.type) {
              case 'conv_id':
                currentConvId = event.data
                setConvId(event.data)
                break
              case 'status':
                if (event.data === 'thinking') setCoreState('thinking')
                else if (event.data === 'planning') setCoreState('planning')
                break
              case 'token':
                assembledText += event.data
                break
              case 'done': {
                const result = event.data
                toolsUsed = (result.tools_used || []).slice(-10)
                const finalStatus = result.status === 'failed' ? 'failed' as const : 'completed' as const
                const doneText = assembledText || result.response || 'Task completed.'
                setExecutions(prev => prev.map(e =>
                  e.id === id ? { ...e, status: finalStatus, tools: toolsUsed, responseText: doneText, result: doneText } : e
                ))
                if (finalStatus === 'failed') {
                  toast.error('Command failed')
                  addActivity('Command failed to execute', 'warning')
                  setCoreState('idle')
                } else {
                  addActivity('Command completed successfully', 'success')
                  if (shouldVoiceReply) {
                    setCoreState('speaking')
                    await speak(doneText)
                    setCoreState('listening')
                  } else {
                    setCoreState('completed')
                  }
                }
                break
              }
              case 'error':
                setExecutions(prev => prev.map(e =>
                  e.id === id ? { ...e, status: 'failed' as const, error: event.data } : e
                ))
                setCoreState('idle')
                toast.error(event.data || 'Execution error')
                addActivity(`Error: ${(event.data || '').slice(0, 60)}`, 'warning')
                break
            }
          } catch {}
        }
      }
    } catch (err: any) {
      if (err.name === 'AbortError') { convLoopRef.current = false; return }
      setExecutions(prev => prev.map(e =>
        e.id === id ? { ...e, status: 'failed' as const, error: err.message || 'Connection lost' } : e
      ))
      setCoreState('idle')
      toast.error(err.message || 'Failed to execute command')
      addActivity(`Connection error: ${(err.message || '').slice(0, 60)}`, 'warning')
    } finally {
      conversationBusyRef.current = false
      setIsExecuting(false)
      abortRef.current = null
      currentExecIdRef.current = null
    }
  }, [convId, speak, addActivity])

  const handleSubmit = useCallback((text: string) => {
    if (!text.trim()) return
    void processTranscript(text, false)
  }, [processTranscript])

  const handleStop = useCallback(() => {
    convLoopRef.current = false
    cancelSpeech()
    geminiVoice.disconnect()
    if (abortRef.current) { abortRef.current.abort(); abortRef.current = null }
    setCoreState('idle')
  }, [cancelSpeech])

  const handleClear = useCallback(() => {
    setExecutions([])
    setConvId(null)
    setInput('')
    setCoreState('idle')
    addActivity('Conversation cleared', 'info')
  }, [addActivity])

  const getCoreState = () => {
    if (coreState === 'listening') return 'listening'
    if (coreState === 'speaking') return 'speaking'
    if (coreState === 'thinking' || coreState === 'executing' || coreState === 'planning') return 'thinking'
    return 'idle'
  }

  const latestExec = executions[executions.length - 1]

  return (
    <div className="flex flex-col h-full bg-black text-emerald-100 overflow-hidden relative">
      {/* Status bar */}
      <div className="h-12 flex items-center justify-between px-5 bg-zinc-950/80 border-b border-emerald-500/10 backdrop-blur-md z-50 flex-none">
        <div className="flex items-center gap-3">
          <Shield size={14} className="text-emerald-500 animate-pulse" />
          <div className="flex flex-col leading-none">
            <span className="font-black tracking-[0.2em] text-xs text-emerald-100">AUTONERVE</span>
            <span className="text-[9px] font-mono text-emerald-500/60 tracking-widest">NEURAL INTERFACE</span>
          </div>
          <span className="w-px h-4 bg-emerald-500/20" />
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-1.5">
              <Wifi size={10} className={backendOnline === true ? 'text-emerald-500' : 'text-zinc-600'} />
              <span className="text-[9px] font-mono text-emerald-500/60 font-bold">{backendOnline === true ? 'LINKED' : backendOnline === null ? 'SCANNING' : 'OFFLINE'}</span>
            </div>
            <div className="flex items-center gap-1.5">
              <Cpu size={10} className="text-emerald-500/60" />
              <span className="text-[9px] font-mono text-emerald-500/60 font-bold">IRIS v3.5</span>
            </div>
          </div>
        </div>
        <div className="flex items-center gap-3">
          <div className="text-[9px] font-mono text-emerald-500/60 font-bold bg-zinc-900/80 px-2 py-1 rounded border border-emerald-500/10">
            {new Date().toLocaleTimeString()}
          </div>
        </div>
      </div>

      {/* Main area - 3 column layout */}
      <div className="flex-1 flex gap-3 overflow-hidden p-3 min-h-0">
        {/* Left column - Conversation + input */}
        <div className="hidden lg:flex lg:w-[280px] xl:w-[320px] flex-col gap-3 overflow-hidden flex-none">
            <div className={`${glassPanel} flex-1 p-3 flex flex-col overflow-hidden`}>
            <div className="flex items-center justify-between border-b border-emerald-500/10 pb-2 flex-none">
              <span className="text-[9px] font-bold tracking-widest text-emerald-500/80">CONVERSATION</span>
              <span className="text-[7px] font-mono text-emerald-500/30">{executions.length > 0 ? `${executions.length} TURNS` : 'READY'}</span>
            </div>
            <div className="grid grid-cols-4 gap-1 border-b border-emerald-500/5 pb-1.5 mb-1.5 pt-1.5 flex-none">
              {[
                { label: 'CPU', value: systemMetrics.cpu },
                { label: 'RAM', value: systemMetrics.ram },
                { label: 'TEMP', value: systemMetrics.temp },
                { label: 'UPTIME', value: systemMetrics.uptime },
              ].map(m => (
                <div key={m.label} className="flex flex-col items-center">
                  <span className="text-[7px] font-mono text-emerald-600/80">{m.label}</span>
                  <span className="text-[10px] font-mono font-bold text-emerald-400">{m.value}</span>
                </div>
              ))}
            </div>
            <div ref={feedRef} className="flex-1 overflow-y-auto space-y-4 pr-1 scrollbar-small mt-0">
              {executions.length === 0 ? (
                <div className="flex flex-col items-center justify-center h-full text-emerald-700/50 gap-2">
                  <span className="text-[9px] tracking-widest uppercase font-mono">No Conversation Yet</span>
                  <span className="text-[8px] text-emerald-800/50 font-mono">Type a message below to start</span>
                </div>
              ) : (
                executions.map((exec) => (
                  <div key={exec.id} className="space-y-2">
                    <div className="flex justify-end">
                      <div className="max-w-[85%] py-2 px-3 rounded-2xl bg-emerald-600/20 border border-emerald-500/20 text-[11px] leading-relaxed font-mono text-emerald-100">
                        {exec.command}
                      </div>
                    </div>
                    {exec.responseText && (
                      <div className="flex justify-start">
                        <div className="max-w-[85%] py-2 px-3 rounded-2xl bg-zinc-900/60 border border-emerald-500/10 text-[11px] leading-relaxed font-mono text-emerald-300/90">
                          {exec.responseText}
                          {exec.status === 'completed' ? null : exec.status === 'failed' && (
                            <span className="block mt-1 text-red-400 text-[9px]">{exec.error || 'Failed'}</span>
                          )}
                        </div>
                      </div>
                    )}
                    {exec.status === 'pending' || exec.status === 'executing' || exec.status === 'planning' ? (
                      <div className="flex justify-start">
                        <div className="py-2 px-3 rounded-2xl bg-zinc-900/40 border border-emerald-500/5 text-[11px] font-mono text-emerald-500/60">
                          <Loader2 size={11} className="animate-spin inline mr-1" />
                          Thinking...
                        </div>
                      </div>
                    ) : null}
                  </div>
                ))
              )}
            </div>
            <div className="flex-none pt-2 border-t border-emerald-500/10">
              <div className="flex items-center gap-2 bg-zinc-900/60 rounded-xl border border-emerald-500/10 px-3 py-2 focus-within:border-emerald-500/30 transition-all">
                <input
                  ref={inputRef}
                  type="text"
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); handleSubmit(input) } }}
                  placeholder={backendOnline === false ? 'Backend offline' : 'Message Jarvis...'}
                  className="flex-1 bg-transparent text-[11px] text-emerald-100 placeholder:text-emerald-700/50 outline-none font-mono"
                  disabled={isExecuting || backendOnline === false}
                />
                <button
                  onClick={() => handleSubmit(input)}
                  disabled={!input.trim() || isExecuting || backendOnline === false}
                  className="w-6 h-6 rounded-full flex items-center justify-center bg-emerald-500/20 text-emerald-500 hover:bg-emerald-500/30 disabled:opacity-30 disabled:cursor-not-allowed transition-all flex-none"
                >
                  {isExecuting ? <Loader2 size={10} className="animate-spin" /> : <SendHorizonal size={10} />}
                </button>
              </div>
            </div>
          </div>
        </div>

        {/* Center column - Core sphere + 3 buttons */}
        <div className="flex-1 flex flex-col items-center justify-center relative min-h-0">
          <div className="w-[50vh] h-[50vh] max-w-[500px] max-h-[500px] transition-all duration-1000">
            <JarvisCore3D state={getCoreState()} />
          </div>

          {/* Status indicator */}
          <div className={`inline-flex items-center gap-2 px-4 py-2 rounded-full border backdrop-blur-md transition-all duration-300 mt-2 ${
            coreState === 'idle' ? 'border-emerald-500/20 bg-black/40 text-emerald-500/60' :
            coreState === 'listening' ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-400 shadow-[0_0_15px_rgba(16,185,129,0.1)]' :
            coreState === 'speaking' ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-400' :
            'border-emerald-500/20 bg-black/40 text-emerald-500/60'
          }`}>
            <span className={`w-1.5 h-1.5 rounded-full ${
              coreState === 'idle' ? 'bg-emerald-600' :
              coreState === 'listening' ? 'bg-emerald-400 animate-pulse shadow-[0_0_6px_rgba(16,185,129,0.5)]' :
              coreState === 'speaking' ? 'bg-emerald-400' :
              coreState === 'thinking' || coreState === 'executing' ? 'bg-emerald-500 animate-pulse shadow-[0_0_6px_rgba(16,185,129,0.5)]' :
              'bg-zinc-600'
            }`} />
            <span className="text-[10px] font-bold tracking-[0.15em]">{STATUS_LABELS[coreState]}</span>
          </div>

          {/* 3 control buttons (like Stonic) */}
          <div className="mt-4">
            <div className={`${glassPanel} px-5 py-2.5 rounded-full flex items-center gap-5 border-emerald-500/20 shadow-[0_0_30px_rgba(0,0,0,0.5)]`}>
              {/* Mic - Voice toggle (Gemini Live API) */}
              <button
                onClick={async () => {
                  if (geminiVoice.isConnected) {
                    geminiVoice.disconnect()
                    setCoreState('idle')
                    return
                  }
                  const existingKey = typeof window !== 'undefined' ? localStorage.getItem('jarvis_gemini_api_key') : ''
                  if (!existingKey) {
                    const key = window.prompt('Enter your Gemini API key for voice conversation:')
                    if (!key) return
                    localStorage.setItem('jarvis_gemini_api_key', key)
                  }
                  try {
                    await geminiVoice.connect()
                    setCoreState('listening')
                    addActivity('Voice conversation started', 'success')
                    voiceResponseRef.current = ''
                  } catch (err: any) {
                    if (err.message === 'NO_API_KEY') toast.error('Gemini API key required')
                    else toast.error('Voice failed: ' + (err.message || ''))
                    setCoreState('idle')
                  }
                }}
                disabled={false}
                className="relative group p-2.5 rounded-full transition-all duration-300 hover:bg-emerald-500/10 disabled:opacity-30"
              >
                <div className={`p-3 rounded-full border-2 transition-all duration-500 ${
                  coreState === 'listening' || coreState === 'speaking'
                    ? 'bg-emerald-500 border-emerald-400 text-black shadow-[0_0_20px_rgba(16,185,129,0.5)]'
                    : 'bg-emerald-500/10 border-emerald-500/50 text-emerald-500'
                }`}>
                  <Mic size={18} className={coreState === 'listening' ? 'animate-pulse' : ''} />
                </div>
              </button>

              <span className="w-px h-6 bg-emerald-500/20" />

              {/* Stop - Cancel execution */}
              <button
                onClick={handleStop}
                disabled={coreState === 'idle'}
                className="p-2.5 rounded-full hover:bg-red-500/10 text-zinc-400 hover:text-red-500 transition-all disabled:opacity-30"
              >
                <div className={`p-2.5 rounded-full border ${
                  coreState !== 'idle' ? 'border-red-500/30 bg-red-500/10' : 'border-transparent'
                }`}>
                  <Power size={16} />
                </div>
              </button>

              <span className="w-px h-6 bg-emerald-500/20" />

              {/* Clear - Clear conversation */}
              <button
                onClick={handleClear}
                disabled={executions.length === 0}
                className="p-2.5 rounded-full hover:bg-zinc-800 text-zinc-400 hover:text-emerald-400 transition-all disabled:opacity-30"
              >
                <div className="p-2.5 rounded-full border border-transparent">
                  <Trash2 size={16} />
                </div>
              </button>
            </div>
          </div>
        </div>

        {/* Right column - Activity + Quick actions */}
        <div className="hidden lg:flex lg:w-[200px] xl:w-[240px] flex-col gap-3 overflow-hidden flex-none">
          <div className={`${glassPanel} flex-1 p-3 flex flex-col overflow-hidden`}>
            <div className="flex items-center justify-between border-b border-emerald-500/10 pb-2 flex-none">
              <span className="text-[9px] font-bold tracking-widest text-emerald-500/80">ACTIVITY</span>
              <span className="text-[7px] font-mono text-emerald-500/30">STREAM</span>
            </div>
            <div className="flex-1 overflow-y-auto mt-2">
              <ActivityTimeline activities={activities} />
            </div>
          </div>

          <div className={`${glassPanel} p-3 flex-none`}>
            <div className="text-[9px] font-bold tracking-widest text-emerald-500/80 mb-2 border-b border-emerald-500/10 pb-2">QUICK ACTIONS</div>
            <div className="grid grid-cols-2 gap-1.5">
              {QUICK_ACTIONS.slice(0, 4).map(({ icon: Icon, label, action }) => (
                <button
                  key={label}
                  onClick={() => handleSubmit(action)}
                  disabled={isExecuting || backendOnline === false}
                  className="flex items-center gap-1.5 px-2 py-1.5 rounded-lg text-[9px] font-mono text-emerald-500/60 hover:text-emerald-400 hover:bg-emerald-500/10 border border-emerald-500/10 transition-all disabled:opacity-30"
                >
                  <Icon size={10} />
                  {label}
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Backend offline overlay */}
      {backendOnline === false && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          className="absolute inset-0 z-20 flex items-center justify-center bg-black/80 backdrop-blur-sm"
        >
          <div className="flex flex-col items-center gap-3 text-center max-w-[320px]">
            <AlertCircle size={28} className="text-emerald-500" />
            <p className="text-sm font-medium text-emerald-100">Backend Not Connected</p>
            <p className="text-[11px] text-emerald-600 leading-relaxed">Start the AutoNav server to use Jarvis.</p>
            <code className="text-[10px] font-mono bg-black/60 px-3 py-2 rounded-lg border border-emerald-500/10 text-emerald-500">python main.py</code>
            <button onClick={() => checkHealthRef.current?.()} className="text-[10px] font-mono text-emerald-500 hover:text-emerald-400 underline underline-offset-2">Retry connection</button>
          </div>
        </motion.div>
      )}
    </div>
  )
}
