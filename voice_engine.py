"""
voice_engine.py
===============================================================================
Production-grade Voice Engine with:
- Sarvam AI STT (cloud, high-accuracy Indian English + Hinglish)
- Sarvam AI TTS (cloud, Bulbul v3, 30+ voices, 11 Indian languages)
- Audio preprocessing: normalization, silence trimming, noise gating
"""

import base64
import io
import json
import logging
import os
import subprocess
import tempfile
from typing import Optional
import numpy as np

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Audio preprocessing helpers
# ---------------------------------------------------------------------------

def _normalize_audio(audio: np.ndarray, target_dbfs: float = -3.0) -> np.ndarray:
    """Normalise peak amplitude so the loudest sample hits target_dbfs."""
    if len(audio) == 0:
        return audio
    peak = np.max(np.abs(audio))
    if peak < 1e-8:
        return audio
    target_amp = 10 ** (target_dbfs / 20.0)
    gain = target_amp / peak
    return np.clip(audio * gain, -1.0, 1.0)


def _remove_silence(audio: np.ndarray, sr: int = 16000,
                    threshold_db: float = -30.0, min_silence_ms: int = 300) -> np.ndarray:
    """Trim leading/trailing silence. Keeps the core utterance."""
    threshold = 10 ** (threshold_db / 20.0)
    mask = np.abs(audio) > threshold
    # Find first and last sample above threshold
    indices = np.where(mask)[0]
    if len(indices) == 0:
        return audio  # all silence — return as-is
    start = max(0, indices[0] - int(sr * min_silence_ms / 1000))
    end = min(len(audio), indices[-1] + int(sr * min_silence_ms / 1000))
    return audio[start:end]


def _preprocess_audio(audio_data: np.ndarray) -> np.ndarray:
    """Full preprocessing pipeline before STT."""
    if len(audio_data) == 0:
        return audio_data
    audio = _remove_silence(audio_data)
    audio = _highpass(audio)
    audio = _normalize_audio(audio)
    return audio


# ---------------------------------------------------------------------------
# High-pass filter (DC removal + rumble reduction)
# ---------------------------------------------------------------------------

def _highpass(audio: np.ndarray, sr: int = 16000, cutoff_hz: float = 80.0) -> np.ndarray:
    """Simple 1-pole high-pass to remove DC offset and low-frequency rumble."""
    if len(audio) < 2:
        return audio
    rc = 1.0 / (2.0 * np.pi * cutoff_hz)
    dt = 1.0 / sr
    alpha = rc / (rc + dt)
    y = np.zeros_like(audio)
    y[0] = audio[0]
    for i in range(1, len(audio)):
        y[i] = alpha * (y[i-1] + audio[i] - audio[i-1])
    return y


# ---------------------------------------------------------------------------
# ffmpeg WebM → WAV decoder
# ---------------------------------------------------------------------------

_FFMPEG_CACHE: bool | None = None

def _ffmpeg_available() -> bool:
    global _FFMPEG_CACHE
    if _FFMPEG_CACHE is not None:
        return _FFMPEG_CACHE
    try:
        r = subprocess.run(
            ["ffmpeg", "-version"],
            capture_output=True, text=True, timeout=5,
        )
        _FFMPEG_CACHE = r.returncode == 0
    except Exception:
        _FFMPEG_CACHE = False
    if not _FFMPEG_CACHE:
        logger.warning("ffmpeg not found — WebM decoding will be unavailable")
    return _FFMPEG_CACHE


def _decode_webm_to_wav(webm_bytes: bytes) -> Optional[bytes]:
    """Decode WebM/Opus bytes to 16-bit 16kHz mono WAV using ffmpeg subprocess."""
    try:
        with tempfile.NamedTemporaryFile(suffix=".webm", delete=False) as inf:
            inf.write(webm_bytes)
            in_path = inf.name
        out_path = in_path + ".wav"
        r = subprocess.run(
            ["ffmpeg", "-y", "-i", in_path,
             "-ar", "16000", "-ac", "1", "-sample_fmt", "s16",
             "-f", "wav", out_path],
            capture_output=True, text=True, timeout=15,
        )
        if r.returncode != 0:
            logger.warning("ffmpeg decode failed: %s", r.stderr[:200])
            return None
        with open(out_path, "rb") as f:
            wav_bytes = f.read()
        return wav_bytes
    except subprocess.TimeoutExpired:
        logger.warning("ffmpeg decode timed out")
        return None
    except Exception as exc:
        logger.warning("ffmpeg decode error: %s", exc)
        return None
    finally:
        try:
            os.unlink(in_path)
            if os.path.exists(out_path):
                os.unlink(out_path)
        except Exception:
            pass


# ---- STT: faster-whisper --------------------------------------------------

