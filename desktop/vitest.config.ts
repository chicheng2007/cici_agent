import { defineConfig } from 'vitest/config'

export default defineConfig({
  test: {
    // DOM 测试用 happy-dom（比 jsdom 轻，够用于视图层）
    environment: 'happy-dom',
    include: ['tests/**/*.test.ts'],
    reporters: 'default',
  },
})
