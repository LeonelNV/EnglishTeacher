import { useEffect, useReducer, useRef, useState, type SubmitEvent } from 'react'

import { EMOTION_STYLE } from '../avatar/emotionStyle'
import { SessionClient } from '../ws/client'
import { chatReducer, initialChatState, type ChatEntry } from './chatReducer'

const MAX_MESSAGE = 1000

/** Phase 1: provisional text chat with the tutor. Replaced by the voice call in phase 2. */
export function ChatPage() {
  const [state, dispatch] = useReducer(chatReducer, initialChatState)
  const clientRef = useRef<SessionClient | null>(null)
  const listEndRef = useRef<HTMLDivElement | null>(null)
  const [topic, setTopic] = useState('')
  const [draft, setDraft] = useState('')

  useEffect(() => {
    return () => {
      clientRef.current?.close()
    }
  }, [])

  useEffect(() => {
    listEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [state.entries, state.waitingForTutor])

  function startCall(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    const chosenTopic = topic.trim()
    dispatch({ type: 'call.connecting' })
    const client: SessionClient = new SessionClient({
      onStatus: (status) => {
        if (status === 'open') {
          client.send({ type: 'session.start', ...(chosenTopic ? { topic: chosenTopic } : {}) })
        } else if (status === 'closed') {
          dispatch({ type: 'call.closed' })
        }
      },
      onMessage: (msg) => {
        dispatch({ type: 'server', msg })
      },
    })
    clientRef.current = client
  }

  function hangUp() {
    clientRef.current?.send({ type: 'session.end' })
  }

  function sendMessage(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    const text = draft.trim()
    if (!text || !clientRef.current) return
    clientRef.current.send({ type: 'user.text', text })
    dispatch({ type: 'user.sent' })
    setDraft('')
  }

  const inCall = state.status === 'active' || state.status === 'connecting'
  const last = state.entries.at(-1)
  const showTyping = state.waitingForTutor && !(last?.kind === 'tutor' && !last.done)

  return (
    <main className="mx-auto flex h-screen max-w-3xl flex-col px-4 py-6">
      <header className="mb-4 flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Aria</h1>
          <p className="text-sm text-slate-500">
            Text chat (provisional) · voice arrives in phase 2
          </p>
        </div>
        {inCall && (
          <button
            type="button"
            onClick={hangUp}
            className="rounded-full bg-rose-600 px-4 py-2 text-sm font-medium text-white hover:bg-rose-700"
          >
            Hang up
          </button>
        )}
      </header>

      {state.status === 'idle' || state.status === 'ended' ? (
        <StartPanel
          ended={state.status === 'ended'}
          topic={topic}
          onTopicChange={setTopic}
          onStart={startCall}
        />
      ) : (
        <>
          <section
            aria-label="Conversation"
            className="flex-1 space-y-3 overflow-y-auto rounded-2xl bg-slate-50 p-4"
          >
            {state.entries.map((entry) => (
              <Message key={`${entry.kind}-${String(entry.turnId)}`} entry={entry} />
            ))}
            {showTyping && <p className="text-sm text-slate-400">Aria is typing…</p>}
            <div ref={listEndRef} />
          </section>

          {state.error && (
            <div
              role="alert"
              className="mt-3 flex items-center justify-between rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-800"
            >
              <span>{state.error}</span>
              <button
                type="button"
                aria-label="Dismiss"
                onClick={() => {
                  dispatch({ type: 'error.dismissed' })
                }}
              >
                ✕
              </button>
            </div>
          )}

          <form onSubmit={sendMessage} className="mt-3 flex gap-2">
            <input
              value={draft}
              onChange={(e) => {
                setDraft(e.target.value)
              }}
              maxLength={MAX_MESSAGE}
              disabled={state.status !== 'active'}
              placeholder="Write in English…"
              aria-label="Message"
              className="flex-1 rounded-xl border border-slate-300 px-4 py-3 focus:border-slate-500 focus:outline-none"
            />
            <button
              type="submit"
              disabled={state.status !== 'active' || !draft.trim()}
              className="rounded-xl bg-slate-900 px-5 py-3 font-medium text-white disabled:opacity-40"
            >
              Send
            </button>
          </form>
        </>
      )}
    </main>
  )
}

function StartPanel(props: {
  ended: boolean
  topic: string
  onTopicChange: (topic: string) => void
  onStart: (event: SubmitEvent<HTMLFormElement>) => void
}) {
  return (
    <form
      onSubmit={props.onStart}
      className="m-auto flex w-full max-w-md flex-col gap-4 rounded-2xl bg-slate-50 p-8"
    >
      {props.ended && <p className="text-center text-slate-600">Call ended. Start another one?</p>}
      <label className="flex flex-col gap-1 text-sm text-slate-600">
        Topic (optional)
        <input
          value={props.topic}
          onChange={(e) => {
            props.onTopicChange(e.target.value)
          }}
          maxLength={200}
          placeholder="e.g. travel, my job, movies"
          className="rounded-xl border border-slate-300 px-4 py-3 text-base text-slate-900"
        />
      </label>
      <button
        type="submit"
        className="rounded-xl bg-emerald-600 px-5 py-3 font-medium text-white hover:bg-emerald-700"
      >
        Start call
      </button>
    </form>
  )
}

function Message({ entry }: { entry: ChatEntry }) {
  if (entry.kind === 'user') {
    return (
      <div className="flex justify-end">
        <p className="max-w-[80%] rounded-2xl rounded-br-sm bg-slate-900 px-4 py-2 text-white">
          {entry.text}
        </p>
      </div>
    )
  }
  const lastEmotion = entry.sentences.at(-1)?.emotion ?? 'neutral'
  return (
    <div className="flex items-end gap-2">
      <span className="text-2xl" aria-hidden>
        {EMOTION_STYLE[lastEmotion].face}
      </span>
      <p className="max-w-[80%] rounded-2xl rounded-bl-sm bg-white px-4 py-2 text-slate-900 shadow-sm">
        {entry.sentences.map((s) => (
          <span key={s.idx} className="mr-1">
            <span
              className={`mr-1 rounded px-1.5 py-0.5 align-middle text-[10px] font-medium uppercase ${EMOTION_STYLE[s.emotion].chip}`}
            >
              {s.emotion}
            </span>
            {s.text}
          </span>
        ))}
      </p>
    </div>
  )
}
