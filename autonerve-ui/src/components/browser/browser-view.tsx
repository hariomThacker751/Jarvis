'use client'

import { useState, useEffect } from 'react'
import { toast } from 'sonner'
import { getBrowserCapabilities, executeBrowserCommand, clearBrowserRecents } from '@/lib/api'
import type { BrowserCapabilities } from '@/lib/types'

const QUICKLINK_DISPLAY: Record<string, { label: string; icon: string }> = {
  youtube: { label: 'YouTube', icon: '▶' },
  gmail: { label: 'Gmail', icon: '✉' },
  github: { label: 'GitHub', icon: '❮❯' },
  chatgpt: { label: 'ChatGPT', icon: '✦' },
  claude: { label: 'Claude', icon: '✶' },
  linkedin: { label: 'LinkedIn', icon: 'in' },
  maps: { label: 'Maps', icon: '◉' },
  scholar: { label: 'Scholar', icon: '🎓' },
  arxiv: { label: 'arXiv', icon: '📄' },
  reddit: { label: 'Reddit', icon: '◍' },
  x: { label: 'X', icon: '𝕏' },
  wikipedia: { label: 'Wikipedia', icon: 'W' },
  calendar: { label: 'Calendar', icon: '▦' },
  drive: { label: 'Drive', icon: '△' },
  notion: { label: 'Notion', icon: 'N' },
  figma: { label: 'Figma', icon: '✎' },
}
const QUICKLINK_ORDER = ['youtube', 'gmail', 'github', 'chatgpt', 'claude', 'linkedin', 'maps', 'scholar', 'arxiv', 'reddit', 'x', 'wikipedia', 'calendar', 'drive', 'notion', 'figma']

