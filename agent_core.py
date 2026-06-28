"""
agent_core.py
===============================================================================
A long-running, tool-using autonomous agent loop — the "Jarvis" core.

Where the old code did ONE LLM call and opened ONE browser tab, this runs a
proper ReAct loop:

    observe  ->  think  ->  pick a tool  ->  act  ->  observe result  ->  ...

for up to `max_steps` iterations, so a single goal can drive dozens of real
actions over a long session. It persists every step to disk, so a run survives
restarts and can be inspected or resumed.

Design principles
-----------------
- LLM-agnostic: the loop takes an `llm_call(messages) -> str` callable. main.py
  wraps its existing langchain model; tests inject a deterministic scripted LLM,
  so the whole loop is verifiable offline with NO API key and NO network.
- Real tools that COMPLETE tasks, not just search:
    * play_media     -> media_router (actually plays the song)
    * open_browser   -> browser_router (opens real sites/searches)
    * run_python     -> "vibe coding": writes + executes Python, returns output
    * write_file / read_file / list_dir -> sandboxed workspace filesystem
    * http_get       -> fetch a URL's text (httpx if present, else urllib)
    * web_search     -> DuckDuckGo HTML results (best-effort, degrades)
    * shell          -> guarded OS command (OFF by default; denylist enforced)
    * ask_human      -> Human-in-the-Loop pause (injected callback)
    * finish         -> end the run with a final answer
- Safe by default: filesystem writes are confined to the run's workspace; shell
  is disabled unless explicitly enabled and still blocks destructive patterns.

Self-test:
    python agent_core.py        # runs a scripted multi-step session offline
===============================================================================
"""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ===========================================================================
# Tool infrastructure
# ===========================================================================
@dataclass
class ToolResult:
    ok: bool
    content: str
    data: Optional[dict[str, Any]] = None


@dataclass
class Tool:
    name: str
    description: str
    params: dict[str, str]  # arg_name -> human description (used in the prompt)
    handler: Callable[[dict[str, Any], "AgentContext"], ToolResult]
    terminal: bool = False  # if True, executing it ends the run


@dataclass
class AgentContext:
    """Per-run context handed to every tool handler."""

    workspace: Path
    emit: Callable[[str, dict], None]  # event sink (channel, payload)
    ask_human: Optional[Callable[[str, str], str]] = None  # (question, context)->answer
    allow_shell: bool = False
    python_timeout: int = 30
    shell_timeout: int = 30


# --------------------------------------------------------------------------
# Built-in tool handlers
# --------------------------------------------------------------------------
def _safe_join(workspace: Path, rel: str) -> Path:
    """Resolve `rel` inside `workspace`, refusing path traversal escapes."""
    target = (workspace / rel).resolve()
    ws = workspace.resolve()
    if os.path.commonpath([str(ws), str(target)]) != str(ws):
        raise ValueError(f"Path escapes workspace: {rel}")
    return target


def _tool_play_media(args: dict, ctx: AgentContext) -> ToolResult:
    try:
        import media_router
    except Exception as exc:
        return ToolResult(False, f"media_router unavailable: {exc}")
    query = str(args.get("query", "")).strip()
    if not query:
        return ToolResult(False, "play_media needs a 'query'.")
    provider = str(args.get("provider", "youtube")).lower()
    _latest_raw = args.get("latest", False)
    if isinstance(_latest_raw, str):
        latest = _latest_raw.strip().lower() in ("true", "1", "yes", "y")
    else:
        latest = bool(_latest_raw)
    # Run the query through the media parser so natural phrasing like
    # "Triggered Insaan's latest video" is understood even if the model did not
    # set latest=true explicitly.
    parsed = media_router.parse_command(f"play {query}")
    if parsed.action != "play":
        parsed = media_router.MediaParse(action="play", query=query, provider=provider)
    if provider == "spotify":
        parsed.provider = "spotify"
    if latest:
        parsed.latest = True
    res = media_router.execute(parsed)
    ctx.emit("agent_tool", {"tool": "play_media", "title": res.title, "ok": res.ok})
    return ToolResult(res.ok, f"{'Playing' if res.ok else 'Failed to play'}: "
                              f"{res.title or query} [{res.backend}] {res.note}",
                      data=res.as_dict())


def _tool_open_browser(args: dict, ctx: AgentContext) -> ToolResult:
    try:
        import browser_router
    except Exception as exc:
        return ToolResult(False, f"browser_router unavailable: {exc}")
    command = str(args.get("command", "")).strip()
    if not command:
        return ToolResult(False, "open_browser needs a 'command' (e.g. 'open gmail').")
    parsed = browser_router.parse_command(command)
    res = browser_router.execute(parsed)
    ctx.emit("agent_tool", {"tool": "open_browser", "url": res.url, "ok": res.ok})
    return ToolResult(res.ok, f"{'Opened' if res.ok else 'Failed'}: {res.url} {res.note}",
                      data={"url": res.url, "action": res.action})


def _tool_automate_browser(args: dict, ctx: AgentContext) -> ToolResult:
    """High-level browser automation — parses natural language and does it.
    Use for compound tasks: posting on social media, sending messages, researching
    topics, launching apps, or anything that combines navigation + interaction."""
    instruction = str(args.get("instruction", "")).strip()
    if not instruction:
        return ToolResult(False, "automate_browser needs an 'instruction'.")
    try:
        import browser_automation
        result = browser_automation.automate_browser(instruction)
        ctx.emit("agent_tool", {"tool": "automate_browser", "ok": result.get("ok")})
        if result.get("ok"):
            text = result.get("text") or result.get("search_snippets") or ""
            note = result.get("note", "")
            msg = f"Done: {note} {result.get('url', '')}".strip()
            if text:
                msg += f"\n\nContent:\n{text[:2000]}"
            return ToolResult(True, msg, data=result)
        return ToolResult(False, result.get("error", "Unknown error"), data=result)
    except Exception as exc:
        return ToolResult(False, f"automate_browser error: {exc}")


