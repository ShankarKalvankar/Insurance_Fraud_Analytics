import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

const api = process.env.VITE_API_TARGET ?? 'http://127.0.0.1:8000'

// The UI calls /api/...; the dev server proxies it to the FastAPI backend, so only port 5173 must be forwarded.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { host: '0.0.0.0', port: 5173, proxy: { '/api': api } },
  test: { environment: 'jsdom', globals: true, setupFiles: ['./src/test-setup.ts'] },
})
