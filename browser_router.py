"""
browser_router.py
===============================================================================
Deterministic, NO-LLM browser command engine.

This module lets the user drive their REAL default browser from a single plain-
English command, with zero dependencies and zero tokens spent. It uses the
Python standard library `webbrowser` module to open the user's actual browser
profile (so login sessions, cookies, and history all carry over), and layers an
optional Playwright backend on top for richer actions (screenshot, PDF, page
text extraction) that degrades gracefully when Playwright is not installed.

Design goals
------------
- No LLM, no API key, no tokens. Pure deterministic parsing.
- Works on Python 3.10 out of the box (webbrowser is stdlib).
- Instant: opening a tab is ~10ms vs ~30s+ for an LLM-driven agent.
- Private: runs locally, opens the user's own browser, nothing leaves the box.

Command grammar (examples)
--------------------------
    open youtube                      -> https://youtube.com
    youtube                           -> (shortcut) youtube.com
    search rust async traits          -> Google search
    google rust async traits          -> Google search
    g rust async traits               -> Google search
    github tokio                      -> GitHub search for "tokio"
    gh tokio                          -> GitHub search
    maps coffee near me               -> Google Maps
    map coffee near me                -> Google Maps
    gmail                             -> Gmail
    chatgpt                           -> ChatGPT
    claude                            -> Claude
    stackoverflow python decorators   -> Stack Overflow search
    so python decorators              -> Stack Overflow search
    wikipedia alan turing             -> Wikipedia search
    wiki alan turing                  -> Wikipedia search
    linkedin                          -> LinkedIn
    x elonmusk                        -> X/Twitter profile @elonmusk
    twitter python                    -> Twitter search
    reddit machinelearning            -> Reddit search
    youtube lofi study music          -> YouTube search
    yt lofi study music               -> YouTube search
    scholar vision transformer        -> Google Scholar search
    arxiv 2401.04088                  -> arXiv paper
    amazon mechanical keyboard        -> Amazon search
    wiki-en alan turing               -> Wikipedia (English)
    goto https://news.ycombinator.com -> raw URL open

Rich actions (require Playwright, optional):
    screenshot https://example.com -> saves PNG to data/screenshots/
    pdf https://example.com        -> saves PDF to data/pdfs/
    text https://example.com       -> returns extracted page text

Anything unrecognized is treated as a plain web search.
===============================================================================
"""

from __future__ import annotations

import os
import shutil
import re
import shlex
import threading
import urllib.parse
import webbrowser

# ===========================================================================
# Force Python's webbrowser module to use Brave as the default browser.
# This ensures ALL webbrowser.open() calls (even from third-party code)
# open Brave instead of whatever Windows has as "default".
# ===========================================================================
_BRAVE_EXE = None
for _p in [
    os.environ.get("BRAVE_PATH", ""),
    r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
    r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"),
]:
    if _p and os.path.isfile(_p):
        _BRAVE_EXE = _p
        break

if _BRAVE_EXE:
    webbrowser.register("brave", None,
                        webbrowser.BackgroundBrowser(_BRAVE_EXE))
    webbrowser.get("brave")  # make it resolve
    # Override the default get() to always return Brave
    _original_webbrowser_get = webbrowser.get
    def _patched_get(using=None):
        if using is None:
            return webbrowser.get("brave")
        return _original_webbrowser_get(using)
    webbrowser.get = _patched_get
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional


# ===========================================================================
# Optional Playwright backend (degrades gracefully if absent)
# ===========================================================================
try:
    from playwright.sync_api import sync_playwright  # type: ignore
    PLAYWRIGHT_AVAILABLE = True
except Exception:  # pragma: no cover
    PLAYWRIGHT_AVAILABLE = False


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ===========================================================================
# Route table — the heart of the deterministic parser.
# Each route is (aliases, builder). The builder receives the parsed query and
# returns a final URL. Order matters: more specific aliases first.
# ===========================================================================

def _qsearch(base: str, query: str, param: str = "q") -> str:
    """Build a search URL against `base` using `param`."""
    return f"{base}?{param}={urllib.parse.quote_plus(query)}"


