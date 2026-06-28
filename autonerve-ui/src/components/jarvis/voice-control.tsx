'use client'

import { useCallback, useEffect, useRef, useState, forwardRef, useImperativeHandle } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { transcribeJarvisVoice } from '@/lib/api'

interface VoiceControlProps {
  onTranscript: (text: string, isFinal?: boolean) => void
  onSpeechStart?: () => void
  onError?: (message: string) => void
  onStage?: (event: VoiceStageEvent) => void
  disabled?: boolean
  compact?: boolean
}

export interface VoiceStageEvent {
  stage: string
  message: string
  severity?: 'default' | 'info' | 'warning' | 'success'
  details?: Record<string, unknown>
}

export interface VoiceControlHandle {
  prepare: () => Promise<boolean>
  start: () => Promise<boolean>
  stop: () => void
  toggle: () => void
  isListening: boolean
}

const VAD_ON_THRESHOLD = 12
const VAD_OFF_THRESHOLD = 8
const SILENCE_HOLD_MS = 4000
const MAX_RECORD_MS = 45000
const SILENT_FRAMES_TO_STOP = Math.round(SILENCE_HOLD_MS / 16)
const MIC_GAIN_BOOST = 2.5

let diagCounter = 0
const diag = (label: string, extra?: Record<string, unknown>) => {
  const ts = performance.now().toFixed(1)
  const i = ++diagCounter
  console.log(`[VOICE ${i} @${ts}ms] ${label}`, extra ?? '')
}

function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(new Error('Failed to read audio blob'))
    reader.onload = () => {
      const result = String(reader.result || '')
      const idx = result.indexOf('base64,')
      resolve(idx >= 0 ? result.slice(idx + 7) : '')
    }
    reader.readAsDataURL(blob)
  })
}

async function webmToWav(blob: Blob, gain = 1.0): Promise<Blob> {
  const arrayBuffer = await blob.arrayBuffer()
  const audioCtx = new AudioContext()
  let audioBuffer: AudioBuffer
  try {
    audioBuffer = await audioCtx.decodeAudioData(arrayBuffer)
  } finally {
    await audioCtx.close()
  }

  const numChannels = audioBuffer.numberOfChannels
  const sampleRate = audioBuffer.sampleRate
  const length = audioBuffer.length
  const bitsPerSample = 16
  const bytesPerSample = bitsPerSample / 8
  const dataSize = length * numChannels * bytesPerSample
  const headerSize = 44

  const buf = new ArrayBuffer(headerSize + dataSize)
  const v = new DataView(buf)

  const w = (offset: number, str: string) => {
    for (let i = 0; i < str.length; i++) v.setUint8(offset + i, str.charCodeAt(i))
  }
  v.setUint32(4, headerSize + dataSize - 8, true)
  v.setUint16(16, 1, true)
  v.setUint16(20, 1, true)
  v.setUint16(22, numChannels, true)
  v.setUint32(24, sampleRate, true)
  v.setUint32(28, sampleRate * numChannels * bytesPerSample, true)
  v.setUint16(32, numChannels * bytesPerSample, true)
  v.setUint16(34, bitsPerSample, true)
  v.setUint32(40, dataSize, true)
  w(0, 'RIFF'); w(8, 'WAVE'); w(12, 'fmt '); w(36, 'data')

  let offset = 44
  for (let i = 0; i < length; i++) {
    for (let ch = 0; ch < numChannels; ch++) {
      const s = Math.max(-32768, Math.min(32767, Math.round(audioBuffer.getChannelData(ch)[i] * 32767 * gain)))
      v.setInt16(offset, s, true)
      offset += 2
    }
  }
  return new Blob([buf], { type: 'audio/wav' })
}



