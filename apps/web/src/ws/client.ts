import { parseAudioFrame, type AudioFrame } from '../audio/pcm'
import { parseServerMessage, sessionUrl, type ClientMessage, type ServerMessage } from './protocol'

export type ConnectionStatus = 'connecting' | 'open' | 'closed'

interface Handlers {
  onMessage: (msg: ServerMessage) => void
  onAudio: (frame: AudioFrame) => void
  onStatus: (status: ConnectionStatus) => void
}

/** Thin typed wrapper around the browser WebSocket for /ws/session. */
export class SessionClient {
  private readonly ws: WebSocket

  constructor(handlers: Handlers, url: string = sessionUrl()) {
    handlers.onStatus('connecting')
    this.ws = new WebSocket(url)
    this.ws.binaryType = 'arraybuffer'
    this.ws.onopen = () => {
      handlers.onStatus('open')
    }
    this.ws.onclose = () => {
      handlers.onStatus('closed')
    }
    this.ws.onmessage = (event: MessageEvent<string | ArrayBuffer>) => {
      if (typeof event.data !== 'string') {
        const frame = parseAudioFrame(event.data)
        if (frame) handlers.onAudio(frame)
        return
      }
      const msg = parseServerMessage(event.data)
      if (msg) handlers.onMessage(msg)
      else console.warn('Unknown server message', event.data)
    }
  }

  send(msg: ClientMessage): void {
    this.ws.send(JSON.stringify(msg))
  }

  sendBinary(data: ArrayBuffer): void {
    this.ws.send(data)
  }

  get open(): boolean {
    return this.ws.readyState === WebSocket.OPEN
  }

  close(): void {
    this.ws.close()
  }
}