# Top-level site shortcuts (no query). `open <alias>` or just `<alias>`.
SITE_SHORTCUTS: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "yt": "https://www.youtube.com",
    "github": "https://github.com",
    "gh": "https://github.com",
    "gmail": "https://mail.google.com",
    "gmaps": "https://maps.google.com",
    "maps": "https://maps.google.com",
    "google": "https://www.google.com",
    "linkedin": "https://www.linkedin.com",
    "li": "https://www.linkedin.com",
    "twitter": "https://twitter.com",
    "x": "https://twitter.com",
    "reddit": "https://www.reddit.com",
    "chatgpt": "https://chat.openai.com",
    "claude": "https://claude.ai",
    "gemini": "https://gemini.google.com",
    "grok": "https://grok.x.ai",
    "stackoverflow": "https://stackoverflow.com",
    "so": "https://stackoverflow.com",
    "wikipedia": "https://www.wikipedia.org",
    "wiki": "https://www.wikipedia.org",
    "scholar": "https://scholar.google.com",
    "arxiv": "https://arxiv.org",
    "amazon": "https://www.amazon.com",
    "hackernews": "https://news.ycombinator.com",
    "hn": "https://news.ycombinator.com",
    "figma": "https://www.figma.com",
    "notion": "https://www.notion.so",
    "drive": "https://drive.google.com",
    "calendar": "https://calendar.google.com",
    "cal": "https://calendar.google.com",
    "docs": "https://docs.google.com",
    "whatsapp": "https://web.whatsapp.com",
    "spotify": "https://open.spotify.com",
    "netflix": "https://www.netflix.com",
}

# Search routes: alias -> (base search URL, query param). When a query is
# supplied after the alias, we search; when no query, we open the site home.
SEARCH_ROUTES: dict[str, tuple[str, str]] = {
    "google": ("https://www.google.com/search", "q"),
    "g": ("https://www.google.com/search", "q"),
    "search": ("https://www.google.com/search", "q"),
    "youtube": ("https://www.youtube.com/results", "search_query"),
    "yt": ("https://www.youtube.com/results", "search_query"),
    "github": ("https://github.com/search", "q"),
    "gh": ("https://github.com/search", "q"),
    "stackoverflow": ("https://stackoverflow.com/search", "q"),
    "so": ("https://stackoverflow.com/search", "q"),
    "wikipedia": ("https://en.wikipedia.org/w/index.php", "search"),
    "wiki": ("https://en.wikipedia.org/w/index.php", "search"),
    "wiki-en": ("https://en.wikipedia.org/w/index.php", "search"),
    "reddit": ("https://www.reddit.com/search/", "q"),
    "twitter": ("https://twitter.com/search", "q"),
    "x": ("https://twitter.com/search", "q"),
    "maps": ("https://www.google.com/maps/search/", "query"),
    "map": ("https://www.google.com/maps/search/", "query"),
    "scholar": ("https://scholar.google.com/scholar", "q"),
    "amazon": ("https://www.amazon.com/s", "k"),
    "duckduckgo": ("https://duckduckgo.com/", "q"),
    "ddg": ("https://duckduckgo.com/", "q"),
    "bing": ("https://www.bing.com/search", "q"),
    "perplexity": ("https://www.perplexity.ai/search", "q"),
}

# arXiv is special: bare number -> paper, else search.
ARXIV_BASE = "https://arxiv.org"


# ===========================================================================
# Parser
# ===========================================================================
_URL_RE = re.compile(r"^(https?://|www\.)", re.IGNORECASE)
_ARXIV_ID_RE = re.compile(r"^\d{4}\.\d{4,5}(v\d+)?$")


@dataclass
class ParseResult:
    """The structured outcome of parsing a command, before any side effects."""

    action: str  # open | search | goto | screenshot | pdf | text | unknown
    url: str
    engine: str = "webbrowser"  # webbrowser | playwright
    raw_command: str = ""
    note: str = ""


def _looks_like_url(token: str) -> bool:
    if _URL_RE.match(token):
        return True
    # bare domain like example.com or sub.example.co.uk
    if "." in token and " " not in token and not token.startswith("/"):
        host = token.split("/")[0].split(":")[0]
        return "." in host and " " not in host
    return False


