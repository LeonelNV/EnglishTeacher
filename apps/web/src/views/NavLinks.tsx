import { ChartIcon, PhoneIcon, Sparkle, UserIcon } from '../design/icons'

export type Page = 'call' | 'profile' | 'metrics'

const LINKS: { page: Page; href: string; label: string; Icon: typeof PhoneIcon }[] = [
  { page: 'call', href: '/', label: 'Call', Icon: PhoneIcon },
  { page: 'profile', href: '/profile', label: 'Profile', Icon: UserIcon },
  { page: 'metrics', href: '/metrics', label: 'Metrics', Icon: ChartIcon },
]

/**
 * Links between the three pages (plain links: each page loads on its own). On a
 * computer they sit under the title; on a phone the tab bar replaces them.
 */
export function NavLinks(props: { current: Page }) {
  return (
    <nav aria-label="Pages" className="mt-1.5 hidden gap-1 text-sm md:-ml-3 md:flex">
      {LINKS.map((link) => (
        <a
          key={link.page}
          href={link.href}
          aria-current={link.page === props.current ? 'page' : undefined}
          className={
            link.page === props.current
              ? 'link inline-flex min-h-11 items-center px-3 font-semibold text-ink underline decoration-accent decoration-[3px] underline-offset-[6px]'
              : 'link inline-flex min-h-11 items-center px-3 text-muted transition-colors hover:text-ink'
          }
        >
          {link.label}
        </a>
      ))}
    </nav>
  )
}

/** The phone's navigation: tabs at the bottom, in thumb reach. Hidden during a call. */
export function TabBar(props: { current: Page }) {
  return (
    <nav
      aria-label="Pages"
      className="fixed inset-x-0 bottom-0 z-20 flex border-t border-line bg-surface/95 pb-[env(safe-area-inset-bottom)] backdrop-blur md:hidden"
    >
      {LINKS.map(({ page, href, label, Icon }) => {
        const current = page === props.current
        return (
          <a
            key={page}
            href={href}
            aria-current={current ? 'page' : undefined}
            className={`link flex min-h-14 flex-1 flex-col items-center justify-center gap-0.5 text-xs font-semibold ${
              current ? 'text-primary' : 'text-muted'
            }`}
          >
            <Icon className="h-6 w-6" />
            {label}
          </a>
        )
      })}
    </nav>
  )
}

/** Room at the bottom of a page for the phone's tab bar. */
export const TAB_BAR_ROOM = 'pb-24 md:pb-5'

/** Title and navigation of the profile and metrics pages. */
export function PageHeader(props: { current: Page; subtitle: string }) {
  return (
    <header className="mb-6">
      <h1 className="heading flex items-center gap-2 text-3xl">
        Aria <Sparkle />
      </h1>
      <p className="text-sm text-muted">{props.subtitle}</p>
      <NavLinks current={props.current} />
      <TabBar current={props.current} />
    </header>
  )
}