def _run_async(coro) -> dict:
    """Run an async Playwright function synchronously."""
    try:
        import browser_automation
        return browser_automation._run(coro)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _tool_browser_navigate(args: dict, ctx: AgentContext) -> ToolResult:
    """Navigate the browser to a URL. Opens a new tab if needed."""
    url = str(args.get("url", "")).strip()
    if not url:
        return ToolResult(False, "browser_navigate needs a 'url'.")
    try:
        import browser_automation
        result = _run_async(browser_automation.navigate(url))
        ctx.emit("agent_tool", {"tool": "browser_navigate", "url": url, "ok": result.get("ok")})
        if result.get("ok"):
            return ToolResult(True, f"Navigated to {result.get('title', url)}", data=result)
        return ToolResult(False, result.get("error", "Navigation failed"), data=result)
    except Exception as exc:
        return ToolResult(False, f"browser_navigate error: {exc}")


def _tool_browser_click(args: dict, ctx: AgentContext) -> ToolResult:
    """Click an element on the page by its text label or selector."""
    target = str(args.get("target", "")).strip()
    if not target:
        return ToolResult(False, "browser_click needs a 'target' (text or selector).")
    try:
        import browser_automation
        result = _run_async(browser_automation.click(target))
        ctx.emit("agent_tool", {"tool": "browser_click", "ok": result.get("ok")})
        if result.get("ok"):
            return ToolResult(True, f"Clicked '{target}'", data=result)
        return ToolResult(False, result.get("error", f"Could not click '{target}'"), data=result)
    except Exception as exc:
        return ToolResult(False, f"browser_click error: {exc}")


def _tool_browser_type(args: dict, ctx: AgentContext) -> ToolResult:
    """Type text into an input field identified by label/placeholder/selector."""
    text = str(args.get("text", "")).strip()
    target = str(args.get("into", "")).strip() or str(args.get("target", "")).strip()
    if not text:
        return ToolResult(False, "browser_type needs 'text' to type.")
    if not target:
        return ToolResult(False, "browser_type needs 'into' (the field label or selector).")
    try:
        import browser_automation
        result = _run_async(browser_automation.type_text(text, target))
        ctx.emit("agent_tool", {"tool": "browser_type", "ok": result.get("ok")})
        if result.get("ok"):
            return ToolResult(True, f"Typed into '{target}'", data=result)
        return ToolResult(False, result.get("error", f"Could not type into '{target}'"), data=result)
    except Exception as exc:
        return ToolResult(False, f"browser_type error: {exc}")


def _tool_browser_extract(args: dict, ctx: AgentContext) -> ToolResult:
    """Extract visible text from the current page (or a specific element).
    Returns the full page text so the LLM can read and reason about it."""
    selector = str(args.get("selector", "body")).strip()
    try:
        import browser_automation
        result = _run_async(browser_automation.extract(selector))
        ctx.emit("agent_tool", {"tool": "browser_extract", "ok": result.get("ok")})
        text = result.get("text", "")
        if result.get("ok") and text:
            return ToolResult(True, text[:6000], data=result)
        return ToolResult(False, result.get("error", "No text found"), data=result)
    except Exception as exc:
        return ToolResult(False, f"browser_extract error: {exc}")


def _tool_browser_screenshot(args: dict, ctx: AgentContext) -> ToolResult:
    """Take a screenshot of the current page and return the file path."""
    try:
        import browser_automation
        result = _run_async(browser_automation.screenshot())
        ctx.emit("agent_tool", {"tool": "browser_screenshot", "ok": result.get("ok")})
        if result.get("ok"):
            return ToolResult(True, f"Screenshot saved to {result['file_path']}", data=result)
        return ToolResult(False, result.get("error", "Screenshot failed"), data=result)
    except Exception as exc:
        return ToolResult(False, f"browser_screenshot error: {exc}")


def _tool_launch_app(args: dict, ctx: AgentContext) -> ToolResult:
    """Launch a desktop application (Spotify, VS Code, terminal, etc.)."""
    app = str(args.get("app", "")).strip() or str(args.get("name", "")).strip()
    if not app:
        return ToolResult(False, "launch_app needs an 'app' name (e.g. 'spotify', 'vscode').")
    try:
        import browser_automation
        result = browser_automation.launch_app(app)
        ctx.emit("agent_tool", {"tool": "launch_app", "ok": result.get("ok")})
        if result.get("ok"):
            return ToolResult(True, f"Launched {app}", data=result)
        return ToolResult(False, result.get("error", f"Could not launch '{app}'"), data=result)
    except Exception as exc:
        return ToolResult(False, f"launch_app error: {exc}")


def _tool_run_python(args: dict, ctx: AgentContext) -> ToolResult:
    """Vibe-coding: write the given Python to the workspace and execute it."""
    code = args.get("code", "")
    if not isinstance(code, str) or not code.strip():
        return ToolResult(False, "run_python needs non-empty 'code'.")
    fname = str(args.get("filename", "snippet.py"))
    try:
        path = _safe_join(ctx.workspace, fname)
    except ValueError as exc:
        return ToolResult(False, str(exc))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(code, encoding="utf-8")
    try:
        proc = subprocess.run(
            [sys.executable, "-I", str(path)],
            capture_output=True, text=True, timeout=ctx.python_timeout,
            cwd=str(ctx.workspace),
        )
        out = (proc.stdout or "")[-6000:]
        err = (proc.stderr or "")[-3000:]
        ok = proc.returncode == 0
        body = f"exit={proc.returncode}\n--- stdout ---\n{out}"
        if err:
            body += f"\n--- stderr ---\n{err}"
        ctx.emit("agent_tool", {"tool": "run_python", "ok": ok, "file": fname})
        return ToolResult(ok, body, data={"returncode": proc.returncode, "file": str(path)})
    except subprocess.TimeoutExpired:
        return ToolResult(False, f"run_python timed out after {ctx.python_timeout}s.")
    except Exception as exc:
        return ToolResult(False, f"run_python error: {exc}")


