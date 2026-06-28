'use client'

import { useState } from 'react'
import { toast } from 'sonner'
import { addIdea, deleteIdea } from '@/lib/api'

interface IdeasViewProps {
  ideas: any[]
  onChange: (ideas: any[]) => void
}

export function IdeasView({ ideas, onChange }: IdeasViewProps) {
  const [input, setInput] = useState('')

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!input.trim()) return
    try {
      const newIdea = await addIdea(input.trim())
      onChange([newIdea, ...ideas])
      setInput('')
      toast.success('Idea saved')
    } catch (err: any) { toast.error(err.message) }
  }

  async function handleDelete(id: string) {
    try {
      await deleteIdea(id)
      onChange(ideas.filter(i => i.id !== id))
      toast.success('Idea deleted')
    } catch (err: any) { toast.error(err.message) }
  }

  return (
    <>
      <div className="card">
        <div className="card-head">
          <h3 className="card-title">Idea parking lot</h3>
          <span className="chip">no deadlines</span>
        </div>
        <p className="text-text-tertiary text-xs mb-3">Things you could do when you have time. Not tasks — just possibilities.</p>
        <form onSubmit={handleSubmit} className="flex gap-3 items-end">
          <label className="form-label flex-1 min-w-[210px]">
            <input className="form-input" placeholder="Build an AI restaurant lead scraper SaaS..." value={input} onChange={e => setInput(e.target.value)} />
          </label>
          <button className="btn-primary" type="submit"><span>Add idea</span></button>
        </form>
      </div>

      <div className="card">
        <div className="card-head"><h3 className="card-title">Your ideas</h3></div>
        <div className="flex flex-col gap-3">
          {ideas.length === 0 ? (
            <p className="text-text-tertiary italic">No ideas yet. Jot some down above.</p>
          ) : (
            ideas.map(i => (
              <div key={i.id} className="item">
                <div className="item-top">
                  <span className="item-title">{i.idea}</span>
                  <button onClick={() => handleDelete(i.id)} className="text-text-tertiary hover:text-accent-coral transition-colors p-0.5">
                    <svg viewBox="0 0 24 24" className="w-3.5 h-3.5 fill-current"><path d="M6 19a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2V7H6v12zM19 4h-3.5l-1-1h-5l-1 1H5v2h14V4z"/></svg>
                  </button>
                </div>
                <div className="item-sub">{new Date(i.created_at).toLocaleString()}</div>
              </div>
            ))
          )}
        </div>
      </div>
    </>
  )
}
