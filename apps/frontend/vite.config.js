import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      // The SSO access gate, now a mounted sub-app of the same backend rather
      // than a separate service on :8000. Proxying it keeps sign-in on the dev
      // server's origin, so the gate's SameSite=lax session cookie is a
      // first-party cookie and the login redirect needs no CORS.
      '/auth': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})


