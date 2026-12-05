import { useEffect, useRef, useState } from 'react'

import { SessionClient, type ConnectionStatus } from './ws/client'
import type { ServerMessage } from './ws/protocol'

const STATUS_STYLE: Record<ConnectionStatus, string> = {
  connecting: 'bg-amber-100 text-amber-800',
  open: 'bg-emerald-100 text-emerald-800',
  closed: 'bg-rose-100 text-rose-800',
}

/** Phase 0 page: connects to /ws/session and shows the echo round-trip. */
export default function App() {
  const clientRef = useRef<SessionClient | null>(null)
  const [status, setStatus] = useState<ConnectionStatus>('connecting')
  const [messages, setMessages] = useState<ServerMessage[]>([])

  useEffect(() => {
    const client = new SessionClient({
      onStatus: setStatus,
      onMessage: (msg) => {
        setMessages((prev) => [...prev, msg])
      },
    })
    clientRef.current = client
    return () => {
      client.close()
    }
  }, [])

  const open = status === 'open'

  return (
    <main className="mx-auto flex min-h-screen max-w-2xl flex-col gap-6 p-8">
      <header className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold">English Tutor</h1>
        <span className={`rounded-full px-3 py-1 text-sm font-medium ${STATUS_STYLE[status]}`}>
          {status}
        </span>
      </header>

      <div className="flex gap-3">
        <button
          type="button"
          disabled={!open}
          onClick={() => clientRef.current?.send({ type: 'session.start', topic: 'travel' })}
          className="rounded-lg bg-slate-900 px-4 py-2 text-white disabled:opacity-40"
        >
          Send session.start
        </button>
        <button
          type="button"
          disabled={!open}
          onClick={() => clientRef.current?.sendBinary(new ArrayBuffer(320))}
          className="rounded-lg border border-slate-300 px-4 py-2 disabled:opacity-40"
        >
          Send 320 bytes
        </button>
      </div>

      <ol className="flex flex-col gap-2 font-mono text-sm" aria-label="Server messages">
        {messages.map((msg, i) => (
          <li key={i} className="rounded-md bg-slate-100 px-3 py-2">
            {JSON.stringify(msg)}
          </li>
        ))}
      </ol>
    </main>
  )
}