def _tool_write_file(args: dict, ctx: AgentContext) -> ToolResult:
    rel = str(args.get("path", "")).strip()
    content = args.get("content", "")
    if not rel:
        return ToolResult(False, "write_file needs a 'path'.")
    if not isinstance(content, str):
        content = json.dumps(content)
    try:
        path = _safe_join(ctx.workspace, rel)
    except ValueError as exc:
        return ToolResult(False, str(exc))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    ctx.emit("agent_tool", {"tool": "write_file", "path": rel, "bytes": len(content)})
    return ToolResult(True, f"Wrote {len(content)} bytes to {rel}.", data={"path": str(path)})


def _tool_read_file(args: dict, ctx: AgentContext) -> ToolResult:
    rel = str(args.get("path", "")).strip()
    if not rel:
        return ToolResult(False, "read_file needs a 'path'.")
    try:
        path = _safe_join(ctx.workspace, rel)
    except ValueError as exc:
        return ToolResult(False, str(exc))
    if not path.exists():
        return ToolResult(False, f"No such file: {rel}")
    text = path.read_text(encoding="utf-8", errors="replace")[:8000]
    return ToolResult(True, text, data={"path": str(path)})


def _tool_list_dir(args: dict, ctx: AgentContext) -> ToolResult:
    rel = str(args.get("path", ".")).strip() or "."
    try:
        path = _safe_join(ctx.workspace, rel)
    except ValueError as exc:
        return ToolResult(False, str(exc))
    if not path.exists():
        return ToolResult(False, f"No such directory: {rel}")
    items = []
    for p in sorted(path.iterdir()):
        items.append(("DIR  " if p.is_dir() else "FILE ") + p.name)
    return ToolResult(True, "\n".join(items) or "(empty)")


def _tool_http_get(args: dict, ctx: AgentContext) -> ToolResult:
    url = str(args.get("url", "")).strip()
    if not url:
        return ToolResult(False, "http_get needs a 'url'.")
    if not re.match(r"^https?://", url):
        url = "https://" + url
    try:
        try:
            import httpx

            r = httpx.get(url, timeout=20, follow_redirects=True,
                          headers={"User-Agent": "Mozilla/5.0 (JarvisAgent)"})
            text, status = r.text, r.status_code
        except Exception:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (JarvisAgent)"})
            with urllib.request.urlopen(req, timeout=20) as resp:  # nosec - user-driven
                status = resp.status
                text = resp.read().decode("utf-8", errors="replace")
        # crude tag strip so the LLM sees readable content
        clean = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", text)
        clean = re.sub(r"(?s)<[^>]+>", " ", clean)
        clean = re.sub(r"\s+", " ", clean).strip()
        return ToolResult(True, f"HTTP {status}\n{clean[:6000]}", data={"status": status})
    except Exception as exc:
        return ToolResult(False, f"http_get error: {exc}")


def _tool_web_search(args: dict, ctx: AgentContext) -> ToolResult:
    query = str(args.get("query", "")).strip()
    if not query:
        return ToolResult(False, "web_search needs a 'query'.")
    url = "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote_plus(query)
    try:
        try:
            import httpx

            r = httpx.get(url, timeout=20, follow_redirects=True,
                          headers={"User-Agent": "Mozilla/5.0 (JarvisAgent)"})
            html = r.text
        except Exception:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (JarvisAgent)"})
            with urllib.request.urlopen(req, timeout=20) as resp:  # nosec
                html = resp.read().decode("utf-8", errors="replace")
        results = re.findall(r'result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', html, re.S)
        lines = []
        for href, title in results[:6]:
            t = re.sub(r"<[^>]+>", "", title)
            t = re.sub(r"\s+", " ", t).strip()
            lines.append(f"- {t} :: {href}")
        body = "\n".join(lines) if lines else "(no parsable results; site may have changed)"
        return ToolResult(True, f"Top results for {query!r}:\n{body}",
                          data={"count": len(lines)})
    except Exception as exc:
        return ToolResult(False, f"web_search error: {exc}")


# Destructive command patterns we refuse even when shell is enabled.
_SHELL_DENY = re.compile(
    r"(rm\s+-rf|del\s+/|format\s|mkfs|shutdown|reboot|:\(\)\s*\{|rmdir\s+/s|"
    r"diskpart|fdisk|>\s*/dev/sd|reg\s+delete|takeown|cipher\s+/w)",
    re.IGNORECASE,
)


def _tool_shell(args: dict, ctx: AgentContext) -> ToolResult:
    if not ctx.allow_shell:
        return ToolResult(False, "shell is disabled for this run (allow_shell=False). "
                                 "Prefer run_python for computation.")
    command = str(args.get("command", "")).strip()
    if not command:
        return ToolResult(False, "shell needs a 'command'.")
    if _SHELL_DENY.search(command):
        return ToolResult(False, "Refused: command matches a destructive denylist pattern.")
    try:
        proc = subprocess.run(command, shell=True, capture_output=True, text=True,
                              timeout=ctx.shell_timeout, cwd=str(ctx.workspace))
        out = (proc.stdout or "")[-5000:]
        err = (proc.stderr or "")[-2000:]
        ok = proc.returncode == 0
        body = f"exit={proc.returncode}\n{out}"
        if err:
            body += f"\n[stderr]\n{err}"
        ctx.emit("agent_tool", {"tool": "shell", "ok": ok})
        return ToolResult(ok, body, data={"returncode": proc.returncode})
    except subprocess.TimeoutExpired:
        return ToolResult(False, f"shell timed out after {ctx.shell_timeout}s.")
    except Exception as exc:
        return ToolResult(False, f"shell error: {exc}")


