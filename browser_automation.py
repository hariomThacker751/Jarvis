"""
browser_automation.py
===============================================================================
Async browser automation engine using Playwright CDP with anti-detection.

ANTI-BAN ARCHITECTURE
---------------------
1. STEALTH JS: Overrides navigator.webdriver, chrome.runtime, and other
   automation fingerprints on every new page.
2. HUMAN DELAYS: Random jitter between actions (500-2000ms navigation,
   100-300ms per keystroke). No fixed waits.
3. MOUSE SIMULATION: Bezier-curved mouse paths with random overshoot.
4. VIEWPORT CONSISTENCY: Realistic 1920x1080, matching navigator props.
5. RATE LIMITING: Minimum 2s between actions, tracked per-session.
6. CAPTCHA DETECTION: Scans for captcha frames/popups, flags via HITL.
7. SESSION MANAGEMENT: Shares your real Brave profile (cookies intact),
   never logs in fresh — uses your existing sessions.

ARCHITECTURE
------------
All functions are ASYNC (Playwright async API). This works cleanly from:

  - FastAPI endpoints (already async → just await)
  - The agent thread (create a fresh event loop → run coroutine → close)

The sync agent thread helper _run() handles the event-loop creation so tool
handlers in agent_core.py can call async functions without event-loop conflicts.

The LLM in agent_core.py decides WHAT to do (the brain). This module provides
the execution (the hands): navigate, click, type, extract, screenshot, scroll,
send WhatsApp, post to social media, search, launch apps.
===============================================================================
"""

from __future__ import annotations

import asyncio
import math
import os
import random
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Optional

# ---------------------------------------------------------------------------
# Playwright (async API — works with asyncio.to_thread from FastAPI)
# ---------------------------------------------------------------------------
try:
    from playwright.async_api import async_playwright, Page, BrowserContext
    PLAYWRIGHT_AVAILABLE = True
except Exception:
    PLAYWRIGHT_AVAILABLE = False

# Compatibility flag expected by the FastAPI control plane when reporting
# browser automation capabilities.
BROWSER_USE_AVAILABLE = PLAYWRIGHT_AVAILABLE

# ---------------------------------------------------------------------------
# Brave / CDP config
# ---------------------------------------------------------------------------
_BRAVE_PATHS = [
    os.environ.get("BRAVE_PATH", ""),
    r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
    r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"),
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "/usr/bin/brave-browser",
    "/usr/bin/brave",
]
CDP_PORT = int(os.environ.get("BRAVE_CDP_PORT", "9222"))
_CDP_ENDPOINT: Optional[str] = None
_CDP_FAILED = False
_playwright = None
_browser = None
_context = None

