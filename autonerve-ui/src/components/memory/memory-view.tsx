'use client'

import { useCallback, useEffect, useState } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { toast } from 'sonner'
import {
  getMemoryV3Dashboard, getMemoryV3Items, createMemoryV3Item,
  getMemoryV3Item, updateMemoryV3Item, deleteMemoryV3Item,
  searchMemoryV3, pinMemoryV3Item, unpinMemoryV3Item, archiveMemoryV3Item,
  getMemoryV3Entities, upsertMemoryV3Entity, deleteMemoryV3Entity,
  getMemoryV3EntityItems, getMemoryV3Graph, addMemoryV3Edge, removeMemoryV3Edge,
  getMemoryV3Suggestions, acceptMemoryV3Suggestion, rejectMemoryV3Suggestion,
  getMemoryV3Conflicts, resolveMemoryV3Conflict,
  getMemoryV3ItemEntities, getMemoryV3ItemRefs, linkMemoryV3Ref, unlinkMemoryV3Ref,
} from '@/lib/api'
import { useRefreshSignal } from '@/hooks/use-refresh'
import type {
  MemoryItemV3, EntityNodeV3, EntityGraphV3,
  MemorySuggestionV3, MemoryConflictV3, MemoryDashboardV3,
} from '@/lib/types'

type TabId = 'dashboard' | 'browse' | 'graph' | 'suggestions' | 'conflicts' | 'detail'

const CATEGORIES = [
  'general', 'personal', 'goal', 'project', 'contact',
  'preference', 'habit', 'deadline', 'meeting', 'document', 'knowledge', 'custom',
]

const CATEGORY_COLORS: Record<string, string> = {
  personal: 'bg-purple-500/20 text-purple-300 border-purple-500/30',
  goal: 'bg-emerald-500/20 text-emerald-300 border-emerald-500/30',
  project: 'bg-blue-500/20 text-blue-300 border-blue-500/30',
  contact: 'bg-amber-500/20 text-amber-300 border-amber-500/30',
  preference: 'bg-pink-500/20 text-pink-300 border-pink-500/30',
  habit: 'bg-orange-500/20 text-orange-300 border-orange-500/30',
  deadline: 'bg-red-500/20 text-red-300 border-red-500/30',
  meeting: 'bg-cyan-500/20 text-cyan-300 border-cyan-500/30',
  document: 'bg-indigo-500/20 text-indigo-300 border-indigo-500/30',
  knowledge: 'bg-teal-500/20 text-teal-300 border-teal-500/30',
  custom: 'bg-white/10 text-text-secondary border-glass-stroke',
}

function catColor(cat: string): string {
  return CATEGORY_COLORS[cat] || CATEGORY_COLORS.custom
}

function formatDate(iso: string): string {
  if (!iso) return ''
  return new Date(iso).toLocaleDateString('en-IN', { month: 'short', day: 'numeric', year: 'numeric' })
}

// ─── Mini components ────────────────────────────────────────────────────

function ItemCard({ item, onSelect, onPin, onArchive, onDelete }: {
  item: MemoryItemV3
  onSelect: (i: MemoryItemV3) => void
  onPin: (i: MemoryItemV3) => void
  onArchive: (i: MemoryItemV3) => void
  onDelete: (i: MemoryItemV3) => void
}) {
  return (
    <motion.div
      layout
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      className="group relative bg-white/[0.03] border border-glass-stroke rounded-xl p-3.5 hover:bg-white/[0.06] cursor-pointer transition-all"
      onClick={() => onSelect(item)}
    >
      <div className="flex items-start gap-2.5">
        <span className={`chip text-[9px] ${catColor(item.category)}`}>
          {item.category}
        </span>
        {item.is_pinned === 1 && <span className="text-[10px] text-accent-teal">📌</span>}
        {item.importance >= 4 && (
          <span className="text-[10px] text-red-400 ml-auto font-semibold">high</span>
        )}
      </div>
      <p className="text-[13px] text-text-secondary mt-2 line-clamp-3">{item.content}</p>
      {item.short_summary && (
        <p className="text-[11px] text-text-tertiary mt-1 italic line-clamp-1">{item.short_summary}</p>
      )}
      <div className="flex items-center gap-2 mt-2 text-[10px] text-text-tertiary">
        <span>{formatDate(item.created_at)}</span>
        {item.tags?.length > 0 && item.tags.map(t => (
          <span key={t} className="px-1.5 py-0.5 rounded bg-white/5 text-[9px]">{t}</span>
        ))}
      </div>
      <div className="absolute top-2 right-2 flex gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
        <button onClick={(e) => { e.stopPropagation(); onPin(item) }}
          className="w-6 h-6 flex items-center justify-center rounded-md bg-white/5 hover:bg-white/10 text-[11px]">
          {item.is_pinned ? '📌' : '📍'}
        </button>
        <button onClick={(e) => { e.stopPropagation(); onArchive(item) }}
          className="w-6 h-6 flex items-center justify-center rounded-md bg-white/5 hover:bg-white/10 text-[11px]">
          📦
        </button>
        <button onClick={(e) => { e.stopPropagation(); onDelete(item) }}
          className="w-6 h-6 flex items-center justify-center rounded-md bg-red-500/10 hover:bg-red-500/20 text-[11px]">
          🗑️
        </button>
      </div>
    </motion.div>
  )
}