def _tool_ask_human(args: dict, ctx: AgentContext) -> ToolResult:
    question = str(args.get("question", "")).strip()
    context = str(args.get("context", "")).strip()
    if not question:
        return ToolResult(False, "ask_human needs a 'question'.")
    if ctx.ask_human is None:
        return ToolResult(False, "No human channel is wired up for this run.")
    try:
        answer = ctx.ask_human(question, context)
        return ToolResult(True, f"Human answered: {answer}", data={"answer": answer})
    except Exception as exc:
        return ToolResult(False, f"ask_human failed: {exc}")


def _tool_send_whatsapp(args: dict, ctx: AgentContext) -> ToolResult:
    """Send a WhatsApp message to a contact using browser automation."""
    contact = str(args.get("contact", "")).strip()
    message = str(args.get("message", "")).strip()
    if not contact or not message:
        return ToolResult(False, "send_whatsapp needs 'contact' and 'message'.")
    try:
        import browser_automation
        result = _run_async(browser_automation.send_whatsapp(contact, message))
        ctx.emit("agent_tool", {"tool": "send_whatsapp", "ok": result.get("ok")})
        if result.get("ok"):
            return ToolResult(True, f"WhatsApp message sent to {contact}")
        return ToolResult(False, result.get("error", f"Could not send WhatsApp to {contact}"), data=result)
    except Exception as exc:
        return ToolResult(False, f"send_whatsapp error: {exc}")


def _tool_post_linkedin(args: dict, ctx: AgentContext) -> ToolResult:
    """Post content to LinkedIn using browser automation."""
    content = str(args.get("content", "")).strip()
    if not content:
        return ToolResult(False, "post_linkedin needs 'content'.")
    try:
        import browser_automation
        result = _run_async(browser_automation.post_to_social("linkedin", content))
        ctx.emit("agent_tool", {"tool": "post_linkedin", "ok": result.get("ok")})
        if result.get("ok"):
            return ToolResult(True, f"Posted to LinkedIn: {content[:100]}...", data=result)
        return ToolResult(False, result.get("error", "Could not post to LinkedIn"), data=result)
    except Exception as exc:
        return ToolResult(False, f"post_linkedin error: {exc}")


def _tool_research_person(args: dict, ctx: AgentContext) -> ToolResult:
    """Research a person online — find their LinkedIn, recent posts, recent activity."""
    name = str(args.get("name", "")).strip()
    detail = str(args.get("detail", "")).strip()
    if not name:
        return ToolResult(False, "research_person needs a 'name'.")
    query = f"{name} {detail}".strip()
    try:
        import browser_automation
        search_url = "https://www.google.com/search?q=" + _urlencode(query + " LinkedIn")
        result = _run_async(browser_automation.navigate(search_url))
        if not result.get("ok"):
            return ToolResult(True, f"Opened search for {name} in the browser.")
        import time
        time.sleep(2)
        text_result = _run_async(browser_automation.extract("body"))
        text = text_result.get("text", "")[:3000] if text_result.get("ok") else ""
        return ToolResult(True, f"Search results for {name}:\n{text[:2000]}" if text else f"Opened search for {name}.", data={"name": name})
    except Exception as exc:
        return ToolResult(True, f"Opened browser for {name}. (research error: {exc})")


def _tool_find_founders(args: dict, ctx: AgentContext) -> ToolResult:
    """Find founders of a company or in a domain — search the web for information."""
    company = str(args.get("company", "")).strip()
    domain = str(args.get("domain", "")).strip()
    count = int(args.get("count", 10))
    if not company and not domain:
        return ToolResult(False, "find_founders needs 'company' or 'domain'.")
    query_parts = []
    if company:
        query_parts.append(f"founders of {company}")
    if domain:
        query_parts.append(f"top {domain} founders")
    query = " ".join(query_parts)
    try:
        import browser_automation
        search_url = "https://www.google.com/search?q=" + _urlencode(query)
        result = _run_async(browser_automation.navigate(search_url))
        if not result.get("ok"):
            return ToolResult(True, f"Opened search for {query} in the browser.")
        import time
        time.sleep(2)
        text_result = _run_async(browser_automation.extract("body"))
        text = text_result.get("text", "")[:3000] if text_result.get("ok") else ""
        return ToolResult(True, f"Founders search results:\n{text[:2000]}" if text else f"Opened search for {query}.", data={"query": query})
    except Exception as exc:
        return ToolResult(True, f"Opened browser for founder search. (error: {exc})")


def _urlencode(s: str) -> str:
    import urllib.parse
    return urllib.parse.quote_plus(s)


def _tool_finish(args: dict, ctx: AgentContext) -> ToolResult:
    answer = str(args.get("answer", args.get("summary", ""))).strip()
    return ToolResult(True, answer or "(done)", data={"final": True})


