'use client'

import { useCallback, useEffect, useState } from 'react'
import { motion } from 'framer-motion'
import { getIntegrations, connectIntegration, disconnectIntegration, storeIntegrationToken, deleteIntegration } from '@/lib/api'
import type { Integration } from '@/lib/types'

interface IntegrationDef {
  id: string
  name: string
  icon: string
  description: string
  category: 'calendar' | 'mail' | 'messaging' | 'storage' | 'docs' | 'project' | 'social' | 'crm'
  color: string
  auth_type: 'oauth2' | 'api_key'
}

const INTEGRATION_DEFS: IntegrationDef[] = [
  { id: 'google-calendar', name: 'Google Calendar', icon: '📅', description: 'Sync events, meetings, and availability', category: 'calendar', color: '#4285F4', auth_type: 'oauth2' },
  { id: 'outlook-calendar', name: 'Outlook Calendar', icon: '📅', description: 'Microsoft 365 calendar sync', category: 'calendar', color: '#0078D4', auth_type: 'oauth2' },
  { id: 'gmail', name: 'Gmail', icon: '✉️', description: 'Read, compose, and manage emails', category: 'mail', color: '#EA4335', auth_type: 'oauth2' },
  { id: 'outlook-mail', name: 'Outlook Mail', icon: '✉️', description: 'Microsoft 365 email integration', category: 'mail', color: '#0078D4', auth_type: 'oauth2' },
  { id: 'whatsapp', name: 'WhatsApp', icon: '💬', description: 'Send and receive messages', category: 'messaging', color: '#25D366', auth_type: 'api_key' },
  { id: 'slack', name: 'Slack', icon: '💬', description: 'Channel messages and notifications', category: 'messaging', color: '#4A154B', auth_type: 'oauth2' },
  { id: 'discord', name: 'Discord', icon: '💬', description: 'Server messages and bot commands', category: 'messaging', color: '#5865F2', auth_type: 'oauth2' },
  { id: 'linkedin-msg', name: 'LinkedIn', icon: '💼', description: 'Messaging, posts, and profile', category: 'messaging', color: '#0A66C2', auth_type: 'oauth2' },
  { id: 'google-drive', name: 'Google Drive', icon: '📁', description: 'File access and management', category: 'storage', color: '#FBBC05', auth_type: 'oauth2' },
  { id: 'dropbox', name: 'Dropbox', icon: '📁', description: 'Cloud file storage and sharing', category: 'storage', color: '#0061FF', auth_type: 'oauth2' },
  { id: 'onedrive', name: 'OneDrive', icon: '☁️', description: 'Microsoft cloud file storage', category: 'storage', color: '#0078D4', auth_type: 'oauth2' },
  { id: 'google-docs', name: 'Google Docs', icon: '📝', description: 'Create and edit documents', category: 'docs', color: '#4285F4', auth_type: 'oauth2' },
  { id: 'office', name: 'Microsoft Office', icon: '📝', description: 'Word, Excel, PowerPoint integration', category: 'docs', color: '#D83B01', auth_type: 'oauth2' },
  { id: 'notion', name: 'Notion', icon: '📓', description: 'Knowledge base and documentation', category: 'docs', color: '#000000', auth_type: 'oauth2' },
  { id: 'jira', name: 'Jira', icon: '📋', description: 'Issue tracking and project management', category: 'project', color: '#0052CC', auth_type: 'oauth2' },
  { id: 'linear', name: 'Linear', icon: '📋', description: 'Issue tracking and sprints', category: 'project', color: '#5E6AD2', auth_type: 'oauth2' },
  { id: 'trello', name: 'Trello', icon: '📋', description: 'Card-based project management', category: 'project', color: '#0079BF', auth_type: 'oauth2' },
  { id: 'asana', name: 'Asana', icon: '📋', description: 'Task and project tracking', category: 'project', color: '#F06A6A', auth_type: 'oauth2' },
  { id: 'clickup', name: 'ClickUp', icon: '📋', description: 'Unified project management', category: 'project', color: '#7B68EE', auth_type: 'oauth2' },
  { id: 'github', name: 'GitHub', icon: '🐙', description: 'Repository management and automation', category: 'social', color: '#181717', auth_type: 'oauth2' },
  { id: 'salesforce', name: 'Salesforce', icon: '📊', description: 'CRM and sales pipeline', category: 'crm', color: '#00A1E0', auth_type: 'oauth2' },
  { id: 'hubspot', name: 'HubSpot', icon: '📊', description: 'CRM and marketing automation', category: 'crm', color: '#FF7A59', auth_type: 'oauth2' },
]