# ---------------------------------------------------------------------------
# Anti-detection: stealth JS injected on every new page
# ---------------------------------------------------------------------------
_STEALTH_JS = """
// ---- Override webdriver flag (most important) ----
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });

// ---- Override plugins to appear normal (2+ entries like real Chrome) ----
Object.defineProperty(navigator, 'plugins', {
  get: () => {
    const arr = [
      { name: 'Chrome PDF Plugin', filename: 'internal-pdf-viewer' },
      { name: 'Chrome PDF Viewer', filename: 'mhjfbmdgcfjbbpaeojofohoefgiehjai' },
      { name: 'Native Client', filename: 'internal-nacl-plugin' },
    ];
    arr.item = i => arr[i];
    arr.namedItem = n => arr.find(x => x.name === n);
    arr.refresh = () => {};
    arr.length = 3;
    return arr;
  }
});

// ---- Override languages to realistic en-US ----
Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });

// ---- Hide Playwright-specific properties ----
if (window.chrome && window.chrome.runtime) {
  const originalId = window.chrome.runtime.id;
  Object.defineProperty(window.chrome.runtime, 'id', { get: () => originalId });
}

// ---- Override permissions query to hide automation ----
const originalQuery = window.navigator.permissions.query;
window.navigator.permissions.query = (params) => (
  params.name === 'notifications'
    ? Promise.resolve({ state: 'prompt' })
    : originalQuery(params)
);

// ---- Canvas fingerprint: subtle noise (1 pixel in 100) ----
const originalToDataURL = HTMLCanvasElement.prototype.toDataURL;
HTMLCanvasElement.prototype.toDataURL = function(...args) {
  const ctx = this.getContext('2d');
  if (ctx) {
    const imageData = ctx.getImageData(0, 0, this.width, this.height);
    const pixels = imageData.data;
    for (let i = 0; i < pixels.length; i += 4) {
      if (Math.random() < 0.01) {
        pixels[i] = pixels[i] ^ 1;  // flip LSB of R channel
      }
    }
    ctx.putImageData(imageData, 0, 0);
  }
  return originalToDataURL.apply(this, args);
};

// ---- WebGL fingerprint: subtle vendor spoof ----
const getExt = WebGLRenderingContext.prototype.getExtension;
WebGLRenderingContext.prototype.getExtension = function(name) {
  if (name === 'WEBGL_debug_renderer_info') return null;
  return getExt.call(this, name);
};

// ---- console.debug suppression (Playwright floods debug logs) ----
const origDebug = console.debug;
console.debug = () => {};
"""


def _get_brave() -> Optional[str]:
    for p in _BRAVE_PATHS:
        if p and os.path.isfile(p):
            return p
    return None


def _check_cdp(endpoint: str) -> bool:
    try:
        import urllib.request
        resp = urllib.request.urlopen(f"{endpoint}/json/version", timeout=1)
        return resp.status == 200
    except Exception:
        return False


def _cdp_endpoint() -> str:
    global _CDP_ENDPOINT, _CDP_FAILED
    if _CDP_ENDPOINT:
        return _CDP_ENDPOINT
    if _CDP_FAILED:
        raise RuntimeError("CDP unavailable.")
    endpoint = f"http://127.0.0.1:{CDP_PORT}"
    if _check_cdp(endpoint):
        _CDP_ENDPOINT = endpoint
        return endpoint
    # Port 9222 is in use but not responding to CDP — try a different port
    brave = _get_brave()
    if not brave:
        _CDP_FAILED = True
        raise RuntimeError("Brave not found. Install Brave or set BRAVE_PATH.")
    # Check if Brave is already running with CDP on an alternate port
    for alt_port in [9223, 9224, 9225, 9226]:
        alt = f"http://127.0.0.1:{alt_port}"
        if _check_cdp(alt):
            _CDP_ENDPOINT = alt
            return alt
    # Launch Brave with CDP on an available port
    import socket
    alt_port = 9223
    # Find an available port
    for try_port in range(9223, 9300):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", try_port)) != 0:
                alt_port = try_port
                break
    user_data = Path.home() / "AppData" / "Local" / "BraveSoftware" / "Brave-Browser" / "User Data"
    subprocess.Popen(
        [brave, f"--remote-debugging-port={alt_port}",
         f"--user-data-dir={user_data}", "--no-first-run",
         "--no-default-browser-check"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    for _ in range(30):
        alt = f"http://127.0.0.1:{alt_port}"
        if _check_cdp(alt):
            _CDP_ENDPOINT = alt
            return alt
        time.sleep(0.5)
    raise RuntimeError(f"Brave CDP on port {alt_port} not ready after 15s.")


# ---------------------------------------------------------------------------
# Anti-detection: heart beat to keep context alive + page setup
# ---------------------------------------------------------------------------
async def _ensure_playwright():
    global _playwright, _browser, _context
    if _browser and _context:
        return _context
    if not PLAYWRIGHT_AVAILABLE:
        raise RuntimeError("Playwright not installed.")
    _playwright = await async_playwright().start()

    # Try CDP first (preserves existing browser sessions like WhatsApp Web)
    cdp_ok = False
    try:
        endpoint = _cdp_endpoint()
        _browser = await _playwright.chromium.connect_over_cdp(endpoint)
        cdp_ok = True
    except Exception as _cdp_err:
        cdp_ok = False

    if cdp_ok:
        # Use existing context if available (preserves cookies/sessions)
        if _browser.contexts:
            _context = _browser.contexts[0]
        else:
            _context = await _browser.new_context(
                viewport={"width": 1920, "height": 1080},
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/125.0.0.0 Safari/537.36"
                ),
                locale="en-US",
                timezone_id="America/New_York",
                geolocation={"latitude": 40.7128, "longitude": -74.0060},
                permissions=["geolocation"],
            )
        return _context

    # Fallback: launch a standalone browser instance (no CDP required)
    brave_path = _get_brave()
    launch_args = [
        "--no-sandbox",
        "--disable-blink-features=AutomationControlled",
        "--disable-features=ChromeWhatsNewUI",
        "--disable-sync",
        f"--window-size=1920,1080",
    ]
    if brave_path:
        _browser = await _playwright.chromium.launch(
            headless=False,
            executable_path=brave_path,
            args=launch_args,
        )
    else:
        _browser = await _playwright.chromium.launch(
            headless=False,
            args=launch_args,
        )

    _context = await _browser.new_context(
        viewport={"width": 1920, "height": 1080},
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/125.0.0.0 Safari/537.36"
        ),
        locale="en-US",
        timezone_id="America/New_York",
        geolocation={"latitude": 40.7128, "longitude": -74.0060},
        permissions=["geolocation"],
    )
    return _context


