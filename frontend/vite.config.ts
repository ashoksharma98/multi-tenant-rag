import path from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': path.resolve(import.meta.dirname, './src'),
    },
  },
  build: {
    // Small fonts would be inlined as data: URLs, which the Content-Security-Policy blocks.
    assetsInlineLimit: (file) => (file.endsWith('.woff2') ? false : undefined),
  },
  server: {
    port: 5173,
    proxy: {
      // Dev convenience: the FE calls relative /api/... paths, Vite proxies
      // them to the local FastAPI server. In production both are expected
      // to sit behind the same reverse proxy, so this mirrors that setup --
      // the FE code never needs to know the backend's real host/port.
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
})
