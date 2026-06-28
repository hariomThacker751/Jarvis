export interface Task {
  id: string
  task: string
  due_date?: string
  priority: 'high' | 'medium' | 'low'
  status: 'todo' | 'in_progress' | 'done'
  notes?: string
  created_at: string
  completed_at?: string
  rolled_over?: boolean
}

export interface TaskData {
  timeline: {
    overdue: Task[]
    today: Task[]
    upcoming: Task[]
    no_date: Task[]
  }
  kanban: {
    todo: Task[]
    in_progress: Task[]
    done: Task[]
  }
  all_active: Task[]
}

export interface PlanDay {
  date: string
  tasks: { task: string }[]
}

export interface PlanData {
  days: PlanDay[]
}

export interface Draft {
  id: string
  topic?: string
  draft_text?: string
  status: string
  created_at: string
  updated_at?: string
  error?: string
  edited?: boolean
  style?: string
  source?: string
}

export interface JobRun {
  id: string
  target_role: string
  locations: string[]
  status: string
  created_at: string
  updated_at?: string
  result?: string
  error?: string
  type: 'job_apply'
}

export interface HITLRequest {
  request_id: string
  question: string
  context?: string
  category?: string
  status: string
  created_at: string
  answered_at?: string
  answer?: string
}

export interface Idea {
  id: string
  idea: string
  created_at: string
}

export interface AppState {
  runs: Record<string, JobRun>
  drafts: Record<string, Draft>
  hitl: Record<string, HITLRequest>
  llm_provider: string
  browser_use_available: boolean
  use_n8n: boolean
  tone_samples: number
  paused?: boolean
}

export interface BrowserCapabilities {
  site_shortcuts: string[]
  search_aliases: string[]
  actions: string[]
  cheatsheet: { command: string; desc: string; example: string }[]
  playwright_available: boolean
  recents?: BrowserRecent[]
}

export interface BrowserRecent {
  command: string
  action: string
  url: string
  ok?: boolean
}

export interface LogEntry {
  ts: string
  level: string
  message: string
}

export interface SSEEvent {
  type: string
  data: any
  ts: string
}



// ===========================================================================
// Phase 1+2+3 types (the unified Brain surfaces). NOTE: the new backend APIs
// return core-model task dicts whose title lives under `title` (not `task`).
// ===========================================================================
export interface CoreTask {
  id: string
  title: string
  status: string
  priority: string
  due_date?: string | null
  notes?: string
  created_at?: string
  completed_at?: string | null
}

export interface CalendarEvent {
  id: string
  title: string
  start: string
  end?: string | null
  location?: string
  notes?: string
  attendees?: string[]
}

export interface Notification {
  id: string
  title: string
  kind: 'reminder' | 'briefing' | 'followup' | 'nudge' | 'risk' | string
  body: string
  ref_type: string
  ref_id: string
  status: 'new' | 'seen' | 'dismissed' | string
  priority: string
  ts: string
  created_at: string
}

export interface CommandResult {
  route: string
  ok: boolean
  message: string
  data?: any
}

export interface Briefing {
  greeting: string
  date: string
  top_3: CoreTask[]
  deadlines: CoreTask[]
  overdue: CoreTask[]
  needs_you: any[]
  handled: { tasks_completed_today: CoreTask[]; delegations_done: Delegation[] }
  suggested_next_actions: string[]
  counts: Record<string, number>
  notifications?: Notification[]
  memory?: Record<string, number>
}

export interface PlanDayEntry {
  date: string
  weekday: string
  tasks: CoreTask[]
  events: CalendarEvent[]
}

export interface UnifiedPlan {
  generated_at: string
  today: string
  day: { date: string; tasks: CoreTask[]; events: CalendarEvent[] }
  week: PlanDayEntry[]
  horizon: CoreTask[]
  backlog: CoreTask[]
  counts: Record<string, number>
}

export interface DelegationStep {
  n: number
  thought: string
  tool: string
  args?: string
  observation: string
  ok: boolean
  ts: string
}

export interface Delegation {
  id: string
  goal: string
  type: string
  status: string
  final_answer?: string
  error?: string
  created_at: string
  updated_at?: string
  steps?: DelegationStep[]
}

export interface Approval {
  id: string
  action: string
  category: string
  question: string
  context?: string
  status: string
  created_at: string
}

export interface InboxData {
  approvals: Approval[]
  hitl: HITLRequest[]
  count: number
}