class VoiceEngine:
    """Speech-to-Text via faster-whisper (local, GPU-accelerated)."""

    def __init__(self, model_size: str = "base.en", device: str = "cuda", compute_type: str = "float16"):
        self.available = FASTER_WHISPER_AVAILABLE
        self.model = None
        self._model_size = model_size
        self._device = device
        self._compute_type = compute_type

    def _ensure_model(self):
        if self.available and self.model is None:
            try:
                logger.info(f"Initializing VoiceEngine (model='{self._model_size}', device='{self._device}')")
                self.model = WhisperModel(self._model_size, device=self._device, compute_type=self._compute_type)
                logger.info("VoiceEngine initialization complete.")
            except Exception as e:
                logger.error(f"Failed to load WhisperModel: {e}")
                self.available = False

    def transcribe(self, audio_data: np.ndarray) -> str:
        self._ensure_model()
        if not self.available or not self.model:
            return ""
        try:
            segments, info = self.model.transcribe(
                audio_data,
                beam_size=5,
                language="en",
                vad_filter=True,
                vad_parameters=dict(min_silence_duration_ms=500)
            )
            text = " ".join([segment.text.strip() for segment in segments])
            return text.strip()
        except Exception as e:
            logger.error(f"Voice engine transcription error: {e}")
            return ""

    def transcribe_bytes(self, audio_bytes: bytes, mime_type: str = "audio/webm") -> str:
        """Transcribe an uploaded audio blob.

        Full pipeline:
        1. Decode WebM/Opus to 16-bit 16kHz mono WAV via ffmpeg (if webm)
        2. Preprocess: trim silence → high-pass → normalize peak to -3dB
        3. Send clean, loud WAV to Sarvam translate endpoint
        4. Fall back to Sarvam standard STT if translate fails
        """
        if not self.available or not audio_bytes:
            return ""
        
        is_webm = "webm" in mime_type

        # Step 1: Decode to clean 16kHz mono WAV
        if is_webm and _ffmpeg_available():
            wav_bytes = _decode_webm_to_wav(audio_bytes)
            if wav_bytes and len(wav_bytes) > 100:
                # Step 2: Preprocess (trim silence, normalize)
                try:
                    preprocessed = self._preprocess_wav_bytes(wav_bytes)
                    if preprocessed:
                        audio_bytes = preprocessed
                except Exception as exc:
                    logger.warning("WAV preprocessing failed, using raw: %s", exc)
                
                filename = "audio.wav"
                mime_type = "audio/wav"
            else:
                filename = "audio.webm"
        else:
            filename = "audio.webm" if is_webm else "audio.wav"

        result = self._sarvam_translate_request(audio_bytes, filename, mime_type)
        if result:
            return result

        return self._sarvam_transcribe_request(audio_bytes, filename, mime_type)

    def _preprocess_wav_bytes(self, wav_bytes: bytes) -> Optional[bytes]:
        """Read 16-bit mono WAV bytes, apply preprocessing, re-encode as WAV."""
        import wave
        import io as _io
        try:
            with wave.open(_io.BytesIO(wav_bytes), 'rb') as wf:
                n_channels = wf.getnchannels()
                sampwidth = wf.getsampwidth()
                framerate = wf.getframerate()
                frames = wf.readframes(wf.getnframes())
            
            if sampwidth != 2:
                return None
            
            audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32767.0
            
            if n_channels > 1:
                audio = audio.reshape(-1, n_channels).mean(axis=1)
            
            audio = _preprocess_audio(audio)
            
            if len(audio) < 160:
                logger.warning("Audio too short after preprocessing (%d samples)", len(audio))
                return None
            
            buf = _io.BytesIO()
            with wave.open(buf, 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(framerate)
                wf.writeframes((audio * 32767).astype(np.int16).tobytes())
            return buf.getvalue()
        except Exception as exc:
            logger.warning("WAV preprocessing error: %s", exc)
            return None

    def _sarvam_translate_request(self, audio_bytes: bytes, filename: str, mime_type: str) -> str:
        """Use Sarvam's /speech-to-text-translate endpoint (supports WebM/Opus natively).
        Best choice for Hinglish → English translation."""
        import httpx
        try:
            with httpx.Client(timeout=35.0) as client:
                files = {"file": (filename, audio_bytes, mime_type)}
                resp = client.post(
                    "https://api.sarvam.ai/speech-to-text-translate",
                    headers={"api-subscription-key": self.api_key},
                    files=files,
                    data={
                        "model": "saaras:v3",
                        "prompt": (
                            "This is a technical conversation with an AI assistant named Jarvis. "
                            "The user is a B.Tech engineer working on AI automation projects. "
                            "They speak fluent Hinglish (Hindi-English mix). "
                            "Translate their speech to clean English. "
                            "Preserve code terms, technical jargon, API names, and proper nouns exactly as spoken. "
                            "Common Hinglish patterns: 'karo' → 'do', 'hai' → 'is/are', 'kaise' → 'how', 'kya' → 'what', 'nahi' → 'not/without'."
                        ),
                    },
                )
                resp.raise_for_status()
                data = resp.json()
                transcript = data.get("transcript", "").strip()
                if transcript:
                    logger.info("Sarvam translate endpoint succeeded (chars=%d)", len(transcript))
                    return transcript
                logger.warning(
                    "Sarvam translate endpoint returned empty — full response: %s",
                    json.dumps(data)[:500],
                )
        except httpx.HTTPStatusError as e:
            logger.warning("Sarvam translate endpoint HTTP %d: %s", e.response.status_code, e.response.text[:500])
        except Exception as e:
            logger.warning("Sarvam translate endpoint failed: %s", e)
        return ""

    def _sarvam_transcribe_request(self, audio_bytes: bytes, filename: str, mime_type: str) -> str:
        """Fallback: try all Sarvam STT modes, preferring translate for Hinglish."""
        import httpx
        modes = ["translate", "codemix", "transcribe"]
        last_error: str | None = None
        last_response_text: str | None = None
        with httpx.Client(timeout=30.0) as client:
            for mode in modes:
                try:
                    files = {"file": (filename, audio_bytes, mime_type)}
                    resp = client.post(
                        "https://api.sarvam.ai/speech-to-text",
                        headers={"api-subscription-key": self.api_key},
                        files=files,
                        data={
                            "model": "saaras:v3",
                            "mode": mode,
                            "prompt": (
                                "This is a technical conversation with an AI assistant named Jarvis. "
                                "The user is a B.Tech engineer working on AI automation projects. "
                                "They speak English and Hinglish (Hindi-English mix). "
                                "Transcribe accurately including code terms, technical jargon, and proper names."
                            ),
                        },
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    transcript = data.get("transcript", "").strip()
                    if transcript:
                        if mode != "translate":
                            logger.info("Sarvam STT succeeded with fallback mode %s", mode)
                        return transcript
                    logger.warning(
                        "Sarvam STT returned empty transcript for mode %s (resp: %s)",
                        mode, json.dumps(data)[:500],
                    )
                except httpx.HTTPStatusError as e:
                    last_error = str(e)
                    last_response_text = e.response.text[:300]
                    logger.warning("Sarvam STT HTTP %d for mode %s: %s", e.response.status_code, mode, last_response_text)
                except Exception as e:
                    last_error = str(e)
                    logger.warning("Sarvam STT failed for mode %s: %s", mode, e)
        if last_error:
            details = last_response_text or last_error
            logger.error("Sarvam STT exhausted all modes: %s", details)
        return ""


# ---- TTS: Sarvam AI --------------------------------------------------------
# Bulbul v3 (latest): https://docs.sarvam.ai/api-reference-docs/getting-started/models/bulbul
# REST endpoint: POST https://api.sarvam.ai/text-to-speech
# Auth header: api-subscription-key

SARVAM_MODELS = {
    "bulbul:v3": "Bulbul v3 (latest, 30+ voices, 11 languages)",
    "bulbul:v2": "Bulbul v2 (legacy, pitch/loudness support)",
}

SARVAM_VOICES = {
    "male": ["shubh", "ratan", "mani", "varun", "aditya", "rahul", "rohan", "amit", "dev",
             "manan", "sumit", "kabir", "aayan", "ashutosh", "advait", "anand", "tarun",
             "sunny", "gokul", "vijay", "mohit", "rehan", "soham"],
    "female": ["priya", "ishita", "neha", "pooja", "simran", "kavya", "shreya", "roopa",
               "tanya", "shruti", "suhani", "kavitha", "rupali", "ritu"],
}

SARVAM_LANGUAGES = [
    "en-IN", "hi-IN", "bn-IN", "gu-IN", "kn-IN", "ml-IN",
    "mr-IN", "od-IN", "pa-IN", "ta-IN", "te-IN",
]

SARVAM_STYLES = ["conversational", "expressive", "neutral"]

DEFAULT_TTS_CONFIG = {
    "model": "bulbul:v3",
    "speaker": "shubh",
    "pace": 1.0,
    "temperature": 0.6,
    "language": "en-IN",
    "auto_confirm": False,
    "wake_phrase": "",
    "interrupt_enabled": False,
    "response_length": "balanced",
}


class SarvamTTS:
    """Text-to-Speech via Sarvam AI API (Bulbul v3)."""

    def __init__(self):
        self.api_key = os.environ.get("SARVAM_API_KEY", "")
        self.available = bool(self.api_key)
        self.config = dict(DEFAULT_TTS_CONFIG)

    def synthesize(self, text: str, **overrides) -> Optional[bytes]:
        """Synthesize text to speech audio bytes.

        Args:
            text: Text to speak
            **overrides: Override config (model, speaker, pace, temperature, language)

        Returns:
            WAV audio bytes, or None if unavailable/failed
        """
        if not self.available or not text:
            return None

        model = overrides.get("model", self.config["model"])
        speaker = overrides.get("speaker", overrides.get("voice", self.config["speaker"]))
        pace = overrides.get("pace", overrides.get("speed", self.config["pace"]))
        language = overrides.get("language", overrides.get("target_language_code", self.config["language"]))

        body = {
            "model": model,
            "text": text,
            "speaker": speaker,
            "target_language_code": language,
            "pace": pace,
            "speech_sample_rate": 24000,
            "output_audio_codec": "wav",
        }

        if model == "bulbul:v3":
            temperature = overrides.get("temperature", self.config["temperature"])
            body["temperature"] = temperature
        else:
            pitch = overrides.get("pitch", 0)
            body["pitch"] = pitch

        try:
            import httpx
            logger.debug(
                "Synthesizing speech model=%s speaker=%s language=%s chars=%d",
                model, speaker, language, len(text),
            )
            with httpx.Client(timeout=30) as client:
                resp = client.post(
                    "https://api.sarvam.ai/text-to-speech",
                    headers={
                        "Content-Type": "application/json",
                        "api-subscription-key": self.api_key,
                    },
                    json=body,
                )
                resp.raise_for_status()
                data = resp.json()
                import base64
                audios = data.get("audios", [])
                if audios:
                    return base64.b64decode("".join(audios))
                return None
        except Exception as e:
            logger.error(f"Sarvam TTS synthesis error: {e}")
            return None

    def speak(self, text: str, **overrides) -> Optional[bytes]:
        """Alias for synthesize."""
        return self.synthesize(text, **overrides)

    def get_available_voices(self) -> dict:
        return {**SARVAM_MODELS, "speakers": SARVAM_VOICES}

    def get_available_styles(self) -> list:
        return []

    def update_config(self, **kwargs) -> dict:
        for k, v in kwargs.items():
            if k in self.config:
                self.config[k] = v
        return dict(self.config)

    def get_config(self) -> dict:
        return dict(self.config)


# ===========================================================================
# Google Cloud TTS (alternative voice provider)
# ===========================================================================

class GoogleTTS:
    """Text-to-Speech via Google Cloud TTS REST API.

    Uses GEMINI_API_KEY (or any Google Cloud API key with Text-to-Speech
    API enabled).  Get a key at https://aistudio.google.com/apikey —
    Cloud TTS may need the API enabled at https://console.cloud.google.com.
    """

    DEFAULT_VOICE = "en-US-Journey-F"
    DEFAULT_LANGUAGE = "en-US"

    def __init__(self):
        self.api_key = os.environ.get("GEMINI_API_KEY", "")
        self.available = bool(self.api_key)

    def synthesize(self, text: str, **overrides) -> Optional[bytes]:
        if not self.available or not text:
            return None

        voice_name = overrides.get("voice", overrides.get("speaker", self.DEFAULT_VOICE))
        language = overrides.get("language", overrides.get("target_language_code", self.DEFAULT_LANGUAGE))
        speaking_rate = overrides.get("pace", overrides.get("speed", 1.0))

        body = {
            "input": {"text": text},
            "voice": {"languageCode": language, "name": voice_name},
            "audioConfig": {
                "audioEncoding": "LINEAR16",
                "speakingRate": speaking_rate,
                "sampleRateHertz": 24000,
            },
        }

        try:
            import httpx
            with httpx.Client(timeout=30) as client:
                resp = client.post(
                    f"https://texttospeech.googleapis.com/v1/text:synthesize?key={self.api_key}",
                    headers={"Content-Type": "application/json"},
                    json=body,
                )
                resp.raise_for_status()
                data = resp.json()
                import base64
                audio_b64 = data.get("audioContent", "")
                if audio_b64:
                    return base64.b64decode(audio_b64)
                return None
        except Exception as e:
            logger.error(f"Google TTS synthesis error: {e}")
            return None

    def speak(self, text: str, **overrides) -> Optional[bytes]:
        return self.synthesize(text, **overrides)

    def get_available_voices(self) -> dict:
        return {
            "models": {"google-cloud-tts": "Google Cloud Text-to-Speech"},
            "speakers": [
                "en-US-Journey-F", "en-US-Journey-D", "en-US-News-N",
                "en-US-News-L", "en-GB-News-G", "en-IN-Standard-A",
                "en-IN-Standard-B", "en-IN-Standard-C", "en-IN-Standard-D",
            ],
        }

    def get_available_styles(self) -> list:
        return []

    def update_config(self, **kwargs) -> dict:
        return {}

    def get_config(self) -> dict:
        return {"provider": "google", "voice": self.DEFAULT_VOICE, "language": self.DEFAULT_LANGUAGE}
