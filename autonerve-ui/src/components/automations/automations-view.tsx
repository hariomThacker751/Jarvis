'use client'

import { useCallback, useEffect, useState } from 'react'
import { toast } from 'sonner'
import { getAutomations, createAutomation, toggleAutomation, runAutomation, deleteAutomation } from '@/lib/api'
import { useRefreshSignal } from '@/hooks/use-refresh'
import { timeShort } from '@/lib/utils'
import type { Automation } from '@/lib/types'

const TRIGGERS = ['daily', 'overdue_tasks', 'pending_approvals', 'manual']
const ACTIONS = ['notify', 'add_task', 'create_delegation']

export function AutomationsView() {
  const [items, setItems] = useState<Automation[]>([])
  const [name, setName] = useState('')
  const [trigger, setTrigger] = useState('daily')
  const [action, setAction] = useState('notify')
  const [param, setParam] = useState('')

  const load = useCallback(async () => {
    try { setItems((await getAutomations()).automations) } catch {}
  }, [])
  useEffect(() => { load() }, [load])
  useRefreshSignal(load)

  const create = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!name.trim()) return
    const params: any = {}
    if (param.trim()) {
      if (action === 'add_task') params.title = param.trim()
      else if (action === 'create_delegation') params.goal = param.trim()
      else params.body = param.trim()
    }
    try {
      await createAutomation({ name: name.trim(), trigger, action, params })
      setName(''); setParam(''); toast.success('Automation saved'); load()
    } catch (e: any) { toast.error(e?.message || 'failed') }
  }
  const toggle = async (id: string) => { try { await toggleAutomation(id); load() } catch {} }
  const fire = async (id: string) => {
    try { await runAutomation(id); toast.success('Automation fired'); load() }
    catch (e: any) { toast.error(e?.message || 'failed') }
  }
  const remove = async (id: string) => { try { await deleteAutomation(id); load() } catch {} }

  return (
    <>
      <div className="card">
        <div className="card-head"><h3 className="card-title">New automation</h3><span className="chip">trigger → action</span></div>
        <form onSubmit={create} className="grid grid-cols-4 gap-3 max-md:grid-cols-1">
          <input className="form-input" placeholder="Name" value={name} onChange={(e) => setName(e.target.value)} />
          <select className="form-select" value={trigger} onChange={(e) => setTrigger(e.target.value)}>
            {TRIGGERS.map(t => <option key={t} value={t}>{t.replace(/_/g, ' ')}</option>)}
          </select>
          <select className="form-select" value={action} onChange={(e) => setAction(e.target.value)}>
            {ACTIONS.map(a => <option key={a} value={a}>{a.replace(/_/g, ' ')}</option>)}
          </select>
          <input className="form-input" placeholder={action === 'add_task' ? 'task title' : action === 'create_delegation' ? 'goal' : 'message'} value={param} onChange={(e) => setParam(e.target.value)} />
          <button type="submit" className="btn-primary col-span-4 max-md:col-span-1">Save automation</button>
        </form>
      </div>

      <div className="card">
        <div className="card-head"><h3 className="card-title">Your automations</h3><span className="badge badge-teal">{items.length}</span></div>
        {items.length === 0 ? (
          <p className="text-text-tertiary italic text-sm py-2">No automations yet. Recipes fire on the schedule when their trigger matches.</p>
        ) : (
          <div className="flex flex-col gap-2">
            {items.map(a => (
              <div key={a.id} className="item">
                <div className="item-top">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <span className={`pill ${a.enabled ? 'pill-done' : 'pill-queued'}`}>{a.enabled ? 'on' : 'off'}</span>
                    <span className="item-title truncate">{a.name}</span>
                  </div>
                  <div className="flex items-center gap-2 flex-none">
                    <button onClick={() => fire(a.id)} className="btn btn-sm">Run</button>
                    <button onClick={() => toggle(a.id)} className="btn btn-sm">{a.enabled ? 'Disable' : 'Enable'}</button>
                    <button onClick={() => remove(a.id)} className="btn btn-danger btn-sm">Delete</button>
                  </div>
                </div>
                <div className="item-sub">
                  when <b className="text-text-secondary">{a.trigger.replace(/_/g, ' ')}</b> → <b className="text-text-secondary">{a.action.replace(/_/g, ' ')}</b>
                  {a.last_run && ` · last ran ${timeShort(a.last_run)}`}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </>
  )
}
