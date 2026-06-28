export class GeminiVoiceService {
  public socket: WebSocket | null = null
  public isConnected: boolean = false
  public apiKey: string = ''

  // Audio capture
  private captureCtx: AudioContext | null = null
  private mediaStream: MediaStream | null = null
  private workletNode: AudioWorkletNode | null = null

  // Audio playback — dedicated 24kHz context + queue worklet
  private playbackCtx: AudioContext | null = null
  private playbackNode: AudioWorkletNode | null = null

  private isMicMuted: boolean = false
  private aiResponseBuffer: string = ''
  private model: string = 'models/gemini-2.5-flash-native-audio-latest'
  private setupResolve: (() => void) | null = null
  private setupReject: ((err: Error) => void) | null = null

  // Callbacks
  private onTranscript: ((text: string) => void) | null = null
  private onStatusChange: ((status: string) => void) | null = null
  private onAudioData: ((data: Uint8Array) => void) | null = null

  constructor() {
    this.apiKey = ''
  }

  private getApiKey(): string {
    if (typeof window !== 'undefined') {
      return localStorage.getItem('jarvis_gemini_api_key') || ''
    }
    return ''
  }

  setMute(muted: boolean) { this.isMicMuted = muted }

  setCallbacks(opts: {
    onTranscript?: (text: string) => void
    onStatusChange?: (status: string) => void
    onAudioData?: (data: Uint8Array) => void
  }) {
    if (opts.onTranscript) this.onTranscript = opts.onTranscript
    if (opts.onStatusChange) this.onStatusChange = opts.onStatusChange
    if (opts.onAudioData) this.onAudioData = opts.onAudioData
  }

  // ── Connect ──────────────────────────────────────────────────────
  async connect(): Promise<void> {
    this.apiKey = this.getApiKey()
    if (!this.apiKey || this.apiKey.trim() === '') throw new Error('NO_API_KEY')

    this.aiResponseBuffer = ''
    this.onStatusChange?.('connecting')

    // ── 1. Set up capture AudioContext (16 kHz for sending mic) ──
    this.captureCtx = new AudioContext({ sampleRate: 16000 })
    if (this.captureCtx.state === 'suspended') await this.captureCtx.resume()

    const captureWorkletCode = `
      class PCMCaptureProcessor extends AudioWorkletProcessor {
        process(inputs) {
          const ch = inputs[0]?.[0];
          if (ch && ch.length > 0) this.port.postMessage(ch);
          return true;
        }
      }
      registerProcessor('pcm-capture', PCMCaptureProcessor);
    `
    const captureBlob = new Blob([captureWorkletCode], { type: 'application/javascript' })
    await this.captureCtx.audioWorklet.addModule(URL.createObjectURL(captureBlob))

    // ── 2. Set up playback AudioContext (24 kHz for Gemini output) ──
    this.playbackCtx = new AudioContext({ sampleRate: 24000 })
    if (this.playbackCtx.state === 'suspended') await this.playbackCtx.resume()

    const playbackWorkletCode = `
      class PCMPlaybackProcessor extends AudioWorkletProcessor {
        constructor() {
          super();
          this._buffer = [];
          this.port.onmessage = (e) => {
            if (e.data === 'clear') {
              this._buffer = [];
              return;
            }
            // e.data is Float32Array of audio samples
            this._buffer.push(...e.data);
          };
        }
        process(inputs, outputs) {
          const out = outputs[0][0];
          if (!out) return true;
          for (let i = 0; i < out.length; i++) {
            out[i] = this._buffer.length > 0 ? this._buffer.shift() : 0;
          }
          return true;
        }
      }
      registerProcessor('pcm-playback', PCMPlaybackProcessor);
    `
    const playbackBlob = new Blob([playbackWorkletCode], { type: 'application/javascript' })
    await this.playbackCtx.audioWorklet.addModule(URL.createObjectURL(playbackBlob))

    this.playbackNode = new AudioWorkletNode(this.playbackCtx, 'pcm-playback')
    this.playbackNode.connect(this.playbackCtx.destination)

    // ── 3. Open WebSocket to Gemini Live ──
    const url = `wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent?key=${this.apiKey}`
    console.log('[GeminiVoice] connecting to', this.model)
    this.socket = new WebSocket(url)
    this.socket.binaryType = 'arraybuffer'

    this.socket.onopen = () => {
      console.log('[GeminiVoice] socket open, sending setup')
      const voiceName = localStorage.getItem('jarvis_voice_profile') === 'FEMALE' ? 'Aoede' : 'Puck'
      this.socket!.send(JSON.stringify({
        setup: {
          model: this.model,
          systemInstruction: {
            parts: [{ text: 'You are JARVIS, an AI Chief of Staff. You are helpful, concise, and proactive. When a voice session starts, greet the user warmly and let them know you are ready to assist.' }]
          },
          generationConfig: {
            responseModalities: ['AUDIO'],
            speechConfig: {
              voiceConfig: {
                prebuiltVoiceConfig: { voiceName }
              }
            }
          }
        }
      }))
    }

    this.socket.onerror = (ev) => {
      console.error('[GeminiVoice] socket error', ev)
      this.setupReject?.(new Error('WebSocket connection failed'))
      this.setupReject = null
    }

    this.socket.onclose = (ev) => {
      console.warn('[GeminiVoice] closed:', ev.code, ev.reason)
      this.isConnected = false
      if (this.setupReject) {
        this.setupReject(new Error(`Connection closed: ${ev.code} ${ev.reason}`))
        this.setupReject = null
        this.setupResolve = null
      }
      this.onStatusChange?.('disconnected')
    }

    this.socket.onmessage = (event) => {
      try {
        const raw = typeof event.data === 'string'
          ? event.data
          : new TextDecoder().decode(event.data as ArrayBuffer)
        const response = JSON.parse(raw)

        // ── Setup complete ──
        if (response.setupComplete) {
          console.log('[GeminiVoice] setup complete, starting mic')
          this.isConnected = true
          this.onStatusChange?.('connected')
          this.setupAudioCapture()
          // Send an initial text greeting so Jarvis speaks first
          setTimeout(() => {
            this.sendText('Hello! Please greet me.')
          }, 300)
          this.setupResolve?.()
          this.setupResolve = null
          this.setupReject = null
          return
        }

        // ── Server content (audio + text) ──
        if (response.serverContent) {
          const sc = response.serverContent

          // Handle barge-in / interruption
          if (sc.interrupted) {
            console.log('[GeminiVoice] interrupted — clearing audio queue')
            this.playbackNode?.port.postMessage('clear')
            return
          }

          const parts = sc.modelTurn?.parts || []

          for (const part of parts) {
            if (part.text) {
              this.aiResponseBuffer += part.text
              this.onTranscript?.(part.text)
            }
            if (part.inlineData?.data) {
              this.onStatusChange?.('speaking')
              this.queueAudioChunk(part.inlineData.data)
            }
          }

          if (sc.outputTranscription?.text) {
            this.aiResponseBuffer += sc.outputTranscription.text
            this.onTranscript?.(sc.outputTranscription.text)
          }

          if (sc.turnComplete) {
            this.onStatusChange?.('response-complete')
          }
          return
        }

        // ── Tool calls (stub) ──
        if (response.toolCall) {
          this.handleToolCall(response.toolCall)
          return
        }

        console.log('[GeminiVoice] unhandled:', JSON.stringify(response).slice(0, 200))
      } catch (e) {
        console.warn('[GeminiVoice] message parse error:', e)
      }
    }

    return new Promise<void>((resolve, reject) => {
      this.setupResolve = resolve
      this.setupReject = reject
    })
  }

  // ── Mic capture ──────────────────────────────────────────────────
  private async setupAudioCapture() {
    if (!this.captureCtx || !this.socket) return
    try {
      this.mediaStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          sampleRate: 16000,
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        }
      })
      const source = this.captureCtx.createMediaStreamSource(this.mediaStream)
      this.workletNode = new AudioWorkletNode(this.captureCtx, 'pcm-capture')
      source.connect(this.workletNode)

      this.workletNode.port.onmessage = (event) => {
        if (this.isMicMuted || !this.socket || this.socket.readyState !== WebSocket.OPEN) return
        const float32 = event.data as Float32Array
        if (!float32 || float32.length === 0) return

        const pcm16 = this.float32ToPCM16(float32)
        this.socket.send(JSON.stringify({
          realtimeInput: {
            mediaChunks: [{
              mimeType: 'audio/pcm;rate=16000',
              data: this.arrayBufferToBase64(pcm16.buffer as ArrayBuffer),
            }]
          }
        }))
      }
    } catch (err) {
      console.error('[GeminiVoice] mic error:', err)
      this.onStatusChange?.('mic-error')
    }
  }

  // ── Queue incoming audio chunks to the playback worklet ─────────
  private queueAudioChunk(base64Audio: string) {
    if (!this.playbackNode) return
    try {
      const binary = atob(base64Audio)
      const bytes = new Uint8Array(binary.length)
      for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i)

      // Gemini sends 16-bit PCM at 24 kHz
      const pcm16 = new Int16Array(bytes.buffer)
      const float32 = new Float32Array(pcm16.length)
      for (let i = 0; i < pcm16.length; i++) float32[i] = pcm16[i] / 32768.0

      // Post to the playback worklet's ring buffer
      this.playbackNode.port.postMessage(float32)
    } catch (err) {
      console.error('[GeminiVoice] audio queue error:', err)
    }
  }

  // ── Send text to model ──────────────────────────────────────────
  sendText(text: string) {
    if (this.socket?.readyState === WebSocket.OPEN) {
      this.socket.send(JSON.stringify({
        clientContent: {
          turns: [{ role: 'user', parts: [{ text }] }],
          turnComplete: true,
        }
      }))
    }
  }

  // ── Helpers ─────────────────────────────────────────────────────
  private float32ToPCM16(float32: Float32Array): Int16Array {
    const pcm = new Int16Array(float32.length)
    for (let i = 0; i < float32.length; i++) {
      const s = Math.max(-1, Math.min(1, float32[i]))
      pcm[i] = s < 0 ? s * 0x8000 : s * 0x7FFF
    }
    return pcm
  }

  private arrayBufferToBase64(buffer: ArrayBuffer): string {
    const bytes = new Uint8Array(buffer)
    let binary = ''
    for (let i = 0; i < bytes.byteLength; i++) binary += String.fromCharCode(bytes[i])
    return btoa(binary)
  }

  private handleToolCall(toolCall: any) {
    if (this.socket && this.socket.readyState === WebSocket.OPEN) {
      this.socket.send(JSON.stringify({
        toolCall: {},
        toolResponse: {
          functionResponses: toolCall.functionCalls?.map((fc: any) => ({
            id: fc.id, name: fc.name, response: { result: 'ok' }
          })) || []
        }
      }))
    }
  }

  // ── Disconnect ──────────────────────────────────────────────────
  disconnect() {
    // Clear playback
    this.playbackNode?.port.postMessage('clear')
    this.playbackNode?.disconnect()
    this.playbackNode = null
    this.playbackCtx?.close()
    this.playbackCtx = null

    // Stop mic
    this.workletNode?.disconnect()
    this.workletNode = null
    this.mediaStream?.getTracks().forEach(t => t.stop())
    this.mediaStream = null
    this.captureCtx?.close()
    this.captureCtx = null

    // Close socket
    this.socket?.close()
    this.socket = null

    this.isConnected = false
    this.aiResponseBuffer = ''
    this.setupResolve = null
    this.setupReject = null
    this.onStatusChange?.('disconnected')
  }
}

export const geminiVoice = new GeminiVoiceService()
