"""
media_router.py
===============================================================================
Deterministic media engine that ACTUALLY plays songs and videos.

Unlike browser_router.py (which only opens a search-results URL), this module
*completes the task*: when you say "play bohemian rhapsody" it resolves the real
track and starts audio playback, rather than dumping you on a Google results
page.

Resolution + playback strategy (graceful degradation, no hard dependencies)
--------------------------------------------------------------------------
1. Resolve the query to a concrete media target:
   - If `yt-dlp` is installed: use `ytsearch1:<query>` to get the top match's
     real watch URL, title, and a direct audio stream URL. This is exact.
   - Otherwise: fall back to a deterministic YouTube *watch* deep-link is not
     possible without an id, so we fall back to opening the search page (the
     same behaviour the old browser router had) and clearly say so.

2. Play it, preferring the most "headless / it just plays" backend available:
   - A local CLI player on PATH (mpv > vlc > ffplay) streaming the audio URL.
     This plays the song with NO browser and NO video window. Best experience.
   - Else open the resolved `watch?v=<id>` URL in the default browser, which
     autoplays the actual track (still the real song, not a search page).
   - Spotify: `play ... on spotify` opens a `spotify:` URI that launches the
     desktop app (autoplays a track when a track id is resolvable).

Playback controls
-----------------
- `stop` terminates the current local-player process (reliable, cross-platform).
- `pause` / `resume` are sent over mpv's JSON IPC when the active player is mpv;
  for other backends they are reported as unsupported rather than faked.
- `volume up|down|mute` adjusts the OS master volume on Windows via the
  `nircmd`/`SendKeys` fallbacks, degrading gracefully when unavailable.

Everything is import-safe and self-testable offline:
    python media_router.py            # parse self-test, opens nothing
    python media_router.py --play "lofi hip hop"   # actually plays
===============================================================================
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.parse
import webbrowser

# Force webbrowser module to use Brave
_BRAVE_EXE_PATH = None
for _p in [
    os.environ.get("BRAVE_PATH", ""),
    r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
    r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"),
]:
    if _p and os.path.isfile(_p):
        _BRAVE_EXE_PATH = _p
        break

if _BRAVE_EXE_PATH:
    webbrowser.register("brave", None,
                        webbrowser.BackgroundBrowser(_BRAVE_EXE_PATH))
    _orig_wb_get = webbrowser.get
    def _patched_wb_get(using=None):
        if using is None:
            return webbrowser.get("brave")
        return _orig_wb_get(using)
    webbrowser.get = _patched_wb_get
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ===========================================================================
# Feature detection (all optional, all runtime — never import-time hard fail)
# ===========================================================================
def _which(*names: str) -> Optional[str]:
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return None


def _yt_dlp_module() -> Any:
    """Return the imported yt_dlp module or None (cached on the function)."""
    if getattr(_yt_dlp_module, "_cache", "unset") != "unset":
        return _yt_dlp_module._cache  # type: ignore[attr-defined]
    mod = None
    try:
        import yt_dlp  # type: ignore

        mod = yt_dlp
    except Exception:
        mod = None
    _yt_dlp_module._cache = mod  # type: ignore[attr-defined]
    return mod


def detect_backends() -> dict[str, Any]:
    """Return a snapshot of what playback machinery is available right now."""
    return {
        "yt_dlp": _yt_dlp_module() is not None,
        "mpv": _which("mpv"),
        "vlc": _which("vlc", "cvlc"),
        "ffplay": _which("ffplay"),
        "platform": sys.platform,
    }


# ===========================================================================
# Parser — pure, no IO. Mirrors browser_router's parse/execute split.
# ===========================================================================
_CONTROL_WORDS = {
    "pause": "pause",
    "resume": "resume",
    "unpause": "resume",
    "continue": "resume",
    "stop": "stop",
    "halt": "stop",
    "kill": "stop",
    "quit": "stop",
    "next": "next",
    "skip": "next",
    "mute": "mute",
    "unmute": "unmute",
}

# leading verbs we strip from a "play ..." style command
_PLAY_VERBS = ("play", "start", "put on", "blast", "stream", "open", "watch")

_PROVIDER_RE = re.compile(
    r"\s+(?:on|using|via|through|with)\s+(youtube|yt|spotify|ytmusic|youtube music)\s*$",
    re.IGNORECASE,
)

# Detects a request for a channel's most recent upload and extracts the channel.
_LATEST_KW_RE = re.compile(r"(latest|newest|recent|new)\s+(video|upload|vid)s?", re.IGNORECASE)


def _extract_latest_channel(body: str) -> Optional[str]:
    """If `body` asks for a channel's latest video, return the channel name."""
    if not _LATEST_KW_RE.search(body):
        return None
    # "latest video of/from/by/on <channel>"
    m = re.search(
        r"(?:latest|newest|recent|new)\s+(?:video|upload|vid)s?\s+(?:of|from|by|on)\s+(.+)$",
        body, re.IGNORECASE,
    )
    if m and m.group(1).strip():
        return m.group(1).strip(" '\"")
    # "<channel>'s latest video"  /  "<channel> latest video"
    m = re.search(
        r"^(.*?)(?:'s|s'|’s)?\s*(?:latest|newest|recent|new)\s+(?:video|upload|vid)s?\b",
        body, re.IGNORECASE,
    )
    if m and m.group(1).strip():
        return m.group(1).strip(" '\"")
    return None


