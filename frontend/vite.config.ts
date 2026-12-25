/// <reference types="vitest/config" />
import path from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Same protections as the production nginx (nginx.conf), loosened only for what the dev server
// needs: inline script/style for hot reload, a websocket back to itself, and the local API (any port, so a second API such as the e2e one on 8100 works).
const devSecurityHeaders = {
  'Content-Security-Policy': [
    "default-src 'self'",
    "script-src 'self' 'unsafe-inline'",
    "style-src 'self' 'unsafe-inline'",
    // The logo is an <img> served by the API, which is another origin in development.
    "img-src 'self' data: blob: http://localhost:* http://127.0.0.1:*",
    "font-src 'self' data:",
    "connect-src 'self' ws://localhost:* ws://127.0.0.1:* http://localhost:* http://127.0.0.1:*",
    "frame-ancestors 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "object-src 'none'",
  ].join('; '),
  'X-Content-Type-Options': 'nosniff',
  'X-Frame-Options': 'DENY',
  'Referrer-Policy': 'strict-origin-when-cross-origin',
  'Permissions-Policy': 'camera=(), microphone=(), geolocation=(), payment=(), usb=()',
}

export default defineConfig({
  server: { headers: devSecurityHeaders },
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': path.resolve(import.meta.dirname, './src'),
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    exclude: ['e2e/**', 'node_modules/**'],
    // `npm run test:coverage`. Measured 2026-12-26 (160 files, 1093 tests): statements 61.26%,
    // branches 58.64%, functions 50.04%, lines 62.85%. The floor sits about one point below, so
    // ordinary churn passes and a real drop fails. Raise it as tests are added; never lower it.
    coverage: {
      provider: 'v8',
      include: ['src/**/*.{ts,tsx}'],
      exclude: ['src/**/*.test.{ts,tsx}', 'src/test/**', 'src/**/*.d.ts'],
      reporter: ['text-summary', 'html'],
      thresholds: { statements: 60, branches: 57, functions: 49, lines: 61 },
    },
  },
})
