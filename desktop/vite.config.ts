import { defineConfig } from 'vite'
import pkg from './package.json' with { type: 'json' }

// Tauri 需要固定端口（tauri.conf.json 的 devUrl 要一致）
export default defineConfig({
  define: {
    __APP_VERSION__: JSON.stringify(pkg.version),
  },
  clearScreen: false,
  server: {
    port: 5183,
    strictPort: true,
  },
  build: {
    // Tauri 用 WebView2 / WKWebView，现代语法不用降级
    target: 'es2022',
    outDir: 'dist',
    emptyOutDir: true,
  },
})