export interface SystemStatus {
  paused: boolean
  cpu: string
  ram: string
  temp: string
  uptime: string
  audit: { ts: string; actor: string; action: string; target: string; outcome: string; detail: string }[]
  pending_approvals: Approval[]
}


// ===========================================================================
// Phase 4 types
// ===========================================================================
export interface Automation {
  id: string
  name: string
  trigger: string
  action: string
  params: Record<string, any>
  enabled: boolean
  last_run?: string | null
  created_at: string
}

export interface Project {
  id: string
  name: string
  goal: string
  status: string
  created_at: string
  updated_at?: string | null
  meta?: { milestones?: string[] }
}

export interface GraphNode { id: string; name: string; kind: string }
export interface GraphEdge { from: string; to: string; relation: string; note?: string }
export interface MemoryGraph { nodes: GraphNode[]; edges: GraphEdge[] }

export interface AuditEntry {
  id?: number
  ts: string
  actor: string
  action: string
  target: string
  outcome: string
  detail: string
}

export interface Integration {
  id: string
  provider: string
  connection_name: string
  status: 'disconnected' | 'connecting' | 'connected' | 'error'
  auth_type: 'oauth2' | 'api_key'
  scopes: string
  error: string
  created_at: string
  updated_at?: string | null
}

export interface IntegrationsData {
  integrations: Integration[]
}

// ===========================================================================
// v3 Memory System types
// ===========================================================================
export interface MemoryItemV3 {
  id: string
  content: string
  short_summary: string
  category: string
  subcategory: string
  tags: string[]
  importance: number
  confidence: number
  is_pinned: number
  is_archived: number
  source: string
  origin_conversation_id: string
  origin_message_index: number
  confirmed_by_user: number
  created_at: string
  updated_at: string
  last_accessed_at: string
  access_count: number
  meta: Record<string, any>
}

export interface EntityNodeV3 {
  id: string
  name: string
  kind: string
  attributes: Record<string, any>
  created_at: string
  updated_at: string
}

export interface EntityEdgeV3 {
  id: number
  source: string
  target: string
  source_id: string
  target_id: string
  relation_type: string
  weight: number
  note: string
}

export interface EntityGraphV3 {
  nodes: EntityNodeV3[]
  edges: EntityEdgeV3[]
}

export interface MemorySuggestionV3 {
  id: string
  content: string
  short_summary: string
  category: string
  reason: string
  source_type: string
  source_detail: Record<string, any>
  confidence: number
  status: string
  origin_conversation_id: string
  origin_message_index: number
  related_item_ids: string[]
  created_at: string
  reviewed_at: string
}

export interface MemoryConflictV3 {
  id: string
  item_a_id: string
  item_b_id: string
  description: string
  resolution: string
  created_at: string
  resolved_at: string
}

export interface MemoryDashboardV3 {
  total_items: number
  pinned_items: number
  categories: Record<string, number>
  suggestions: number
  conflicts: number
  recent: { id: string; content: string; short_summary: string; category: string; created_at: string }[]
}

// ===========================================================================
// Jarvis AI Chief of Staff types
// ===========================================================================

export interface JarvisMessage {
  id: string
  role: 'user' | 'assistant' | 'system' | 'tool'
  content: string
  tool_calls?: { tool: string; thought: string; ok: boolean }[]
  created_at: string
}

export interface JarvisConversation {
  id: string
  title: string
  message_count: number
  created_at: string
  updated_at: string
}

export interface JarvisConversationDetail {
  id: string
  title: string
  messages: JarvisMessage[]
  created_at: string
  updated_at: string
}

export interface ToolPermission {
  allowed: boolean
  require_approval: boolean
  category: string
}

export interface JarvisPermissions {
  permissions: Record<string, ToolPermission>
}

export interface VoicePreferences {
  model: string
  speaker: string
  language: string
  speed: number
  temperature: number
  style: string
  tone: string
  pitch: number
  response_length: string
  auto_confirm: boolean
  interrupt_enabled: boolean
  wake_phrase_enabled: boolean
  wake_phrase: string
  voice_input_mode: 'push_to_talk' | 'always_listen' | 'toggle'
  voice_output_enabled: boolean
}

export interface VoiceOptions {
  voices: Record<string, string>
  speakers: Record<string, string[]>
  styles: string[]
  available: boolean
}

export interface OnboardingState {
  completed: boolean
  current_step: string
  steps_completed: string[]
  started_at: string | null
  completed_at: string | null
}

export interface JarvisState {
  onboarding: OnboardingState
  voice_preferences: VoicePreferences
  permissions: Record<string, ToolPermission>
  conversation_count: number
}
