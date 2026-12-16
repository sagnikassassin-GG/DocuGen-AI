import { defineConfig } from 'vite'

export default defineConfig({
  server: {
    host: '127.0.0.1', strictPort: true,
    proxy: Object.fromEntries(['/health', '/api/v1'].map(path => [path, { target: 'http://127.0.0.1:' + (process.env.NEXUS_API_PORT || '8000') }]))
  }
})
