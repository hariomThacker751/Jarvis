import type {
  AppState, TaskData, PlanData, Draft, JobRun,
  HITLRequest, Idea, BrowserCapabilities, LogEntry,
  Task,
} from './types'

const BASE = process.env.NEXT_PUBLIC_API_URL || ''

async function api<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const opts: RequestInit = {
    method,
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      'Cache-Control': 'no-cache, no-store, must-revalidate',
      Pragma: 'no-cache',
      Expires: '0',
    },
    cache: 'no-store',
  }
  if (body !== undefined) opts.body = JSON.stringify(body)
  const res = await fetch(`${BASE}${path}`, opts)
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.detail || `${res.status} ${res.statusText}`)
  return data as T
}

// --- State ---
export const getState = () => api<AppState>('/api/state')
export const getLogs = () => api<{ logs: LogEntry[] }>('/api/logs')
export const getHealth = () => api<{ status: string }>('/health')

// --- Tasks ---
export const getTasks = () => api<TaskData>('/api/tasks')
export const addTask = (task: Partial<Task>) =>
  api<Task>('/api/tasks/add', 'POST', task)
export const commandTask = (command: string) =>
  api<{ status: string; message: string }>('/api/tasks/command', 'POST', { command })
export const updateTaskStatus = (id: string, status: string) =>
  api<Task>(`/api/tasks/${id}/status`, 'PATCH', { status })
export const updateTask = (id: string, data: Partial<Task>) =>
  api<Task>(`/api/tasks/${id}`, 'PATCH', data)
export const deleteTask = (id: string) =>
  api<void>(`/api/tasks/${id}`, 'DELETE')
export const getTaskSummary = () =>
  api<{ streak: number; completed_today: number; total_active: number; completed_this_week: number }>('/api/tasks/summary')
export const getPlan = () => api<PlanData>('/api/tasks/plan')
export const regeneratePlan = () =>
  api<PlanData>('/api/tasks/plan', 'POST')

// --- Jobs ---
export const startJobRun = (target_role: string, locations: string[]) =>
  api<{ status: string; run_id: string }>('/api/jobs/apply', 'POST', { target_role, locations })

// --- Social ---
export const draftPost = (topic: string) =>
  api<{ status: string; draft_id: string }>('/api/socials/draft', 'POST', { topic })
export const approveDraft = (draftId: string, approved: boolean, post_text?: string) =>
  api<{ status: string }>(`/api/socials/${draftId}/approve`, 'POST', { approved, post_text })

// --- HITL ---
export const answerHITL = (request_id: string, answer: string) =>
  api<{ status: string }>('/api/hitl/answer', 'POST', { request_id, answer })

// --- Ideas ---
export const getIdeas = () => api<{ ideas: Idea[] }>('/api/ideas')
export const addIdea = (idea: string) =>
  api<Idea>('/api/ideas', 'POST', { idea })
export const deleteIdea = (id: string) =>
  api<void>(`/api/ideas/${id}`, 'DELETE')

// --- Browser ---
export const getBrowserCapabilities = () =>
  api<BrowserCapabilities>('/api/browser/capabilities')
export const executeBrowserCommand = (command: string, execute = true) =>
  api<any>('/api/browser/command', 'POST', { command, execute })
export const clearBrowserRecents = () =>
  api<void>('/api/browser/recents', 'DELETE')

// --- Tone ---
export const getToneSamples = () =>
  api<{ samples: string[]; count: number }>('/api/tone/samples')
export const feedToneSamples = (samples: string[]) =>
  api<{ added: number; total: number }>('/api/tone/feed', 'POST', { samples })
export const clearToneSamples = () =>
  api<void>('/api/tone/clear', 'DELETE')

// --- Smart Input ---
export const parseText = (text: string) =>
  api<{ tasks: any[]; dates: any[]; summary: string }>('/api/parse', 'POST', { text })

// --- Ghostwriter ---
export const generatePost = (story?: string, topic?: string, style = 'viral') =>
  api<{ post_id: string; post_text: string; status: string }>('/api/posts/generate', 'POST', { story, topic, style })