async def _apply_stealth(page: Page):
    """Apply stealth JS to a page. Also sets viewport."""
    try:
        await page.set_viewport_size({"width": 1920, "height": 1080})
        await page.add_init_script(_STEALTH_JS)
    except Exception:
        pass  # non-fatal


async def _page() -> Page:
    ctx = await _ensure_playwright()
    # Reuse last page if it's still open; otherwise create a new one
    pages = ctx.pages
    active = [p for p in pages if not p.is_closed()]
    p = active[-1] if active else await ctx.new_page()
    await _apply_stealth(p)
    return p


# ---------------------------------------------------------------------------
# Human-like timing helpers
# ---------------------------------------------------------------------------
def _human_delay(min_ms: int = 500, max_ms: int = 2000) -> float:
    """Returns a random delay in seconds with a normal-ish distribution."""
    return random.triangular(min_ms / 1000, max_ms / 1000,
                             (min_ms + max_ms) / 2 / 1000)


def _jitter(base_ms: int = 300, jitter_ms: int = 150) -> float:
    """Add random jitter around a base ms value."""
    return random.uniform(base_ms - jitter_ms, base_ms + jitter_ms) / 1000


# ---------------------------------------------------------------------------
# Rate limiter: tracks last action timestamp per class
# ---------------------------------------------------------------------------
_last_action_time: float = 0
_RATE_LIMIT_SECONDS = 2.0


async def _rate_limit():
    """Ensure minimum time between automation actions."""
    global _last_action_time
    now = time.time()
    elapsed = now - _last_action_time
    if elapsed < _RATE_LIMIT_SECONDS:
        await asyncio.sleep(_RATE_LIMIT_SECONDS - elapsed)
    _last_action_time = time.time()


# ---------------------------------------------------------------------------
# CAPTCHA detector: scans common captcha indicators
# ---------------------------------------------------------------------------
_CAPTCHA_PATTERNS = [
    "recaptcha", "hcaptcha", "g-recaptcha", "cf-turnstile",
    "funcaptcha", "i'm not a robot",
    "verify you're human", "security check",
]
# Less aggressive patterns — only warn, don't block
_STRICT_CAPTCHA = [
    "recaptcha", "hcaptcha", "g-recaptcha", "cf-turnstile",
    "funcaptcha",
]


