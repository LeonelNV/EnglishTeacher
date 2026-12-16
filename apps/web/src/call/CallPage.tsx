import { useCallback, useEffect, useReducer, useRef, useState, type SubmitEvent } from 'react'
import { flushSync } from 'react-dom'

import { AnswerFeedbackCard } from '../analysis/AnswerFeedbackCard'
import { SummarizingPanel, SummaryPanel } from '../analysis/SummaryPanel'
import { Avatar } from '../avatar/Avatar'
import { avatarPose } from '../avatar/avatarPose'
import { EMOTION_CHIP } from '../avatar/emotionStyle'
import { avatarImageUrl, talkPose } from '../avatar/poses'
import {
  ChevronIcon,
  HangUpIcon,
  KeyboardIcon,
  MicIcon,
  MicOffIcon,
  PhoneIcon,
  Sparkle,
} from '../design/icons'
import { useMediaQuery, WIDE_QUERY } from '../design/useMediaQuery'
import { NavLinks, TabBar } from '../views/NavLinks'
import { BottomSheet } from './BottomSheet'
import {
  callPhase,
  callReducer,
  feedbackByTurn,
  initialCallState,
  type AnswerFeedback,
  type CallPhase,
  type CallState,
  type ChatEntry,
} from './callReducer'
import { SHEET_PEEK_PX, unseenCorrections } from './sheet'
import { VoiceCall } from './voiceCall'

const MAX_MESSAGE = 1000
const NOD_MS = 600
const SHOW_CORRECTIONS_KEY = 'aria.showCorrections'

const PHASE_LABEL: Record<CallPhase, string> = {
  listening: 'Listening',
  user_speaking: 'You are speaking',
  thinking: 'Thinking…',
  speaking: 'Speaking',
}

/**
 * Voice call with the tutor: avatar, status, transcript and a text fallback.
 *
 * On a computer the transcript sits under Aria and the controls in the header. On a
 * phone (PLAN_V2.md, section 4.2) Aria fills the screen, the controls are at the
 * bottom in thumb reach and the transcript is a bottom sheet over her.
 */