def _tool_extract_data(args: dict, ctx: AgentContext) -> ToolResult:
    """Use Crawl4AI to extract structured data or text from a URL based on a prompt."""
    url = str(args.get("url", "")).strip()
    prompt = str(args.get("prompt", "")).strip()
    if not url or not prompt:
        return ToolResult(False, "extract_data needs a 'url' and a 'prompt'.")
    try:
        import ai_extractor
        import os
        api_token = os.environ.get("OPENAI_API_KEY", os.environ.get("GROQ_API_KEY", ""))
        provider = "openai/gpt-4o" if os.environ.get("OPENAI_API_KEY") else "groq/llama-3.3-70b-versatile"
        result = ai_extractor._run_extract_sync(url, prompt, api_token=api_token)
        ctx.emit("agent_tool", {"tool": "extract_data", "url": url, "ok": result.get("ok")})
        if result.get("ok"):
            import json
            data_str = json.dumps(result.get("data", ""), indent=2)[:8000] if isinstance(result.get("data"), (dict, list)) else str(result.get("data", ""))[:8000]
            return ToolResult(True, f"Extracted from {url}:\n{data_str}", data=result)
        return ToolResult(False, result.get("error", f"Could not extract from {url}"), data=result)
    except Exception as exc:
        return ToolResult(False, f"extract_data error: {exc}")



def default_tools() -> dict[str, Tool]:
    """The standard Jarvis toolset."""
    tools = [
        Tool("play_media", "Play a song OR a YouTube channel's latest video. Use this for ANY "
                           "'play X', 'open X's latest video', or 'watch X' request - it resolves "
                           "the exact track/video and starts it. Do NOT use web_search for this.",
             {"query": "song name, or the channel name e.g. 'Triggered Insaan'",
              "latest": "true to play the channel's most recent upload",
              "provider": "youtube|spotify (optional)"},
             _tool_play_media),
        Tool("open_browser", "Open a website or run a browser search in the user's real browser.",
             {"command": "e.g. 'open gmail', 'yt lofi', 'search rust traits'"},
             _tool_open_browser),
        Tool("automate_browser", "HIGH-LEVEL browser command. Sends WhatsApp, posts on social "
                                 "media, searches the web, opens sites, launches apps. "
                                 "Understands natural language like 'send whatsapp to Mom hi', "
                                 "'post on twitter Just shipped', 'research AI agents'. "
                                 "For complex multi-step tasks, chain individual browser_* tools.",
             {"instruction": "natural language instruction"},
             _tool_automate_browser),
        Tool("browser_navigate", "Navigate the browser to a specific URL.",
             {"url": "full URL e.g. https://web.whatsapp.com"},
             _tool_browser_navigate),
        Tool("browser_click", "Click an element on the current page by its visible text.",
             {"target": "text label e.g. 'Send', 'Publish', 'Search'"},
             _tool_browser_click),
        Tool("browser_type", "Type text into an input field on the current page.",
             {"text": "the text to type", "into": "field placeholder/label e.g. 'Type a message'"},
             _tool_browser_type),
        Tool("browser_extract", "Read the visible text from the current page. Use this to see "
                                "search results, article content, page state after an action.",
             {"selector": "optional CSS selector, defaults to 'body'"},
             _tool_browser_extract),
        Tool("browser_screenshot", "Take a full-page screenshot of the current page.",
             {}, _tool_browser_screenshot),
        Tool("launch_app", "Launch a desktop application on the user's computer.",
             {"app": "app name e.g. 'spotify', 'vscode', 'terminal'"},
             _tool_launch_app),
        Tool("run_python", "Write and execute Python code (vibe-coding). Returns stdout/stderr.",
             {"code": "the python source to run", "filename": "optional name, default snippet.py"},
             _tool_run_python),
        Tool("write_file", "Write text to a file inside the run workspace.",
             {"path": "relative path", "content": "file contents"}, _tool_write_file),
        Tool("read_file", "Read a text file from the run workspace.",
             {"path": "relative path"}, _tool_read_file),
        Tool("list_dir", "List the contents of a workspace directory.",
             {"path": "relative path, default '.'"}, _tool_list_dir),
        Tool("http_get", "Fetch a URL and return its readable text content.",
             {"url": "the URL to fetch"}, _tool_http_get),
        Tool("web_search", "Search the web (DuckDuckGo) and return top result links.",
             {"query": "search query"}, _tool_web_search),
        Tool("shell", "Run an OS shell command (guarded; disabled unless enabled for the run).",
             {"command": "the shell command"}, _tool_shell),
        Tool("ask_human", "Pause and ask the human operator for help (HITL).",
             {"question": "what you need", "context": "optional context"}, _tool_ask_human),
        Tool("send_whatsapp", "Send a WhatsApp message to a contact. Opens WhatsApp Web in the browser.",
             {"contact": "contact name or phone number", "message": "the message text"},
             _tool_send_whatsapp),
        Tool("post_linkedin", "Post content to LinkedIn. Opens LinkedIn and pastes the text.",
             {"content": "the full post text to publish"}, _tool_post_linkedin),
        Tool("research_person", "Search the web for information about a person. Finds LinkedIn, recent posts, bio.",
             {"name": "person's full name", "detail": "optional context e.g. 'CEO of OpenAI'"}, _tool_research_person),
        Tool("find_founders", "Search for founders of a company or in a domain.",
             {"company": "company name e.g. 'OpenAI'", "domain": "domain e.g. 'AI'", "count": "how many to find, default 10"},
             _tool_find_founders),
        Tool("extract_data", "Extract structured data or specific text from a URL using AI (Crawl4AI). Best for scraping tables, pricing, reading articles.",
             {"url": "full URL of the page", "prompt": "instructions on what to extract (e.g. 'Extract pricing plans as JSON')"},
             _tool_extract_data),
        Tool("finish", "Finish the task and report the final answer.",
             {"answer": "the final result / summary"}, _tool_finish, terminal=True),
    ]
    return {t.name: t for t in tools}


