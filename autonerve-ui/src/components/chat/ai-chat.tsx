'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { toast } from 'sonner'
import ReactMarkdown from 'react-markdown'
import { useRefreshSignal } from '@/hooks/use-refresh'
import { getMemoryV2Context } from '@/lib/api'
import type { CoreTask, CalendarEvent } from '@/lib/types'

interface ChatMessage {
  id: string
  role: 'user' | 'assistant' | 'system'
  content: string
  created_at: string
}

interface ChatResponse {
  message: string
  conversation_id?: string
  intent?: string
  route?: string
  data?: any
}

interface AIChatProps {
  onNavigate?: (view: string, data?: any) => void
  tasks?: CoreTask[]
  events?: CalendarEvent[]
}

const SUGGESTIONS = [
  "What's on my plate today?",
  "Remember that I prefer morning deep work",
  "Research the latest AI agent frameworks",
  "Plan my week ahead",
  "What do you know about me?",
  "Add a task: review Q2 roadmap",
]

export function AIChat({ onNavigate, tasks, events }: AIChatProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const [convId, setConvId] = useState<string | null>(null)
  const [streamText, setStreamText] = useState('')
  const [isRecording, setIsRecording] = useState(false)
  const wsRef = useRef<WebSocket | null>(null)
  const audioContextRef = useRef<any>(null)
  const mediaStreamRef = useRef<any>(null)
  
  const bottomRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, streamText])

  const sendMessage = useCallback(async (text: string) => {
    const t = text.trim()
    if (!t || loading) return

    const userMsg: ChatMessage = {
      id: Date.now().toString(),
      role: 'user',
      content: t,
      created_at: new Date().toISOString(),
    }
    setMessages(prev => [...prev, userMsg])
    setInput('')
    setLoading(true)
    setStreamText('')

    try {
      const res = await fetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          text: t,
          conversation_id: convId,
        }),
      })
      const data: ChatResponse = await res.json()
      setConvId(data.conversation_id || null)

      if (data.intent === 'memory_recall' || data.intent === 'plan_query') {
        setStreamText(data.message)
        setTimeout(() => {
          const assistantMsg: ChatMessage = {
            id: (Date.now() + 1).toString(),
            role: 'assistant',
            content: data.message,
            created_at: new Date().toISOString(),
          }
          setMessages(prev => [...prev, assistantMsg])
          setStreamText('')
        }, 300)
      } else {
        let displayed = ''
        const words = data.message.split(' ')
        for (let i = 0; i < words.length; i++) {
          displayed += (i > 0 ? ' ' : '') + words[i]
          setStreamText(displayed)
          await new Promise(r => setTimeout(r, 15))
        }
        await new Promise(r => setTimeout(r, 100))
        const assistantMsg: ChatMessage = {
          id: (Date.now() + 1).toString(),
          role: 'assistant',
          content: data.message,
          created_at: new Date().toISOString(),
        }
        setMessages(prev => [...prev, assistantMsg])
        setStreamText('')
      }
    } catch (e: any) {
      toast.error(e?.message || 'Failed to send message')
      setStreamText('')
    } finally {
      setLoading(false)
    }
  }, [convId, loading])

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      sendMessage(input)
    }
  }

  const toggleRecording = async () => {
    if (isRecording) {
      setIsRecording(false)
      wsRef.current?.send(JSON.stringify({ action: 'stop' }))
      mediaStreamRef.current?.getTracks().forEach((t: any) => t.stop())
      if (audioContextRef.current?.state !== 'closed') {
        audioContextRef.current?.close().catch(() => {})
      }
      return
    }

    try {
      const baseInput = input // Capture current input
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      mediaStreamRef.current = stream
      
      const audioCtx = new (window.AudioContext || (window as any).webkitAudioContext)({ sampleRate: 16000 })
      audioContextRef.current = audioCtx
      
      const source = audioCtx.createMediaStreamSource(stream)
      const processor = audioCtx.createScriptProcessor(4096, 1, 1)
      
      // Bypass Next.js proxy for WebSockets since it often drops the Upgrade header in dev mode
      const wsHost = window.location.hostname === 'localhost' ? 'localhost:8000' : `${window.location.hostname}:8000`
      wsRef.current = new WebSocket(`ws://${wsHost}/api/voice/stream`)
      
      wsRef.current.onerror = () => {
        toast.error('Failed to connect to the voice server. Please make sure the backend is fully restarted.')
        setIsRecording(false)
        mediaStreamRef.current?.getTracks().forEach((t: any) => t.stop())
        if (audioContextRef.current?.state !== 'closed') {
          audioContextRef.current?.close().catch(() => {})
        }
      }

      wsRef.current.onmessage = (event) => {
        const data = JSON.parse(event.data)
        if (data.error) {
          toast.error(data.error)
          setIsRecording(false)
          mediaStreamRef.current?.getTracks().forEach((t: any) => t.stop())
          if (audioContextRef.current?.state !== 'closed') {
            audioContextRef.current?.close().catch(() => {})
          }
          return
        }
        if (data.text !== undefined) {
          setInput(baseInput + (baseInput ? ' ' : '') + data.text)
          if (data.final) {
             setIsRecording(false)
             mediaStreamRef.current?.getTracks().forEach((t: any) => t.stop())
             if (audioContextRef.current?.state !== 'closed') {
               audioContextRef.current?.close().catch(() => {})
             }
          }
        }
      }

      processor.onaudioprocess = (e) => {
        if (!isRecording && wsRef.current?.readyState !== WebSocket.OPEN) return
        const inputData = e.inputBuffer.getChannelData(0)
        if (wsRef.current?.readyState === WebSocket.OPEN) {
           wsRef.current.send(inputData.buffer)
        }
      }

      source.connect(processor)
      processor.connect(audioCtx.destination)
      setIsRecording(true)
      
    } catch (err) {
      console.error(err)
      toast.error('Microphone access denied or error occurred')
    }
  }

  return (
    <div className="flex flex-col h-full" style={{ maxHeight: 'calc(100vh - 120px)' }}>
      <div className="flex-1 overflow-y-auto scroll-area px-1">
        {messages.length === 0 && !streamText ? (
          <div className="flex flex-col items-center justify-center h-full gap-4 py-12">
            <div className="relative w-16 h-16">
              <div className="absolute inset-1 rounded-full bg-brand-gradient opacity-70 animate-pulse-soft" />
              <div className="absolute inset-0 rounded-full border border-transparent border-t-accent-teal border-r-accent-violet animate-spin-slow" />
            </div>
            <h2 className="font-display text-xl font-bold">How can I help you?</h2>
            <p className="text-text-tertiary text-sm text-center max-w-md">
              I am your AI Chief of Staff. Ask me to manage tasks, remember information,
              plan your day, research topics, or execute workflows.
            </p>
            <div className="flex flex-wrap gap-2 justify-center max-w-lg mt-2">
              {SUGGESTIONS.map((s) => (
                <button
                  key={s}
                  onClick={() => sendMessage(s)}
                  className="text-[12px] px-3 py-1.5 rounded-full border border-glass-stroke bg-white/[0.03] text-text-secondary hover:text-white hover:border-glass-stroke-strong transition-colors"
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="flex flex-col gap-4 py-4">
            <AnimatePresence>
              {messages.map((msg) => (
                <motion.div
                  key={msg.id}
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}
                >
                  {msg.role === 'assistant' && (
                    <div className="flex-none w-8 h-8 rounded-full bg-brand-gradient mr-3 flex items-center justify-center text-[11px] font-bold text-white mt-1">
                      AI
                    </div>
                  )}
                  <div
                    className={`max-w-[75%] rounded-2xl px-4 py-3 text-sm leading-relaxed ${
                      msg.role === 'user'
                        ? 'bg-brand-gradient text-white'
                        : 'glass border-glass-stroke text-text-primary'
                    }`}
                  >
                    <div className="prose prose-sm dark:prose-invert max-w-none break-words">
                      <ReactMarkdown>{msg.content}</ReactMarkdown>
                    </div>
                  </div>
                  {msg.role === 'user' && (
                    <div className="flex-none w-8 h-8 rounded-full bg-white/[0.08] ml-3 flex items-center justify-center text-[11px] font-bold text-text-secondary mt-1">
                      U
                    </div>
                  )}
                </motion.div>
              ))}
            </AnimatePresence>
            {streamText && (
              <div className="flex justify-start">
                <div className="flex-none w-8 h-8 rounded-full bg-brand-gradient mr-3 flex items-center justify-center text-[11px] font-bold text-white mt-1">
                  AI
                </div>
                <div className="max-w-[75%] rounded-2xl px-4 py-3 text-sm leading-relaxed glass border-glass-stroke text-text-primary">
                  {streamText}
                  <span className="inline-block w-1.5 h-4 bg-accent-teal ml-0.5 animate-pulse" />
                </div>
              </div>
            )}
            {loading && !streamText && (
              <div className="flex justify-start">
                <div className="flex-none w-8 h-8 rounded-full bg-brand-gradient mr-3 flex items-center justify-center text-[11px] font-bold text-white mt-1">
                  AI
                </div>
                <div className="glass rounded-2xl px-4 py-3">
                  <span className="inline-flex gap-1">
                    <span className="w-2 h-2 rounded-full bg-text-tertiary animate-bounce" style={{ animationDelay: '0ms' }} />
                    <span className="w-2 h-2 rounded-full bg-text-tertiary animate-bounce" style={{ animationDelay: '150ms' }} />
                    <span className="w-2 h-2 rounded-full bg-text-tertiary animate-bounce" style={{ animationDelay: '300ms' }} />
                  </span>
                </div>
              </div>
            )}
            <div ref={bottomRef} />
          </div>
        )}
      </div>

      <div className="flex-none pt-3 border-t border-glass-stroke mt-2">
        <div className="flex items-end gap-2">
          <textarea
            ref={inputRef}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Message your AI Chief of Staff..."
            rows={1}
            className="flex-1 bg-black/40 border border-glass-stroke rounded-xl px-4 py-3 text-sm text-text-primary placeholder-text-tertiary resize-none focus:outline-none focus:border-brand-400/50 focus:ring-4 focus:ring-brand-400/10 transition-all"
            style={{ minHeight: '44px', maxHeight: '120px' }}
          />
          <button
            onClick={toggleRecording}
            className={`flex-none w-[44px] h-[44px] flex items-center justify-center rounded-xl transition-all ${
              isRecording ? 'bg-red-500/20 text-red-500 border border-red-500/50 animate-pulse' : 'bg-black/40 border border-glass-stroke text-text-secondary hover:text-white'
            }`}
          >
            <svg viewBox="0 0 24 24" className="w-5 h-5 fill-current">
              <path d="M12 14c1.66 0 2.99-1.34 2.99-3L15 5c0-1.66-1.34-3-3-3S9 3.34 9 5v6c0 1.66 1.34 3 3 3zm5.3-3c0 3-2.54 5.1-5.3 5.1S6.7 14 6.7 11H5c0 3.41 2.72 6.23 6 6.72V21h2v-3.28c3.28-.48 6-3.3 6-6.72h-1.7z"/>
            </svg>
          </button>
          <button
            onClick={() => sendMessage(input)}
            disabled={loading || !input.trim()}
            className="btn-primary !px-4 !py-3 h-[44px]"
          >
            <svg viewBox="0 0 24 24" className="w-5 h-5 fill-current">
              <path d="M2.01 21L23 12 2.01 3 2 10l15 2-15 2z" />
            </svg>
          </button>
        </div>
        <p className="text-[10px] text-text-tertiary/60 text-center mt-1.5">
          Autonerve AI — Your Chief of Staff. Press Enter to send, Shift+Enter for new line.
        </p>
      </div>
    </div>
  )
}