export function BrowserView() {
  const [caps, setCaps] = useState<BrowserCapabilities | null>(null)
  const [cmd, setCmd] = useState('')
  const [result, setResult] = useState<{ ok: boolean; data?: any; error?: string } | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => { loadCaps() }, [])

  async function loadCaps() {
    try {
      const c = await getBrowserCapabilities()
      setCaps(c)
    } catch {}
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!cmd.trim()) return
    setLoading(true)
    setResult(null)
    try {
      const data = await executeBrowserCommand(cmd.trim(), true)
      const r = data.result || {}
      if (data.executed && r.ok) {
        setResult({ ok: true, data: r })
        setCmd('')
        toast.success('Opened in your browser')
        loadCaps()
      } else {
        setResult({ ok: false, error: r.error || 'Command did not execute' })
        toast.error(r.error || 'Command did not execute')
      }
    } catch (err: any) {
      setResult({ ok: false, error: err.message })
      toast.error(err.message)
    }
    setLoading(false)
  }

  const recents = caps?.recents || []
  const cheatsheet = caps?.cheatsheet || []

  return (
    <>
      {/* Command card */}
      <div className="card relative">
        <div className="card-head">
          <h3 className="card-title">Browser command</h3>
          <span className="chip">no LLM</span>
        </div>
        <p className="text-text-tertiary text-xs mb-3">
          Type a command and press Enter. It opens your real default browser in milliseconds — no AI, no tokens, no waiting.
        </p>
        <form onSubmit={handleSubmit} className="flex gap-3 items-end">
          <label className="form-label flex-1 min-w-[210px] relative group">
            <input
              className="form-input text-[15px] font-medium pr-10"
              placeholder="open youtube · g rust async traits · maps coffee near me"
              value={cmd}
              onChange={e => setCmd(e.target.value)}
            />
            <span className="kbd-hint">/</span>
          </label>
          <button className="btn-primary" type="submit" disabled={loading}>
            <span>{loading ? 'Opening...' : 'Run'}</span>
          </button>
        </form>

        {/* Preview / result */}
        {result && (
          <div className={`mt-3 p-3.5 rounded-xl text-sm flex items-start gap-3 ${
            result.ok ? 'bg-accent-teal/8 border border-accent-teal/20' : 'bg-accent-coral/8 border border-accent-coral/20'
          }`}>
            {result.ok ? (
              <>
                <span className="text-accent-teal font-bold text-lg leading-none flex-none">✓</span>
                <div>
                  <div>Opened <b>{result.data?.action}</b> via <b>{result.data?.engine}</b>.</div>
                  <div className="font-mono text-xs mt-1"><a href={result.data?.url} target="_blank" rel="noopener" className="text-brand-300 hover:text-accent-teal">{result.data?.url}</a></div>
                </div>
              </>
            ) : (
              <>
                <span className="w-[22px] h-[22px] rounded-full bg-accent-coral/15 grid place-items-center text-accent-coral text-xs font-bold flex-none">!</span>
                <div>{result.error}</div>
              </>
            )}
          </div>
        )}
      </div>

      {/* Quick links + recents */}
      <div className="grid grid-cols-2 gap-4 max-md:grid-cols-1">
        <div className="card">
          <div className="card-head"><h3 className="card-title">Quick links</h3><span className="chip">one click</span></div>
          <div className="grid grid-cols-[repeat(auto-fill,minmax(80px,1fr))] gap-2.5">
            {QUICKLINK_ORDER
              .filter(k => caps?.site_shortcuts?.includes(k))
              .map(k => {
                const d = QUICKLINK_DISPLAY[k] || { label: k, icon: k[0].toUpperCase() }
                return (
                  <button
                    key={k}
                    onClick={() => { setCmd(`open ${k}`); }}
                    className="flex flex-col items-center gap-1.5 p-3 bg-white/[0.03] border border-glass-stroke rounded-xl cursor-pointer transition-all duration-200 hover:bg-brand-400/10 hover:border-brand-400/40 hover:-translate-y-0.5 text-text-secondary text-[11px] font-medium font-sans"
                  >
                    <span className="text-base w-8 h-8 grid place-items-center bg-brand-400/8 rounded-lg">{d.icon}</span>
                    <span>{d.label}</span>
                  </button>
                )
              })}
          </div>
        </div>

        <div className="card">
          <div className="card-head">
            <h3 className="card-title">Recent commands</h3>
            <button className="btn-ghost btn-sm" onClick={async () => { await clearBrowserRecents(); await loadCaps(); toast.success('Recents cleared') }}>Clear</button>
          </div>
          <div className="flex flex-col gap-2">
            {recents.length === 0 ? (
              <p className="text-text-tertiary italic">No commands yet.</p>
            ) : (
              recents.slice(0, 8).map((r, i) => (
                <div key={i} className="flex items-center gap-2 p-2 bg-white/[0.02] border border-glass-stroke rounded-lg">
                  <span className="text-xs font-medium flex-1">{r.command}</span>
                  <a href={r.url} target="_blank" rel="noopener" className="text-[10px] text-brand-300 font-mono truncate max-w-[140px]">{r.url}</a>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      {/* Cheatsheet */}
      <div className="card">
        <div className="card-head">
          <h3 className="card-title">Command reference</h3>
          <span className="chip">{caps?.playwright_available ? 'playwright on' : 'deterministic'}</span>
        </div>
        <div className="flex flex-col gap-2">
          {cheatsheet.map((row, i) => (
            <div key={i} className="flex items-center gap-3 px-3 py-2 bg-white/[0.02] rounded-xl text-xs flex-wrap hover:bg-brand-400/6 transition-colors">
              <code className="font-mono text-accent-teal flex-none min-w-[160px] bg-accent-teal/6 px-2 py-0.5 rounded">{row.command}</code>
              <span className="text-text-secondary flex-1">{row.desc}</span>
              <code className="font-mono text-text-tertiary flex-none opacity-70">{row.example}</code>
            </div>
          ))}
          {cheatsheet.length === 0 && <p className="text-text-tertiary italic">No reference.</p>}
        </div>
      </div>
    </>
  )
}
