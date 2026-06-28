'use client'

import { useCallback, useEffect, useState } from 'react'
import { toast } from 'sonner'
import { getAudit, exportBackup, importBackup } from '@/lib/api'
import { useRefreshSignal } from '@/hooks/use-refresh'
import { timeShort } from '@/lib/utils'
import type { AuditEntry } from '@/lib/types'

const OUTCOME_PILL: Record<string, string> = {
  ok: 'pill-done', denied: 'pill-failed', error: 'pill-failed', ask: 'pill-running',
}

export function SystemView() {
  const [audit, setAudit] = useState<AuditEntry[]>([])
  const [pass, setPass] = useState('')
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try { setAudit((await getAudit(100)).audit) } catch {}
  }, [])
  useEffect(() => { load() }, [load])
  useRefreshSignal(load)

  const doExport = async () => {
    if (pass.length < 6) { toast.error('Passphrase must be at least 6 characters'); return }
    setBusy(true)
    try {
      const r = await exportBackup(pass)
      setToken(r.token)
      toast.success(`Encrypted backup ready (${r.bytes} bytes). Copy it somewhere safe.`)
    } catch (e: any) { toast.error(e?.message || 'export failed') }
    setBusy(false)
  }
  const doImport = async () => {
    if (!token.trim() || pass.length < 6) { toast.error('Paste a backup token + its passphrase'); return }
    setBusy(true)
    try {
      const r = await importBackup(token.trim(), pass)
      toast.success(`Restored: ${Object.entries(r.report).map(([k, v]) => `${v} ${k}`).join(', ')}`)
      load()
    } catch (e: any) { toast.error(e?.message || 'restore failed (wrong passphrase?)') }
    setBusy(false)
  }

  return (
    <>
      {/* Encrypted backup */}
      <div className="card">
        <div className="card-head">
          <h3 className="card-title">Encrypted backup &amp; restore</h3>
          <span className="chip">your key only</span>
        </div>
        <p className="text-text-tertiary text-[13px] mb-3">
          Export your whole workspace as a single encrypted token, sealed with a passphrase only you hold.
          Paste a token back in to restore it on another device.
        </p>
        <div className="flex gap-2 mb-3 max-md:flex-col">
          <input
            type="password" className="form-input flex-1" placeholder="Passphrase (min 6 chars)"
            value={pass} onChange={(e) => setPass(e.target.value)}
          />
          <button onClick={doExport} className="btn-primary" disabled={busy}>Export</button>
          <button onClick={doImport} className="btn" disabled={busy}>Restore</button>
        </div>
        <textarea
          className="form-textarea font-mono text-[11px]" rows={4}
          placeholder="Encrypted backup token appears here on export — or paste one to restore."
          value={token} onChange={(e) => setToken(e.target.value)}
        />
      </div>

      {/* Audit trail */}
      <div className="card">
        <div className="card-head">
          <h3 className="card-title">Audit trail</h3>
          <button onClick={load} className="btn btn-sm">Refresh</button>
        </div>
        {audit.length === 0 ? (
          <p className="text-text-tertiary italic text-sm py-2">No autonomous actions recorded yet.</p>
        ) : (
          <div className="flex flex-col gap-1 max-h-[460px] scroll-area">
            {audit.map((a, i) => (
              <div key={a.id ?? i} className="flex items-center gap-3 py-1.5 border-b border-glass-stroke/50 last:border-0 text-[12px]">
                <span className="text-text-tertiary flex-none w-[64px]">{timeShort(a.ts)}</span>
                <span className={`pill ${OUTCOME_PILL[a.outcome] || 'pill-queued'} flex-none`}>{a.outcome}</span>
                <span className="text-text-secondary font-mono flex-none">{a.action}</span>
                <span className="text-text-tertiary truncate">{a.detail || a.target}</span>
                <span className="text-text-tertiary flex-none ml-auto">{a.actor}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </>
  )
}
