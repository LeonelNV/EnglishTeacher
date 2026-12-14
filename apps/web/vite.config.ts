import { createReadStream, existsSync } from 'node:fs'
import { extname, join } from 'node:path'

import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import type { Plugin } from 'vite'
import { VitePWA } from 'vite-plugin-pwa'
import { defineConfig } from 'vitest/config'

const apiTarget = process.env.API_URL ?? 'http://localhost:8000'

const VAD_MIME: Record<string, string> = {
  '.mjs': 'text/javascript',
  '.js': 'text/javascript',
  '.wasm': 'application/wasm',
  '.onnx': 'application/octet-stream',
}

/**
 * Dev only: onnxruntime-web `import()`s its .mjs loader from /vad/, and the Vite dev
 * server refuses imports of files in public/. Serve those files as-is instead (the
 * production build is plain static files, so it needs nothing).
 */
function serveVadAssets(): Plugin {
  return {
    name: 'serve-vad-assets',
    apply: 'serve',
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const path = req.url?.split('?')[0] ?? ''
        const file = join(server.config.publicDir, path)
        if (!path.startsWith('/vad/') || !existsSync(file)) {
          next()
          return
        }
        res.setHeader('Content-Type', VAD_MIME[extname(file)] ?? 'application/octet-stream')
        createReadStream(file).pipe(res)
      })
    },
  }
}

/**
 * Installable app (PLAN_V2.md, section 4.1). The service worker precaches only the app
 * shell: HTML, JS, CSS, fonts, icons and the avatar. Never /api or /ws (live data), nor
 * /vad (17 MB of speech model, fetched when a call starts and cached by nginx headers).
 * It never reloads the page by itself: a new version takes over on the next visit, so
 * an update can't cut a call.
 */
const pwa = VitePWA({
  registerType: 'autoUpdate',
  injectRegister: 'script',
  manifest: {
    name: 'Aria · Voice English tutor',
    short_name: 'Aria',
    description: 'Talk with Aria, a voice English tutor.',
    lang: 'en',
    start_url: '/',
    scope: '/',
    display: 'standalone',
    orientation: 'portrait',
    // Lavanda palette (src/design/theme.css): --color-canvas.
    background_color: '#f8f4fc',
    theme_color: '#f8f4fc',
    icons: [
      { src: '/icons/icon-192.png', sizes: '192x192', type: 'image/png' },
      { src: '/icons/icon-512.png', sizes: '512x512', type: 'image/png' },
      {
        src: '/icons/icon-maskable-512.png',
        sizes: '512x512',
        type: 'image/png',
        purpose: 'maskable',
      },
    ],
  },
  workbox: {
    // The manifest icons are added by the plugin.
    globPatterns: ['**/*.{html,js,css,svg,woff2}', 'avatar/*.png'],
    globIgnores: ['vad/**'],
    navigateFallback: '/index.html',
    navigateFallbackDenylist: [/^\/api\//, /^\/ws\//, /^\/vad\//],
    cleanupOutdatedCaches: true,
  },
})

export default defineConfig({
  plugins: [react(), tailwindcss(), serveVadAssets(), pwa],
  server: {
    // Same-origin in dev too: the browser talks to Vite, Vite forwards to FastAPI.
    proxy: {
      '/api': apiTarget,
      '/ws': { target: apiTarget, ws: true },
    },
  },
  test: {
    environment: 'jsdom',
  },
})
