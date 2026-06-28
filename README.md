# HITL Personal AI Agent

A fully autonomous, Human-in-the-Loop (HITL) personal AI agent that browses the
web on your behalf, applies to jobs, and drafts technical social posts. Whenever
the agent is blocked (captcha, 2FA, a missing resume detail, or an ambiguous
form field) it pauses and asks a human for help through n8n and Telegram, then
resumes once the human answers.

## Architecture

```
                 +-------------------+
                 |   personal_brain  |   (config/personal_brain.yaml)
                 |   "The Brain"     |
                 +---------+---------+
                           |
                           v
  trigger  +--------------------------------+      ask_human / draft
  ───────► |  main.py  (FastAPI + browser-use) | ───────────────────────┐
           |  - apply_to_jobs()              |                          │
           |  - draft_and_post_socials()     |                          ▼
           |  - publish_to_linkedin()        |               +--------------------+
           |  - ask_human_for_help tool      |               |        n8n         |
           +----------------+----------------+               |  - ask-human WF    |
                            ▲                                 |  - social-approval |
                            │  callback (answer / approval)   +---------+----------+
                            │                                           │
                            └───────────────────────────────────────────┘
                                              Telegram (human in the loop)
```

- Core automation: `browser-use` (Playwright under the hood)
- LLM: `langchain_openai` (gpt-4o) or `langchain_anthropic` (claude-3-5-sonnet)
- Orchestration / HITL: `n8n` Webhook + Telegram "Send and Wait" nodes
- API / routing: `FastAPI` receives human answers and approvals

## File layout

```
.
├── start.bat                   # One-click Windows launcher (venv + deps + server + UI)
├── main.py                     # FastAPI server, web API/SSE, browser-use controller, agent logic
├── browser_router.py           # Deterministic, no-LLM browser command engine (stdlib webbrowser)
├── requirements.txt            # Core dependencies (Python 3.10+)
├── requirements-agent.txt      # Browser automation deps (Python 3.11+)
├── n8n_workflows.json          # 2 importable n8n workflows (ask-human, social-approval)
├── .env.example                # Copy to .env and fill in
├── web/                        # Web dashboard (served at http://localhost:8000)
│   ├── app.html
│   ├── style.css
│   └── app.js
├── config/
│   └── personal_brain.yaml     # "The Brain": professional identity + policies
└── README.md
```

## Browser Command engine (no LLM)

The **Browser** view in the dashboard (sidebar icon: globe) lets you drive your
**real default browser** from a plain-English command. It uses Python's
stdlib `webbrowser` module — zero dependencies, zero tokens, zero latency.

Because it opens your actual browser with your actual login sessions, you can
`open gmail` and land on your inbox, `open github` and see your repos, or
`maps coffee near me` and get real results instantly.

**No API key needed. No LLM involved. Works on Python 3.10 out of the box.**

### Command grammar

| Command | What it does |
|---------|-------------|
| `open youtube` | Opens youtube.com in a new tab |
| `youtube` | Same (bare shortcut) |
| `search rust async traits` | Google web search |
| `g best laptop 2026` | Google search (alias) |
| `gh tokio` | GitHub search for "tokio" |
| `yt lofi study music` | YouTube search |
| `so python decorators` | Stack Overflow search |
| `wiki alan turing` | Wikipedia search |
| `maps coffee near me` | Google Maps search |
| `scholar vision transformer` | Google Scholar search |
| `arxiv 2401.04088` | Opens arXiv paper page |
| `arxiv diffusion models` | Searches arXiv |
| `x elonmusk` | Opens X/Twitter profile @elonmusk |
| `reddit machinelearning` | Reddit search |
| `amazon mechanical keyboard` | Amazon search |
| `goto https://news.ycombinator.com` | Opens raw URL |
| `example.com` | Opens bare domain |
| _anything else_ | Falls back to Google search |

### Optional Playwright actions

If you install `playwright` and Chromium (`pip install playwright &&
playwright install chromium`), three extra actions become available:

| Command | What it does |
|---------|-------------|
| `screenshot https://example.com` | Full-page PNG saved to `data/browser/` |
| `pdf https://example.com` | Page saved as PDF to `data/browser/` |
| `text https://example.com` | Extracts visible page text (first 20k chars) |

### API