def _normalize_url(token: str) -> str:
    token = token.strip()
    if token.startswith("http://") or token.startswith("https://"):
        return token
    if token.startswith("www."):
        return "https://" + token
    if _looks_like_url(token):
        return "https://" + token
    return token


def parse_command(command: str) -> ParseResult:
    """Parse a raw command string into a ParseResult. Pure function (no IO)."""
    raw = (command or "").strip()
    if not raw:
        return ParseResult(action="unknown", url="", note="Empty command")

    # 1) Try to tokenize. Falls back to a simple split on failure (e.g. on
    #    Windows where shlex can choke on certain quotes) so we never crash.
    try:
        tokens = shlex.split(raw, posix=False)
        tokens = [t.strip().strip('"').strip("'") for t in tokens if t.strip()]
    except ValueError:
        tokens = raw.split()
    if not tokens:
        return ParseResult(action="unknown", url="", note="Empty command")

    head = tokens[0].lower()
    rest = " ".join(tokens[1:]).strip()

    # --- Rich Playwright actions -------------------------------------------
    if head in ("screenshot", "shot", "ss") and rest:
        return ParseResult(
            action="screenshot",
            url=_normalize_url(rest.split()[0]),
            engine="playwright",
            raw_command=raw,
            note="Capture a full-page screenshot (requires Playwright).",
        )
    if head in ("pdf",) and rest:
        return ParseResult(
            action="pdf",
            url=_normalize_url(rest.split()[0]),
            engine="playwright",
            raw_command=raw,
            note="Save the page as PDF (requires Playwright).",
        )
    if head in ("text", "read", "extract") and rest:
        return ParseResult(
            action="text",
            url=_normalize_url(rest.split()[0]),
            engine="playwright",
            raw_command=raw,
            note="Extract the visible text of a page (requires Playwright).",
        )

    # --- Explicit openers --------------------------------------------------
    if head in ("open", "go", "launch", "visit") and rest:
        # `open youtube` -> site, `open <url>` -> url
        first = rest.split()[0].lower()
        if first in SITE_SHORTCUTS and len(rest.split()) == 1:
            return ParseResult("open", SITE_SHORTCUTS[first], raw_command=raw)
        return ParseResult("open", _normalize_url(rest.split()[0]), raw_command=raw)

    if head in ("goto", "url", "to") and rest:
        return ParseResult("goto", _normalize_url(rest.split()[0]), raw_command=raw)

    # --- arXiv special handling -------------------------------------------
    if head in ("arxiv",):
        if not rest:
            return ParseResult("open", ARXIV_BASE, raw_command=raw)
        first = rest.split()[0]
        if _ARXIV_ID_RE.match(first):
            return ParseResult("open", f"{ARXIV_BASE}/abs/{first}", raw_command=raw,
                               note=f"arXiv paper {first}")
        return ParseResult("search", _qsearch(f"{ARXIV_BASE}/search/", rest, "search_query"),
                           raw_command=raw)

    # --- Twitter/X profile shortcut: `x <handle>` with no spaces -----------
    if head in ("x", "twitter") and rest:
        first = rest.split()[0]
        if first.startswith("@") or (re.match(r"^[A-Za-z0-9_]+$", first) and len(rest.split()) == 1):
            handle = first.lstrip("@")
            return ParseResult("open", f"https://twitter.com/{handle}", raw_command=raw,
                               note=f"X/Twitter profile @{handle}")
        return ParseResult("search", _qsearch("https://twitter.com/search", rest, "q"),
                           raw_command=raw)

    # --- Search routes (alias + query) -------------------------------------
    if head in SEARCH_ROUTES and rest:
        base, param = SEARCH_ROUTES[head]
        return ParseResult("search", _qsearch(base, rest, param), raw_command=raw)

    # --- Bare alias with no query -> site home -----------------------------
    if head in SITE_SHORTCUTS and not rest:
        return ParseResult("open", SITE_SHORTCUTS[head], raw_command=raw)

    # --- Bare URL / domain -------------------------------------------------
    if _looks_like_url(head) and len(tokens) == 1:
        return ParseResult("open", _normalize_url(head), raw_command=raw)

    # --- Default: treat the whole thing as a Google web search ------------
    return ParseResult("search", _qsearch("https://www.google.com/search", raw, "q"),
                       raw_command=raw, note="No command recognized — fell back to web search.")