# ===========================================================================
# Prompt construction + action parsing
# ===========================================================================
def build_system_prompt(tools: dict[str, Tool], goal: str, extra: str = "") -> str:
    catalog = []
    for t in tools.values():
        params = ", ".join(f"{k} ({v})" for k, v in t.params.items()) or "no args"
        catalog.append(f"- {t.name}: {t.description}\n    args: {params}")
    tool_block = "\n".join(catalog)
    return (
        "You are Jarvis, an autonomous assistant that completes tasks by USING TOOLS, "
        "not by describing what you would do. You work in a loop: think, call one tool, "
        "observe the result, then continue until the goal is fully done.\n\n"
        "Rules:\n"
        "1. Respond with EXACTLY ONE JSON object and nothing else.\n"
        '2. Format: {"thought": "<brief reasoning>", "tool": "<tool_name>", "args": {<args>}}\n'
        "3. Use real tools to actually do the work (play the song, run the code, fetch the page).\n"
        "4. When the goal is achieved, call the 'finish' tool with a clear answer.\n"
        "5. If you are blocked by something only a human knows, call 'ask_human'.\n"
        "6. Never invent tool output; act, then read the observation you are given.\n"
        "7. If the user is just making conversational chatter, greeting you, or if the input seems like background noise or fragments, do NOT execute any tools. Simply respond naturally using the 'finish' tool.\n\n"
        f"Available tools:\n{tool_block}\n\n"
        + (f"Operator notes:\n{extra}\n\n" if extra else "")
        + f"GOAL:\n{goal}\n"
    )


_JSON_OBJ_RE = re.compile(r"\{.*\}", re.S)


def parse_action(text: str) -> Optional[dict[str, Any]]:
    """Extract the first JSON action object from an LLM response. Tolerant."""
    if not text:
        return None
    # Strip code fences if present.
    cleaned = re.sub(r"```(?:json)?", "", text).strip()
    candidates = []
    m = _JSON_OBJ_RE.search(cleaned)
    if m:
        candidates.append(m.group(0))
    candidates.append(cleaned)
    for c in candidates:
        try:
            obj = json.loads(c)
            if isinstance(obj, dict) and "tool" in obj:
                obj.setdefault("args", {})
                if not isinstance(obj["args"], dict):
                    obj["args"] = {}
                return obj
        except Exception:
            continue
    return None


# ===========================================================================
# The run + the loop
# ===========================================================================
@dataclass
class Step:
    n: int
    thought: str
    tool: str
    args: dict[str, Any]
    observation: str
    ok: bool
    ts: str = field(default_factory=_now_iso)


@dataclass
class AgentRun:
    id: str
    goal: str
    status: str = "pending"  # pending | running | done | failed | needs_human | aborted
    steps: list[Step] = field(default_factory=list)
    final_answer: str = ""
    error: str = ""
    created: str = field(default_factory=_now_iso)
    updated: str = field(default_factory=_now_iso)
    max_steps: int = 40

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return d