export const VoiceControl = forwardRef<VoiceControlHandle, VoiceControlProps>(function VoiceControl(
  { onTranscript, onSpeechStart, onError, onStage, disabled, compact },
  ref,
) {
  const [isListening, setIsListening] = useState(false)
  const [volume, setVolume] = useState(0)
  const [isPreparing, setIsPreparing] = useState(false)
  const streamRef = useRef<MediaStream | null>(null)
  const mediaRecorderRef = useRef<MediaRecorder | null>(null)
  const chunksRef = useRef<Blob[]>([])
  const audioContextRef = useRef<AudioContext | null>(null)
  const analyserRef = useRef<AnalyserNode | null>(null)
  const animationRef = useRef<number>(0)
  const silenceTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const maxTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const stoppingRef = useRef(false)
  const endTurnRequestedRef = useRef(false)
  const listeningRef = useRef(false)
  const hasSpeechRef = useRef(false)
  const silentFramesRef = useRef(0)
  const onTranscriptRef = useRef(onTranscript)
  const onSpeechStartRef = useRef(onSpeechStart)
  const onErrorRef = useRef(onError)
  const onStageRef = useRef(onStage)
  const disabledRef = useRef(disabled)
  const stopAndTranscribeRef = useRef<(() => Promise<void>) | null>(null)

  onTranscriptRef.current = onTranscript
  onSpeechStartRef.current = onSpeechStart
  onErrorRef.current = onError
  onStageRef.current = onStage
  disabledRef.current = disabled

  const clearTimers = useCallback(() => {
    if (silenceTimerRef.current) {
      clearTimeout(silenceTimerRef.current)
      silenceTimerRef.current = null
    }
    if (maxTimerRef.current) {
      clearTimeout(maxTimerRef.current)
      maxTimerRef.current = null
    }
  }, [])

  const report = useCallback((stage: string, message: string, details?: Record<string, unknown>, severity: VoiceStageEvent['severity'] = 'default') => {
    diag(stage, details)
    onStageRef.current?.({ stage, message, details, severity })
  }, [])

  const requestStopForTurn = useCallback((stage: 'silence-timeout-fired' | 'silence-frames-threshold-met' | 'max-record-timeout', details: Record<string, unknown>) => {
    if (endTurnRequestedRef.current) return
    endTurnRequestedRef.current = true
    clearTimers()
    report(
      stage,
      stage === 'max-record-timeout' ? 'Maximum record time reached' : 'Silence threshold reached',
      details,
      stage === 'max-record-timeout' ? 'warning' : 'success',
    )
    void stopAndTranscribeRef.current?.()
  }, [clearTimers, report])

  const stopMediaGraph = useCallback(() => {
    if (animationRef.current) {
      cancelAnimationFrame(animationRef.current)
      animationRef.current = 0
    }
    if (audioContextRef.current) {
      void audioContextRef.current.close().catch(() => undefined)
      audioContextRef.current = null
    }
    analyserRef.current = null
    if (streamRef.current) {
      streamRef.current.getTracks().forEach(track => track.stop())
      streamRef.current = null
    }
    setVolume(0)
  }, [])

  const cleanup = useCallback(() => {
    report('cleanup', 'Cleaning up voice resources', {
      listening: listeningRef.current,
      recorder: Boolean(mediaRecorderRef.current),
      stream: Boolean(streamRef.current),
    })
    clearTimers()
    stoppingRef.current = false
    endTurnRequestedRef.current = false
    hasSpeechRef.current = false
    silentFramesRef.current = 0
    listeningRef.current = false
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
      try { mediaRecorderRef.current.stop() } catch {}
    }
    mediaRecorderRef.current = null
    chunksRef.current = []
    stopMediaGraph()
    setIsListening(false)
    setIsPreparing(false)
  }, [clearTimers, report, stopMediaGraph])

  const ensureMediaStream = useCallback(async (): Promise<boolean> => {
    if (streamRef.current?.active) return true
    if (!navigator.mediaDevices?.getUserMedia) {
      onErrorRef.current?.('Microphone access is not supported in this browser.')
      return false
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: false, autoGainControl: false },
      })
      report('mic-request-success', 'Microphone permission granted', { hasStream: true }, 'success')
      streamRef.current = stream
      return true
    } catch (error) {
      report('microphone-error', 'Microphone permission or setup failed', { error: String(error) }, 'warning')
      onErrorRef.current?.('Microphone permission was denied. Allow microphone access and try again.')
      stopMediaGraph()
      return false
    }
  }, [report, stopMediaGraph])

  const startVAD = useCallback((): boolean => {
    if (audioContextRef.current) return true
    const stream = streamRef.current
    if (!stream?.active) return false
    try {
      const audioContext = new AudioContext()
      audioContextRef.current = audioContext
      const source = audioContext.createMediaStreamSource(stream)
      const analyser = audioContext.createAnalyser()
      analyser.fftSize = 256
      source.connect(analyser)
      analyserRef.current = analyser
      if (audioContext.state === 'suspended') audioContext.resume()

      hasSpeechRef.current = false
      silentFramesRef.current = 0
      endTurnRequestedRef.current = false

      let speechWasActive = false
      const tick = () => {
        if (!streamRef.current?.active || !analyserRef.current) return
        const data = new Uint8Array(analyserRef.current.frequencyBinCount)
        analyserRef.current.getByteFrequencyData(data)
        const average = data.reduce((a, b) => a + b, 0) / data.length
        const boosted = average * MIC_GAIN_BOOST
        const normalized = Math.min(boosted / 128, 1)
        setVolume(normalized)

        const speechActive = speechWasActive
          ? boosted > VAD_OFF_THRESHOLD
          : boosted > VAD_ON_THRESHOLD

        if (speechActive) {
          silentFramesRef.current = 0
        } else {
          silentFramesRef.current += 1
        }

        if (speechActive !== speechWasActive) {
          report('vad-change', speechActive ? 'Voice activity detected' : 'Voice activity ended', {
            speechActive,
            average: Math.round(average * 100) / 100,
            silentFrames: silentFramesRef.current,
          }, 'info')
        }

        if (speechActive && !speechWasActive) {
          hasSpeechRef.current = true
          endTurnRequestedRef.current = false
          report('speech-start-detected', 'Speech started', {
            average: Math.round(average * 100) / 100,
          }, 'success')
          onSpeechStartRef.current?.()
          clearTimers()
          silenceTimerRef.current = setTimeout(() => {
            requestStopForTurn('silence-timeout-fired', {
              listening: listeningRef.current,
              hasSpeech: hasSpeechRef.current,
              stopping: stoppingRef.current,
              silentFrames: silentFramesRef.current,
            })
          }, SILENCE_HOLD_MS)
        } else if (speechActive) {
          clearTimers()
          silenceTimerRef.current = setTimeout(() => {
            requestStopForTurn('silence-timeout-fired', {
              listening: listeningRef.current,
              hasSpeech: hasSpeechRef.current,
              stopping: stoppingRef.current,
              silentFrames: silentFramesRef.current,
            })
          }, SILENCE_HOLD_MS)
        } else if (hasSpeechRef.current) {
          if (silentFramesRef.current >= SILENT_FRAMES_TO_STOP) {
            requestStopForTurn('silence-frames-threshold-met', {
              silentFrames: silentFramesRef.current,
              average: Math.round(average * 100) / 100,
            })
            return
          }
          if (!silenceTimerRef.current) {
            silenceTimerRef.current = setTimeout(() => {
              silenceTimerRef.current = null
              if (listeningRef.current && hasSpeechRef.current) {
                requestStopForTurn('silence-timeout-fired', {
                  listening: listeningRef.current,
                  hasSpeech: hasSpeechRef.current,
                  stopping: stoppingRef.current,
                  silentFrames: silentFramesRef.current,
                })
              }
            }, SILENCE_HOLD_MS)
          }
        }

        speechWasActive = speechActive
        animationRef.current = requestAnimationFrame(tick)
      }
      tick()
      return true
    } catch {
      return false
    }
  }, [clearTimers, report])

  const prepare = useCallback(async (): Promise<boolean> => {
    setIsPreparing(true)
    try {
      return await ensureMediaStream()
    } finally {
      setIsPreparing(false)
    }
  }, [ensureMediaStream])

  const transcribeChunk = useCallback(async (blob: Blob) => {
    if (!blob.size) return
    try {
      const audio = await blobToBase64(blob)
      if (!audio) return
      const mimeType = blob.type || 'audio/webm'
      report('transcribe:begin', 'Sending audio to transcription service', { mimeType, bytes: blob.size }, 'info')
      const result = await transcribeJarvisVoice(audio, mimeType)
      const text = result.transcript?.trim() || ''
      report('transcribe:done', text ? 'Transcription returned text' : 'Transcription returned empty text', { textLen: text.length }, text ? 'success' : 'warning')
      if (text) onTranscriptRef.current(text, true)
      else onErrorRef.current?.('I could not understand that. Please try again.')
    } catch (error) {
      report('transcribe:failed', 'Transcription request failed', { error: String(error) }, 'warning')
      onErrorRef.current?.('Speech transcription failed. Please try again.')
    }
  }, [report])

  const stopAndTranscribe = useCallback(async () => {
    if (!listeningRef.current || stoppingRef.current) return
    stoppingRef.current = true
    clearTimers()

    const recorder = mediaRecorderRef.current
    if (!recorder) {
      cleanup()
      return
    }

    const blob = await new Promise<Blob | null>((resolve) => {
      const finish = () => {
        listeningRef.current = false
        setIsListening(false)
        const mimeType = chunksRef.current[0]?.type || recorder.mimeType || 'audio/webm'
        resolve(chunksRef.current.length ? new Blob(chunksRef.current, { type: mimeType }) : null)
      }
      recorder.onstop = finish
      try {
        if (recorder.state !== 'inactive') recorder.stop()
        else finish()
      } catch {
        finish()
      }
    })

    mediaRecorderRef.current = null
    stopMediaGraph()
    chunksRef.current = []
    stoppingRef.current = false

    if (!blob || !blob.size) {
      report('recording-empty', 'Recording stopped without usable audio', {}, 'warning')
      onErrorRef.current?.('No speech was captured. Try speaking a little louder.')
      return
    }

    if (!hasSpeechRef.current) {
      report('recording-no-speech', 'No speech detected during recording', { bytes: blob.size }, 'info')
      return
    }

    let audioBlob = blob
    if (blob.type?.includes('webm')) {
      report('converting-audio', 'Converting WebM to WAV with gain boost', {}, 'info')
      audioBlob = await webmToWav(blob, MIC_GAIN_BOOST)
      report('converted-audio', 'Conversion complete', { bytes: audioBlob.size }, 'success')
    }

    report('recording-stopped', 'Recording finished; starting transcription', { bytes: audioBlob.size }, 'success')
    await transcribeChunk(audioBlob)
  }, [clearTimers, cleanup, report, stopMediaGraph, transcribeChunk])

  useEffect(() => {
    stopAndTranscribeRef.current = stopAndTranscribe
  }, [stopAndTranscribe])

  const warmAudioContext = useCallback(() => {
    try {
      const ctx = new AudioContext()
      if (ctx.state === 'suspended') void ctx.resume()
      const silent = ctx.createConstantSource()
      silent.connect(ctx.destination)
      silent.start()
      setTimeout(() => { silent.stop(); void ctx.close() }, 100)
    } catch { }
  }, [])

  const start = useCallback(async (): Promise<boolean> => {
    if (disabledRef.current) return false
    if (listeningRef.current) return true
    warmAudioContext()
    const streamReady = await ensureMediaStream()
    if (!streamReady || !streamRef.current) return false
    const vadReady = startVAD()
    if (!vadReady) return false

    const mimeType =
      (window.MediaRecorder && MediaRecorder.isTypeSupported('audio/webm;codecs=opus') && 'audio/webm;codecs=opus') ||
      (window.MediaRecorder && MediaRecorder.isTypeSupported('audio/webm') && 'audio/webm') ||
      ''

    if (!window.MediaRecorder) {
      onErrorRef.current?.('This browser cannot record microphone audio.')
      return false
    }

    try {
      chunksRef.current = []
      const recorder = new MediaRecorder(streamRef.current, mimeType ? { mimeType } : undefined)
      mediaRecorderRef.current = recorder
      recorder.ondataavailable = (event: BlobEvent) => {
        if (event.data.size > 0) chunksRef.current.push(event.data)
      }
      recorder.onerror = () => {
        report('recording-error', 'Recorder error', {}, 'warning')
        onErrorRef.current?.('Microphone recording stopped unexpectedly.')
        cleanup()
      }
      recorder.onstop = () => undefined
      recorder.start(250)
      listeningRef.current = true
      endTurnRequestedRef.current = false
      hasSpeechRef.current = false
      silentFramesRef.current = 0
      setIsListening(true)
      clearTimers()
      report('recording-started', 'Microphone recording started', { mimeType: recorder.mimeType || mimeType || 'audio/webm' }, 'success')
      maxTimerRef.current = setTimeout(() => {
        requestStopForTurn('max-record-timeout', {
          listening: listeningRef.current,
          hasSpeech: hasSpeechRef.current,
          bufferedChunks: chunksRef.current.length,
        })
      }, MAX_RECORD_MS)
      return true
    } catch (error) {
      report('recording-start-failed', 'Could not start recording', { error: String(error) }, 'warning')
      onErrorRef.current?.('Could not start microphone recording. Please try again.')
      cleanup()
      return false
    }
  }, [clearTimers, cleanup, ensureMediaStream, startVAD, report, requestStopForTurn, stopAndTranscribe])

  const stop = useCallback(() => {
    report('stop-requested', 'Stop requested by user', {}, 'info')
    void stopAndTranscribe()
  }, [report, stopAndTranscribe])

  const toggle = useCallback(() => {
    if (listeningRef.current) stop()
    else void start()
  }, [start, stop])

  useImperativeHandle(ref, () => ({
    prepare,
    start,
    stop,
    toggle,
    get isListening() { return listeningRef.current },
  }), [prepare, start, stop, toggle])

  useEffect(() => cleanup, [cleanup])

  const button = (
    <button
      onClick={toggle}
      disabled={disabled || isPreparing}
      className={`w-10 h-10 rounded-lg flex items-center justify-center transition-all duration-200 ${
        isListening
          ? 'bg-accent-coral text-white shadow-[0_0_12px_rgba(255,107,107,0.4)]'
          : 'border border-glass-stroke bg-glass hover:bg-white/[0.08] text-text-secondary hover:text-text-primary disabled:opacity-30'
      }`}
    >
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z" />
        <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
        <line x1="12" y1="19" x2="12" y2="23" />
        <line x1="8" y1="23" x2="16" y2="23" />
      </svg>
    </button>
  )

  if (compact) return button

  return (
    <div className="flex flex-col items-center gap-3">
      <motion.button
        onClick={toggle}
        disabled={disabled || isPreparing}
        whileTap={{ scale: 0.95 }}
        className={`w-16 h-16 rounded-full flex items-center justify-center transition-all duration-300 ${
          isListening
            ? 'bg-accent-coral text-white shadow-[0_0_20px_rgba(255,107,107,0.5)] scale-105'
            : 'border border-glass-stroke bg-glass hover:bg-white/[0.08] text-text-secondary hover:text-text-primary disabled:opacity-30'
        }`}
      >
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z" />
          <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
          <line x1="12" y1="19" x2="12" y2="23" />
          <line x1="8" y1="23" x2="16" y2="23" />
        </svg>
      </motion.button>
      <AnimatePresence mode="wait">
        {isListening && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="flex items-center gap-1"
          >
            {Array.from({ length: 5 }).map((_, i) => (
              <motion.div
                key={i}
                animate={{ height: `${Math.max(4, volume * 24 * (1 + Math.sin(i * 1.5) * 0.3))}px` }}
                className="w-[3px] bg-accent-coral rounded-full"
                transition={{ duration: 0.1 }}
              />
            ))}
            <span className="text-[11px] font-mono text-accent-coral ml-2">Listening...</span>
          </motion.div>
        )}
      </AnimatePresence>
      {!isListening && <p className="text-[11px] font-mono text-text-tertiary">Tap to speak</p>}
    </div>
  )
})