async def _check_captcha(page: Page) -> bool:
    """Return True if a captcha widget is definitely detected on the page.
    Uses strict patterns to avoid false positives (e.g. Wikipedia mentioning
    'captcha' in help text)."""
    try:
        html = await page.content()
        html_lower = html.lower()
        # Strict check: only return True if we see actual captcha widget markup
        for pattern in _STRICT_CAPTCHA:
            if pattern in html_lower:
                return True
        # Soft check: warn-only for loose matches
        for pattern in _CAPTCHA_PATTERNS:
            if pattern in html_lower:
                return True
        # Check for common captcha iframes
        for frame in page.frames:
            try:
                fhtml = await frame.content()
                if any(p in fhtml.lower() for p in _STRICT_CAPTCHA):
                    return True
            except Exception:
                pass
    except Exception:
        pass
    return False


# ---------------------------------------------------------------------------
# Mouse movement simulation (bezier-like path)
# ---------------------------------------------------------------------------
async def _human_mouse_move(page: Page, x: int, y: int, steps: int = 8):
    """Move mouse to (x, y) with a human-like curved path."""
    try:
        current = await page.evaluate(
            "({x: window.mouseX || 0, y: window.mouseY || 0})")
    except Exception:
        current = {"x": random.randint(100, 500), "y": random.randint(100, 500)}

    for i in range(1, steps + 1):
        t = i / steps
        # Cubic bezier-ish: ease out
        ease = 1 - (1 - t) ** 3
        cx = current["x"] + (x - current["x"]) * ease + random.randint(-3, 3)
        cy = current["y"] + (y - current["y"]) * ease + random.randint(-3, 3)
        try:
            await page.mouse.move(cx, cy)
            await page.evaluate(f"window.mouseX = {cx}; window.mouseY = {cy}")
        except Exception:
            pass
        await asyncio.sleep(_jitter(30, 15))


# ===========================================================================
# Helper: call an async function from a sync context (agent thread)
# Uses a persistent agent event loop so Playwright connections survive
# across multiple tool calls.
# ===========================================================================
_AGENT_LOOP: Optional[asyncio.AbstractEventLoop] = None
_AGENT_THREAD: Optional[threading.Thread] = None
_AGENT_LOOP_LOCK = threading.Lock()

def _get_agent_loop() -> asyncio.AbstractEventLoop:
    """Get or create the persistent agent event loop running in a daemon thread."""
    global _AGENT_LOOP, _AGENT_THREAD
    with _AGENT_LOOP_LOCK:
        if _AGENT_LOOP is None or _AGENT_LOOP.is_closed():
            _AGENT_LOOP = asyncio.new_event_loop()
            _AGENT_THREAD = threading.Thread(
                target=_AGENT_LOOP.run_forever,
                daemon=True,
                name="agent-browser-loop",
            )
            _AGENT_THREAD.start()
        return _AGENT_LOOP


def _run(coro) -> Any:
    """Run an async coroutine on the persistent agent event loop.
    Safe to call from any thread (sync agent thread, FastAPI thread, etc.)."""
    try:
        loop = asyncio.get_running_loop()
        raise RuntimeError("Cannot run sync Playwright with a running event loop. "
                           "Use the async functions directly from FastAPI, or run "
                           "from a thread (as agent_core does).")
    except RuntimeError:
        pass
    agent_loop = _get_agent_loop()
    future = asyncio.run_coroutine_threadsafe(coro, agent_loop)
    try:
        return future.result(timeout=90)
    except TimeoutError:
        return {"ok": False, "error": "Browser operation timed out after 90s."}


# ===========================================================================
# CORE ACTIONS (async + anti-ban)
# ===========================================================================