@dataclass
class MediaParse:
    """Structured parse of a media command, before any side effects."""

    action: str  # play | pause | resume | stop | next | volume | mute | unmute | unknown
    query: str = ""
    provider: str = "youtube"  # youtube | spotify
    latest: bool = False  # play the most recent upload from a channel
    volume_delta: int = 0  # for action == "volume"
    raw: str = ""
    note: str = ""


def parse_command(command: str) -> MediaParse:
    """Parse a raw media command into a MediaParse. Pure function (no IO)."""
    raw = (command or "").strip()
    if not raw:
        return MediaParse(action="unknown", raw=raw, note="Empty command")

    low = raw.lower().strip()

    # --- transport / volume controls (single-word or simple phrases) --------
    if low in _CONTROL_WORDS:
        return MediaParse(action=_CONTROL_WORDS[low], raw=raw)

    if re.fullmatch(r"(volume|vol)\s+up|turn\s+it\s+up|louder", low):
        return MediaParse(action="volume", volume_delta=+10, raw=raw)
    if re.fullmatch(r"(volume|vol)\s+down|turn\s+it\s+down|quieter|lower", low):
        return MediaParse(action="volume", volume_delta=-10, raw=raw)
    m = re.fullmatch(r"(?:volume|vol)\s+(\d{1,3})", low)
    if m:
        return MediaParse(action="volume", volume_delta=int(m.group(1)), raw=raw,
                          note="absolute volume")

    # --- "play X [on provider]" -------------------------------------------
    provider = "youtube"
    body = raw
    pm = _PROVIDER_RE.search(body)
    if pm:
        token = pm.group(1).lower()
        provider = "spotify" if token == "spotify" else "youtube"
        body = body[: pm.start()].strip()

    # strip a leading verb
    lowered = body.lower()
    for verb in _PLAY_VERBS:
        if lowered == verb:
            # bare "play" with no query == resume
            return MediaParse(action="resume", raw=raw, note="bare verb -> resume")
        if lowered.startswith(verb + " "):
            body = body[len(verb) + 1 :].strip()
            break

    # strip filler like "the song", "some", "me"
    body = re.sub(r"^(?:the\s+song\s+|some\s+|me\s+|a\s+)", "", body, flags=re.IGNORECASE).strip()
    body = body.strip(" \"'")

    if not body:
        return MediaParse(action="unknown", raw=raw, note="No song/query given")

    # Channel "latest video" requests resolve differently (newest upload).
    channel = _extract_latest_channel(body)
    if channel:
        return MediaParse(action="play", query=channel, provider=provider,
                          latest=True, raw=raw,
                          note="Resolve the channel's most recent upload.")

    return MediaParse(action="play", query=body, provider=provider, raw=raw)


# ===========================================================================
# Active-player registry (so stop/pause can reach the current process)
# ===========================================================================
@dataclass
class _ActivePlayer:
    proc: subprocess.Popen
    backend: str  # mpv | vlc | ffplay
    title: str
    url: str
    ipc_path: Optional[str] = None  # for mpv pause/resume
    started: str = field(default_factory=_now_iso)


_ACTIVE: Optional[_ActivePlayer] = None
_ACTIVE_LOCK = threading.Lock()


# ===========================================================================
# Resolution (yt-dlp) — turns a text query into a concrete media target
# ===========================================================================
@dataclass
class Resolved:
    ok: bool
    title: str = ""
    webpage_url: str = ""  # the watch page (autoplays in a browser)
    audio_url: str = ""  # direct stream (for a local player)
    video_id: str = ""
    error: str = ""