export function CallPage() {
  const [state, dispatch] = useReducer(callReducer, initialCallState)
  const stateRef = useRef(state)
  const callRef = useRef<VoiceCall | null>(null)
  const listEndRef = useRef<HTMLDivElement | null>(null)
  const inputRef = useRef<HTMLInputElement | null>(null)
  const [topic, setTopic] = useState('')
  const [draft, setDraft] = useState('')
  const [showTranscript, setShowTranscript] = useState(true)
  const [showCorrections, setShowCorrections] = useState(
    () => localStorage.getItem(SHOW_CORRECTIONS_KEY) !== 'false',
  )
  const [muted, setMuted] = useState(false)
  const [typing, setTyping] = useState(false)
  const [sheetOpen, setSheetOpen] = useState(false)
  // Corrections already seen when the sheet last opened or closed.
  const [seenCorrections, setSeenCorrections] = useState(0)
  const wide = useMediaQuery(WIDE_QUERY)
  const nodding = useNod(state.userPauses)
  const audioLevel = useCallback(() => callRef.current?.audioLevel() ?? 0, [])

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
    // Scroll the transcript's own box: scrollIntoView would also move the page and the
    // closed sheet's container.
    const box = listEndRef.current?.parentElement
    box?.scrollTo({ top: box.scrollHeight, behavior: 'smooth' })
  }, [state.entries, state.feedback, sheetOpen, wide])

  function startCall(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    dispatch({ type: 'call.connecting' })
    setMuted(false)
    setTyping(false)
    setSheetOpen(false)
    setSeenCorrections(0)
    callRef.current = new VoiceCall(dispatch, () => stateRef.current, topic.trim())
  }

  function sendMessage(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    const text = draft.trim()
    if (!text || !callRef.current) return
    callRef.current.sendText(text)
    setDraft('')
  }

  function toggleCorrections() {
    const next = !showCorrections
    setShowCorrections(next)
    localStorage.setItem(SHOW_CORRECTIONS_KEY, String(next))
  }

  function toggleMute() {
    const next = !muted
    setMuted(next)
    void callRef.current?.setMuted(next)
  }

  function toggleTyping() {
    if (typing) {
      setTyping(false)
      return
    }
    // Focus inside the tap, or iOS does not bring up the keyboard.
    flushSync(() => {
      setTyping(true)
    })
    inputRef.current?.focus()
  }

  function continueCall() {
    callRef.current?.continueCall()
  }

  function hangUp() {
    callRef.current?.hangUp()
  }

  const corrections = countCorrections(state)
  function changeSheet(open: boolean) {
    setSheetOpen(open)
    setSeenCorrections(corrections)
  }

  const inCall = ['active', 'connecting', 'reconnecting', 'paused'].includes(state.status)
  const voiceIn = state.audio?.input ?? false
  const active = state.status === 'active'
  const feedback = feedbackByTurn(state)

  const transcript = (
    <>
      {state.entries.map((entry) => (
        <Message
          key={`${entry.kind}-${String(entry.turnId)}`}
          entry={entry}
          feedback={
            showCorrections && entry.kind === 'user' ? feedback.get(entry.turnId) : undefined
          }
        />
      ))}
      <div ref={listEndRef} />
    </>
  )

  const correctionsToggle = (
    <button
      type="button"
      onClick={toggleCorrections}
      aria-pressed={showCorrections}
      className="link inline-flex min-h-11 items-center px-2 text-sm text-muted underline-offset-4 hover:text-ink hover:underline"
    >
      {showCorrections ? 'Hide corrections' : 'Show corrections'}
    </button>
  )

  const errorAlert = state.error && state.status !== 'paused' && (
    <div
      role="alert"
      className="appear mt-3 flex items-center justify-between gap-2 rounded-2xl border border-note-line bg-note py-1 pr-1 pl-4 text-sm text-wrong"
    >
      <span>{state.error}</span>
      <button
        type="button"
        aria-label="Dismiss"
        className="grid h-11 w-11 shrink-0 place-items-center rounded-full"
        onClick={() => {
          dispatch({ type: 'error.dismissed' })
        }}
      >
        ✕
      </button>
    </div>
  )

  const messageForm = (
    <form onSubmit={sendMessage} className="mt-3 flex gap-2">
      <input
        ref={inputRef}
        value={draft}
        onChange={(e) => {
          setDraft(e.target.value)
        }}
        maxLength={MAX_MESSAGE}
        disabled={!active}
        placeholder={voiceIn ? 'Or type in English…' : 'Write in English…'}
        aria-label="Message"
        // 16px: iOS zooms into smaller fields when they get focus.
        className="field flex-1 text-base"
      />
      <button type="submit" disabled={!active || !draft.trim()} className="btn btn-primary px-5">
        Send
      </button>
    </form>
  )

  const stage =
    state.status === 'paused' ? (
      <PausedPanel
        network={state.pauseReason === 'network'}
        error={state.error}
        onContinue={continueCall}
      />
    ) : (
      <Stage
        state={state}
        nodding={nodding}
        muted={muted}
        level={audioLevel}
        avatarClass={wide ? 'w-44 sm:w-60' : 'w-52'}
      />
    )

  return (
    <main
      // Bottom room: the tab bar between calls on a phone; the call buttons sit low.
      className={`mx-auto flex h-safe-screen max-w-3xl flex-col px-4 pt-5 sm:px-6 ${
        wide ? 'pb-5' : inCall ? 'pb-3' : 'pb-24'
      }`}
    >
      <header className="mb-4 flex items-start justify-between gap-3">
        <div>
          <h1 className="heading flex items-center gap-2 text-3xl">
            Aria <Sparkle />
          </h1>
          <p className="text-sm text-muted">Voice English tutor</p>
          {/* Leaving the page ends the call: links only between calls. */}
          {!inCall && <NavLinks current="call" />}
        </div>
        {inCall && wide && (
          <div className="flex items-center gap-2">
            {voiceIn && active && (
              <button
                type="button"
                onClick={toggleMute}
                aria-pressed={muted}
                className="btn btn-quiet px-4 text-sm"
              >
                {muted ? 'Unmute' : 'Mute'}
              </button>
            )}
            <button type="button" onClick={hangUp} className="btn btn-danger px-4 text-sm">
              Hang up
            </button>
          </div>
        )}
      </header>

      {state.status === 'summarizing' ? (
        <SummarizingPanel />
      ) : state.status === 'ended' && state.summary ? (
        <SummaryPanel
          summary={state.summary}
          onNewCall={() => {
            dispatch({ type: 'summary.dismissed' })
          }}
        />
      ) : state.status === 'idle' || state.status === 'ended' ? (
        <StartPanel
          ended={state.status === 'ended'}
          notice={state.status === 'ended' ? state.error : null}
          topic={topic}
          onTopicChange={setTopic}
          onStart={startCall}
        />
      ) : wide ? (
        <>
          {stage}
          <div className="mb-2 flex justify-end gap-2">
            {correctionsToggle}
            <button
              type="button"
              onClick={() => {
                setShowTranscript(!showTranscript)
              }}
              className="link inline-flex min-h-11 items-center px-2 text-sm text-muted underline-offset-4 hover:text-ink hover:underline"
            >
              {showTranscript ? 'Hide transcript' : 'Show transcript'}
            </button>
          </div>
          <section
            aria-label="Transcript"
            className="card flex-1 space-y-3 overflow-y-auto p-4 sm:p-5"
          >
            {showTranscript ? transcript : <div ref={listEndRef} />}
          </section>
          {errorAlert}
          {messageForm}
        </>
      ) : (
        <>
          {/* Clips the closed sheet: below the container it would cover the call buttons. */}
          <div className="relative min-h-0 flex-1 overflow-hidden">
            <div
              className="flex h-full flex-col items-center justify-center"
              style={{ paddingBottom: SHEET_PEEK_PX + 8 }}
            >
              {stage}
            </div>
            <BottomSheet
              label="Transcript"
              open={sheetOpen}
              onOpenChange={changeSheet}
              peek={
                <SheetPeek
                  lastLine={lastLine(state.entries)}
                  newCorrections={
                    showCorrections ? unseenCorrections(corrections, seenCorrections, sheetOpen) : 0
                  }
                />
              }
              heading={
                <>
                  <span className="heading flex-1 text-base">Transcript</span>
                  <ChevronIcon className="h-5 w-5 text-muted" />
                </>
              }
              actions={<div className="pt-3 pr-3">{correctionsToggle}</div>}
            >
              {transcript}
            </BottomSheet>
          </div>
          {errorAlert}
          {(typing || !voiceIn) && messageForm}
          <CallControls
            voiceIn={voiceIn}
            active={active}
            muted={muted}
            typing={typing}
            onMute={toggleMute}
            onType={toggleTyping}
            onHangUp={hangUp}
          />
        </>
      )}
      {!inCall && <TabBar current="call" />}
    </main>
  )
}