- `POST /api/browser/command` — parse + execute a command. Set `execute: false`
  for a live URL preview without opening the browser.
- `GET /api/browser/capabilities` — list supported commands + Playwright status.
- `GET /api/browser/recents` — command history.
- `DELETE /api/browser/recents` — clear history.

### Keyboard shortcut

Press `/` anywhere in the app to focus the browser command input (or the task
command input, whichever view is active).

## Quick start (Windows): one click

Double-click **`start.bat`** (or run it from a terminal). It will:

1. Create a `.venv` virtual environment if missing.
2. Install dependencies and the Chromium browser on first run.
3. Copy `.env.example` to `.env` if you do not have one yet.
4. Start the FastAPI server and open the dashboard at `http://localhost:8000`.

Edit `.env` to add your `OPENAI_API_KEY` before launching real agent tasks.
The remaining sections describe the manual setup and the moving parts.

## The web dashboard

The UI at `http://localhost:8000` is a live operations console:

- **Dashboard** - summary stats and a recent-activity feed, plus quick forms to
  launch a job run or draft a post.
- **Job Applier** - start an autonomous application run and watch its status.
- **Social Posts** - generate a draft, then review/edit and **Approve & publish**
  or **Reject** it directly in the browser.
- **Human Requests** - when the agent is blocked (captcha, 2FA, a missing
  detail), the question appears here. Type an answer and the paused agent
  resumes instantly. This works even if n8n/Telegram is offline.
- **Live Console** - streams the server logs in real time over Server-Sent
  Events (SSE), so you can watch the agent think.

The dashboard talks to these backend routes: `POST /api/jobs/apply`,
`POST /api/socials/draft`, `POST /api/socials/{id}/approve`,
`POST /api/hitl/answer`, `GET /api/state`, `GET /api/logs`, and the SSE stream
`GET /api/events`. These `/api/*` routes are unauthenticated and intended for
local use only; do not expose them publicly without your own auth/reverse proxy.

> n8n is optional. Set `USE_N8N=false` in `.env` to drive the entire loop
> (answering questions, approving posts) from the web UI alone. With
> `USE_N8N=true` you get both the web UI and the Telegram approval path.

## 1. Prerequisites

- Python 3.11+ for the autonomous browser automation (job applier + LinkedIn
  publisher). Python 3.10 runs the dashboard, post drafting, and the
  Human-in-the-Loop flow, but `browser-use` requires 3.11+.
- An n8n instance (self-hosted Docker, or n8n Cloud) - optional, see below
- A Telegram bot token + your Telegram chat id - optional, only if using n8n
- An OpenAI or Anthropic API key

## 2. Install

Dependencies are split so the dashboard works even on Python 3.10:

- `requirements.txt` - core app (API, web UI, LLM drafting, HITL). Python 3.10+.
- `requirements-agent.txt` - browser automation (`browser-use`). Python 3.11+.

`start.bat` installs the right set automatically. To do it manually:

```bash
# from the project root
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

# Core app (works on Python 3.10+)
pip install -r requirements.txt

# Browser automation (Python 3.11+ only)
pip install -r requirements-agent.txt
playwright install chromium
```

If you are on Python 3.10 the server still starts and `/health` reports
`"browser_use_available": false`; only the job applier and publisher are
disabled until you switch to Python 3.11+ and install `requirements-agent.txt`.

## 3. Configure

```bash
copy .env.example .env      # Windows
# cp .env.example .env      # macOS / Linux
```

Edit `.env`:

- Set `OPENAI_API_KEY` (or switch `LLM_PROVIDER=anthropic` and set `ANTHROPIC_API_KEY`).
- Set `HITL_SHARED_SECRET` to a long random string. n8n echoes this back in the
  `X-HITL-Secret` header so the callback endpoints can authenticate it.
- Set `N8N_ASK_HUMAN_WEBHOOK` and `N8N_SOCIAL_APPROVAL_WEBHOOK` to your n8n
  production webhook URLs once the workflows are active.
- Set `SELF_BASE_URL` to a URL n8n can reach (e.g. `http://localhost:8000` for
  local, or your tunnel/reverse-proxy URL otherwise).

Then personalize `config/personal_brain.yaml` (at minimum, replace
`linkedin_profile_url`). The brain is injected verbatim into every agent prompt
and enforces the strict, technical, no-emoji voice.

