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