// --- Image ---
export const generateImage = (prompt: string) =>
  api<{ image_url: string }>('/api/posts/image', 'POST', { prompt })

// --- Memory ---
export const getMemory = () =>
  api<any>('/api/memory')
export const getMemoryContext = () =>
  api<{ context: string }>('/api/memory/context')



// ===========================================================================
// Phase 1+2+3: unified Brain APIs (command, home, plan, delegations, inbox,
// notifications, memory v2, calendar, system control)
// ===========================================================================
import type {
  CommandResult, Briefing, UnifiedPlan, Delegation, Notification,
  InboxData, CalendarEvent, SystemStatus,
} from './types'

// --- Command palette ---
export const runCommand = (text: string) =>
  api<CommandResult>('/api/command', 'POST', { text })

// --- Home briefing ---
export const getBriefing = () => api<Briefing>('/api/home/briefing')

// --- Unified plan ---
export const getUnifiedPlan = () => api<UnifiedPlan>('/api/plan/unified')

// --- Delegations ---
export const getDelegations = () =>
  api<{ delegations: Delegation[] }>('/api/delegations')
export const getDelegation = (id: string) =>
  api<Delegation>(`/api/delegations/${id}`)
export const createDelegation = (goal: string, type = 'general') =>
  api<Delegation>('/api/delegations', 'POST', { goal, type })
export const cancelDelegation = (id: string) =>
  api<{ status: string }>(`/api/delegations/${id}/cancel`, 'POST')

// --- Inbox ---
export const getInbox = () => api<InboxData>('/api/inbox')
export const resolveApproval = (id: string, approved: boolean, answer = '') =>
  api<{ status: string }>(`/api/inbox/approvals/${id}`, 'POST', { approved, answer })

// --- Notifications (Proactive Engine) ---
export const getNotifications = (includeDismissed = false) =>
  api<{ notifications: Notification[]; count: number }>(
    `/api/notifications?include_dismissed=${includeDismissed}`)
export const dismissNotification = (id: string) =>
  api<{ status: string }>(`/api/notifications/${id}/dismiss`, 'POST')
export const markNotificationsSeen = () =>
  api<{ marked: number }>('/api/notifications/seen', 'POST')
export const runProactiveScan = () =>
  api<{ surfaced: number; notifications: Notification[]; paused: boolean }>(
    '/api/proactive/scan', 'POST')

// --- Memory v2 ---
export const getMemoryV2Context = (q = '') =>
  api<{ query: string; context: string; snapshot: Record<string, number> }>(
    `/api/memory/v2/context?q=${encodeURIComponent(q)}`)
export const getMemoryFacts = () =>
  api<{ facts: { fact: string; category: string }[] }>('/api/memory/v2/facts')
export const getMemoryEntities = () =>
  api<{ entities: { name: string; kind: string }[] }>('/api/memory/v2/entities')

// --- Calendar ---
export const getCalendar = () =>
  api<{ events: CalendarEvent[] }>('/api/calendar')
export const addCalendarEvent = (e: { title: string; start: string; end?: string; location?: string; notes?: string }) =>
  api<{ event: CalendarEvent }>('/api/calendar', 'POST', e)
export const deleteCalendarEvent = (id: string) =>
  api<void>(`/api/calendar/${id}`, 'DELETE')

// --- System control (kill switch) ---
export const getSystemStatus = () => api<SystemStatus>('/api/system/status')
export const pauseSystem = () => api<{ paused: boolean }>('/api/system/pause', 'POST')
export const resumeSystem = () => api<{ paused: boolean }>('/api/system/resume', 'POST')


// ===========================================================================
// Phase 4 client: automations, goals/projects, relationship graph, backup, audit
// ===========================================================================
import type { Automation, Project, MemoryGraph, AuditEntry } from './types'

export const getAutomations = () =>
  api<{ automations: Automation[] }>('/api/automations')
export const createAutomation = (a: { name: string; trigger: string; action: string; params?: any }) =>
  api<Automation>('/api/automations', 'POST', { params: {}, ...a })
