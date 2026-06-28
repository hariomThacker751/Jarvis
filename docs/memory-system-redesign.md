# Memory System Redesign v3.0

> **Author**: Principal Product Architect
> **Date**: 2026-06-27
> **Status**: Design Proposal — Pending Implementation Approval

---

## Table of Contents

1. [Executive Summary](#1-executive-summary)
2. [Problems with Current System](#2-problems-with-current-system)
3. [UX Pain Points](#3-ux-pain-points)
4. [Architectural Issues](#4-architectural-issues)
5. [Missing Capabilities](#5-missing-capabilities)
6. [Core Philosophy Shift](#6-core-philosophy-shift)
7. [Redesigned Information Architecture](#7-redesigned-information-architecture)
8. [Database Schema v3](#8-database-schema-v3)
9. [AI Workflows](#9-ai-workflows)
10. [Memory Center UX](#10-memory-center-ux)
11. [API Design](#11-api-design)
12. [Integration Map](#12-integration-map)
13. [Phased Implementation Roadmap](#13-phased-implementation-roadmap)

---

## 1. Executive Summary

The current Memory System v2 stores facts well but asks users to think like database administrators. Users must navigate to a separate page and manually perform CRUD operations. The AI does not proactively manage memory — it waits for explicit commands.

**The redesign transforms memory from a database management page into a living knowledge base** that the AI manages conversationally, with the Memory Center serving as a secondary review/search/organize interface.

### Key Design Decisions (confirmed)

| Decision | Chosen Approach | Rationale |
|----------|----------------|-----------|
| Memory extraction | Ask every time | Builds trust, prevents errors |
| Memory → Planning | Auto-create linked items | Reduces manual work |
| Memory relationships | Graph-based (typed edges) | Richer connections |
| Suggestion delivery | Inbox + inline | Covers all use cases |

---

## 2. Problems with Current System

### 2.1 Dual Memory Systems (V1 + V2)
- **V1** (`memory.py`): JSON file-based, onboarding flow, 14 questions, basic regex fact extraction
- **V2** (`core/brain.py`): SQLite-backed, `memory_facts`/`memory_entities`/`memory_events` tables, MemoryEngine with relevance scoring
- **Problem**: Two parallel systems with partial overlap. V1 handles onboarding, V2 handles ongoing. Neither is authoritative. Users and developers must understand both.

### 2.2 Memory Center is a CRUD Page
- Flat list of facts with a text input and "Add" button
- 18 hardcoded categories with no hierarchy
- No way to edit existing facts (delete + re-add only)
- No search across categories
- No visual indication of importance, freshness, or confidence
- No bulk operations

### 2.3 No Conversational Memory Training
- Users must navigate to /memory to add facts
- The AI never proactively asks "Should I remember that?"
- Chat-based `memory_store` intent exists but requires specific phrasing ("remember that...")
- No natural language extraction from ongoing conversation

### 2.4 Memory is Disconnected
- Memory lives in its own page and its own table
- No automatic links from memory → tasks, projects, deadlines
- Agent context (`AgentContext.relevant_memory`) is populated but never used for planning
- `memory_events` table collects data but nothing meaningful surfaces from it

### 2.5 No Intelligence Layer
- No conflict detection ("You said deadline is Aug 15 AND Sep 1")
- No deduplication (same fact can be stored 5 times)
- No pattern recognition ("You mention Growaxa frequently — create a project?")
- No suggestions ("3 facts unused for 30 days — archive?")
- No provenance tracking (origin conversation, last accessed, last modified)

### 2.6 Flat Entity Model
- `MemoryEntity` has a `relations` JSON field with a flat list
- No bidirectional graph traversal
- Entity-to-task/project/deadline links require manual setup
- No entity timelines ("Punit bhaiya started working on sales agent on July 1")

---

## 3. UX Pain Points

| Pain Point | User Says | Root Cause |
|------------|-----------|------------|
| "Where do I save this?" | After telling AI something important, user expects it to remember automatically | No conversational extraction |
| "I don't know what the AI knows" | No easy way to review all stored knowledge | Memory Center is basic CRUD |
| "Why does it remember that?" | Outdated or incorrect facts persist silently | No review/aging mechanism |
| "I told it twice but it forgot" | Memory is not deduplicated or merged | No intelligent merge |
| "Can it remember my preferences?" | User expects preference learning from conversation | No implicit extraction |
| "This is a database, not an assistant" | Memory Center feels like phpMyAdmin | No knowledge graph UX |
| "How do I fix what it knows?" | Editing a fact requires delete + re-add | No edit operation |
| "I don't want to go to another page" | Adding memory should happen in the chat | No inline memory prompts |

---

## 4. Architectural Issues

### 4.1 Fragmented Storage
Three memory tables (`memory_facts`, `memory_entities`, `memory_events`) plus V1 JSON file plus tasks/projects/notes tables all contain overlapping information with no cross-references.

### 4.2 No Provenance
Memory facts store `source` and `created_at` but not:
- Which conversation created them (`conversation_id`)
- Which message triggered the extraction
- Whether the user confirmed or the AI inferred
- When the fact was last accessed or used

### 4.3 Scoring is Weak
Current relevance scoring uses simple token overlap + confidence + recency decay. No:
- Semantic similarity (embeddings)
- Relationship graph traversal distance
- User interaction signals (pinned vs archived vs ignored)
- Cross-entity inference

### 4.4 Agent Memory is Static
`AgentContext.relevant_memory` is populated once at request start. No:
- Streaming updates as new facts are discovered
- Post-request memory consolidation
- Long-term agent memory (across conversations)

---

## 5. Missing Capabilities

- [ ] Edit memory facts (current: delete + re-add only)
- [ ] Merge duplicate facts
- [ ] Pin/archive importance control
- [ ] Semantic search (embeddings)
- [ ] Origin tracking (conversation + message)
- [ ] AI-suggested memories (pending approval)
- [ ] Conflict detection and resolution
- [ ] Pattern-based auto-categorization
- [ ] Memory → Project → Task → Deadline auto-linking
- [ ] Memory aging and archival
- [ ] Bulk operations (select, categorize, delete, export)
- [ ] Memory activity feed ("Today the AI learned 3 new things")
- [ ] Category management (create, rename, merge, color)
- [ ] Entity relationship graph visualization
- [ ] Memory usage analytics (most accessed, stale, etc.)

---

## 6. Core Philosophy Shift

```
CURRENT:
  User → Memory Center (CRUD page) → Database
  User → Chat (forget what they said) → No memory

TARGET:
  User ↔ AI (natural conversation) → Memory (automatic + confirmed)
  User → Memory Center (review/search/organize) → Database
  Memory → Planning → Tasks → Calendar → Research → Chat
```

### Three Memory Modes

| Mode | Description | Example |
|------|-------------|---------|
| **Explicit** | User directly tells AI to remember | "Remember I prefer concise responses" |
| **Implicit** | AI detects important info, asks to save | "Should I remember that your startup is called Growaxa?" |
| **Derived** | AI infers patterns from stored facts | "I notice you have 3 hackathons. Want me to create a category?" |

### Design Principles

1. **Conversation First, Configuration Second** — Memory management happens in chat. The Memory Center is for review.
2. **Ask Before Remembering** — AI always confirms before saving anything (builds trust, prevents errors).
3. **Everything Connects** — A memory about a project deadline auto-creates the project, task, and calendar entry.
4. **Knowledge as a Graph** — Facts are nodes, relationships are edges. Navigation reveals connected context.
5. **AI Proactively Improves** — The AI suggests merges, detects conflicts, archives stale data without being asked.

---

## 7. Redesigned Information Architecture

### 7.1 Memory Items (Unified)

Everything becomes a **MemoryItem** — the single source of truth for what the AI knows.

```
MemoryItem
├── content          (the fact/knowledge, e.g. "Growaxa is a SaaS startup")
├── short_summary    (AI-generated 10-word summary for cards)
├── category         (personal | goal | project | contact | preference | habit | ...)
├── subcategory      (optional refinement)
├── tags[]           (user-defined or AI-suggested)
│
├── importance       (0-5, user-set, default 2)
├── confidence       (0.0-1.0, AI-estimated, used for implicit extraction)
├── is_pinned        (user-marked important, always shown in context)
├── is_archived      (hidden from normal view, still searchable)
│
├── source           (chat | explicit | import | suggestion | system | api)
├── origin_conversation_id  (link back to the chat)
├── origin_message_id      (link back to the specific message)
├── confirmed_by_user      (true/false — was the AI's suggestion accepted?)
│
├── created_at
├── updated_at
├── last_accessed_at
├── access_count
│
├── relations[]      (graph edges to other items/projects/tasks)
│   ├── target_id
│   ├── relation_type (works_on | has_deadline | belongs_to | ...)
│   └── note
│
└── linked_items
    ├── project_id
    ├── task_id
    ├── calendar_event_id
    └── ...
```

### 7.2 Category Hierarchy

Categories are organized in a hierarchy rather than a flat list:

```
Personal
├── Bio (name, role, company)
├── Contact (email, phone, location)
├── Preferences (communication style, tone, response length)
├── Skills (programming, design, domain expertise)
└── Habits (daily routines, productivity patterns)

Work
├── Businesses (own ventures)
├── Projects (active, completed, paused)
├── Team Members (colleagues, collaborators)
├── Meetings (recurring, one-off)
└── Goals (quarterly, annual, long-term)

Knowledge
├── Documents (important files, links)
├── Resources (frequently used tools, libraries)
├── Research (topics, papers, learnings)
└── Notes (freeform thoughts)

Life
├── Contacts (friends, family)
├── Interests (hobbies, topics to follow)
├── Deadlines (personal)
└── Events (appointments, travel)
```

### 7.3 Entity Graph

Instead of a flat `MemoryEntity` with JSON relations:

```
EntityNode
├── id
├── name
├── kind (person | project | org | tool | event)
├── attributes (typed fields based on kind)
│   ├── person: { email, phone, role, company }
│   ├── project: { status, start_date, deadline, url }
│   └── ...
├── created_at
├── updated_at
└── meta

EntityEdge
├── source_id
├── target_id
├── relation_type (works_on | manages | reports_to | belongs_to | ...)
├── weight (0.0-1.0 — strength of connection)
├── note
├── valid_from
├── valid_until (optional — for temporary relationships)
└── meta
```

### 7.4 Suggestions & Conflicts

```
MemorySuggestion
├── id
├── content (the fact to remember)
├── short_summary
├── category
├── reason (why AI thinks this matters)
├── source_type (observation | pattern | conflict | dedup | reorg)
├── source_detail (JSON context from extraction)
├── confidence (0.0-1.0)
├── status (pending | accepted | rejected | merged)
├── origin_conversation_id
├── origin_message_id
├── related_item_ids[]
├── created_at
└── reviewed_at

MemoryConflict
├── id
├── item_a_id
├── item_b_id
├── field (which attribute conflicts)
├── description (AI explanation)
├── resolution (keep_a | keep_b | merge | neither)
├── status (unresolved | resolved)
├── created_at
└── resolved_at
```

---

## 8. Database Schema v3

```sql
-- ===========================================================================
-- CORE: Memory Items (replaces memory_facts, consolidates entities)
-- ===========================================================================
CREATE TABLE memory_items (
    id          TEXT PRIMARY KEY,          -- UUID
    content     TEXT NOT NULL,             -- the actual knowledge
    short_summary TEXT DEFAULT '',         -- AI-generated 1-liner
    category    TEXT DEFAULT 'general',    -- personal | goal | project | ...
    subcategory TEXT DEFAULT '',
    tags        TEXT DEFAULT '[]',         -- JSON array of strings
    importance  INTEGER DEFAULT 2,         -- 0-5, user-set
    confidence  REAL DEFAULT 1.0,          -- 0.0-1.0, AI-estimated
    is_pinned   INTEGER DEFAULT 0,
    is_archived INTEGER DEFAULT 0,
    source      TEXT DEFAULT 'manual',     -- chat | explicit | import | suggestion | system
    origin_conversation_id TEXT DEFAULT '',
    origin_message_index  INTEGER DEFAULT -1,
    confirmed_by_user     INTEGER DEFAULT 0,
    created_at  TEXT NOT NULL,
    updated_at  TEXT DEFAULT '',
    last_accessed_at TEXT DEFAULT '',
    access_count INTEGER DEFAULT 0,
    meta        TEXT DEFAULT '{}'
);
CREATE INDEX idx_mi_category ON memory_items(category);
CREATE INDEX idx_mi_pinned  ON memory_items(is_pinned);
CREATE INDEX idx_mi_created ON memory_items(created_at);
CREATE INDEX idx_mi_accessed ON memory_items(last_accessed_at);
CREATE INDEX idx_mi_search ON memory_items(content);

-- ===========================================================================
-- CORE: Entity Nodes (people, projects, organizations the user interacts with)
-- ===========================================================================
CREATE TABLE memory_entity_nodes (
    id          TEXT PRIMARY KEY,          -- UUID
    name        TEXT NOT NULL,
    kind        TEXT DEFAULT 'person',     -- person | project | org | tool | event
    attributes  TEXT DEFAULT '{}',         -- typed fields per kind (JSON)
    created_at  TEXT NOT NULL,
    updated_at  TEXT DEFAULT '',
    meta        TEXT DEFAULT '{}'
);
CREATE INDEX idx_men_kind ON memory_entity_nodes(kind);

-- ===========================================================================
-- CORE: Entity Edges (relationships between nodes)
-- ===========================================================================
CREATE TABLE memory_entity_edges (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id    TEXT NOT NULL REFERENCES memory_entity_nodes(id),
    target_id    TEXT NOT NULL REFERENCES memory_entity_nodes(id),
    relation_type TEXT NOT NULL,           -- works_on | manages | reports_to | ...
    weight       REAL DEFAULT 1.0,        -- 0.0-1.0
    note         TEXT DEFAULT '',
    valid_from   TEXT DEFAULT '',
    valid_until  TEXT DEFAULT '',
    meta         TEXT DEFAULT '{}',
    UNIQUE(source_id, target_id, relation_type)
);
CREATE INDEX idx_mee_source ON memory_entity_edges(source_id);
CREATE INDEX idx_mee_target ON memory_entity_edges(target_id);

-- ===========================================================================
-- CORE: Item-Entity Links (connects memory items to entity nodes)
-- ===========================================================================
CREATE TABLE memory_item_links (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id     TEXT NOT NULL REFERENCES memory_items(id),
    entity_id   TEXT NOT NULL REFERENCES memory_entity_nodes(id),
    relation    TEXT DEFAULT 'related',    -- describes | belongs_to | references | ...
    meta        TEXT DEFAULT '{}',
    UNIQUE(item_id, entity_id, relation)
);
CREATE INDEX idx_mil_item   ON memory_item_links(item_id);
CREATE INDEX idx_mil_entity ON memory_item_links(entity_id);

-- ===========================================================================
-- CORE: Suggestions (AI-generated, pending user review)
-- ===========================================================================
CREATE TABLE memory_suggestions (
    id           TEXT PRIMARY KEY,
    content      TEXT NOT NULL,
    short_summary TEXT DEFAULT '',
    category     TEXT DEFAULT 'general',
    reason       TEXT DEFAULT '',
    source_type  TEXT DEFAULT 'observation', -- observation | pattern | conflict | dedup
    source_detail TEXT DEFAULT '{}',        -- JSON
    confidence   REAL DEFAULT 0.0,
    status       TEXT DEFAULT 'pending',     -- pending | accepted | rejected | merged
    origin_conversation_id TEXT DEFAULT '',
    origin_message_index  INTEGER DEFAULT -1,
    related_item_ids TEXT DEFAULT '[]',     -- JSON array
    created_at   TEXT NOT NULL,
    reviewed_at  TEXT DEFAULT '',
    meta         TEXT DEFAULT '{}'
);
CREATE INDEX idx_ms_status ON memory_suggestions(status);
CREATE INDEX idx_ms_created ON memory_suggestions(created_at);

-- ===========================================================================
-- CORE: Conflicts (contradictory memory items detected by AI)
-- ===========================================================================
CREATE TABLE memory_conflicts (
    id           TEXT PRIMARY KEY,
    item_a_id    TEXT NOT NULL REFERENCES memory_items(id),
    item_b_id    TEXT NOT NULL REFERENCES memory_items(id),
    description  TEXT DEFAULT '',
    resolution   TEXT DEFAULT 'unresolved', -- keep_a | keep_b | merge | neither
    resolved_at  TEXT DEFAULT '',
    created_at   TEXT NOT NULL,
    meta         TEXT DEFAULT '{}'
);
CREATE INDEX idx_mc_status ON memory_conflicts(resolution);

-- ===========================================================================
-- LINKS: Memory-to-Task/Project/Calendar cross-references
-- ===========================================================================
CREATE TABLE memory_linked_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    memory_id   TEXT NOT NULL REFERENCES memory_items(id),
    ref_type    TEXT NOT NULL,              -- task | project | calendar_event | note | ...
    ref_id      TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    UNIQUE(memory_id, ref_type, ref_id)
);
CREATE INDEX idx_mli_memory ON memory_linked_items(memory_id);
CREATE INDEX idx_mli_ref    ON memory_linked_items(ref_type, ref_id);

-- ===========================================================================
-- TASK: Add origin tracking (which memory item created/modified this task)
-- ===========================================================================
ALTER TABLE tasks ADD COLUMN memory_id TEXT DEFAULT '';
ALTER TABLE projects ADD COLUMN memory_id TEXT DEFAULT '';
ALTER TABLE calendar_events ADD COLUMN memory_id TEXT DEFAULT '';
```

### Migration Strategy (v2 → v3)

```
Phase 1: Create new tables alongside old ones
Phase 2: Run migration script:
  - Copy all memory_facts → memory_items
  - Copy all memory_entities → memory_entity_nodes  
  - Convert entity relations JSON → memory_entity_edges rows
  - Drop legacy tables after verification
Phase 3: Remove V1 memory.py (JSON file)
Phase 4: Update all queries to use new schema
```

---

## 9. AI Workflows

### 9.1 Message Processing Pipeline

```
User sends message
  │
  ├─ 1. Chat response generation (existing)
  │
  └─ 2. Memory extraction (NEW — runs after response)
       │
       ├─ Evaluate: "Does this message contain rememberable info?"
       │   ├─ Detect entities (people, projects, dates, preferences)
       │   ├─ Detect facts (statements of truth about the user)
       │   ├─ Detect changes (updates to existing facts)
       │   └─ Detect patterns (repeated mentions)
       │
       ├─ If confidence > 0.8 (high):
       │   ├─ Save as MemoryItem (is_auto_generated = 1)
       │   ├─ Create linked project/task/calendar if applicable
       │   └─ Append to response: "I'll remember that."
       │
       ├─ If confidence 0.4-0.8 (medium):
       │   ├─ Save as MemorySuggestion (pending)
       │   └─ Append to response: "Should I remember that...?"
       │
       └─ If confidence < 0.4 (low):
           └─ Do nothing (not enough signal)
```

### 9.2 Extraction Signals

The AI looks for these indicators to determine what to remember:

| Signal | Example | Confidence | Action |
|--------|---------|------------|--------|
| Statement of identity | "My startup is Growaxa" | 0.95 | Auto-save + create Project |
| Preference | "I prefer TypeScript" | 0.85 | Auto-save |
| Date/deadline | "Deadline moved to Aug 15" | 0.90 | Auto-save + update linked task |
| Person introduction | "This is Punit, he's working on sales" | 0.80 | Auto-save + create Entity |
| Repeated topic | "About the hackathon..." (3rd time) | 0.70 | Suggest saving |
| Vague statement | "I like this approach" | 0.30 | Ignore |
| General chat | "The weather is nice" | 0.10 | Ignore |

### 9.3 Periodic Review Scan

Runs in the background (tied to existing ProactiveEngine):

```
Every 24 hours:
  1. Scan items not accessed in 30 days → suggest archival
  2. Scan items with confidence < 0.5 → suggest review
  3. Find potential duplicates (similar content) → suggest merge
  4. Find conflicting facts → create Conflict
  5. Find frequently mentioned unregistered entities → suggest saving
  6. Count items by category → suggest reorg if imbalanced
```

### 9.4 Conflict Detection

```
Triggers when storing a fact that contradicts existing:
  - Same field, different value: "deadline is Aug 15" vs "deadline is Sep 1"
  - Same entity, different relation: "Punit works on sales" vs "Punit works on hackathon"

Resolution flow:
  1. Create MemoryConflict record
  2. Notify user via inbox: "You told me two different deadlines..."
  3. User resolves: keep one, merge, or neither
  4. Update affected items
```

### 9.5 Memory → Planning Integration

```
When memory is created/updated:
  1. Check: "Does this look like a project?" (name + goal + deadline)
     → Yes: Create Project, link to memory_id
     → Create Tasks (from milestones/goals), link to project
     → Create CalendarEvent (from deadline)
     → Notify user: "I've created a project for Growaxa with these milestones"

  2. Check: "Does this change existing plans?"
     → Yes: Update linked tasks/calendar
     → Reschedule dependent items if needed
     → Notify user: "I've updated the timeline since the deadline moved"

  3. Check: "Does this affect today's plan?"
     → Yes: Update proactive briefing
     → Re-prioritize tasks
```

---

## 10. Memory Center UX

The redesigned Memory Center has 6 tabs with a unified aesthetic:

### 10.1 Dashboard (Tab 1)

```
┌─────────────────────────────────────────────────────────┐
│  Memory Center                                  Jan 2026 │
├─────────────────────────────────────────────────────────┤
│  ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐ │
│  │ 47   │ │ 8    │ │ 3    │ │ 2    │ │ 132  │ │ 12   │ │
│  │Facts │ │Cats  │ │Suggs │ │Conf  │ │Used  │ │Days  │ │
│  └──────┘ └──────┘ └──────┘ └──────┘ └──────┘ └──────┘ │
│                                                         │
│  Recent Activity ───────────────────────────────────── │
│  Today: 3 new, 2 updated, 1 archived                   │
│  ├─ "Punit bhaiya is working on sales agent"  (added)  │
│  ├─ "Deadline: kiro subscription autopay"     (added)  │
│  └─ "Prefer concise responses"                (added)  │
│                                                         │
│  Pending Suggestions ────── 3 ─────────────────────── │
│  ├─ Should I remember "flowzint hackathon Jul 3"?   ✓✗ │
│  ├─ Should I remember "isro hackathon deadline"?     ✓✗ │
│  └─ Merge 2 similar facts about "odoo hackathon"?   ✓✗ │
└─────────────────────────────────────────────────────────┘
```

### 10.2 Browse (Tab 2) — Main Knowledge View

```
┌─────────────────────────────────────────────────────────┐
│  Browse │ ● Graph │ ● Suggestions │ ● Conflicts │ ● ... │
├─────────────────────────────────────────────────────────┤
│  🔍 Search all memories...     [Category ▼] [Sort ▼]   │
│                                                         │
│  📁 Personal              ▾  (12 items)                 │
│  │                                                        │
│  │ 📌 Growaxa is a B2B SaaS startup                     │
│  │    Personal > Bio | Added Jun 27 | Used 5 times       │
│  │    [Edit] [Pin] [Link] [Archive]                      │
│  │                                                        │
│  │ I prefer concise responses                             │
│  │    Personal > Preferences | Added Jun 26 | Used 3x    │
│  │    [Edit] [Pin] [Link] [Archive]                      │
│  │                                                        │
│  ├── 📁 Work              ▸  (18 items)                  │
│  ├── 📁 Knowledge         ▸  (8 items)                   │
│  └── 📁 Life              ▸  (9 items)                   │
│                                                         │
│  Showing 12 of 47 items                    [Load More]   │
└─────────────────────────────────────────────────────────┘
```

### 10.3 Graph (Tab 3) — Knowledge Visualization

```
┌─────────────────────────────────────────────────────────┐
│  Browse │ ● Graph │ ● Suggestions │ ● Conflicts         │
├─────────────────────────────────────────────────────────┤
│                                                         │
│              ┌──────────────┐                            │
│              │   Growaxa    │ ◄─── Startup              │
│              │   (Project)  │                            │
│              └──────┬───────┘                            │
│                     │                                    │
│            works_on │ has_deadline                       │
│                     │                                    │
│    ┌──────────┐     │     ┌────────────┐                 │
│    │  Punit   │─────┘     │  Oct Launch │                │
│    │ (Person) │           │  (Goal)    │                 │
│    └──────────┘           └────────────┘                 │
│         │                                                │
│    manages│                                             │
│         │                                                │
│    ┌──────────┐                                          │
│    │  Divya   │                                          │
│    │ (Person) │                                          │
│    └──────────┘                                          │
│                                                         │
│  [Zoom: ████████░░]  [Filter: ▾]  [Layout: ▾]          │
└─────────────────────────────────────────────────────────┘
```

### 10.4 Suggestions (Tab 4) — AI Review Queue

```
┌─────────────────────────────────────────────────────────┐
│  Browse │ Graph │ ● Suggestions │ Conflicts             │
├─────────────────────────────────────────────────────────┤
│  3 pending suggestions from your conversations          │
│                                                         │
│  ┌────────────────────────────────────────────────────┐ │
│  │ 🤖 From: "isro hackthoan idea submission"          │ │
│  │ I notice you're working on an ISRO hackathon.      │ │
│  │ Should I remember the deadline?                    │ │
│  │                                    [Accept] [Dismiss]│ │
│  └────────────────────────────────────────────────────┘ │
│  ┌────────────────────────────────────────────────────┐ │
│  │ 🔄 Merge suggestion:                               │ │
│  │ "odoo hackathon on 11th July" &                    │ │
│  │ "odoo hackathon deadline July 11"                  │ │
│  │ These look like the same thing. Merge?             │ │
│  │                                    [Merge] [Keep Both]│ │
│  └────────────────────────────────────────────────────┘ │
│  ┌────────────────────────────────────────────────────┐ │
│  │ 🗄 Archival suggestion:                             │ │
│  │ "Deploy WhatsApp bot" (not used in 45 days)        │ │
│  │                                    [Archive] [Keep] │ │
│  └────────────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────────────┘
```

### 10.5 Conflicts (Tab 5) — AI-Detected Contradictions

```
┌─────────────────────────────────────────────────────────┐
│  Browse │ Graph │ Suggestions │ ● Conflicts             │
├─────────────────────────────────────────────────────────┤
│  2 unresolved conflicts                                 │
│                                                         │
│  ⚠ Deadline conflict:                                   │
│  Fact A: "kiro subscription autopay has deadline Jul 3" │
│  Fact B: "kiro subscription autopay has deadline Jul 5" │
│  Which is correct?                                      │
│              [Keep Jul 3] [Keep Jul 5] [Both wrong]     │
│                                                         │
│  ⚠ Preference conflict:                                 │
│  Fact A: "I prefer detailed responses"                  │
│  Fact B: "I prefer concise responses"                   │
│  Resolution: [Keep detailed] [Keep concise] [Merge]     │
└─────────────────────────────────────────────────────────┘
```

### 10.6 Detail Panel (Click any item)

```
┌─────────────────────────────────────────────────┐
│  ✕  Edit Memory Item                            │
├─────────────────────────────────────────────────┤
│  Content                                          │
│  ┌─────────────────────────────────────────────┐ │
│  │ Growaxa is a B2B SaaS startup focused on    │ │
│  │ AI-powered sales automation tools.          │ │
│  └─────────────────────────────────────────────┘ │
│                                                  │
│  Summary    Growaxa B2B SaaS startup             │
│  Category   Work > Businesses     [Change ▾]     │
│  Tags       startup, saas, ai, sales             │
│  Importance ★★★★☆                                │
│                                                  │
│  Origin     Chat on Jun 27, 2026                 │
│             "My startup Growaxa is building..."  │
│             [View in Chat]                       │
│                                                  │
│  Linked Items                                     │
│  ├── 📋 Project: Growaxa                         │
│  ├── 📝 Task: "Define MVP features"   (due Jul 5)│
│  └── 📅 Event: Launch target         (Oct 2026)  │
│                                                  │
│  Relationships                                    │
│  ├── Punit  ── works_on ──►  Growaxa             │
│  └── Growaxa ── has_goal ──►  Oct Launch         │
│                                                  │
│  Activity                                          │
│  Created: Jun 27 | Updated: never                │
│  Accessed: 5 times | Last: Today                 │
│                                                  │
│  [Save]  [Delete]  [Archive]  [Merge...]         │
└─────────────────────────────────────────────────┘
```

### 10.7 Inline Chat Integration

When the AI extracts information from chat:

```
User: My startup Growaxa is building AI sales agents.

AI: That's fascinating. I'll remember that.

  ┌─────────────────────────────┐
  │ 📝 Saved to memory:         │
  │ Growaxa → B2B SaaS startup  │
  │ building AI sales agents    │
  │                             │
  │ ✅ Created Project: Growaxa │
  │    with default milestones  │
  │ [View in Memory] [Undo]     │
  └─────────────────────────────┘

User: The deadline is October.

AI: Got it. I've updated the Growaxa project timeline.
```

When the AI is uncertain:

```
User: I attended a hackathon last week.

AI: Should I remember that?

  ┌─────────────────────────────┐
  │ 🤔 Which hackathon?         │
  │                             │
  │ [ISRO Hackathon]            │
  │ [Flowzint Hackathon]        │
  │ [Odoo Hackathon]            │
  │ [Something else...]         │
  └─────────────────────────────┘
```

---

## 11. API Design

### 11.1 New Endpoints

```
Memory Items
  GET    /api/memory/v3/items          — List (filtered, paginated, searchable)
  POST   /api/memory/v3/items          — Create
  GET    /api/memory/v3/items/:id      — Get with relations
  PUT    /api/memory/v3/items/:id      — Update
  DELETE /api/memory/v3/items/:id      — Delete (or archive)
  POST   /api/memory/v3/items/:id/pin  — Toggle pin
  POST   /api/memory/v3/items/:id/archive — Toggle archive
  POST   /api/memory/v3/items/merge    — Merge multiple items
  POST   /api/memory/v3/items/:id/link — Link to entity/project/task

Entity Graph
  GET    /api/memory/v3/entities       — List entity nodes
  POST   /api/memory/v3/entities       — Create entity
  GET    /api/memory/v3/entities/:id   — Get with edges
  PUT    /api/memory/v3/entities/:id   — Update
  DELETE /api/memory/v3/entities/:id   — Delete (cascade edges)
  POST   /api/memory/v3/entities/:id/edge — Add edge
  DELETE /api/memory/v3/edges/:id      — Remove edge
  GET    /api/memory/v3/graph          — Full graph (nodes + edges)

Suggestions
  GET    /api/memory/v3/suggestions    — List pending
  POST   /api/memory/v3/suggestions/:id/accept — Accept suggestion
  POST   /api/memory/v3/suggestions/:id/reject — Reject
  POST   /api/memory/v3/suggestions/accept-all — Accept all

Conflicts
  GET    /api/memory/v3/conflicts      — List unresolved
  POST   /api/memory/v3/conflicts/:id/resolve — Resolve

AI Extraction (called inline by chat)
  POST   /api/memory/v3/extract        — Analyze message, return suggestions
                                       → Used by chat bridge to detect memory ops

Categories
  GET    /api/memory/v3/categories     — List with counts
  POST   /api/memory/v3/categories     — Create custom
  PUT    /api/memory/v3/categories/:id — Rename/recolor
  DELETE /api/memory/v3/categories/:id — Delete (reassign items)

Dashboard
  GET    /api/memory/v3/dashboard      — Summary stats, recent activity
  GET    /api/memory/v3/activity       — Timeline of changes
```

### 11.2 Chat Integration (modified existing)

The chat bridge (`core/bridge.py`) gets a memory extraction pipeline:

```
POST /api/chat
  → Generate response (existing)
  → Run extraction on user message (new)
  → If extraction yields suggestions:
      → Save suggestion(s) to memory_suggestions
      → Append inline confirmation UI to response
  → Return response + memory_ops metadata
```

Response envelope for the chat endpoint:

```json
{
  "message": "...",
  "conversation_id": "...",
  "memory_ops": {
    "saved": [
      {"id": "uuid", "summary": "Growaxa is a B2B SaaS startup", "action": "created"}
    ],
    "suggested": [
      {"id": "uuid", "summary": "Should I remember the ISRO hackathon deadline?"}
    ],
    "linked": [
      {"type": "project", "id": "...", "name": "Growaxa"}
    ],
    "conflicts": []
  }
}
```

---

## 12. Integration Map

```
                    ┌─────────────────────────────────────┐
                    │         CHAT INTERFACE               │
                    │  (Primary memory interaction point)  │
                    └──────────┬──────────────────────────┘
                               │
                               ▼
                    ┌─────────────────────────────────────┐
                    │       MEMORY EXTRACTION ENGINE       │
                    │  (runs after every chat response)     │
                    └──────────┬──────────────────────────┘
                               │
            ┌──────────────────┼──────────────────┐
            ▼                  ▼                  ▼
   ┌──────────────┐   ┌──────────────┐   ┌──────────────┐
   │  MemoryItem  │   │  Suggestion  │   │   Conflict   │
   │  (saved)     │   │  (pending)   │   │  (detected)  │
   └──────┬───────┘   └──────────────┘   └──────────────┘
          │
          ▼
   ┌─────────────────────────────────────────────────────┐
   │             LINKED ITEMS CREATOR                     │
   │  (If memory looks like a project/task/event...)      │
   └──────────┬──────────────────────────┬───────────────┘
              ▼                          ▼
   ┌──────────────────┐       ┌──────────────────────┐
   │  Planning Engine  │       │   Calendar Engine     │
   │  (create project) │       │  (create event)       │
   └────────┬─────────┘       └──────────┬───────────┘
            ▼                            ▼
   ┌──────────────────┐       ┌──────────────────────┐
   │   Task Engine     │       │  Proactive Engine    │
   │  (create tasks)   │       │  (update briefings)  │
   └──────────────────┘       └──────────────────────┘

                    ┌─────────────────────────────────────┐
                    │       PERIODIC REVIEW ENGINE         │
                    │  (24h cycle: dedup, conflict,        │
                    │   archive suggestions)               │
                    └──────────┬──────────────────────────┘
                               │
                               ▼
                    ┌─────────────────────────────────────┐
                    │      MEMORY CENTER UI                │
                    │  (Dashboard/Browse/Graph/Suggestions │
                    │   /Conflicts/Detail)                 │
                    └─────────────────────────────────────┘
```

### Integration: Memory → Proactive Engine

The ProactiveEngine gains new memory-aware triggers:

| Trigger | Action | Data Source |
|---------|--------|-------------|
| Memory has deadline within 7 days | Create reminder notification | memory_items + linked calendar events |
| Memory has high importance, low access | Suggest review | memory_items |
| Memory conflict unresolved > 24h | Escalate reminder | memory_conflicts |
| New suggestions available | Badge count | memory_suggestions |
| Memory count by category imbalanced | Suggest reorg | memory_items analytics |

### Integration: Memory → Planning

When the user creates/updates a memory item:

1. **If category = project or contains project-like keywords**:
   - Create `Project` record linked to `memory_items.id`
   - Add default milestones based on content
   - Create `CalendarEvent` from any extracted deadlines
   - Notify: "I've set up a project for this. Review milestones?"

2. **If category = preference or communication_style**:
   - Update the chat system prompt to reflect the new preference
   - No additional records needed

3. **If category = goal or deadline**:
   - Update existing linked project/task deadlines
   - If conflicts with other deadlines, create a `MemoryConflict`

### Integration: Memory → Research Agent

The ResearchAgent gains access to memory context:

- Before running a research query, the agent checks: "Do I already know this?"
- Research results that match memory items get cross-referenced
- New information from research can be suggested as memory items

---

## 13. Phased Implementation Roadmap

### Phase 1: Foundation (Week 1-2)
**Goal**: New schema + data migration + basic CRUD API

- [ ] Create `memory_items` table (v3 schema)
- [ ] Create `memory_entity_nodes` and `memory_entity_edges` tables
- [ ] Create `memory_suggestions` and `memory_conflicts` tables
- [ ] Create `memory_linked_items` table
- [ ] Write v2→v3 migration script
- [ ] Add new models to `core/models.py`
- [ ] Add new store methods to `core/store.py`
- [ ] Add new API endpoints (CRUD for all tables)
- [ ] Add frontend type definitions
- [ ] Add frontend API functions

### Phase 2: AI Extraction (Week 3-4)
**Goal**: AI extracts memories from chat, asks for confirmation

- [ ] Build extraction prompt for the chat LLM
- [ ] Wire extraction into chat bridge (`core/bridge.py`)
- [ ] Implement suggestion creation flow
- [ ] Implement inline UI for memory confirmation (chat response cards)
- [ ] Implement "high confidence → auto-save" logic
- [ ] Add memory metadata to chat response envelope
- [ ] Build extraction evaluation metrics

### Phase 3: Memory Center UI (Week 5-6)
**Goal**: Full-featured Memory Center

- [ ] Build Dashboard tab (stats, recent activity, suggestions summary)
- [ ] Build Browse tab (categories, search, edit/delete/pin/archive)
- [ ] Build Graph tab (knowledge graph visualization)
- [ ] Build Suggestions tab (inbox with accept/reject/merge)
- [ ] Build Conflicts tab (resolution UI)
- [ ] Build Detail panel (origin, linked items, activity)
- [ ] Wire all tabs to new API endpoints

### Phase 4: Integration (Week 7-8)
**Goal**: Memory connects to planning, tasks, calendar

- [ ] Implement Memory → Project auto-creation
- [ ] Implement Memory → Task auto-creation
- [ ] Implement Memory → Calendar auto-creation
- [ ] Implement Memory → Proactive Engine triggers
- [ ] Wire memory context into ResearchAgent
- [ ] Update PlanningAgent to use memory for task prioritization
- [ ] Add memory-linked items to project/task/event detail views

### Phase 5: Intelligence Layer (Week 9-10)
**Goal**: Proactive memory management

- [ ] Build periodic review engine (24h cycle)
- [ ] Implement duplicate detection (cosine similarity on content)
- [ ] Implement conflict detection (same field, different value)
- [ ] Implement pattern recognition (frequent entities → suggest saving)
- [ ] Implement archival suggestions (stale facts)
- [ ] Add batch operations (bulk categorize, delete, export)
- [ ] Add memory activity feed/audit log

### Phase 6: Polish (Week 11-12)
**Goal**: Enterprise readiness

- [ ] Add semantic search (embeddings via local model or API)
- [ ] Add memory export/import (JSON, CSV, markdown)
- [ ] Performance optimization (indexing, query caching)
- [ ] UI polish (animations, empty states, loading skeletons)
- [ ] Onboarding flow (first-time memory setup)
- [ ] Documentation for users and developers
- [ ] Remove V1 memory system (`memory.py`)
---
