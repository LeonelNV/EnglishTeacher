import { AvatarDebugPage } from './avatar/AvatarDebugPage'
import { CallPage } from './call/CallPage'
import { MetricsPage } from './views/MetricsPage'
import { ProfilePage } from './views/ProfilePage'

const PAGES: Record<string, () => React.JSX.Element> = {
  '/avatar-debug': AvatarDebugPage,
  '/profile': ProfilePage,
  '/metrics': MetricsPage,
}

export default function App() {
  // A few pages only: no router needed (nginx and Vite serve index.html for any path).
  const Page = PAGES[window.location.pathname.replace(/\/$/, '')] ?? CallPage
  return <Page />
}
