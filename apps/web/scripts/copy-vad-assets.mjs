// Copies the browser VAD assets (Silero model, audio worklet, onnxruntime wasm) into
// public/vad/, so they are served by the app itself instead of a CDN.
// Runs automatically before `npm run dev` and `npm run build`.
import { copyFileSync, mkdirSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = join(dirname(fileURLToPath(import.meta.url)), '..')
const target = join(root, 'public', 'vad')
const files = [
  ['node_modules/@ricky0123/vad-web/dist', 'silero_vad_v5.onnx'],
  ['node_modules/@ricky0123/vad-web/dist', 'vad.worklet.bundle.min.js'],
  ['node_modules/onnxruntime-web/dist', 'ort-wasm-simd-threaded.wasm'],
  ['node_modules/onnxruntime-web/dist', 'ort-wasm-simd-threaded.mjs'],
]

mkdirSync(target, { recursive: true })
for (const [dir, name] of files) {
  copyFileSync(join(root, dir, name), join(target, name))
}
console.log(`VAD assets copied to ${target}`)