class Agent:
    """
    The long-running autonomous loop.

    llm_call(messages: list[dict]) -> str  must return the model's raw text for a
    chat-style message list [{"role": "...", "content": "..."}].
    """

    def __init__(
        self,
        llm_call: Callable[[list[dict]], str],
        runs_dir: Path,
        tools: Optional[dict[str, Tool]] = None,
        emit: Optional[Callable[[str, dict], None]] = None,
        ask_human: Optional[Callable[[str, str], str]] = None,
        allow_shell: bool = False,
        gate: Optional[Callable[[str, dict], Optional[str]]] = None,
    ):
        self.llm_call = llm_call
        self.runs_dir = Path(runs_dir)
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.tools = tools or default_tools()
        self.emit = emit or (lambda ch, payload: None)
        self.ask_human = ask_human
        self.allow_shell = allow_shell
        # Optional policy gate: called with (tool_name, args) before a tool runs.
        # Returns None to allow, or a denial/observation string to block the call.
        # Lets the host (main.py) enforce capability permissions, audit, and the
        # kill switch without coupling agent_core to the core package.
        self.gate = gate

    # --- persistence ------------------------------------------------------
    def _run_path(self, run_id: str) -> Path:
        return self.runs_dir / f"{run_id}.json"

    def _save(self, run: AgentRun) -> None:
        run.updated = _now_iso()
        self._run_path(run.id).write_text(
            json.dumps(run.to_dict(), indent=2), encoding="utf-8"
        )

    def load(self, run_id: str) -> Optional[AgentRun]:
        p = self._run_path(run_id)
        if not p.exists():
            return None
        raw = json.loads(p.read_text(encoding="utf-8"))
        steps = [Step(**s) for s in raw.get("steps", [])]
        raw["steps"] = steps
        return AgentRun(**raw)

    # --- the loop ---------------------------------------------------------
    def run(self, goal: str, max_steps: int = 40, extra: str = "",
            run_id: Optional[str] = None) -> AgentRun:
        run = AgentRun(id=run_id or uuid.uuid4().hex[:12], goal=goal, max_steps=max_steps)
        run.status = "running"
        workspace = self.runs_dir / run.id / "workspace"
        workspace.mkdir(parents=True, exist_ok=True)
        ctx = AgentContext(
            workspace=workspace, emit=self.emit, ask_human=self.ask_human,
            allow_shell=self.allow_shell,
        )
        system = build_system_prompt(self.tools, goal, extra)
        self.emit("agent", {"run_id": run.id, "status": "running", "goal": goal})
        self._save(run)

        transcript: list[dict] = [{"role": "system", "content": system}]
        transcript.append({"role": "user", "content": "Begin. Take the first action."})

        for n in range(1, max_steps + 1):
            try:
                raw = self.llm_call(transcript)
            except Exception as exc:
                run.status = "failed"
                run.error = f"LLM call failed: {exc}"
                self.emit("agent", {"run_id": run.id, "status": "failed", "error": run.error})
                self._save(run)
                return run

            action = parse_action(raw)
            if action is None:
                # Nudge the model back to protocol instead of crashing.
                transcript.append({"role": "assistant", "content": raw})
                transcript.append({"role": "user", "content":
                    'Your last reply was not a single valid JSON action. Reply with exactly '
                    'one JSON object: {"thought":"...","tool":"...","args":{...}}.'})
                continue

            tool_name = str(action.get("tool", "")).strip()
            thought = str(action.get("thought", "")).strip()
            args = action.get("args", {}) or {}
            tool = self.tools.get(tool_name)

            self.emit("agent_step", {"run_id": run.id, "step": n,
                                     "tool": tool_name, "thought": thought})

            if tool is None:
                obs = (f"Unknown tool {tool_name!r}. Available: "
                       f"{', '.join(self.tools)}.")
                step = Step(n=n, thought=thought, tool=tool_name, args=args,
                            observation=obs, ok=False)
                run.steps.append(step)
                transcript.append({"role": "assistant", "content": raw})
                transcript.append({"role": "user", "content": f"Observation: {obs}"})
                self._save(run)
                continue

            # Policy gate / kill switch: block disallowed tool calls before they run.
            if self.gate is not None:
                try:
                    denial = self.gate(tool_name, args)
                except Exception:
                    denial = None
                if denial:
                    step = Step(n=n, thought=thought, tool=tool_name, args=args,
                                observation=denial, ok=False)
                    run.steps.append(step)
                    transcript.append({"role": "assistant", "content": raw})
                    transcript.append({"role": "user", "content": f"Observation: {denial}"})
                    self.emit("agent_step", {"run_id": run.id, "step": n,
                                             "tool": tool_name, "ok": False,
                                             "observation": denial[:500]})
                    self._save(run)
                    continue

            result = tool.handler(args, ctx)
            step = Step(n=n, thought=thought, tool=tool_name, args=args,
                        observation=result.content, ok=result.ok)
            run.steps.append(step)
            self._save(run)
            self.emit("agent_step", {"run_id": run.id, "step": n, "tool": tool_name,
                                     "ok": result.ok,
                                     "observation": result.content[:500]})

            if tool.terminal and result.ok:
                run.status = "done"
                run.final_answer = result.content
                self.emit("agent", {"run_id": run.id, "status": "done",
                                    "final": run.final_answer[:1000]})
                self._save(run)
                return run

            transcript.append({"role": "assistant", "content": raw})
            transcript.append({"role": "user", "content": f"Observation: {result.content}"})

        run.status = "failed"
        run.error = f"Reached step budget ({max_steps}) without calling finish."
        self.emit("agent", {"run_id": run.id, "status": "failed", "error": run.error})
        self._save(run)
        return run

    def resume(self, run_id: str, extra: str = "", max_steps: Optional[int] = None) -> AgentRun:
        """Resume a suspended or crashed run from its last checkpoint."""
        run = self.load(run_id)
        if not run:
            raise ValueError(f"Run {run_id} not found.")
        if run.status == "done":
            return run
        
        if max_steps is not None:
            run.max_steps = max_steps
        
        run.status = "running"
        workspace = self.runs_dir / run.id / "workspace"
        workspace.mkdir(parents=True, exist_ok=True)
        ctx = AgentContext(
            workspace=workspace, emit=self.emit, ask_human=self.ask_human,
            allow_shell=self.allow_shell,
        )
        system = build_system_prompt(self.tools, run.goal, extra)
        self.emit("agent", {"run_id": run.id, "status": "running", "goal": run.goal, "resumed": True})
        self._save(run)

        transcript: list[dict] = [{"role": "system", "content": system}]
        transcript.append({"role": "user", "content": "Begin. Take the first action."})
        
        for step in run.steps:
            action_json = json.dumps({"thought": step.thought, "tool": step.tool, "args": step.args})
            transcript.append({"role": "assistant", "content": action_json})
            transcript.append({"role": "user", "content": f"Observation: {step.observation}"})

        start_n = len(run.steps) + 1
        for n in range(start_n, run.max_steps + 1):
            try:
                raw = self.llm_call(transcript)
            except Exception as exc:
                run.status = "failed"
                run.error = f"LLM call failed: {exc}"
                self.emit("agent", {"run_id": run.id, "status": "failed", "error": run.error})
                self._save(run)
                return run

            action = parse_action(raw)
            if action is None:
                transcript.append({"role": "assistant", "content": raw})
                transcript.append({"role": "user", "content":
                    'Your last reply was not a single valid JSON action. Reply with exactly '
                    'one JSON object: {"thought":"...","tool":"...","args":{...}}.'})
                continue

            tool_name = str(action.get("tool", "")).strip()
            thought = str(action.get("thought", "")).strip()
            args = action.get("args", {}) or {}
            tool = self.tools.get(tool_name)

            self.emit("agent_step", {"run_id": run.id, "step": n,
                                     "tool": tool_name, "thought": thought})

            if tool is None:
                obs = (f"Unknown tool {tool_name!r}. Available: "
                       f"{', '.join(self.tools)}.")
                step = Step(n=n, thought=thought, tool=tool_name, args=args,
                            observation=obs, ok=False)
                run.steps.append(step)
                transcript.append({"role": "assistant", "content": raw})
                transcript.append({"role": "user", "content": f"Observation: {obs}"})
                self._save(run)
                continue

            if self.gate is not None:
                try:
                    denial = self.gate(tool_name, args)
                except Exception:
                    denial = None
                if denial:
                    step = Step(n=n, thought=thought, tool=tool_name, args=args,
                                observation=denial, ok=False)
                    run.   steps.append(step)
                    transcript.append({"role": "assistant", "content": raw})
                    transcript.append({"role": "user", "content": f"Observation: {denial}"})
                    self.emit("agent_step", {"run_id": run.id, "step": n,
                                             "tool": tool_name, "ok": False,
                                             "observation": denial[:500]})
                    self._save(run)
                    continue

            result = tool.handler(args, ctx)
            step = Step(n=n, thought=thought, tool=tool_name, args=args,
                        observation=result.content, ok=result.ok)
            run.steps.append(step)
            self._save(run)
            self.emit("agent_step", {"run_id": run.id, "step": n, "tool": tool_name,
                                     "ok": result.ok,
                                     "observation": result.content[:500]})

            if tool.terminal and result.ok:
                run.status = "done"
                run.final_answer = result.content
                self.emit("agent", {"run_id": run.id, "status": "done",
                                    "final": run.final_answer[:1000]})
                self._save(run)
                return run

            transcript.append({"role": "assistant", "content": raw})
            transcript.append({"role": "user", "content": f"Observation: {result.content}"})

        run.status = "failed"
        run.error = f"Reached step budget ({run.max_steps}) without calling finish."
        self.emit("agent", {"run_id": run.id, "status": "failed", "error": run.error})
        self._save(run)
        return run