## 4. Import the n8n workflows

`n8n_workflows.json` contains two workflows as a JSON array.

Option A - n8n CLI:

```bash
n8n import:workflow --input=n8n_workflows.json
```

Option B - n8n UI: create two workflows and paste each object from the array
(`Workflows` → `Import from File`, or copy/paste the node JSON).

After import, in each workflow:

1. Open the Telegram nodes and attach your **Telegram Bot** credential
   (replace the `TELEGRAM_CRED_ID` placeholder).
2. Set the environment variable `TELEGRAM_CHAT_ID` on your n8n instance to the
   chat that should receive the prompts.
3. **Activate** both workflows. Copy each production webhook URL into your `.env`
   (`N8N_ASK_HUMAN_WEBHOOK`, `N8N_SOCIAL_APPROVAL_WEBHOOK`).

Workflow summary:

| Workflow | Webhook path | Human prompt | Callback to FastAPI |
|----------|--------------|--------------|---------------------|
| HITL - Ask Human For Help | `/webhook/ask-human` | Telegram free-text reply | `POST /hitl/response` |
| Social Media Approval Pipeline | `/webhook/social-approval` | Telegram Approve / Reject | `POST /social/publish` |

## 5. Start the FastAPI server

```bash
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

Verify it is healthy:

```bash
curl http://localhost:8000/health
# {"status":"ok","browser_use_available":true,"llm_provider":"openai"}
```

> Security: the `/hitl/response` and `/social/publish` endpoints are protected
> by the `X-HITL-Secret` shared secret. If `HITL_SHARED_SECRET` is empty the
> endpoints are effectively unauthenticated and the server logs a warning at
> startup. Always set the secret before exposing the service beyond localhost,
> and prefer TLS (a tunnel or reverse proxy) for the n8n-to-FastAPI callbacks.

## 6. Run your first agent loop

### A. Autonomous job applier

```bash
curl -X POST http://localhost:8000/jobs/apply ^
  -H "Content-Type: application/json" ^
  -d "{\"target_role\":\"Computer Vision Engineer\",\"locations\":[\"Bangalore\",\"Remote\"]}"
```

The browser opens and searches LinkedIn/Indeed. When it meets a field that is
not in the Brain (work authorization, a "5 years of Swift?" question, a captcha,
or a 2FA code) it calls `ask_human_for_help`:

1. main.py POSTs the question to the n8n `ask-human` webhook and waits.
2. n8n sends it to your Telegram and waits for your reply.
3. Your reply is POSTed back to `POST /hitl/response`, which unblocks the agent.
4. The agent resumes with your answer.

### B. Social media approval pipeline

```bash
curl -X POST http://localhost:8000/socials/draft ^
  -H "Content-Type: application/json" ^
  -d "{\"topic\":\"Infrastructure tradeoffs in real-time deepfake detection\"}"
```

1. The LLM drafts a technical, emoji-free LinkedIn post.
2. main.py POSTs it to the n8n `social-approval` webhook.
3. n8n sends the draft to Telegram with Approve / Reject buttons.
4. On **Approve**, n8n calls `POST /social/publish`, and browser-use navigates
   to LinkedIn and publishes the exact text. On **Reject**, nothing is posted.

## How the HITL bridge works (main.py)

- `HumanResponseBroker` keeps a dict of `request_id -> asyncio.Future`.
- The `ask_human_for_help` browser-use action opens a request, POSTs it to n8n,
  then `await`s the Future (with `HITL_WAIT_TIMEOUT_SECONDS` timeout).
- `POST /hitl/response` resolves the matching Future, returning control to the
  paused agent.
- The same pattern drives social publishing: drafts wait for the
  `POST /social/publish` approval callback before any browser action runs.

## Notes and guardrails

- No emojis: the brain's voice policy plus a defensive `_strip_emojis()` filter
  enforce the no-emoji constraint on all generated content.
- The agent never fabricates qualifications. Anything not in `resume_facts`
  triggers a human question.
- Browser automation of LinkedIn/Indeed may be subject to those sites' terms of
  service and anti-automation measures. Use a logged-in profile responsibly and
  review applications before final submission where required.
- API keys and the HITL secret live only in `.env` (git-ignore it).