def resolve_youtube(query: str) -> Resolved:
    """Resolve a free-text query to the top YouTube match using yt-dlp."""
    yt = _yt_dlp_module()
    if yt is None:
        # No yt-dlp: we cannot get an exact watch id, so signal fallback.
        return Resolved(ok=False, error="yt-dlp not installed")
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "default_search": "ytsearch1",
        "skip_download": True,
        # Prefer an audio-only progressive stream for local players.
        "format": "bestaudio/best",
    }
    try:
        with yt.YoutubeDL(opts) as ydl:  # type: ignore[attr-defined]
            info = ydl.extract_info(f"ytsearch1:{query}", download=False)
        if info and "entries" in info:
            entries = [e for e in info["entries"] if e]
            if not entries:
                return Resolved(ok=False, error="No results")
            info = entries[0]
        vid = info.get("id", "")
        return Resolved(
            ok=True,
            title=info.get("title", query),
            webpage_url=info.get("webpage_url") or (f"https://www.youtube.com/watch?v={vid}" if vid else ""),
            audio_url=info.get("url", ""),
            video_id=vid,
        )
    except Exception as exc:  # pragma: no cover - network dependent
        return Resolved(ok=False, error=str(exc))


def _resolve_single(url_or_id: str) -> Resolved:
    """Full-extract a concrete video URL/id to get its audio stream + title."""
    yt = _yt_dlp_module()
    if yt is None:
        return Resolved(ok=False, error="yt-dlp not installed")
    target = url_or_id
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", url_or_id):
        target = f"https://www.youtube.com/watch?v={url_or_id}"
    opts = {"quiet": True, "no_warnings": True, "noplaylist": True,
            "skip_download": True, "format": "bestaudio/best"}
    try:
        with yt.YoutubeDL(opts) as ydl:  # type: ignore[attr-defined]
            info = ydl.extract_info(target, download=False)
        vid = info.get("id", "")
        return Resolved(
            ok=True, title=info.get("title", ""),
            webpage_url=info.get("webpage_url") or target,
            audio_url=info.get("url", ""), video_id=vid,
        )
    except Exception as exc:  # pragma: no cover
        return Resolved(ok=False, error=str(exc))


def resolve_latest_video(channel_query: str) -> Resolved:
    """
    Resolve the MOST RECENT upload of a channel given a free-text channel name.

    Strategy: find the channel via a flat search, then read the first (newest)
    entry of its /videos feed. This is reliable, unlike a relevance search for
    "<channel> latest video" which returns unrelated popular videos.
    """
    yt = _yt_dlp_module()
    if yt is None:
        return Resolved(ok=False, error="yt-dlp not installed")
    # 1) Find the channel URL. Prefer a candidate whose channel name overlaps
    #    the query tokens; fall back to the first result with a channel_url.
    flat = {"quiet": True, "no_warnings": True, "skip_download": True,
            "extract_flat": True}
    q_tokens = {t for t in re.findall(r"\w+", channel_query.lower()) if len(t) > 2}
    channel_url = None
    try:
        with yt.YoutubeDL(flat) as ydl:  # type: ignore[attr-defined]
            info = ydl.extract_info(f"ytsearch5:{channel_query}", download=False)
        entries = [e for e in (info.get("entries") or []) if e]
        best = None
        for e in entries:
            cname = (e.get("channel") or e.get("uploader") or "").lower()
            curl = e.get("channel_url") or e.get("uploader_url")
            if not curl:
                continue
            ctokens = set(re.findall(r"\w+", cname))
            if q_tokens and q_tokens & ctokens and best is None:
                best = curl
        if best is None:
            for e in entries:
                curl = e.get("channel_url") or e.get("uploader_url")
                if curl:
                    best = curl
                    break
        channel_url = best
    except Exception as exc:  # pragma: no cover
        return Resolved(ok=False, error=f"channel lookup failed: {exc}")
    if not channel_url:
        return Resolved(ok=False, error="Could not identify the channel.")

    # 2) Read the newest upload from the channel's /videos feed.
    feed = {"quiet": True, "no_warnings": True, "skip_download": True,
            "extract_flat": True, "playlistend": 1}
    try:
        with yt.YoutubeDL(feed) as ydl:  # type: ignore[attr-defined]
            info = ydl.extract_info(channel_url.rstrip("/") + "/videos", download=False)
        ents = [e for e in (info.get("entries") or []) if e]
        if not ents:
            return Resolved(ok=False, error="Channel has no listed videos.")
        e = ents[0]
        vid = e.get("id", "")
        watch = e.get("url") or (f"https://www.youtube.com/watch?v={vid}" if vid else "")
        # 3) Upgrade to a full extract for an audio stream (best effort).
        single = _resolve_single(watch or vid)
        if single.ok:
            return single
        return Resolved(ok=True, title=e.get("title", channel_query),
                        webpage_url=watch, video_id=vid)
    except Exception as exc:  # pragma: no cover
        return Resolved(ok=False, error=f"feed read failed: {exc}")
    return "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query)


