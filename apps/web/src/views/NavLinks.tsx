export type Page = 'call' | 'profile' | 'metrics'

const LINKS: { page: Page; href: string; label: string }[] = [
  { page: 'call', href: '/', label: 'Call' },
  { page: 'profile', href: '/profile', label: 'Profile' },
  { page: 'metrics', href: '/metrics', label: 'Metrics' },
]

/** Links between the three pages (plain links: each page loads on its own). */
export function NavLinks(props: { current: Page }) {
  return (
    <nav aria-label="Pages" className="mt-1 flex gap-1 text-sm">
      {LINKS.map((link, i) => (
        <span key={link.page} className="flex items-center gap-1">
          {i > 0 && (
            <span aria-hidden className="text-slate-300">
              ·
            </span>
          )}
          {link.page === props.current ? (
            <a href={link.href} aria-current="page" className="font-medium text-indigo-700">
              {link.label}
            </a>
          ) : (
            <a href={link.href} className="text-slate-500 hover:text-slate-900">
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
      <h1 className="text-2xl font-semibold text-slate-900">Aria</h1>
      <p className="text-sm text-slate-500">{props.subtitle}</p>
      <NavLinks current={props.current} />
    </header>
  )
}
