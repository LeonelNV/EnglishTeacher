import { Sparkle } from '../design/icons'

export type Page = 'call' | 'profile' | 'metrics'

const LINKS: { page: Page; href: string; label: string }[] = [
  { page: 'call', href: '/', label: 'Call' },
  { page: 'profile', href: '/profile', label: 'Profile' },
  { page: 'metrics', href: '/metrics', label: 'Metrics' },
]

/** Links between the three pages (plain links: each page loads on its own). */
export function NavLinks(props: { current: Page }) {
  return (
    <nav aria-label="Pages" className="mt-1.5 flex gap-4 text-sm">
      {LINKS.map((link) => (
        <span key={link.page}>
          {link.page === props.current ? (
            <a
              href={link.href}
              aria-current="page"
              className="link font-semibold text-ink underline decoration-accent decoration-[3px] underline-offset-[6px]"
            >
              {link.label}
            </a>
          ) : (
            <a href={link.href} className="link text-muted transition-colors hover:text-ink">
              {link.label}
            </a>
          )}
        </span>
      ))}
    </nav>
  )
}

/** Title and navigation of the profile and metrics pages. */
export function PageHeader(props: { current: Page; subtitle: string }) {
  return (
    <header className="mb-6">
      <h1 className="heading flex items-center gap-2 text-3xl">
        Aria <Sparkle />
      </h1>
      <p className="text-sm text-muted">{props.subtitle}</p>
      <NavLinks current={props.current} />
    </header>
  )
}