export const toggleAutomation = (id: string) =>
  api<{ enabled: boolean }>(`/api/automations/${id}/toggle`, 'POST')
export const runAutomation = (id: string) =>
  api<any>(`/api/automations/${id}/run`, 'POST')
export const deleteAutomation = (id: string) =>
  api<void>(`/api/automations/${id}`, 'DELETE')

export const getProjects = () => api<{ projects: Project[] }>('/api/projects')
export const createProject = (p: { name: string; goal?: string; milestones?: string[] }) =>
  api<Project>('/api/projects', 'POST', p)
export const updateProject = (id: string, data: { status?: string; goal?: string; milestones?: string[] }) =>
  api<Project>(`/api/projects/${id}`, 'PATCH', data)
export const deleteProject = (id: string) => api<void>(`/api/projects/${id}`, 'DELETE')

export const getMemoryGraph = () => api<MemoryGraph>('/api/memory/v2/graph')
export const linkEntities = (from_name: string, to_name: string, relation: string, note = '') =>
  api<{ graph: MemoryGraph }>('/api/memory/v2/link', 'POST', { from_name, to_name, relation, note })

export const importCalendar = (ics: string) =>
  api<{ parsed: number; added: number; updated: number }>('/api/calendar/import', 'POST', { ics })

// --- Integrations (connected accounts) ---
import type { Integration, IntegrationsData } from './types'

export const getIntegrations = () =>
  api<IntegrationsData>('/api/integrations')

export const connectIntegration = (provider: string, opts: { connection_name?: string; auth_type?: string; api_key?: string; scopes?: string }) =>
  api<{ status: string; integration: Integration; authorize_url?: string }>(
    `/api/integrations/${provider}/connect`, 'POST', opts)

export const integrationOAuthCallback = (provider: string, code: string, state: string) =>
  api<{ status: string; integration: Integration }>(
    `/api/integrations/${provider}/callback`, 'POST', { code, state })

export const disconnectIntegration = (id: string) =>
  api<{ status: string }>(`/api/integrations/${id}/disconnect`, 'POST')

export const storeIntegrationToken = (id: string, api_key: string) =>
  api<{ status: string; integration: Integration }>(
    `/api/integrations/${id}/token`, 'POST', { api_key })

export const deleteIntegration = (id: string) =>
  api<void>(`/api/integrations/${id}`, 'DELETE')

export const runDelegation = (id: string) =>
  api<{ status: string }>(`/api/delegations/${id}/run`, 'POST')

export const getAudit = (limit = 100) =>
  api<{ audit: AuditEntry[] }>(`/api/system/audit?limit=${limit}`)

export const exportBackup = (passphrase: string) =>
  api<{ token: string; bytes: number }>('/api/backup/export', 'POST', { passphrase })
export const importBackup = (token: string, passphrase: string) =>
  api<{ status: string; report: Record<string, number> }>('/api/backup/import', 'POST', { token, passphrase })


// ===========================================================================
// v3 Memory System API
// ===========================================================================
import type {
  MemoryItemV3, EntityNodeV3, EntityEdgeV3, EntityGraphV3,
  MemorySuggestionV3, MemoryConflictV3, MemoryDashboardV3,
} from './types'

// --- Dashboard ---
export const getMemoryV3Dashboard = () =>
  api<MemoryDashboardV3>('/api/v3/memory/dashboard')

// --- Items (CRUD) ---
export const getMemoryV3Items = (opts?: {
  category?: string; pinned_only?: boolean; archived?: boolean;
  limit?: number; offset?: number;
}) => {
  const p = new URLSearchParams()
  if (opts?.category) p.set('category', opts.category)
  if (opts?.pinned_only) p.set('pinned_only', 'true')
  if (opts?.archived) p.set('archived', 'true')
  if (opts?.limit) p.set('limit', String(opts.limit))
  if (opts?.offset) p.set('offset', String(opts.offset))
  const qs = p.toString()
  return api<{ items: MemoryItemV3[] }>(`/api/v3/memory/items${qs ? '?' + qs : ''}`)
}