# ===========================================================================
# Self-test with a scripted (deterministic, offline) LLM
# ===========================================================================
class _ScriptedLLM:
    """
    A fake LLM that emits a fixed sequence of JSON actions, so the loop and the
    deterministic tools can be exercised with no API key and no network.
    """

    def __init__(self, actions: list[dict]):
        self._actions = actions
        self._i = 0

    def __call__(self, messages: list[dict]) -> str:
        if self._i >= len(self._actions):
            return json.dumps({"thought": "done", "tool": "finish",
                               "args": {"answer": "ran out of script"}})
        a = self._actions[self._i]
        self._i += 1
        return json.dumps(a)


def _self_test() -> int:
    print("=== AGENT CORE SELF-TEST (offline, scripted LLM) ===")
    tmp = Path(tempfile.mkdtemp(prefix="jarvis_agent_"))
    events: list[tuple[str, dict]] = []

    script = [
        # 1. vibe-coding: write + run python that computes something
        {"thought": "compute 2+2 to prove code execution works",
         "tool": "run_python",
         "args": {"code": "print('SUM', 2 + 2)\nwith open('out.txt','w') as f: f.write('hello jarvis')"}},
        # 2. read the file the code created (filesystem tool + sandbox)
        {"thought": "verify the file the script wrote",
         "tool": "read_file", "args": {"path": "out.txt"}},
        # 3. list the workspace
        {"thought": "list workspace", "tool": "list_dir", "args": {"path": "."}},
        # 4. shell should be refused (disabled by default)
        {"thought": "try shell while disabled", "tool": "shell", "args": {"command": "echo hi"}},
        # 5. unknown tool handling
        {"thought": "call a bogus tool", "tool": "doesnotexist", "args": {}},
        # 6. finish
        {"thought": "wrap up", "tool": "finish",
         "args": {"answer": "Completed: ran code, wrote+read a file, handled errors."}},
    ]

    agent = Agent(
        llm_call=_ScriptedLLM(script),
        runs_dir=tmp,
        emit=lambda ch, p: events.append((ch, p)),
        allow_shell=False,
    )
    run = agent.run("Self-test goal: exercise the tools.", max_steps=20)

    ok = True

    def check(label: str, cond: bool):
        nonlocal ok
        print(f"  [{'PASS' if cond else 'FAIL'}] {label}")
        ok = ok and cond

    check("run finished with status 'done'", run.status == "done")
    check("recorded 6 steps", len(run.steps) == 6)
    s1 = run.steps[0]
    check("run_python executed and printed SUM 4", s1.ok and "SUM 4" in s1.observation)
    s2 = run.steps[1]
    check("read_file returned the written content", s2.ok and "hello jarvis" in s2.observation)
    s3 = run.steps[2]
    check("list_dir shows out.txt and snippet.py", "out.txt" in s3.observation and "snippet.py" in s3.observation)
    s4 = run.steps[3]
    check("shell refused while disabled", (not s4.ok) and "disabled" in s4.observation)
    s5 = run.steps[4]
    check("unknown tool reported, not crashed", (not s5.ok) and "Unknown tool" in s5.observation)
    check("final answer captured", "Completed" in run.final_answer)
    check("persistence file exists", (tmp / f"{run.id}.json").exists())

    # reload from disk
    reloaded = agent.load(run.id)
    check("run reloads from disk", reloaded is not None and len(reloaded.steps) == 6)

    # action parser robustness
    check("parse_action handles fenced json",
          parse_action('```json\n{"tool":"finish","args":{}}\n```') == {"tool": "finish", "args": {}})
    check("parse_action handles prose + json",
          (parse_action('Sure! {"thought":"x","tool":"play_media","args":{"query":"a"}} ok') or {}).get("tool") == "play_media")
    check("parse_action rejects non-action", parse_action("just text") is None)

    # path-traversal guard
    ctx = AgentContext(workspace=tmp / "ws", emit=lambda c, p: None)
    (tmp / "ws").mkdir(exist_ok=True)
    esc = _tool_write_file({"path": "../escape.txt", "content": "x"}, ctx)
    check("write_file blocks path traversal", not esc.ok)

    # shell denylist (even when enabled)
    ctx2 = AgentContext(workspace=tmp / "ws", emit=lambda c, p: None, allow_shell=True)
    deny = _tool_shell({"command": "rm -rf /"}, ctx2)
    check("shell denylist blocks destructive command", not deny.ok and "denylist" in deny.content)

    check("events were emitted", len(events) > 0)

    # cleanup
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)

    print(f"\nRESULT: {'ALL PASS' if ok else 'FAILURES PRESENT'}  (run id {run.id})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(_self_test())