// ─── Main component ─────────────────────────────────────────────────────

export function MemoryView() {
  const [tab, setTab] = useState<TabId>('dashboard')
  const [dashboard, setDashboard] = useState<MemoryDashboardV3 | null>(null)
  const [items, setItems] = useState<MemoryItemV3[]>([])
  const [entities, setEntities] = useState<EntityNodeV3[]>([])
  const [graph, setGraph] = useState<EntityGraphV3>({ nodes: [], edges: [] })
  const [suggestions, setSuggestions] = useState<MemorySuggestionV3[]>([])
  const [conflicts, setConflicts] = useState<MemoryConflictV3[]>([])
  const [selectedItem, setSelectedItem] = useState<MemoryItemV3 | null>(null)
  const [itemEntities, setItemEntities] = useState<any[]>([])
  const [itemRefs, setItemRefs] = useState<any[]>([])
  const [searchQ, setSearchQ] = useState('')
  const [catFilter, setCatFilter] = useState('')
  const [showAddModal, setShowAddModal] = useState(false)
  const [newItem, setNewItem] = useState({ content: '', category: 'general', short_summary: '', tags: '' })
  const [newEntity, setNewEntity] = useState({ name: '', kind: 'person' })
  const [newEdge, setNewEdge] = useState({ source: '', target: '', relation: 'related' })
  const [loading, setLoading] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const [dash, itms, ents, gr, sug, conf] = await Promise.all([
        getMemoryV3Dashboard().catch(() => null),
        getMemoryV3Items().catch(() => ({ items: [] })),
        getMemoryV3Entities().catch(() => ({ entities: [] })),
        getMemoryV3Graph().catch(() => ({ nodes: [], edges: [] })),
        getMemoryV3Suggestions().catch(() => ({ suggestions: [] })),
        getMemoryV3Conflicts().catch(() => ({ conflicts: [] })),
      ])
      setDashboard(dash)
      setItems(itms.items)
      setEntities(ents.entities)
      setGraph(gr)
      setSuggestions(sug.suggestions)
      setConflicts(conf.conflicts)
    } catch (e: any) { toast.error(e?.message || 'Failed to load memory') }
    finally { setLoading(false) }
  }, [])

  useEffect(() => { load() }, [load])
  useRefreshSignal(() => load())

  const doAddItem = async () => {
    if (!newItem.content.trim()) return
    try {
      const tags = newItem.tags.split(',').map(t => t.trim()).filter(Boolean)
      await createMemoryV3Item({
        content: newItem.content.trim(),
        category: newItem.category,
        short_summary: newItem.short_summary.trim(),
        tags: JSON.stringify(tags),
      })
      toast.success('Memory saved')
      setNewItem({ content: '', category: 'general', short_summary: '', tags: '' })
      setShowAddModal(false)
      load()
    } catch (e: any) { toast.error(e?.message || 'failed') }
  }

  const doAddEntity = async () => {
    if (!newEntity.name.trim()) return
    try {
      await upsertMemoryV3Entity({ name: newEntity.name.trim(), kind: newEntity.kind })
      toast.success('Entity added')
      setNewEntity({ name: '', kind: 'person' })
      load()
    } catch (e: any) { toast.error(e?.message || 'failed') }
  }

  const doDeleteEntity = async (id: string) => {
    try { await deleteMemoryV3Entity(id); toast.success('Entity deleted'); load() }
    catch (e: any) { toast.error(e?.message || 'failed') }
  }

  const doAddEdge = async () => {
    const src = entities.find(e => e.name === newEdge.source)
    const tgt = entities.find(e => e.name === newEdge.target)
    if (!src || !tgt) { toast.error('Entity not found. Create it first.'); return }
    try {
      await addMemoryV3Edge({ source_id: src.id, target_id: tgt.id, relation_type: newEdge.relation })
      toast.success('Edge added'); setNewEdge({ source: '', target: '', relation: 'related' }); load()
    } catch (e: any) { toast.error(e?.message || 'failed') }
  }

  const doSearch = async () => {
    if (!searchQ.trim()) { load(); return }
    try {
      const res = await searchMemoryV3(searchQ.trim())
      setItems(res.items)
    } catch (e: any) { toast.error(e?.message || 'failed') }
  }

  const selectItem = async (item: MemoryItemV3) => {
    setSelectedItem(item)
    setTab('detail')
    try {
      const [ents, refs] = await Promise.all([
        getMemoryV3ItemEntities(item.id).catch(() => ({ entities: [] })),
        getMemoryV3ItemRefs(item.id).catch(() => ({ refs: [] })),
      ])
      setItemEntities(ents.entities)
      setItemRefs(refs.refs)
    } catch {}
  }

  const doPin = async (item: MemoryItemV3) => {
    const fn = item.is_pinned ? unpinMemoryV3Item : pinMemoryV3Item
    try { await fn(item.id); toast.success(item.is_pinned ? 'Unpinned' : 'Pinned'); load() }
    catch (e: any) { toast.error(e?.message || 'failed') }
  }
  const doArchive = async (item: MemoryItemV3) => {
    if (item.is_archived) return
    try { await archiveMemoryV3Item(item.id); toast.success('Archived'); load() }
    catch (e: any) { toast.error(e?.message || 'failed') }
  }
  const doDelete = async (item: MemoryItemV3) => {
    try { await deleteMemoryV3Item(item.id); toast.success('Deleted'); if (selectedItem?.id === item.id) setSelectedItem(null); load() }
    catch (e: any) { toast.error(e?.message || 'failed') }
  }
  const doAcceptSuggestion = async (id: string) => {
    try { await acceptMemoryV3Suggestion(id); toast.success('Accepted'); load() }
    catch (e: any) { toast.error(e?.message || 'failed') }
  }
  const doRejectSuggestion = async (id: string) => {
    try { await rejectMemoryV3Suggestion(id); toast.success('Rejected'); load() }
    catch (e: any) { toast.error(e?.message || 'failed') }
  }
  const doResolveConflict = async (id: string, resolution: string) => {
    try { await resolveMemoryV3Conflict(id, resolution); toast.success('Resolved'); load() }
    catch (e: any) { toast.error(e?.message || 'failed') }
  }

  const filterByCat = async (cat: string) => {
    setCatFilter(cat === catFilter ? '' : cat)
    const res = await getMemoryV3Items(cat ? { category: cat } : {})
    setItems(res.items)
  }

  const hasUnreadSuggestions = suggestions.length > 0
  const hasUnresolvedConflicts = conflicts.length > 0

  const tabMeta: { id: TabId; label: string; badge?: number }[] = [
    { id: 'dashboard', label: 'Dashboard' },
    { id: 'browse', label: 'Browse', badge: items.length },
    { id: 'graph', label: 'Graph', badge: graph.nodes.length },
    { id: 'suggestions', label: 'Suggestions', badge: suggestions.length },
    { id: 'conflicts', label: 'Conflicts', badge: conflicts.length },
    { id: 'detail', label: 'Detail' },
  ]

  return (
    <div className="flex flex-col gap-4">
      {/* Header bar */}
      <div className="glass p-3 rounded-xl">
        <div className="flex items-center gap-2 flex-wrap">
          {tabMeta.map(t => (
            <button key={t.id} onClick={() => setTab(t.id)}
              className={`px-3 py-1.5 rounded-xl text-xs font-medium transition-colors border relative ${
                tab === t.id
                  ? 'bg-brand-soft border-brand-400/30 text-white'
                  : 'bg-white/[0.03] border-glass-stroke text-text-tertiary hover:text-text-secondary'
              }`}>
              {t.label}
              {t.badge !== undefined && t.badge > 0 && (
                <span className="ml-1.5 text-[10px] opacity-70">({t.badge})</span>
              )}
              {t.id === 'suggestions' && hasUnreadSuggestions && (
                <span className="absolute -top-1 -right-1 w-2 h-2 rounded-full bg-accent-coral" />
              )}
              {t.id === 'conflicts' && hasUnresolvedConflicts && (
                <span className="absolute -top-1 -right-1 w-2 h-2 rounded-full bg-amber-400" />
              )}
            </button>
          ))}
          {tab === 'browse' && (
            <div className="flex gap-2 ml-auto">
              <input className="form-input text-xs py-1.5 w-40" placeholder="Search..." value={searchQ}
                onChange={e => setSearchQ(e.target.value)} onKeyDown={e => e.key === 'Enter' && doSearch()} />
              <button onClick={() => setShowAddModal(true)} className="btn-primary btn-sm">+ Add</button>
            </div>
          )}
          {tab === 'graph' && (
            <button onClick={() => doAddEntity()} className="btn-primary btn-sm ml-auto">+ Entity</button>
          )}
        </div>
      </div>

      {/* Category chips (browse) */}
      {tab === 'browse' && (
        <div className="flex gap-1.5 flex-wrap">
          {CATEGORIES.map(c => (
            <button key={c} onClick={() => filterByCat(c)}
              className={`text-[10px] px-2 py-1 rounded-lg border transition-colors ${
                catFilter === c
                  ? catColor(c) + ' border-current'
                  : 'bg-white/[0.02] border-glass-stroke text-text-tertiary hover:text-text-secondary'
              }`}>
              {c}
            </button>
          ))}
        </div>
      )}

      {/* ── Content ── */}
      <AnimatePresence mode="wait">
        <motion.div key={tab} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: 0.15 }}>
          {/* ──── Dashboard ──── */}
          {tab === 'dashboard' && (
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              <StatCard label="Total Items" value={dashboard?.total_items ?? 0} />
              <StatCard label="Pinned" value={dashboard?.pinned_items ?? 0} />
              <StatCard label="Suggestions" value={dashboard?.suggestions ?? 0} warn={suggestions.length > 0} />
              <StatCard label="Conflicts" value={dashboard?.conflicts ?? 0} warn={conflicts.length > 0} />
              {dashboard?.categories && Object.entries(dashboard.categories).length > 0 && (
                <div className="col-span-full card">
                  <h4 className="text-xs font-semibold text-text-secondary mb-2">By Category</h4>
                  <div className="flex gap-2 flex-wrap">
                    {Object.entries(dashboard.categories).map(([cat, cnt]) => (
                      <span key={cat} className={`chip text-[10px] ${catColor(cat)}`}>{cat} · {cnt}</span>
                    ))}
                  </div>
                </div>
              )}
              {dashboard?.recent && dashboard.recent.length > 0 && (
                <div className="col-span-full card">
                  <h4 className="text-xs font-semibold text-text-secondary mb-2">Recent</h4>
                  <div className="flex flex-col gap-1">
                    {dashboard.recent.map(r => (
                      <div key={r.id} className="flex items-center gap-2 py-1 text-[12px]">
                        <span className={`chip text-[8px] ${catColor(r.category)}`}>{r.category}</span>
                        <span className="text-text-secondary truncate">{r.short_summary || r.content}</span>
                        <span className="text-text-tertiary ml-auto whitespace-nowrap">{formatDate(r.created_at)}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* ──── Browse ──── */}
          {tab === 'browse' && (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
              {items.map(item => (
                <ItemCard key={item.id} item={item} onSelect={selectItem} onPin={doPin} onArchive={doArchive} onDelete={doDelete} />
              ))}
              {items.length === 0 && (
                <div className="col-span-full text-center py-12 text-text-tertiary italic text-sm">
                  No memory items yet. Click &quot;+ Add&quot; to store something.
                </div>
              )}
            </div>
          )}

          {/* ──── Graph ──── */}
          {tab === 'graph' && (
            <div className="flex flex-col gap-4">
              {/* Add entity */}
              <div className="card">
                <h4 className="text-xs font-semibold text-text-secondary mb-2">Add Entity</h4>
                <div className="flex gap-2 max-md:flex-col">
                  <input className="form-input flex-1" placeholder="Name" value={newEntity.name}
                    onChange={e => setNewEntity({ ...newEntity, name: e.target.value })} />
                  <select className="form-select w-32" value={newEntity.kind}
                    onChange={e => setNewEntity({ ...newEntity, kind: e.target.value })}>
                    <option value="person">Person</option>
                    <option value="project">Project</option>
                    <option value="org">Org</option>
                    <option value="tool">Tool</option>
                    <option value="event">Event</option>
                  </select>
                  <button onClick={doAddEntity} className="btn-primary">Add</button>
                </div>
              </div>
              {/* Add edge */}
              <div className="card">
                <h4 className="text-xs font-semibold text-text-secondary mb-2">Link Entities</h4>
                <div className="flex gap-2 max-md:flex-col">
                  <input className="form-input flex-1" placeholder="From" list="entity-list" value={newEdge.source}
                    onChange={e => setNewEdge({ ...newEdge, source: e.target.value })} />
                  <input className="form-input flex-1" placeholder="Relation (e.g. works_on)" value={newEdge.relation}
                    onChange={e => setNewEdge({ ...newEdge, relation: e.target.value })} />
                  <input className="form-input flex-1" placeholder="To" list="entity-list" value={newEdge.target}
                    onChange={e => setNewEdge({ ...newEdge, target: e.target.value })} />
                  <button onClick={doAddEdge} className="btn-primary">Link</button>
                </div>
                <datalist id="entity-list">
                  {entities.map(e => <option key={e.id} value={e.name} />)}
                </datalist>
              </div>
              {/* Entity list */}
              <div className="card">
                <h4 className="text-xs font-semibold text-text-secondary mb-2">Entities ({entities.length})</h4>
                <div className="flex flex-wrap gap-2">
                  {entities.map(e => (
                    <span key={e.id} className="group flex items-center gap-1 bg-white/[0.04] border border-glass-stroke rounded-xl px-3 py-1.5 text-[12px] text-text-secondary">
                      <span className="text-[10px] opacity-60">{e.kind}</span>
                      <span>{e.name}</span>
                      <button onClick={() => doDeleteEntity(e.id)}
                        className="opacity-0 group-hover:opacity-100 text-red-400/60 hover:text-red-400 text-[11px] ml-1">✕</button>
                    </span>
                  ))}
                  {entities.length === 0 && <p className="text-text-tertiary italic text-sm py-2">No entities yet.</p>}
                </div>
              </div>
              {/* Edge list */}
              {graph.edges.length > 0 && (
                <div className="card">
                  <h4 className="text-xs font-semibold text-text-secondary mb-2">Relationships ({graph.edges.length})</h4>
                  <div className="flex flex-wrap gap-2">
                    {graph.edges.map((e, i) => (
                      <span key={i} className="group flex items-center gap-1 bg-white/[0.04] border border-glass-stroke rounded-xl px-3 py-1.5 text-[12px] text-text-secondary">
                        <b className="text-text-primary">{e.source}</b>
                        <span className="text-accent-teal text-[10px]">—{e.relation_type}→</span>
                        <b className="text-text-primary">{e.target}</b>
                        <button onClick={() => removeMemoryV3Edge(e.id).then(() => load())}
                          className="opacity-0 group-hover:opacity-100 text-red-400/60 hover:text-red-400 text-[11px] ml-1">✕</button>
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* ──── Suggestions ──── */}
          {tab === 'suggestions' && (
            <div className="flex flex-col gap-3">
              {suggestions.length === 0 && (
                <div className="card text-center py-10 text-text-tertiary italic text-sm">
                  No pending suggestions. The AI will surface suggestions as it learns.
                </div>
              )}
              {suggestions.map(s => (
                <motion.div key={s.id} layout initial={{ opacity: 0, x: -10 }}
                  className="card border-l-2" style={{ borderLeftColor: s.confidence > 0.7 ? '#3BE0C0' : s.confidence > 0.4 ? '#7C5CFF' : '#666' }}>
                  <div className="flex items-start gap-2 mb-1.5">
                    <span className={`chip text-[9px] ${catColor(s.category)}`}>{s.category}</span>
                    <span className="text-[10px] text-text-tertiary">
                      {Math.round(s.confidence * 100)}% confidence
                    </span>
                    <span className="text-[10px] text-text-tertiary">{s.source_type}</span>
                  </div>
                  <p className="text-[13px] text-text-secondary">{s.content}</p>
                  {s.reason && <p className="text-[11px] text-text-tertiary mt-1 italic">💡 {s.reason}</p>}
                  <div className="flex gap-2 mt-3">
                    <button onClick={() => doAcceptSuggestion(s.id)} className="btn-primary btn-sm text-[11px]">
                      Accept
                    </button>
                    <button onClick={() => doRejectSuggestion(s.id)} className="btn btn-sm text-[11px]">
                      Dismiss
                    </button>
                  </div>
                </motion.div>
              ))}
            </div>
          )}

          {/* ──── Conflicts ──── */}
          {tab === 'conflicts' && (
            <div className="flex flex-col gap-3">
              {conflicts.length === 0 && (
                <div className="card text-center py-10 text-text-tertiary italic text-sm">
                  No unresolved conflicts. Memory is consistent.
                </div>
              )}
              {conflicts.map(c => (
                <motion.div key={c.id} layout initial={{ opacity: 0, x: -10 }}
                  className="card border-l-2 border-amber-400/50">
                  <p className="text-[13px] text-text-secondary">{c.description}</p>
                  <p className="text-[10px] text-text-tertiary mt-1">
                    Item A: {c.item_a_id} · Item B: {c.item_b_id}
                  </p>
                  <p className="text-[10px] text-text-tertiary">Created: {formatDate(c.created_at)}</p>
                  <div className="flex gap-2 mt-3">
                    <button onClick={() => doResolveConflict(c.id, 'resolved_a')}
                      className="btn btn-sm text-[11px]">Keep A</button>
                    <button onClick={() => doResolveConflict(c.id, 'resolved_b')}
                      className="btn btn-sm text-[11px]">Keep B</button>
                    <button onClick={() => doResolveConflict(c.id, 'merged')}
                      className="btn-primary btn-sm text-[11px]">Merge</button>
                    <button onClick={() => doResolveConflict(c.id, 'neither')}
                      className="btn btn-sm text-[11px]">Neither</button>
                  </div>
                </motion.div>
              ))}
            </div>
          )}

          {/* ──── Detail ──── */}
          {tab === 'detail' && (
            selectedItem ? (
              <div className="card max-w-2xl">
                <div className="flex items-start justify-between mb-3">
                  <div className="flex gap-2 flex-wrap">
                    <span className={`chip text-[10px] ${catColor(selectedItem.category)}`}>{selectedItem.category}</span>
                    {selectedItem.is_pinned === 1 && <span className="chip text-[10px] bg-white/5">Pinned</span>}
                    {selectedItem.is_archived === 1 && <span className="chip text-[10px] bg-red-500/10 text-red-300">Archived</span>}
                  </div>
                  <button onClick={() => setTab('browse')} className="text-text-tertiary hover:text-text-secondary text-[12px]">✕</button>
                </div>
                <p className="text-sm text-text-primary whitespace-pre-wrap">{selectedItem.content}</p>
                {selectedItem.short_summary && (
                  <p className="text-[12px] text-text-tertiary mt-2 italic">{selectedItem.short_summary}</p>
                )}
                <div className="grid grid-cols-2 gap-3 mt-4 text-[11px] text-text-tertiary">
                  <div>Importance: <b className="text-text-secondary">{selectedItem.importance}/5</b></div>
                  <div>Confidence: <b className="text-text-secondary">{Math.round(selectedItem.confidence * 100)}%</b></div>
                  <div>Source: <b className="text-text-secondary">{selectedItem.source}</b></div>
                  <div>Access count: <b className="text-text-secondary">{selectedItem.access_count}</b></div>
                  <div>Created: <b className="text-text-secondary">{formatDate(selectedItem.created_at)}</b></div>
                  <div>Updated: <b className="text-text-secondary">{formatDate(selectedItem.updated_at)}</b></div>
                  <div>Conversation ID: <b className="text-text-secondary">{selectedItem.origin_conversation_id || '—'}</b></div>
                  <div>Confirmed by user: <b className="text-text-secondary">{selectedItem.confirmed_by_user ? 'Yes' : 'No'}</b></div>
                </div>
                {selectedItem.tags?.length > 0 && (
                  <div className="flex gap-1.5 flex-wrap mt-3">
                    {selectedItem.tags.map(t => (
                      <span key={t} className="px-2 py-0.5 rounded-md bg-white/5 text-[10px] text-text-tertiary">{t}</span>
                    ))}
                  </div>
                )}
                {/* Linked entities */}
                {itemEntities.length > 0 && (
                  <div className="mt-4">
                    <h4 className="text-xs font-semibold text-text-secondary mb-1">Linked Entities</h4>
                    <div className="flex flex-wrap gap-1.5">
                      {itemEntities.map((e: any, i: number) => (
                        <span key={i} className="chip text-[10px] bg-white/5">
                          {e.name} <span className="opacity-60">· {e.relation}</span>
                        </span>
                      ))}
                    </div>
                  </div>
                )}
                {/* Linked refs */}
                {itemRefs.length > 0 && (
                  <div className="mt-3">
                    <h4 className="text-xs font-semibold text-text-secondary mb-1">Linked References</h4>
                    <div className="flex flex-wrap gap-1.5">
                      {itemRefs.map((r: any, i: number) => (
                        <span key={i} className="chip text-[10px] bg-white/5">
                          {r.ref_type} · {r.ref_id.slice(0, 8)}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
                {/* Actions */}
                <div className="flex gap-2 mt-4 pt-3 border-t border-glass-stroke">
                  <button onClick={() => doPin(selectedItem)} className="btn btn-sm text-[11px]">
                    {selectedItem.is_pinned ? 'Unpin' : 'Pin'}
                  </button>
                  <button onClick={() => doArchive(selectedItem)} className="btn btn-sm text-[11px]">
                    Archive
                  </button>
                  <button onClick={() => doDelete(selectedItem)} className="btn btn-sm text-[11px] text-red-400">
                    Delete
                  </button>
                </div>
              </div>
            ) : (
              <div className="card text-center py-10 text-text-tertiary italic text-sm">
                Select a memory item to view details.
              </div>
            )
          )}
        </motion.div>
      </AnimatePresence>

      {/* ─── Add item modal ─── */}
      <AnimatePresence>
        {showAddModal && (
          <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
            className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm"
            onClick={() => setShowAddModal(false)}>
            <motion.div initial={{ scale: 0.95 }} animate={{ scale: 1 }} exit={{ scale: 0.95 }}
              className="glass p-5 rounded-xl w-full max-w-lg mx-3"
              onClick={(e) => e.stopPropagation()}>
              <h3 className="text-sm font-semibold mb-3">New Memory Item</h3>
              <div className="flex flex-col gap-3">
                <div>
                  <label className="text-[10px] text-text-tertiary block mb-1">Category</label>
                  <select className="form-select" value={newItem.category}
                    onChange={e => setNewItem({ ...newItem, category: e.target.value })}>
                    {CATEGORIES.map(c => <option key={c} value={c}>{c}</option>)}
                  </select>
                </div>
                <div>
                  <label className="text-[10px] text-text-tertiary block mb-1">Content *</label>
                  <textarea className="form-textarea" rows={3} placeholder="What should I remember?"
                    value={newItem.content} onChange={e => setNewItem({ ...newItem, content: e.target.value })} />
                </div>
                <div>
                  <label className="text-[10px] text-text-tertiary block mb-1">Short summary (optional)</label>
                  <input className="form-input" placeholder="TL;DR"
                    value={newItem.short_summary} onChange={e => setNewItem({ ...newItem, short_summary: e.target.value })} />
                </div>
                <div>
                  <label className="text-[10px] text-text-tertiary block mb-1">Tags (comma-separated)</label>
                  <input className="form-input" placeholder="e.g. important, client, project-x"
                    value={newItem.tags} onChange={e => setNewItem({ ...newItem, tags: e.target.value })} />
                </div>
                <div className="flex gap-2 justify-end mt-2">
                  <button onClick={() => setShowAddModal(false)} className="btn btn-sm">Cancel</button>
                  <button onClick={doAddItem} className="btn-primary btn-sm">Save</button>
                </div>
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}

// ─── StatCard ────────────────────────────────────────────────────────────

function StatCard({ label, value, warn }: { label: string; value: number; warn?: boolean }) {
  return (
    <div className={`card ${warn ? 'ring-1 ring-amber-400/30' : ''}`}>
      <div className="text-[11px] text-text-tertiary">{label}</div>
      <div className={`text-2xl font-bold mt-0.5 ${warn ? 'text-amber-300' : 'text-text-primary'}`}>
        {value}
      </div>
    </div>
  )
}