/** Corrections shown so far (answers with nothing to correct don't count). */
function countCorrections(state: CallState): number {
  return state.feedback.reduce((n, f) => n + (f.ok ? f.errors.length : 0), 0)
}

/** The last thing said, for the closed sheet. */
function lastLine(entries: ChatEntry[]): string {
  const last = entries.at(-1)
  if (!last) return ''
  return last.kind === 'user' ? last.text : last.sentences.map((s) => s.text).join(' ')
}

function SheetPeek(props: { lastLine: string; newCorrections: number }) {
  return (
    <>
      <span className="min-w-0 flex-1">
        <span className="block text-xs font-semibold tracking-wide text-muted uppercase">
          Transcript
        </span>
        <span className="block truncate text-sm">
          {props.lastLine || 'The conversation shows up here.'}
        </span>
      </span>
      {props.newCorrections > 0 && (
        <span
          className="shrink-0 rounded-full border border-note-line bg-note px-2.5 py-1 text-xs font-semibold text-wrong"
          data-testid="new-corrections"
        >
          {props.newCorrections === 1
            ? '1 new correction'
            : `${String(props.newCorrections)} new corrections`}
        </span>
      )}
      <ChevronIcon className="h-5 w-5 shrink-0 rotate-180 text-muted" />
    </>
  )
}

