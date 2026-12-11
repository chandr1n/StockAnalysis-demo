import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 开发: vite(5173) 代理 /api 与 /healthz 到 FastAPI(8000)，无跨域问题
// 构建: 产物输出 dist/，由 FastAPI 直接托管（单服务上线）
export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:8000',
      '/healthz': 'http://127.0.0.1:8000',
    },
  },
  build: {
    outDir: 'dist',
  },
})