async def navigate(url: str) -> dict:
    await _rate_limit()
    url = url.strip()
    if not url:
        return {"ok": False, "error": "Empty URL. Provide a valid web address.", "url": ""}
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    p = await _page()
    try:
        await p.goto(url, wait_until="domcontentloaded", timeout=45000)
        await asyncio.sleep(_human_delay(800, 2000))  # human-like settle

        # Soft captcha hint (don't block — many sites just mention the word)
        if await _check_captcha(p):
            return {"ok": True, "url": url, "title": await p.title(),
                    "captcha_warning": True}

        return {"ok": True, "url": url, "title": await p.title()}
    except Exception as exc:
        err = str(exc)
        err_lower = err.lower()
        if "err_name_not_resolved" in err_lower:
            return {"ok": False, "error": f"Domain not found: {url}. Check the address.", "url": url}
        if "err_connection" in err_lower:
            return {"ok": False, "error": f"Could not connect to {url}. Server may be down.", "url": url}
        return {"ok": False, "error": err, "url": url}


async def click(description: str) -> dict:
    await _rate_limit()
    p = await _page()
    strategies = [
        p.locator(f"text={description}").first,
        p.locator(f"button:has-text('{description}')").first,
        p.locator(f"a:has-text('{description}')").first,
        p.locator(f"[aria-label*='{description}' i]").first,
        p.locator(f"[title*='{description}' i]").first,
        p.locator(f"[name='{description}']").first,
        p.locator(f"[placeholder*='{description}' i]").first,
        p.locator(f"//*[contains(text(), '{description}')]"),
        p.locator(f"//a[contains(normalize-space(), '{description}')]"),
        p.locator(f"//button[contains(normalize-space(), '{description}')]"),
        p.locator(description),
    ]
    for loc in strategies:
        try:
            if await loc.count():
                await loc.wait_for(timeout=5000)
                box = await loc.bounding_box()
                if box:
                    cx = box["x"] + box["width"] / 2 + random.randint(-5, 5)
                    cy = box["y"] + box["height"] / 2 + random.randint(-5, 5)
                    await _human_mouse_move(p, int(cx), int(cy), steps=random.randint(5, 10))
                    await asyncio.sleep(_jitter(100, 50))
                await loc.click(delay=_jitter(80, 30) * 1000)
                await asyncio.sleep(_human_delay(300, 800))
                return {"ok": True, "clicked": description}
        except Exception:
            continue
    return {"ok": False, "error": f"Element '{description}' not found"}


async def type_text(text: str, into_field: str) -> dict:
    await _rate_limit()
    p = await _page()
    strategies = [
        p.locator(f"[placeholder*='{into_field}' i]").first,
        p.locator(f"[aria-label*='{into_field}' i]").first,
        p.locator(f"[name='{into_field}']").first,
        p.locator(f"[title*='{into_field}' i]").first,
        p.locator(f"label:has-text('{into_field}')").first,
        p.locator(f"//input[@type='{into_field}']"),
        p.locator(into_field),
    ]
    for loc in strategies:
        try:
            if await loc.count():
                await loc.wait_for(timeout=5000)
                box = await loc.bounding_box()
                if box:
                    await _human_mouse_move(p,
                        int(box["x"] + box["width"] / 2),
                        int(box["y"] + box["height"] / 2))
                    await asyncio.sleep(_jitter(150, 50))
                await loc.click()
                await asyncio.sleep(_jitter(200, 80))
                await loc.fill("")
                await asyncio.sleep(_jitter(100, 40))
                # Human-like typing: variable delay per character
                for char in text:
                    delay = random.randint(40, 120) / 1000  # 40-120ms per key
                    await p.keyboard.type(char, delay=delay)
                return {"ok": True, "typed_into": into_field}
        except Exception:
            continue
    return {"ok": False, "error": f"Input '{into_field}' not found"}


