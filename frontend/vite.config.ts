import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: Object.fromEntries(
      ['/api', '/widget.js', '/widget', '/health', '/metrics', '/docs', '/openapi.json'].map(
        (path) => [path, { target: process.env.VITE_DEV_API_TARGET || 'http://localhost:8000' }],
      ),
    ),
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    clearMocks: true,
  },
})