# ===========================================================================
# Execution layer
# ===========================================================================
@dataclass
class ExecResult:
    """Result of executing a parsed command."""

    ok: bool
    action: str
    url: str
    engine: str
    note: str = ""
    file_path: Optional[str] = None  # for screenshot/pdf
    text: Optional[str] = None  # for text extraction
    error: Optional[str] = None
    ts: str = field(default_factory=_now_iso)


_BRAVE_PATHS = [
    os.environ.get("BRAVE_PATH", ""),
    r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
    r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"),
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "/usr/bin/brave-browser",
    "/usr/bin/brave",
]


def _get_brave() -> Optional[str]:
    """Return the Brave executable path if available, else None."""
    for p in _BRAVE_PATHS:
        if p and os.path.isfile(p):
            return p
    return shutil.which("brave") or shutil.which("brave-browser")


def _open_in_browser(url: str, new: int = 2) -> bool:
    """
    Open url in Brave. Falls back to system default ONLY if Brave is not found.
    Fire-and-forget: returns immediately without waiting for Brave to fully start.
    """
    brave = _get_brave()
    try:
        if brave:
            import subprocess as _sp
            _sp.Popen([brave, url],
                      stdout=_sp.DEVNULL, stderr=_sp.DEVNULL)
            return True
        else:
            webbrowser.open(url, new=new, autoraise=True)
            return True
    except Exception:
        return False


def _run_playwright(action: str, url: str, out_dir) -> ExecResult:
    """Run a Playwright action (screenshot/pdf/text). Requires Playwright."""
    if not PLAYWRIGHT_AVAILABLE:
        return ExecResult(
            ok=False, action=action, url=url, engine="playwright",
            error=("Playwright is not installed. Install it with "
                   "`pip install playwright && playwright install chromium` to enable "
                   "screenshots, PDFs, and text extraction."),
        )
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
                if action == "screenshot":
                    fp = out_dir / f"shot_{stamp}.png"
                    page.screenshot(path=str(fp), full_page=True)
                    return ExecResult(ok=True, action=action, url=url,
                                      engine="playwright", file_path=str(fp),
                                      note="Full-page screenshot saved.")
                if action == "pdf":
                    fp = out_dir / f"page_{stamp}.pdf"
                    page.pdf(path=str(fp))
                    return ExecResult(ok=True, action=action, url=url,
                                      engine="playwright", file_path=str(fp),
                                      note="Page saved as PDF.")
                if action == "text":
                    # Prefer semantic main content, fall back to body text.
                    txt = page.evaluate(
                        "() => (document.body && document.body.innerText) ? "
                        "document.body.innerText.slice(0, 20000) : ''"
                    )
                    return ExecResult(ok=True, action=action, url=url,
                                      engine="playwright", text=txt or "",
                                      note="Page text extracted.")
            finally:
                browser.close()
    except Exception as exc:  # pragma: no cover - network/browser dependent
        return ExecResult(ok=False, action=action, url=url, engine="playwright",
                          error=str(exc))
    return ExecResult(ok=False, action=action, url=url, engine="playwright",
                      error="Unknown action.")


def execute(parsed: ParseResult, out_dir=None) -> ExecResult:
    """Execute a parsed command. The only IO happens here."""
    if out_dir is None:
        from pathlib import Path
        out_dir = Path("data") / "browser"

    if parsed.action in ("screenshot", "pdf", "text"):
        return _run_playwright(parsed.action, parsed.url, out_dir)

    # open / search / goto all just open a URL in the default browser.
    if parsed.action in ("open", "search", "goto"):
        ok = _open_in_browser(parsed.url)
        return ExecResult(
            ok=ok, action=parsed.action, url=parsed.url,
            engine="webbrowser", note=parsed.note,
            error=None if ok else "The browser could not be launched.",
        )

    return ExecResult(ok=False, action=parsed.action, url=parsed.url,
                      engine="webbrowser", error="Unrecognized command.")


