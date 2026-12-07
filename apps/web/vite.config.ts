import { createReadStream, existsSync } from 'node:fs'
import { extname, join } from 'node:path'

import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import type { Plugin } from 'vite'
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

export default defineConfig({
  plugins: [react(), tailwindcss(), serveVadAssets()],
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
