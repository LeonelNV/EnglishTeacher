import { createHash } from 'node:crypto'
import { createReadStream, existsSync, readdirSync, readFileSync } from 'node:fs'
import { extname, join } from 'node:path'

import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import type { Plugin } from 'vite'
import { VitePWA } from 'vite-plugin-pwa'
import { defineConfig } from 'vitest/config'

const apiTarget = process.env.API_URL ?? 'http://localhost:8000'

/**
 * Name of the phone's cache for the VAD files, from their content: a new version of
 * the model or onnxruntime gets a new cache (the app deletes the old one, see main.tsx).
 */
function vadCacheName(): string {
  const dir = join(import.meta.dirname, 'public', 'vad')
  if (!existsSync(dir)) return 'vad-dev'
  const hash = createHash('sha256')
  for (const name of readdirSync(dir).sort()) hash.update(readFileSync(join(dir, name)))
  return `vad-${hash.digest('hex').slice(0, 12)}`
}
const VAD_CACHE = vadCacheName()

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
 * Installable app (PLAN_V2.md, section 4.1). The service worker precaches the app shell:
 * HTML, JS, CSS, fonts, icons and the avatar. Never /api or /ws (live data).
 * The VAD files (/vad, 17 MB; ~6 MB gzipped) are not precached, so installing the app
 * stays light, but kept once the first call fetched them: without that, the phone
 * downloaded them again on every call.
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
    runtimeCaching: [
      {
        urlPattern: ({ url }) => url.pathname.startsWith('/vad/'),
        handler: 'CacheFirst',
        options: { cacheName: VAD_CACHE, cacheableResponse: { statuses: [200] } },
      },
    ],
  },
})

export default defineConfig({
  plugins: [react(), tailwindcss(), serveVadAssets(), pwa],
  define: { __VAD_CACHE__: JSON.stringify(VAD_CACHE) },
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