export const createMemoryV3Item = (data: {
  content: string; category?: string; short_summary?: string;
  subcategory?: string; tags?: string; importance?: number;
  confidence?: number; source?: string;
}) => api<{ item: MemoryItemV3 }>('/api/v3/memory/items', 'POST', data)

export const getMemoryV3Item = (id: string) =>
  api<{ item: MemoryItemV3 }>(`/api/v3/memory/items/${id}`)

export const updateMemoryV3Item = (id: string, data: Partial<{
  content: string; short_summary: string; category: string;
  subcategory: string; tags: string; importance: number;
  confidence: number; is_pinned: number; is_archived: number;
  confirmed_by_user: number;
}>) => api<{ item: MemoryItemV3 }>(`/api/v3/memory/items/${id}`, 'PATCH', data)

export const deleteMemoryV3Item = (id: string) =>
  api<{ status: string }>(`/api/v3/memory/items/${id}`, 'DELETE')

export const searchMemoryV3 = (q: string, limit = 50) =>
  api<{ items: MemoryItemV3[] }>(`/api/v3/memory/search?q=${encodeURIComponent(q)}&limit=${limit}`)

export const pinMemoryV3Item = (id: string) =>
  api<{ item: MemoryItemV3 }>(`/api/v3/memory/items/${id}/pin`, 'POST')
export const unpinMemoryV3Item = (id: string) =>
  api<{ item: MemoryItemV3 }>(`/api/v3/memory/items/${id}/unpin`, 'POST')
export const archiveMemoryV3Item = (id: string) =>
  api<{ item: MemoryItemV3 }>(`/api/v3/memory/items/${id}/archive`, 'POST')

// --- Entities ---
export const getMemoryV3Entities = (kind?: string) =>
  api<{ entities: EntityNodeV3[] }>(`/api/v3/memory/entities${kind ? '?kind=' + kind : ''}`)

export const upsertMemoryV3Entity = (data: { name: string; kind?: string; attributes?: Record<string, any> }) =>
  api<{ entity: EntityNodeV3 }>('/api/v3/memory/entities', 'POST', data)

export const getMemoryV3Entity = (id: string) =>
  api<{ entity: EntityNodeV3 }>(`/api/v3/memory/entities/${id}`)

export const deleteMemoryV3Entity = (id: string) =>
  api<{ status: string }>(`/api/v3/memory/entities/${id}`, 'DELETE')

export const getMemoryV3EntityItems = (id: string) =>
  api<{ items: MemoryItemV3[] }>(`/api/v3/memory/entities/${id}/items`)

// --- Graph ---
export const getMemoryV3Graph = () =>
  api<EntityGraphV3>('/api/v3/memory/graph')

export const addMemoryV3Edge = (data: {
  source_id: string; target_id: string; relation_type?: string;
  weight?: number; note?: string;
}) => api<{ edge: EntityEdgeV3 }>('/api/v3/memory/graph/edges', 'POST', data)

export const removeMemoryV3Edge = (id: number) =>
  api<{ status: string }>(`/api/v3/memory/graph/edges/${id}`, 'DELETE')

// --- Suggestions ---
export const getMemoryV3Suggestions = (status = 'pending', limit = 50) =>
  api<{ suggestions: MemorySuggestionV3[] }>(
    `/api/v3/memory/suggestions?status=${status}&limit=${limit}`)

export const acceptMemoryV3Suggestion = (id: string) =>
  api<{ item: MemoryItemV3 }>(`/api/v3/memory/suggestions/${id}/accept`, 'POST')

export const rejectMemoryV3Suggestion = (id: string) =>
  api<{ status: string }>(`/api/v3/memory/suggestions/${id}/reject`, 'POST')

// --- Conflicts ---
export const getMemoryV3Conflicts = (unresolvedOnly = true) =>
  api<{ conflicts: MemoryConflictV3[] }>(
    `/api/v3/memory/conflicts?unresolved_only=${unresolvedOnly}`)

export const resolveMemoryV3Conflict = (id: string, resolution: string) =>
  api<{ status: string }>(`/api/v3/memory/conflicts/${id}/resolve`, 'POST', { resolution })