/** Aria and the call status. */
function Stage(props: {
  state: CallState
  nodding: boolean
  muted: boolean
  level: () => number
  avatarClass: string
}) {
  const { state } = props
  const phase = callPhase(state)
  const reconnecting = state.status === 'reconnecting'
  return (
    <section className="flex flex-col items-center gap-4 py-3" aria-live="polite">
      <div className="stage" data-state={reconnecting ? 'thinking' : phase}>
        <Avatar
          pose={avatarPose(state, props.nodding)}
          framed
          level={props.level}
          className={props.avatarClass}
        />
      </div>
      <span
        className="chip"
        data-state={reconnecting ? 'thinking' : phase}
        data-testid="call-phase"
      >
        <span className="chip-dot" />
        {reconnecting
          ? 'Reconnecting…'
          : props.muted && phase === 'listening'
            ? 'Muted'
            : PHASE_LABEL[phase]}
      </span>
      {state.audio && !state.audio.input && (
        <p className="text-sm text-muted">Voice input is off on the server: type below.</p>
      )}
    </section>
  )
}

/** The phone's call buttons, at the bottom. */
function CallControls(props: {
  voiceIn: boolean
  active: boolean
  muted: boolean
  typing: boolean
  onMute: () => void
  onType: () => void
  onHangUp: () => void
}) {
  return (
    <div className="mt-3 flex items-start justify-center gap-8" role="group" aria-label="Call">
      {props.voiceIn && (
        <RoundButton
          label={props.muted ? 'Unmute' : 'Mute'}
          pressed={props.muted}
          disabled={!props.active}
          onClick={props.onMute}
        >
          {props.muted ? <MicOffIcon /> : <MicIcon />}
        </RoundButton>
      )}
      {props.voiceIn && (
        <RoundButton
          label="Type"
          pressed={props.typing}
          disabled={!props.active}
          onClick={props.onType}
        >
          <KeyboardIcon />
        </RoundButton>
      )}
      <RoundButton label="Hang up" danger onClick={props.onHangUp}>
        <HangUpIcon />
      </RoundButton>
    </div>
  )
}

function RoundButton(props: {
  label: string
  pressed?: boolean
  danger?: boolean
  disabled?: boolean
  onClick: () => void
  children: React.ReactNode
}) {
  const look = props.danger
    ? 'bg-danger text-on-danger'
    : props.pressed
      ? 'bg-primary text-on-primary'
      : 'border border-line bg-surface text-ink'
  return (
    <button
      type="button"
      onClick={props.onClick}
      aria-pressed={props.pressed}
      disabled={props.disabled}
      className="group flex flex-col items-center gap-1 text-xs font-semibold text-muted disabled:opacity-45"
    >
      <span
        className={`grid h-14 w-14 place-items-center rounded-full shadow-card transition-transform group-active:scale-95 ${look}`}
      >
        {props.children}
      </span>
      {props.label}
    </button>
  )
}

/** True for NOD_MS after each new pause inside the learner's turn. */
function useNod(pauses: number): boolean {
  // The pause count whose nod is over: a newer count means "nod now".
  const [settled, setSettled] = useState(pauses)
  useEffect(() => {
    if (pauses === settled) return
    const timer = setTimeout(() => {
      setSettled(pauses)
    }, NOD_MS)
    return () => {
      clearTimeout(timer)
    }
  }, [pauses, settled])
  return pauses !== settled
}

