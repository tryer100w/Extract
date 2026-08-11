import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import path from 'path'

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, 'src')
    }
  },
  server: {
    host: '0.0.0.0',
    port: 3000,
    // Fail loudly instead of silently binding a different port (default: vite picks 5173, 5174...).
    // Previously caused "flash exit / empty window" on port conflict.
    strictPort: true,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8018',
        changeOrigin: true
      }
    }
  },
  build: {
    outDir: 'dist',
    base: '/'
  }
})
