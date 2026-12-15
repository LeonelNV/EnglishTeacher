import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

import '@fontsource-variable/plus-jakarta-sans'

import App from './App.tsx'
import './index.css'

const root = document.getElementById('root')
if (!root) throw new Error('#root element not found')

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
)

// The VAD files of an older version (the service worker keeps them by content hash).
if ('caches' in window) {
  void caches
    .keys()
    .then((names) =>
      Promise.all(
        names
          .filter((name) => name.startsWith('vad-') && name !== __VAD_CACHE__)
          .map((name) => caches.delete(name)),
      ),
    )
}