/** A cut-off call: the conversation stays on screen and can be continued. */
function PausedPanel(props: { network: boolean; error: string | null; onContinue: () => void }) {
  return (
    <section
      aria-label="Call paused"
      className="appear flex w-full flex-col items-center gap-3 py-3 text-center"
    >
      <div className="stage" data-state="listening">
        <Avatar pose="idle" framed className="w-36 sm:w-44" />
      </div>
      <div>
        <h2 className="heading text-xl">Call paused</h2>
        <p className="text-sm text-muted">
          {props.network
            ? 'The connection was lost. Check your network and continue where you left off.'
            : 'Aria is waiting. Continue where you left off.'}
        </p>
        {props.error && <p className="mt-1 text-sm text-wrong">{props.error}</p>}
      </div>
      <button
        type="button"
        onClick={props.onContinue}
        className="btn btn-accent w-full max-w-xs py-3.5 text-lg md:w-auto md:px-6"
      >
        <PhoneIcon /> Continue call
      </button>
    </section>
  )
}

function StartPanel(props: {
  ended: boolean
  notice: string | null
  topic: string
  onTopicChange: (topic: string) => void
  onStart: (event: SubmitEvent<HTMLFormElement>) => void
}) {
  return (
    <form
      onSubmit={props.onStart}
      className="card appear m-auto flex w-full max-w-md flex-col gap-5 p-6 sm:p-8"
    >
      <div className="stage mx-auto" data-state="listening">
        <Avatar pose="idle" framed className="w-36 sm:w-40" />
      </div>
      <div className="text-center">
        <h2 className="heading text-2xl">
          {props.ended ? 'Call ended. Another one?' : 'Ready when you are'}
        </h2>
        <p className="text-muted">Talk with Aria about anything, in English.</p>
        {props.notice && <p className="mt-2 text-sm text-wrong">{props.notice}</p>}
      </div>
      <label className="flex flex-col gap-1.5 text-sm font-medium text-muted">
        Topic (optional)
        <input
          value={props.topic}
          onChange={(e) => {
            props.onTopicChange(e.target.value)
          }}
          maxLength={200}
          placeholder="e.g. travel, my job, movies"
          className="field text-base"
        />
      </label>
      <button type="submit" className="btn btn-accent py-3.5 text-lg">
        <PhoneIcon /> Start call
      </button>
      <p className="text-center text-xs text-muted">
        On a computer, use headphones: from its speakers, Aria can hear herself and stop talking.
        Phones cancel the echo.
      </p>
    </form>
  )
}

function Message({ entry, feedback }: { entry: ChatEntry; feedback?: AnswerFeedback }) {
  if (entry.kind === 'user') {
    return (
      <div className="appear space-y-1.5">
        <div className="flex justify-end">
          <p className="bubble-user max-w-[85%] px-4 py-2.5 sm:max-w-[80%]">{entry.text}</p>
        </div>
        {feedback && <AnswerFeedbackCard feedback={feedback} />}
      </div>
    )
  }
  const lastEmotion = entry.sentences.at(-1)?.emotion ?? 'neutral'
  return (
    <div className="appear flex items-end gap-2">
      <span className="h-9 w-9 shrink-0 overflow-hidden rounded-full bg-primary-soft" aria-hidden>
        <img
          src={avatarImageUrl(talkPose(lastEmotion))}
          alt=""
          className="h-full w-full scale-[1.7] object-cover object-[50%_18%]"
        />
      </span>
      <p className="bubble-aria max-w-[85%] px-4 py-2.5 sm:max-w-[80%]">
        {entry.sentences.map((s) => (
          <span key={s.idx} className="mr-1">
            <span
              className={`mr-1 rounded px-1.5 py-0.5 align-middle text-[10px] font-medium uppercase ${EMOTION_CHIP[s.emotion]}`}
            >
              {s.emotion}
            </span>
            {s.text}
          </span>
        ))}
        {entry.interrupted && <span className="text-muted"> …</span>}
      </p>
    </div>
  )
}
