/** Small inline icons. Decorative: hidden from assistive technology. */

/** The four-point star of Aria's art. */
export function Sparkle({ className = 'h-5 w-5' }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} aria-hidden>
      <path
        d="M12 2c.6 4.6 2.4 6.9 7 8-4.6 1.1-6.4 3.4-7 8-.6-4.6-2.4-6.9-7-8 4.6-1.1 6.4-3.4 7-8z"
        className="fill-thinking stroke-ink"
        strokeWidth={1.5}
        strokeLinejoin="round"
      />
    </svg>
  )
}

export function PhoneIcon({ className = 'h-5 w-5' }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} aria-hidden fill="none" stroke="currentColor">
      <path
        d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2"
        strokeWidth={2}
        strokeLinejoin="round"
      />
    </svg>
  )
}

function Stroke(props: { className: string; children: React.ReactNode }) {
  return (
    <svg
      viewBox="0 0 24 24"
      className={props.className}
      aria-hidden
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {props.children}
    </svg>
  )
}

export function MicIcon({ className = 'h-6 w-6' }: { className?: string }) {
  return (
    <Stroke className={className}>
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
    </Stroke>
  )
}

export function MicOffIcon({ className = 'h-6 w-6' }: { className?: string }) {
  return (
    <Stroke className={className}>
      <path d="M15 10V6a3 3 0 0 0-5.7-1.3M9 9v2a3 3 0 0 0 4.6 2.5M5 11a7 7 0 0 0 11.2 5.6M19 11a7 7 0 0 1-.6 2.8M12 18v3M3 3l18 18" />
    </Stroke>
  )
}

export function KeyboardIcon({ className = 'h-6 w-6' }: { className?: string }) {
  return (
    <Stroke className={className}>
      <rect x="2" y="6" width="20" height="12" rx="2.5" />
      <path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10" />
    </Stroke>
  )
}

/** The handset turned down: hang up. */
export function HangUpIcon({ className = 'h-6 w-6' }: { className?: string }) {
  return (
    <Stroke className={className}>
      <path d="M3 15.5v-2.2C3 11 7 9 12 9s9 2 9 4.3v2.2a1.5 1.5 0 0 1-1.8 1.5l-3-.6a1.5 1.5 0 0 1-1.2-1.5V13a10 10 0 0 0-6 0v1.9a1.5 1.5 0 0 1-1.2 1.5l-3 .6A1.5 1.5 0 0 1 3 15.5" />
    </Stroke>
  )
}

export function UserIcon({ className = 'h-6 w-6' }: { className?: string }) {
  return (
    <Stroke className={className}>
      <circle cx="12" cy="8" r="4" />
      <path d="M4 21a8 8 0 0 1 16 0" />
    </Stroke>
  )
}

export function ChartIcon({ className = 'h-6 w-6' }: { className?: string }) {
  return (
    <Stroke className={className}>
      <path d="M4 20V10M10 20V4M16 20v-7M22 20H2" />
    </Stroke>
  )
}

export function ChevronIcon({ className = 'h-5 w-5' }: { className?: string }) {
  return (
    <Stroke className={className}>
      <path d="m6 9 6 6 6-6" />
    </Stroke>
  )
}

export function HintIcon({ className = 'h-6 w-6' }: { className?: string }) {
  return (
    <Stroke className={className}>
      <path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3" />
    </Stroke>
  )
}

export function CheckIcon({ className = 'h-4 w-4' }: { className?: string }) {
  return (
    <Stroke className={className}>
      <path d="M5 12.5l4.5 4.5L19 7.5" />
    </Stroke>
  )
}
