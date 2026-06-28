'use client'

import { useState } from 'react'
import { toast } from 'sonner'
import { feedToneSamples, clearToneSamples, getToneSamples } from '@/lib/api'

interface ToneViewProps {
  samples: string[]
  onSamplesChange: (s: string[]) => void
}

export function ToneView({ samples, onSamplesChange }: ToneViewProps) {
  const [s1, setS1] = useState('')
  const [s2, setS2] = useState('')
  const [s3, setS3] = useState('')
  const [loading, setLoading] = useState(false)

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    const sampleList = [s1, s2, s3].map(s => s.trim()).filter(Boolean)
    if (!sampleList.length) {
      toast.error('Paste at least one post.')
      return
    }
    setLoading(true)
    try {
      const data = await feedToneSamples(sampleList)
      toast.success(`Fed ${data.added} new sample(s). Total: ${data.total}`)
      setS1(''); setS2(''); setS3('')
      const refreshed = await getToneSamples()
      onSamplesChange(refreshed.samples)
    } catch (err: any) { toast.error(err.message) }
    setLoading(false)
  }

  async function handleClear() {
    try {
      await clearToneSamples()
      onSamplesChange([])
      toast.success('Tone samples cleared')
    } catch (err: any) { toast.error(err.message) }
  }

  return (
    <>
      <div className="card">
        <div className="card-head">
          <h3 className="card-title">Feed your writing samples</h3>
          <span className="chip">{samples.length} sample{samples.length !== 1 ? 's' : ''} loaded</span>
        </div>
        <p className="text-text-tertiary text-xs mb-3">
          Paste your actual LinkedIn posts below — one per box. The ghostwriter will learn your exact tone, rhythm, vocabulary, and personality from these.
        </p>
        <form onSubmit={handleSubmit} className="flex flex-col gap-3.5">
          <textarea className="form-textarea" rows={4} placeholder="Paste your first LinkedIn post here..." value={s1} onChange={e => setS1(e.target.value)} />
          <textarea className="form-textarea" rows={4} placeholder="Paste another post (optional)..." value={s2} onChange={e => setS2(e.target.value)} />
          <textarea className="form-textarea" rows={4} placeholder="And another (optional)..." value={s3} onChange={e => setS3(e.target.value)} />
          <button className="btn-primary self-start" type="submit" disabled={loading}>
            <span>{loading ? 'Feeding...' : 'Feed samples'}</span>
          </button>
        </form>
      </div>

      <div className="card">
        <div className="card-head">
          <h3 className="card-title">Stored tone samples</h3>
          {samples.length > 0 && (
            <button className="btn-danger btn-sm" onClick={handleClear}>Clear all</button>
          )}
        </div>
        <div className="flex flex-col gap-3">
          {samples.length === 0 ? (
            <p className="text-text-tertiary italic">No samples yet. Feed some above.</p>
          ) : (
            samples.map((s, i) => (
              <div key={i} className="bg-white/[0.03] border border-glass-stroke rounded-xl p-3.5 text-xs text-text-secondary whitespace-pre-wrap leading-relaxed">
                {s}
              </div>
            ))
          )}
        </div>
      </div>
    </>
  )
}