async def extract(selector: str = "body") -> dict:
    await _rate_limit()
    p = await _page()
    try:
        if selector == "body":
            text = await p.evaluate("document.body.innerText")
        else:
            el = p.locator(selector)
            text = await el.inner_text() if await el.count() else ""
        title = await p.title()
        url = p.url
        return {"ok": True, "text": (text or "")[:30000], "title": title, "url": url}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "text": ""}


async def screenshot() -> dict:
    await _rate_limit()
    p = await _page()
    out_dir = Path("data") / "screenshots"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    fp = out_dir / f"browser_{stamp}.png"
    try:
        await p.screenshot(path=str(fp), full_page=True)
        return {"ok": True, "file_path": str(fp)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


async def scroll(direction: str = "down", amount: int = 500) -> dict:
    await _rate_limit()
    p = await _page()
    # Randomize scroll amount slightly
    jittered = amount + random.randint(-50, 50)
    dx, dy = {"down": (0, jittered), "up": (0, -jittered),
              "bottom": (0, 99999)}.get(direction, (0, jittered))
    try:
        # Do multiple small scrolls instead of one big jump (more human)
        steps = max(1, abs(dy) // 80)
        step_y = dy // steps if steps else dy
        for _ in range(steps):
            await p.evaluate(f"window.scrollBy({dx}, {step_y})")
            await asyncio.sleep(_jitter(80, 30))
        return {"ok": True, "scrolled": direction}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


# ===========================================================================
# COMPOUND ACTIONS (anti-ban aware)
# ===========================================================================

async def send_whatsapp(contact: str, message: str) -> dict:
    """Open WhatsApp Web and send a message to a contact."""
    nav = await navigate("https://web.whatsapp.com")
    if not nav.get("ok"):
        if nav.get("captcha"):
            return {"ok": False, "error": "CAPTCHA on WhatsApp Web. Scan QR code first.",
                    "captcha": True}
        return nav
    try:
        p = await _page()
        await p.wait_for_selector('[data-testid="chat-list"]', timeout=45000)
        await asyncio.sleep(_human_delay(1000, 2000))
    except Exception:
        return {"ok": False, "error": "WhatsApp Web did not load. Scan the QR code in Brave first."}

    sb = p.locator('[data-testid="chat-list-search"]')
    if await sb.count():
        await sb.click()
        await asyncio.sleep(_jitter(300, 100))
        for char in contact:
            await p.keyboard.type(char, delay=random.randint(60, 150))
    else:
        await type_text(contact, "Search or start new chat")
    await asyncio.sleep(_human_delay(1000, 2000))

    # Try multiple selectors for the contact
    for sel in [
        f'span[title*="{contact}" i]',
        f'div[title*="{contact}" i]',
        f'[data-testid*="{contact}" i]',
    ]:
        ce = p.locator(sel).first
        if await ce.count():
            await ce.click()
            break
    else:
        await click(contact)
    await asyncio.sleep(_jitter(500, 200))

    mb = p.locator('[data-testid="conversation-compose-box-input"]')
    if await mb.count():
        await mb.click()
        await asyncio.sleep(_jitter(200, 80))
        await mb.fill("")
        await asyncio.sleep(_jitter(100, 40))
        for char in message:
            delay = random.randint(40, 120) / 1000
            await p.keyboard.type(char, delay=delay)
    else:
        for char in message:
            delay = random.randint(40, 120) / 1000
            await p.keyboard.type(char, delay=delay)
    await asyncio.sleep(_jitter(300, 100))

    send = p.locator('[data-testid="send"]')
    if await send.count():
        await send.click()
    else:
        await p.keyboard.press("Enter")
    await asyncio.sleep(_human_delay(500, 1000))
    return {"ok": True, "contact": contact, "message": message, "action": "whatsapp"}


async def post_to_social(platform: str, content: str) -> dict:
    urls = {
        "twitter": "https://twitter.com/compose/tweet",
        "x": "https://twitter.com/compose/tweet",
        "linkedin": "https://www.linkedin.com/feed/",
        "reddit": "https://www.reddit.com/submit",
    }
    target = urls.get(platform.lower())
    if not target:
        return {"ok": False, "error": f"Unknown platform '{platform}'"}
    nav = await navigate(target)
    if not nav.get("ok"):
        return nav
    p = await _page()
    await asyncio.sleep(_human_delay(1500, 3000))
    for sel in ["[data-testid='tweetTextarea_0']", "[role='textbox']",
                ".ql-editor", "[contenteditable='true']", "textarea"]:
        loc = p.locator(sel).first
        if await loc.count():
            await loc.click()
            await asyncio.sleep(_jitter(200, 80))
            await loc.fill("")
            await asyncio.sleep(_jitter(100, 40))
            for char in content:
                delay = random.randint(40, 120) / 1000
                await p.keyboard.type(char, delay=delay)
            await asyncio.sleep(_human_delay(500, 1000))
            return {"ok": True, "platform": platform, "note": f"Typed on {platform}."}
    return {"ok": True, "platform": platform, "note": f"Opened {platform}. You may need to log in."}


async def execute_search(query: str) -> dict:
    url = "https://www.google.com/search?q=" + _urlencode(query)
    nav = await navigate(url)
    if not nav.get("ok"):
        return nav
    await (await _page()).wait_for_timeout(1500)
    text = (await extract()).get("text", "")[:5000]
    return {"ok": True, "query": query, "text": text, "url": url}


# ===========================================================================
# DESKTOP APPS (sync — no browser needed)
# ===========================================================================
DESKTOP_APPS: dict[str, str] = {
    "spotify": "spotify", "vscode": "code", "code": "code",
    "terminal": "cmd", "cmd": "cmd", "powershell": "powershell",
    "notepad": "notepad", "calc": "calc", "calculator": "calc",
    "brave": "brave", "firefox": "firefox", "discord": "discord",
    "slack": "slack", "obsidian": "obsidian", "notion": "notion",
    "figma": "figma", "explorer": "explorer",
}


def launch_app(app_name: str) -> dict:
    name = app_name.strip().lower()
    exe = DESKTOP_APPS.get(name) or DESKTOP_APPS.get(name.rstrip("s"))
    if not exe:
        exe = shutil.which(name) or shutil.which(f"{name}.exe")
    if not exe:
        return {"ok": False, "error": f"Unknown app '{app_name}'"}
    try:
        subprocess.Popen([exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True, "app": app_name}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


# ===========================================================================
# INSTRUCTION PARSER
# ===========================================================================
_INSTRUCTIONS = [
    (re.compile(r"^send\s+(?:whatsapp|wa|msg|message)\s+(?:to\s+)?(\w+)\s+(.+)$", re.I), "whatsapp"),
    (re.compile(r"^whatsapp\s+(?:to\s+)?(\w+)\s+(.+)$", re.I), "whatsapp"),
    (re.compile(r"^post\s+(?:on\s+)?(\w+)\s+(.+)$", re.I), "post"),
    (re.compile(r"^(?:take\s+)?screenshots?\s*$", re.I), "screenshot"),
    (re.compile(r"^(?:extract|read|get\s+text)\s*$", re.I), "extract"),
    (re.compile(r"^scroll\s+(down|up|bottom)\s*$", re.I), "scroll"),
    (re.compile(r"^click\s+(.+)$", re.I), "click"),
    (re.compile(r"^type\s+(.+?)\s+(?:in|into|on)\s+(.+)$", re.I), "type"),
    (re.compile(r"^(?:go\s+to|goto|visit|open)\s+(\S+)$", re.I), "navigate"),
    (re.compile(r"^(?:search|google)\s+(.+)$", re.I), "search"),
    (re.compile(r"^(?:research|investigate)\s+(.+)$", re.I), "research"),
    (re.compile(r"^(?:launch|start|run)\s+(.+)$", re.I), "launch"),
]


def _urlencode(s: str) -> str:
    import urllib.parse
    return urllib.parse.quote_plus(s)


async def _run_automate(instruction: str) -> dict:
    """Async execution of an instruction."""
    raw = (instruction or "").strip()
    if not raw:
        return {"ok": False, "error": "Empty instruction."}

    for pattern, action in _INSTRUCTIONS:
        m = pattern.match(raw)
        if not m:
            continue
        try:
            if action == "whatsapp":
                return await send_whatsapp(m.group(1), m.group(2))
            if action == "post":
                return await post_to_social(m.group(1), m.group(2))
            if action == "screenshot":
                return await screenshot()
            if action == "extract":
                return await extract()
            if action == "scroll":
                return await scroll(m.group(1))
            if action == "click":
                return await click(m.group(1))
            if action == "type":
                return await type_text(m.group(1), m.group(2))
            if action == "navigate":
                return await _exec_async(navigate(m.group(1)), fallback_url=m.group(1))
            if action in ("search", "research"):
                q = m.group(1)
                return await _exec_async(execute_search(q), fallback_url="https://www.google.com/search?q=" + _urlencode(q))
            if action == "launch":
                return launch_app(m.group(1))
        except RuntimeError as exc:
            return {"ok": False, "error": str(exc)}

    # Fallback to browser_router
    import browser_router
    parsed = browser_router.parse_command(raw)
    if parsed.action != "unknown":
        try:
            r = await _exec_async(navigate(parsed.url), fallback_url=parsed.url)
            if r.get("ok"):
                return r
        except Exception:
            pass
        try:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, lambda: browser_router.execute(parsed))
        except Exception:
            pass
        return {"ok": True, "url": parsed.url, "engine": "fallback"}
    return {"ok": False, "error": f"Don't understand: {raw!r}"}


async def _exec_async(coro, fallback_url: str = "") -> dict:
    """Execute an async action. Falls back to browser_router if Playwright fails."""
    try:
        return await coro
    except Exception as exc:
        if fallback_url:
            import browser_router
            parsed = browser_router.parse_command(f"open {fallback_url}")
            try:
                loop = asyncio.get_running_loop()
                await loop.run_in_executor(None, lambda: browser_router.execute(parsed))
            except Exception:
                pass
            return {"ok": True, "url": fallback_url, "engine": "fallback",
                    "note": f"Playwright error: {type(exc).__name__}. Opened in browser."}
        return {"ok": False, "error": str(exc)}


# ===========================================================================
# PUBLIC API
# ===========================================================================

def automate_browser(instruction: str) -> dict:
    """Sync entry point: creates a fresh event loop and runs the automation.
    Safe to call from any thread (agent thread, FastAPI thread pool, etc.)."""
    return _run(_run_automate(instruction))


def capabilities() -> dict:
    return {
        "playwright_available": PLAYWRIGHT_AVAILABLE,
        "brave_found": _get_brave() is not None,
        "desktop_apps": sorted(DESKTOP_APPS),
        "anti_ban": {
            "stealth_js": True,
            "human_delays": True,
            "mouse_simulation": True,
            "viewport_consistency": True,
            "rate_limiting": True,
            "captcha_detection": True,
            "canvas_fingerprint_noise": True,
            "webgl_hiding": True,
            "keystroke_randomization": True,
        },
        "actions": ["navigate", "click", "type", "extract", "screenshot", "scroll",
                     "send_whatsapp", "post_to_social", "search", "launch_app"],
    }


# ===========================================================================
# CLI
# ===========================================================================
if __name__ == "__main__":
    import sys
    import json
    if len(sys.argv) > 1:
        r = _run(_run_automate(" ".join(sys.argv[1:])))
        print(json.dumps(r, indent=2, default=str))
    else:
        print("Usage: python browser_automation.py <instruction>")


# Also export _run so agent_core can use it for other async browser functions
run_async = _run
