import { useEffect, useReducer, useRef, useState, type SubmitEvent } from 'react'

import { EMOTION_STYLE } from '../avatar/emotionStyle'
import type { Emotion } from '../avatar/emotions'
import {
  callPhase,
  callReducer,
  initialCallState,
  type CallPhase,
  type ChatEntry,
} from './callReducer'
import { VoiceCall } from './voiceCall'

const MAX_MESSAGE = 1000

const PHASE_LABEL: Record<CallPhase, string> = {
  listening: 'Listening',
  user_speaking: 'You are speaking',
  thinking: 'Thinking…',
  speaking: 'Speaking',
}

const PHASE_STYLE: Record<CallPhase, string> = {
  listening: 'bg-emerald-100 text-emerald-800',
  user_speaking: 'bg-sky-100 text-sky-800',
  thinking: 'bg-amber-100 text-amber-800',
  speaking: 'bg-violet-100 text-violet-800',
}

/** Voice call with the tutor. The avatar placeholder becomes the real avatar in phase 3. */
export function CallPage() {
  const [state, dispatch] = useReducer(callReducer, initialCallState)
  const stateRef = useRef(state)
  const callRef = useRef<VoiceCall | null>(null)
  const listEndRef = useRef<HTMLDivElement | null>(null)
  const [topic, setTopic] = useState('')
  const [draft, setDraft] = useState('')
  const [showTranscript, setShowTranscript] = useState(true)
  const [muted, setMuted] = useState(false)

  useEffect(() => {
    stateRef.current = state
  }, [state])

  useEffect(() => {
    // Loads a local tutor model (Ollama) before the call starts; a no-op for cloud models.
    void fetch('/api/warmup', { method: 'POST' }).catch(() => undefined)
    return () => {
      void callRef.current?.close()
    }
  }, [])

  useEffect(() => {
    listEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [state.entries])

  function startCall(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    dispatch({ type: 'call.connecting' })
    setMuted(false)
    callRef.current = new VoiceCall(dispatch, () => stateRef.current, topic.trim())
  }

  function sendMessage(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    const text = draft.trim()
    if (!text || !callRef.current) return
    callRef.current.sendText(text)
    setDraft('')
  }

  function toggleMute() {
    const next = !muted
    setMuted(next)
    void callRef.current?.setMuted(next)
  }

  const phase = callPhase(state)
  const inCall = state.status === 'active' || state.status === 'connecting'
  const voiceIn = state.audio?.input ?? false

  return (
    <main className="mx-auto flex h-screen max-w-3xl flex-col px-4 py-6">
      <header className="mb-4 flex items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Aria</h1>
          <p className="text-sm text-slate-500">Voice English tutor</p>
        </div>
        {inCall && (
          <div className="flex items-center gap-2">
            {voiceIn && (
              <button
                type="button"
                onClick={toggleMute}
                aria-pressed={muted}
                className="rounded-full border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
              >
                {muted ? 'Unmute' : 'Mute'}
              </button>
            )}
            <button
              type="button"
              onClick={() => callRef.current?.hangUp()}
              className="rounded-full bg-rose-600 px-4 py-2 text-sm font-medium text-white hover:bg-rose-700"
            >
              Hang up
            </button>
          </div>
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
          <section className="flex flex-col items-center gap-3 py-4" aria-live="polite">
            <AvatarPlaceholder emotion={currentEmotion(state.entries, state.tutorAudio)} />
            <span
              className={`rounded-full px-3 py-1 text-sm font-medium ${PHASE_STYLE[phase]}`}
              data-testid="call-phase"
            >
              {muted && phase === 'listening' ? 'Muted' : PHASE_LABEL[phase]}
            </span>
            {state.audio && !state.audio.input && (
              <p className="text-sm text-slate-500">
                Voice input is off on the server: type below.
              </p>
            )}
          </section>

          <div className="mb-2 flex justify-end">
            <button
              type="button"
              onClick={() => {
                setShowTranscript(!showTranscript)
              }}
              className="text-sm text-slate-500 underline-offset-2 hover:underline"
            >
              {showTranscript ? 'Hide transcript' : 'Show transcript'}
            </button>
          </div>

          <section
            aria-label="Transcript"
            className="flex-1 space-y-3 overflow-y-auto rounded-2xl bg-slate-50 p-4"
          >
            {showTranscript &&
              state.entries.map((entry) => (
                <Message key={`${entry.kind}-${String(entry.turnId)}`} entry={entry} />
              ))}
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
              placeholder={voiceIn ? 'Or type in English…' : 'Write in English…'}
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

function currentEmotion(
  entries: ChatEntry[],
  playing: { turnId: number; idx: number } | null,
): Emotion {
  if (!playing) return 'neutral'
  const entry = entries.find((e) => e.kind === 'tutor' && e.turnId === playing.turnId)
  if (entry?.kind !== 'tutor') return 'neutral'
  return entry.sentences.find((s) => s.idx === playing.idx)?.emotion ?? 'neutral'
}

function AvatarPlaceholder({ emotion }: { emotion: Emotion }) {
  return (
    <div
      className="flex h-40 w-40 items-center justify-center rounded-full bg-slate-100 text-7xl shadow-inner"
      aria-label={`Aria looks ${emotion}`}
      role="img"
    >
      {EMOTION_STYLE[emotion].face}
    </div>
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
      <p className="text-center text-xs text-slate-500">
        Use headphones: from speakers, Aria can hear herself and stop talking.
      </p>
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
        {entry.interrupted && <span className="text-slate-400"> …</span>}
      </p>
    </div>
  )
}