def youtube_watch_autoplay_url(query: str) -> str:
    """
    Deep link that searches AND autoplays the first result without yt-dlp.
    YouTube honours `?search_query=...` + a playlist-style autoplay hint poorly,
    so when yt-dlp is missing we use the documented "feeling lucky" style search
    page. Real autoplay needs a concrete watch id, handled in resolve_youtube.
    """
    return youtube_search_url(query)


def spotify_uri(query: str) -> str:
    """A spotify: URI that opens the desktop app's search for the query."""
    return "spotify:search:" + urllib.parse.quote(query)


# ===========================================================================
# Playback backends
# ===========================================================================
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
    for p in _BRAVE_PATHS:
        if p and os.path.isfile(p):
            return p
    return shutil.which("brave") or shutil.which("brave-browser")


def _open_url(url: str, new: int = 2) -> bool:
    """Open in Brave. Fire-and-forget — returns instantly."""
    brave = _get_brave()
    try:
        if brave:
            subprocess.Popen([brave, url],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        else:
            webbrowser.open(url, new=new, autoraise=True)
            return True
    except Exception:
        return False


def _launch_local_player(audio_url: str, title: str) -> Optional[_ActivePlayer]:
    """
    Start a local CLI player streaming `audio_url` in the background.
    Returns an _ActivePlayer handle, or None if no player is available.
    Preference: mpv (best controls) > vlc > ffplay.
    """
    backends = detect_backends()

    # mpv with a JSON IPC socket so we can pause/resume later.
    if backends["mpv"]:
        ipc = None
        cmd = [backends["mpv"], "--no-video", "--really-quiet", "--force-window=no"]
        if sys.platform.startswith("win"):
            ipc = r"\\.\pipe\jarvis-mpv"
        else:
            ipc = "/tmp/jarvis-mpv.sock"
        cmd.append(f"--input-ipc-server={ipc}")
        cmd.append(audio_url)
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
            return _ActivePlayer(proc=proc, backend="mpv", title=title,
                                 url=audio_url, ipc_path=ipc)
        except Exception:
            pass

    if backends["vlc"]:
        cmd = [backends["vlc"], "--intf", "dummy", "--no-video", "--play-and-exit", audio_url]
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
            return _ActivePlayer(proc=proc, backend="vlc", title=title, url=audio_url)
        except Exception:
            pass

    if backends["ffplay"]:
        cmd = [backends["ffplay"], "-nodisp", "-autoexit", "-loglevel", "quiet", audio_url]
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
            return _ActivePlayer(proc=proc, backend="ffplay", title=title, url=audio_url)
        except Exception:
            pass

    return None


def _mpv_ipc_command(player: _ActivePlayer, payload: dict) -> bool:
    """Send a JSON IPC command to a running mpv. Best-effort."""
    if player.backend != "mpv" or not player.ipc_path:
        return False
    data = (json.dumps(payload) + "\n").encode("utf-8")
    try:
        if sys.platform.startswith("win"):
            # Windows named pipe: open the pipe file and write.
            with open(player.ipc_path, "r+b", buffering=0) as f:
                f.write(data)
            return True
        else:
            import socket

            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.connect(player.ipc_path)
            s.sendall(data)
            s.close()
            return True
    except Exception:
        return False


def _adjust_windows_volume(delta: int) -> bool:
    """Adjust master volume on Windows. Uses nircmd if present, else SendKeys."""
    if not sys.platform.startswith("win"):
        return False
    nircmd = _which("nircmd")
    if nircmd:
        # nircmd uses a 0..65535 scale; 10% ~= 6553.
        step = int(65535 * (abs(delta) / 100.0)) or 6553
        arg = str(step if delta >= 0 else -step)
        try:
            subprocess.run([nircmd, "changesysvolume", arg], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            return False
    # Fallback: simulate volume keys via PowerShell SendKeys.
    presses = max(1, abs(delta) // 2)
    key = "[char]175" if delta >= 0 else "[char]174"  # VK_VOLUME_UP / DOWN
    ps = (
        "$o=New-Object -ComObject WScript.Shell;"
        + f"1..{presses}|%{{$o.SendKeys([char]([int]({'175' if delta>=0 else '174'})))}}"
    )
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


# ===========================================================================
# Execution layer (the only place with side effects)
# ===========================================================================
@dataclass
class MediaResult:
    ok: bool
    action: str
    title: str = ""
    backend: str = ""  # mpv | vlc | ffplay | browser | spotify | os
    url: str = ""
    note: str = ""
    error: Optional[str] = None
    ts: str = field(default_factory=_now_iso)

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "action": self.action,
            "title": self.title,
            "backend": self.backend,
            "url": self.url,
            "note": self.note,
            "error": self.error,
            "ts": self.ts,
        }


def _stop_active() -> bool:
    global _ACTIVE
    with _ACTIVE_LOCK:
        player = _ACTIVE
        _ACTIVE = None
    if not player:
        return False
    try:
        if player.backend == "mpv":
            _mpv_ipc_command(player, {"command": ["quit"]})
        player.proc.terminate()
        try:
            player.proc.wait(timeout=3)
        except Exception:
            player.proc.kill()
        return True
    except Exception:
        return False


def play(query: str, provider: str = "youtube", latest: bool = False) -> MediaResult:
    """Resolve `query` and actually start playback. The headline feature.

    When `latest` is True, `query` is treated as a channel name and the channel's
    most recent upload is resolved and played.
    """
    global _ACTIVE

    if provider == "spotify":
        uri = spotify_uri(query)
        ok = _open_url(uri)
        return MediaResult(
            ok=ok, action="play", title=query, backend="spotify", url=uri,
            note="Opened Spotify desktop app search. Pick a track to play.",
            error=None if ok else "Could not launch the Spotify URI handler.",
        )

    # Resolve a concrete target: newest channel upload, or top track match.
    resolved = resolve_latest_video(query) if latest else resolve_youtube(query)

    if resolved.ok and (resolved.audio_url or resolved.webpage_url):
        # Best case: stream audio through a local player (no browser, no video).
        if resolved.audio_url:
            _stop_active()  # one song at a time
            player = _launch_local_player(resolved.audio_url, resolved.title)
            if player is not None:
                with _ACTIVE_LOCK:
                    _ACTIVE = player
                return MediaResult(
                    ok=True, action="play", title=resolved.title,
                    backend=player.backend, url=resolved.webpage_url,
                    note=f"Streaming audio via {player.backend} (no browser).",
                )
        # No local player (or no direct stream): open the EXACT watch page,
        # which autoplays the real track/video — not a search page.
        ok = _open_url(resolved.webpage_url)
        kind = "latest video" if latest else "track"
        return MediaResult(
            ok=ok, action="play", title=resolved.title, backend="browser",
            url=resolved.webpage_url,
            note=f"Opened the exact YouTube {kind} (autoplays). "
                 "Install mpv/vlc/ffplay for browserless audio.",
            error=None if ok else "Could not open the browser.",
        )

    # Fallback: yt-dlp unavailable or resolution failed -> open search page.
    url = youtube_search_url(query)
    ok = _open_url(url)
    reason = resolved.error or "no exact match"
    return MediaResult(
        ok=ok, action="play", title=query, backend="browser", url=url,
        note=f"Could not resolve an exact {'video' if latest else 'track'} ({reason}); "
             "opened YouTube search. Install yt-dlp for one-tap exact playback.",
        error=None if ok else "Could not open the browser.",
    )


def execute(parsed: MediaParse) -> MediaResult:
    """Execute a parsed media command."""
    global _ACTIVE
    act = parsed.action

    if act == "play":
        return play(parsed.query, parsed.provider, latest=parsed.latest)

    if act == "stop":
        ok = _stop_active()
        return MediaResult(ok=ok, action="stop", backend="os",
                           note="Stopped playback." if ok else "Nothing was playing.")

    if act in ("pause", "resume"):
        with _ACTIVE_LOCK:
            player = _ACTIVE
        if not player:
            return MediaResult(ok=False, action=act, error="Nothing is playing.")
        if player.backend == "mpv":
            ok = _mpv_ipc_command(
                player,
                {"command": ["set_property", "pause", act == "pause"]},
            )
            return MediaResult(ok=ok, action=act, backend="mpv", title=player.title,
                               note=("Paused." if act == "pause" else "Resumed.") if ok
                               else "Could not reach mpv IPC.")
        return MediaResult(ok=False, action=act, backend=player.backend,
                           error=f"{player.backend} does not support live {act}; use stop/play.")

    if act == "next":
        # "next" == stop current; the agent/UI decides what to queue next.
        ok = _stop_active()
        return MediaResult(ok=ok, action="next", backend="os",
                           note="Stopped current track." if ok else "Nothing was playing.")

    if act in ("mute", "unmute"):
        ok = _adjust_windows_volume(-100 if act == "mute" else +100)
        return MediaResult(ok=ok, action=act, backend="os",
                           note="Adjusted system volume." if ok else "Volume control unavailable.")

    if act == "volume":
        ok = _adjust_windows_volume(parsed.volume_delta)
        return MediaResult(ok=ok, action="volume", backend="os",
                           note=f"Changed volume by {parsed.volume_delta}." if ok
                           else "Volume control unavailable on this platform.")

    return MediaResult(ok=False, action="unknown", error=parsed.note or "Unrecognized command.")


def now_playing() -> Optional[dict[str, Any]]:
    """Return info about the active local-player track, if any."""
    with _ACTIVE_LOCK:
        player = _ACTIVE
    if not player:
        return None
    alive = player.proc.poll() is None
    return {
        "title": player.title,
        "backend": player.backend,
        "url": player.url,
        "alive": alive,
        "started": player.started,
    }


def capabilities() -> dict[str, Any]:
    """Capability summary for the API / UI."""
    b = detect_backends()
    has_local = bool(b["mpv"] or b["vlc"] or b["ffplay"])
    return {
        "yt_dlp": b["yt_dlp"],
        "local_players": {k: bool(b[k]) for k in ("mpv", "vlc", "ffplay")},
        "browserless_audio": has_local and b["yt_dlp"],
        "platform": b["platform"],
        "exact_playback": b["yt_dlp"],
        "commands": [
            {"command": "play <song>", "desc": "Resolve + play the real track",
             "example": "play bohemian rhapsody"},
            {"command": "play <song> on spotify", "desc": "Open it in Spotify",
             "example": "play weeknd blinding lights on spotify"},
            {"command": "pause / resume", "desc": "Toggle playback (mpv backend)"},
            {"command": "stop / next", "desc": "Stop the current track"},
            {"command": "volume up / down / <n>", "desc": "Adjust system volume"},
            {"command": "mute / unmute", "desc": "Toggle mute"},
        ],
    }


# ===========================================================================
# CLI / self-test
# ===========================================================================
if __name__ == "__main__":  # pragma: no cover
    if "--play" in sys.argv:
        idx = sys.argv.index("--play")
        q = " ".join(sys.argv[idx + 1 :]) or "lofi hip hop radio"
        print(f"Resolving + playing: {q!r}")
        r = execute(parse_command(f"play {q}"))
        print(json.dumps(r.as_dict(), indent=2))
        if r.backend in ("mpv", "vlc", "ffplay"):
            import time

            print("Playing for 8s then stopping (self-test)...")
            time.sleep(8)
            print(json.dumps(execute(parse_command("stop")).as_dict(), indent=2))
        sys.exit(0)

    print("=== MEDIA PARSE SELF-TEST (no playback) ===")
    tests = [
        "play bohemian rhapsody",
        "play blinding lights on spotify",
        "play the song imagine by john lennon",
        "start lofi hip hop",
        "put on some jazz",
        "pause",
        "resume",
        "stop",
        "next",
        "volume up",
        "volume down",
        "volume 40",
        "mute",
        "play",
    ]
    for t in tests:
        p = parse_command(t)
        extra = f" provider={p.provider}" if p.action == "play" else ""
        extra += f" vol={p.volume_delta}" if p.action == "volume" else ""
        print(f"  {t!r:42} -> {p.action:8}{extra}  query={p.query!r}")

    print("\n=== BACKEND CAPABILITIES ===")
    print(json.dumps(capabilities(), indent=2))
