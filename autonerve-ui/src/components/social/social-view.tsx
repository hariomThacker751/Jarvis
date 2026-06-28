'use client'

import { useState } from 'react'
import { toast } from 'sonner'
import type { AppState } from '@/lib/types'
import { draftPost, approveDraft, generatePost, generateImage } from '@/lib/api'
import { timeShort, statusLabel } from '@/lib/utils'

interface SocialViewProps {
  state: AppState | null
  onRefresh: () => Promise<void>
}

export function SocialView({ state, onRefresh }: SocialViewProps) {
  // Simple draft
  const [topic, setTopic] = useState('')
  const [simpleLoading, setSimpleLoading] = useState(false)

  // Ghostwriter
  const [story, setStory] = useState('')
  const [gwTopic, setGwTopic] = useState('')
  const [gwStyle, setGwStyle] = useState('viral')
  const [gwLoading, setGwLoading] = useState(false)

  // Image gen
  const [imgPrompt, setImgPrompt] = useState('')
  const [imgUrl, setImgUrl] = useState('')
  const [imgLoading, setImgLoading] = useState(false)

  const drafts = Object.values(state?.drafts || {})
    .sort((a, b) => (b.created_at || '').localeCompare(a.created_at || ''))

  async function handleSimpleDraft(e: React.FormEvent) {
    e.preventDefault()
    if (!topic.trim()) return
    setSimpleLoading(true)
    try {
      await draftPost(topic.trim())
      toast.success('Drafting post...')
      setTopic('')
      await onRefresh()
    } catch (err: any) { toast.error(err.message) }
    setSimpleLoading(false)
  }

  async function handleGhostwriter(e: React.FormEvent) {
    e.preventDefault()
    if (!story.trim() && !gwTopic.trim()) {
      toast.error('Provide a story or topic'); return
    }
    setGwLoading(true)
    try {
      await generatePost(story.trim() || undefined, gwTopic.trim() || undefined, gwStyle)
      toast.success('Post generated. Check Drafts.')
      setStory(''); setGwTopic('')
      await onRefresh()
    } catch (err: any) { toast.error(err.message) }
    setGwLoading(false)
  }

  async function handleImageGen(e: React.FormEvent) {
    e.preventDefault()
    if (!imgPrompt.trim()) return
    setImgLoading(true)
    try {
      const data = await generateImage(imgPrompt.trim())
      setImgUrl(data.image_url)
      toast.success('Image generated')
    } catch (err: any) { toast.error(err.message) }
    setImgLoading(false)
  }

  async function handleApprove(draftId: string, approved: boolean) {
    try {
      await approveDraft(draftId, approved)
      toast.success(approved ? 'Approved. Publishing to LinkedIn.' : 'Draft rejected.')
      await onRefresh()
    } catch (err: any) { toast.error(err.message) }
  }

  return (
    <>
      {/* Ghostwriter */}
      <div className="card">
        <div className="card-head">
          <h3 className="card-title">Ghostwriter: story to viral post</h3>
          <span className="chip">your tone</span>
        </div>
        <form onSubmit={handleGhostwriter} className="flex flex-col gap-3.5">
          <label className="form-label">
            Your story / experience
            <textarea className="form-textarea" rows={4} placeholder="I spent 3 months optimizing our deepfake detection pipeline..." value={story} onChange={e => setStory(e.target.value)} />
          </label>
          <div className="flex gap-3 items-end flex-wrap">
            <label className="form-label flex-1 min-w-[160px]">
              Topic (optional)
              <input className="form-input" placeholder="deepfake detection, HAFT" value={gwTopic} onChange={e => setGwTopic(e.target.value)} />
            </label>
            <label className="form-label min-w-[130px]">
              Style
              <select className="form-select" value={gwStyle} onChange={e => setGwStyle(e.target.value)}>
                <option value="viral">Viral / scroll-stopping</option>
                <option value="professional">Professional / technical</option>
              </select>
            </label>
            <button className="btn-primary" type="submit" disabled={gwLoading}>
              <span>{gwLoading ? 'Generating...' : 'Generate post'}</span>
            </button>
          </div>
        </form>
        <p className="text-text-tertiary text-xs mt-3">Writes in YOUR tone (feed samples in "My Tone" first).</p>
      </div>

      {/* Image generation */}
      <div className="card">
        <div className="card-head">
          <h3 className="card-title">Generate cover image</h3>
          <span className="chip">free · Pollinations.ai</span>
        </div>
        <form onSubmit={handleImageGen} className="flex gap-3 items-end flex-wrap">
          <label className="form-label flex-1 min-w-[210px]">
            Image description
            <input className="form-input" placeholder="Abstract neural network visualization, dark background, purple and cyan glow" value={imgPrompt} onChange={e => setImgPrompt(e.target.value)} required />
          </label>
          <button className="btn-primary" type="submit" disabled={imgLoading}>
            <span>{imgLoading ? 'Generating...' : 'Generate image'}</span>
          </button>
        </form>
        {imgUrl && (
          <div className="mt-4 text-center">
            <img src={imgUrl} alt="Generated" className="max-w-full max-h-[420px] rounded-xl border border-glass-stroke" />
            <div className="mt-2"><a href={imgUrl} target="_blank" rel="noopener" className="btn-ghost btn-sm">Open full size</a></div>
          </div>
        )}
      </div>

      {/* Simple draft */}
      <div className="card">
        <div className="card-head"><h3 className="card-title">Simple topic draft</h3></div>
        <form onSubmit={handleSimpleDraft} className="flex gap-3 items-end flex-wrap">
          <label className="form-label flex-1 min-w-[210px]">
            Topic
            <input className="form-input" placeholder="Hybrid Attention Fusion Transformers for bokeh rendering" value={topic} onChange={e => setTopic(e.target.value)} required />
          </label>
          <button className="btn-primary" type="submit" disabled={simpleLoading}>
            <span>{simpleLoading ? 'Drafting...' : 'Generate draft'}</span>
          </button>
        </form>
      </div>

      {/* Drafts list */}
      <div className="card">
        <div className="card-head"><h3 className="card-title">Drafts & approvals</h3></div>
        <div className="flex flex-col gap-3">
          {drafts.length === 0 ? (
            <p className="text-text-tertiary italic">No drafts yet.</p>
          ) : (
            drafts.map(d => {
              const canApprove = d.status === 'pending_approval'
              return (
                <div key={d.id} className="item">
                  <div className="item-top">
                    <span className="item-title">{d.topic || 'Draft'}</span>
                    <span className={`pill ${d.status === 'pending_approval' ? 'pill-running' : d.status === 'published' ? 'pill-done' : d.status === 'failed' || d.status === 'rejected' ? 'pill-failed' : 'pill-queued'}`}>
                      {statusLabel(d.status)}
                    </span>
                  </div>
                  <div className="item-sub">{timeShort(d.created_at)}</div>
                  {d.draft_text && (
                    canApprove
                      ? <div className="item-body text-text-primary">{d.draft_text}</div>
                      : <div className="item-body">{d.draft_text}</div>
                  )}
                  {d.error && <div className="item-body text-accent-coral">Error: {d.error}</div>}
                  {canApprove && (
                    <div className="flex gap-2">
                      <button className="btn-primary btn-sm" onClick={() => handleApprove(d.id, true)}>
                        <span>Approve & publish</span>
                      </button>
                      <button className="btn-danger btn-sm" onClick={() => handleApprove(d.id, false)}>
                        Reject
                      </button>
                    </div>
                  )}
                </div>
              )
            })
          )}
        </div>
      </div>
    </>
  )
}
