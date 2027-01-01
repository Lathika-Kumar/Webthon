import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { copyFileSync, mkdirSync } from 'node:fs'
import { resolve } from 'node:path'

function copyMaplibreWorker() {
  return {
    name: 'copy-maplibre-worker',
    closeBundle() {
      const src = resolve('node_modules/maplibre-gl/dist/maplibre-gl-worker.mjs')
      const outDir = resolve('dist/assets')
      mkdirSync(outDir, { recursive: true })
      copyFileSync(src, resolve(outDir, 'maplibre-gl-worker.mjs'))
    },
  }
}

export default defineConfig({
  plugins: [react(), copyMaplibreWorker()],
  optimizeDeps: { exclude: ['maplibre-gl'] },
  server: { proxy: { '/api': 'http://localhost:8000' } },
})