# ===========================================================================
# Introspection helpers (used by the UI to render the command cheat-sheet)
# ===========================================================================
def routes_cheatsheet() -> list[dict[str, str]]:
    """Return a compact, human-readable list of supported commands for the UI."""
    rows = [
        {"command": "open youtube", "desc": "Open a site by name", "example": "open gmail"},
        {"command": "search <query>", "desc": "Google web search", "example": "search rust async traits"},
        {"command": "g / google <query>", "desc": "Google search (alias)", "example": "g best laptop 2026"},
        {"command": "yt / youtube <query>", "desc": "YouTube search", "example": "yt lofi study music"},
        {"command": "gh / github <query>", "desc": "GitHub search", "example": "gh tokio rs"},
        {"command": "so / stackoverflow <query>", "desc": "Stack Overflow search", "example": "so python decorators"},
        {"command": "wiki / wikipedia <query>", "desc": "Wikipedia search", "example": "wiki alan turing"},
        {"command": "maps <query>", "desc": "Google Maps search", "example": "maps coffee near me"},
        {"command": "scholar <query>", "desc": "Google Scholar search", "example": "scholar vision transformer"},
        {"command": "arxiv <id>", "desc": "Open arXiv paper by id", "example": "arxiv 2401.04088"},
        {"command": "x / twitter <handle>", "desc": "Open X/Twitter profile", "example": "x elonmusk"},
        {"command": "reddit <query>", "desc": "Reddit search", "example": "reddit machinelearning"},
        {"command": "amazon <query>", "desc": "Amazon search", "example": "amazon mechanical keyboard"},
        {"command": "goto <url>", "desc": "Open a raw URL", "example": "goto news.ycombinator.com"},
        {"command": "<bare-domain>", "desc": "Open a bare domain directly", "example": "example.com"},
        {"command": "<anything else>", "desc": "Falls back to Google search", "example": "how to tie a tie"},
    ]
    if PLAYWRIGHT_AVAILABLE:
        rows += [
            {"command": "screenshot <url>", "desc": "Full-page PNG (Playwright)", "example": "screenshot example.com"},
            {"command": "pdf <url>", "desc": "Save page as PDF (Playwright)", "example": "pdf example.com"},
            {"command": "text <url>", "desc": "Extract page text (Playwright)", "example": "text example.com"},
        ]
    return rows


def capabilities() -> dict[str, Any]:
    """Return a capability summary for the /api/browser/capabilities endpoint."""
    return {
        "playwright_available": PLAYWRIGHT_AVAILABLE,
        "default_engine": "webbrowser",
        "site_shortcuts": sorted(SITE_SHORTCUTS.keys()),
        "search_aliases": sorted(SEARCH_ROUTES.keys()),
        "actions": ["open", "search", "goto"] + (["screenshot", "pdf", "text"] if PLAYWRIGHT_AVAILABLE else []),
        "cheatsheet": routes_cheatsheet(),
    }


# ===========================================================================
# CLI / self-test
# ===========================================================================
if __name__ == "__main__":  # pragma: no cover
    import sys

    tests = [
        "open youtube",
        "youtube",
        "search rust async traits",
        "g best mechanical keyboard 2026",
        "gh tokio-rs/tokio",
        "so python decorators",
        "wiki alan turing",
        "maps coffee near me",
        "arxiv 2401.04088",
        "arxiv diffusion models",
        "x elonmusk",
        "reddit machinelearning",
        "goto https://news.ycombinator.com",
        "news.ycombinator.com",
        "how do I center a div",  # fallback to search
        "screenshot https://example.com",
    ]
    print("=== PARSE SELF-TEST (no browsers opened) ===")
    for t in tests:
        p = parse_command(t)
        print(f"  {t!r:45} -> {p.action:10} {p.url}")
    print("\nCapabilities:", capabilities()["playwright_available"] and "Playwright ON" or "Playwright OFF")

    if "--exec" in sys.argv:
        print("\n=== LIVE EXECUTE (opening your browser) ===")
        cmd = " ".join(a for a in sys.argv[1:] if not a.startswith("--"))
        if not cmd:
            cmd = "open youtube"
        r = execute(parse_command(cmd))
        print(f"  ok={r.ok} action={r.action} url={r.url} engine={r.engine}")
        if r.file_path:
            print(f"  file={r.file_path}")
        if r.error:
            print(f"  error={r.error}")