// --- Linked refs ---
export const getMemoryV3ItemEntities = (id: string) =>
  api<{ entities: { id: string; name: string; kind: string; relation: string }[] }>(
    `/api/v3/memory/items/${id}/entities`)

export const getMemoryV3ItemRefs = (id: string) =>
  api<{ refs: { ref_type: string; ref_id: string; created_at: string }[] }>(
    `/api/v3/memory/items/${id}/refs`)

export const linkMemoryV3Ref = (memoryId: string, refType: string, refId: string) =>
  api<{ status: string }>(`/api/v3/memory/items/${memoryId}/refs`, 'POST', { ref_type: refType, ref_id: refId })

export const unlinkMemoryV3Ref = (memoryId: string, refType: string, refId: string) =>
  api<{ status: string }>(`/api/v3/memory/items/${memoryId}/refs/${refType}/${refId}`, 'DELETE')

// ===========================================================================
// Jarvis AI Chief of Staff API
// ===========================================================================
import type {
  JarvisConversation, JarvisConversationDetail,
  JarvisPermissions, VoicePreferences, VoiceOptions,
  OnboardingState, JarvisState,
} from './types'

export const jarvisChat = (message: string, conversationId?: string, signal?: AbortSignal): Promise<Response> => {
  return fetch(`${BASE}/api/jarvis/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, conversation_id: conversationId }),
    credentials: 'same-origin',
    signal,
  })
}

export const getJarvisConversations = () =>
  api<{ conversations: JarvisConversation[] }>('/api/jarvis/conversations')

export const getJarvisConversation = (id: string) =>
  api<JarvisConversationDetail>(`/api/jarvis/conversations/${id}`)

export const deleteJarvisConversation = (id: string) =>
  api<{ status: string }>(`/api/jarvis/conversations/${id}`, 'DELETE')

export const getJarvisVoicePreferences = () =>
  api<VoicePreferences>('/api/jarvis/voice/preferences')

export const updateJarvisVoicePreferences = (prefs: Partial<VoicePreferences>) =>
  api<VoicePreferences>('/api/jarvis/voice/preferences', 'POST', prefs)

export const getJarvisVoices = () =>
  api<VoiceOptions>('/api/jarvis/voice/voices')

export const speakJarvis = (text: string, overrides?: Partial<VoicePreferences>) =>
  api<{ audio: string }>('/api/jarvis/voice/speak', 'POST', { text, ...overrides })

export const transcribeJarvisVoice = (audio: string, mime_type: string) =>
  api<{ transcript: string }>('/api/jarvis/voice/transcribe', 'POST', { audio, mime_type })

export const getJarvisPermissions = () =>
  api<JarvisPermissions>('/api/jarvis/permissions')

export const updateJarvisPermissions = (permissions: Record<string, { allowed?: boolean; require_approval?: boolean }>) =>
  api<JarvisPermissions>('/api/jarvis/permissions', 'POST', { permissions })

export const updateJarvisPermission = (toolName: string, data: { allowed?: boolean; require_approval?: boolean }) =>
  api<{ permission: any }>(`/api/jarvis/permissions/${toolName}`, 'PATCH', data)

export const getJarvisOnboarding = () =>
  api<{ onboarding: OnboardingState; steps: string[] }>('/api/jarvis/onboarding')

export const startJarvisOnboarding = () =>
  api<{ onboarding: OnboardingState }>('/api/jarvis/onboarding/start', 'POST')

export const completeJarvisOnboardingStep = (step: string) =>
  api<{ onboarding: OnboardingState }>(`/api/jarvis/onboarding/step/${step}`, 'POST')

export const advanceJarvisOnboarding = () =>
  api<{ onboarding: OnboardingState }>('/api/jarvis/onboarding/advance', 'POST')

export const finishJarvisOnboarding = () =>
  api<{ onboarding: OnboardingState }>('/api/jarvis/onboarding/finish', 'POST')

export const resetJarvisOnboarding = () =>
  api<{ onboarding: OnboardingState }>('/api/jarvis/onboarding/reset', 'POST')

export const getJarvisState = () =>
  api<JarvisState>('/api/jarvis/state')
