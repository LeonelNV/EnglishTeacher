import { AvatarDebugPage } from './avatar/AvatarDebugPage'
import { CallPage } from './call/CallPage'

export default function App() {
  // Two pages only: no router needed (nginx and Vite serve index.html for any path).
  if (window.location.pathname.replace(/\/$/, '') === '/avatar-debug') return <AvatarDebugPage />
  return <CallPage />
}
