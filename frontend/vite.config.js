import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const apiTarget = process.env.VITE_API_TARGET || 'http://localhost:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 3000,
    proxy: {
      '/api': {
        target: apiTarget,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
        ws: true,
        configure: (proxy) => {
          proxy.on('error', () => {
            // Swallow transient proxy errors (e.g. backend restart or client disconnect)
          })
          proxy.on('proxyReqWs', (_proxyReq, _req, socket) => {
            socket.on('error', () => {
              // Prevent ECONNABORTED on aborted WS upgrades from crashing Vite
            })
          })
          proxy.on('open', (proxySocket) => {
            proxySocket.on('error', () => {
              // Prevent unhandled socket errors when browser tab closes/reloads
            })
          })
        },
      },
    },
  },
})