const CATEGORIES = [
  { id: 'all', label: 'All' },
  { id: 'calendar', label: 'Calendar' },
  { id: 'mail', label: 'Mail' },
  { id: 'messaging', label: 'Messaging' },
  { id: 'storage', label: 'Storage' },
  { id: 'docs', label: 'Docs' },
  { id: 'project', label: 'Project Mgmt' },
]

function statusLabel(def: IntegrationDef, integration?: Integration): string {
  if (!integration) return 'Connect'
  if (integration.status === 'connected') return 'Configure'
  if (integration.status === 'error') return 'Retry'
  return 'Connect'
}

export function IntegrationsView() {
  const [filter, setFilter] = useState('all')
  const [search, setSearch] = useState('')
  const [integrations, setIntegrations] = useState<Integration[]>([])
  const [loading, setLoading] = useState(true)
  const [connecting, setConnecting] = useState<string | null>(null)
  const [dialogIntegration, setDialogIntegration] = useState<IntegrationDef | null>(null)
  const [apiKeyInput, setApiKeyInput] = useState('')
  const [dialogError, setDialogError] = useState('')

  const load = useCallback(async () => {
    try {
      const data = await getIntegrations()
      setIntegrations(data.integrations)
    } catch (e) {
      console.error('Failed to load integrations', e)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  function getConnected(def: IntegrationDef): Integration | undefined {
    return integrations.find(i => i.provider === def.id)
  }

  async function handleConnect(def: IntegrationDef) {
    setConnecting(def.id)
    setDialogError('')
    try {
      const result = await connectIntegration(def.id, { auth_type: def.auth_type })
      setIntegrations(prev => {
        const existing = prev.findIndex(i => i.id === result.integration.id)
        if (existing >= 0) {
          const next = [...prev]
          next[existing] = result.integration
          return next
        }
        return [...prev, result.integration]
      })

      if (def.auth_type === 'oauth2' && result.authorize_url) {
        window.open(result.authorize_url, '_blank', 'noopener,noreferrer')
      } else if (def.auth_type === 'api_key') {
        setDialogIntegration(def)
        setApiKeyInput('')
      }
    } catch (e: any) {
      setDialogError(e.message || 'Connection failed')
    } finally {
      setConnecting(null)
    }
  }

  async function handleApiKeySubmit(def: IntegrationDef) {
    if (!apiKeyInput.trim()) return
    setConnecting(def.id)
    setDialogError('')
    try {
      const connected = getConnected(def)
      if (connected) {
        const result = await storeIntegrationToken(connected.id, apiKeyInput.trim())
        setIntegrations(prev => prev.map(i => i.id === result.integration.id ? result.integration : i))
      }
      setDialogIntegration(null)
      setApiKeyInput('')
    } catch (e: any) {
      setDialogError(e.message || 'Failed to store API key')
    } finally {
      setConnecting(null)
    }
  }

  async function handleDisconnect(def: IntegrationDef) {
    const connected = getConnected(def)
    if (!connected) return
    setConnecting(def.id)
    try {
      await disconnectIntegration(connected.id)
      setIntegrations(prev => prev.map(i =>
        i.id === connected.id ? { ...i, status: 'disconnected' as const, encrypted_token: '', refresh_token: '', error: '' } : i
      ))
    } catch (e: any) {
      setDialogError(e.message || 'Disconnect failed')
    } finally {
      setConnecting(null)
    }
  }

  async function handleRemove(def: IntegrationDef) {
    const connected = getConnected(def)
    if (!connected) return
    if (!confirm(`Remove ${def.name} permanently?`)) return
    setConnecting(def.id)
    try {
      await deleteIntegration(connected.id)
      setIntegrations(prev => prev.filter(i => i.id !== connected.id))
    } catch (e: any) {
      setDialogError(e.message || 'Remove failed')
    } finally {
      setConnecting(null)
    }
  }

  const filtered = INTEGRATION_DEFS.filter(d => {
    if (filter !== 'all' && d.category !== filter) return false
    if (search && !d.name.toLowerCase().includes(search.toLowerCase())) return false
    return true
  })

  return (
    <>
      {dialogError && (
        <div className="card border-accent-coral/30 bg-accent-coral/[0.05]">
          <div className="flex items-center justify-between">
            <span className="text-[13px] text-accent-coral">{dialogError}</span>
            <button onClick={() => setDialogError('')} className="text-accent-coral/60 hover:text-accent-coral text-sm">&times;</button>
          </div>
        </div>
      )}

      <div className="card">
        <div className="flex items-center gap-3 max-md:flex-col">
          <div className="flex-1 relative">
            <input
              className="form-input pl-9"
              placeholder="Search integrations..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <svg viewBox="0 0 24 24" className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 fill-text-tertiary">
              <path d="M15.5 14h-.79l-.28-.27A6.471 6.471 0 0 0 16 9.5 6.5 6.5 0 1 0 9.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14z" />
            </svg>
            <span className="chip absolute right-3 top-1/2 -translate-y-1/2 text-[9px]">{filtered.length}</span>
          </div>
        </div>
        <div className="flex gap-2 mt-3 flex-wrap">
          {CATEGORIES.map(c => (
            <button
              key={c.id}
              onClick={() => setFilter(c.id)}
              className={`px-3 py-1.5 rounded-xl text-xs font-medium transition-colors border ${
                filter === c.id
                  ? 'bg-brand-soft border-brand-400/30 text-white'
                  : 'bg-white/[0.03] border-glass-stroke text-text-tertiary hover:text-text-secondary'
              }`}
            >
              {c.label}
            </button>
          ))}
        </div>
      </div>

      {loading ? (
        <div className="card text-text-tertiary italic">Loading integrations…</div>
      ) : (
        <div className="grid grid-cols-2 gap-3 max-md:grid-cols-1">
          {filtered.map((def, i) => {
            const connected = getConnected(def)
            const isBusy = connecting === def.id
            const status = connected?.status || 'disconnected'
            return (
              <motion.div
                key={def.id}
                initial={{ opacity: 0, y: 12 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: i * 0.03, duration: 0.3 }}
                className={`plugin-card ${status === 'connected' ? 'plugin-card-connected' : status === 'error' ? 'border-accent-coral/30' : ''}`}
              >
                <div
                  className="plugin-icon"
                  style={{ background: `${def.color}15`, color: def.color }}
                >
                  {def.icon}
                </div>
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="text-[13px] font-semibold text-text-primary truncate">{def.name}</span>
                    {status === 'connected' && (
                      <span className="chip text-[8px] bg-accent-teal/10 text-accent-teal border-accent-teal/20">Connected</span>
                    )}
                    {status === 'error' && (
                      <span className="chip text-[8px] bg-accent-coral/10 text-accent-coral border-accent-coral/20">Error</span>
                    )}
                  </div>
                  <div className="text-[11px] text-text-tertiary mt-0.5 truncate">{def.description}</div>
                  <div className="text-[9px] text-text-tertiary/60 mt-1 uppercase tracking-wider">{def.category} · {def.auth_type}</div>
                  {status === 'error' && connected?.error && (
                    <div className="text-[9px] text-accent-coral/80 mt-1 truncate">{connected.error}</div>
                  )}
                </div>
                <div className="flex flex-col gap-1">
                  {status === 'connected' ? (
                    <>
                      <button
                        onClick={() => handleDisconnect(def)}
                        disabled={isBusy}
                        className="btn-sm bg-accent-teal/10 text-accent-teal border-accent-teal/20 hover:bg-accent-teal/20 min-w-[80px]"
                      >
                        {isBusy ? '…' : 'Disconnect'}
                      </button>
                      <button
                        onClick={() => handleRemove(def)}
                        disabled={isBusy}
                        className="btn-sm bg-transparent text-text-tertiary border-glass-stroke hover:text-accent-coral hover:border-accent-coral/30 min-w-[80px] text-[10px]"
                      >
                        Remove
                      </button>
                    </>
                  ) : (
                    <button
                      onClick={() => handleConnect(def)}
                      disabled={isBusy}
                      className={`btn-sm min-w-[80px] ${
                        isBusy ? 'opacity-50' : ''
                      }`}
                    >
                      {isBusy ? 'Connecting…' : statusLabel(def, connected)}
                    </button>
                  )}
                </div>
              </motion.div>
            )
          })}
        </div>
      )}

      {dialogIntegration?.auth_type === 'api_key' && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm" onClick={() => setDialogIntegration(null)}>
          <div className="glass p-6 rounded-2xl w-full max-w-md mx-4" onClick={e => e.stopPropagation()}>
            <div className="flex items-center justify-between mb-4">
              <h3 className="font-display font-bold text-white">Connect {dialogIntegration.name}</h3>
              <button onClick={() => setDialogIntegration(null)} className="text-text-tertiary hover:text-white text-lg">&times;</button>
            </div>
            <p className="text-text-secondary text-[13px] mb-4">Enter your API key or webhook URL to connect.</p>
            <input
              className="form-input mb-3"
              placeholder="Paste your API key…"
              value={apiKeyInput}
              onChange={(e) => setApiKeyInput(e.target.value)}
              autoFocus
              onKeyDown={(e) => e.key === 'Enter' && handleApiKeySubmit(dialogIntegration)}
            />
            {dialogError && <p className="text-accent-coral text-[12px] mb-3">{dialogError}</p>}
            <div className="flex gap-2 justify-end">
              <button onClick={() => setDialogIntegration(null)} className="btn-sm bg-white/[0.05] border-glass-stroke">Cancel</button>
              <button
                onClick={() => handleApiKeySubmit(dialogIntegration)}
                disabled={!apiKeyInput.trim() || connecting === dialogIntegration.id}
                className="btn-sm"
              >
                {connecting === dialogIntegration.id ? 'Saving…' : 'Connect'}
              </button>
            </div>
          </div>
        </div>
      )}

      <div className="card">
        <div className="card-head">
          <h3 className="card-title">Integration Architecture</h3>
          <span className="chip">plugin system</span>
        </div>
        <p className="text-text-secondary text-[13px] leading-relaxed">
          Each integration is a self-contained module implementing a standard interface:
          authenticate, connect, sync, and transform data into the unified internal format.
          Tokens are encrypted at rest and never exposed to the client.
        </p>
        <div className="grid grid-cols-3 gap-3 mt-4 max-md:grid-cols-1">
          {[
            'OAuth 2.0 / API Key auth with encrypted token storage',
            'Bidirectional sync engine with refresh token rotation',
            'Unified data model across all providers',
          ].map((feature, i) => (
            <div key={i} className="bg-white/[0.03] border border-glass-stroke rounded-xl p-3">
              <div className="text-[12px] font-semibold text-accent-teal mb-1">
                {['Auth', 'Sync', 'Data'][i]}
              </div>
              <div className="text-[11px] text-text-tertiary">{feature}</div>
            </div>
          ))}
        </div>
      </div>
    </>
  )
}
