/// <reference types="vitest/config" />
import { defineConfig } from 'vite';
import type { ProxyOptions } from 'vite';
import type { ServerResponse } from 'node:http';
import react from '@vitejs/plugin-react';

/**
 * The dev server proxies API calls to the local FastAPI backend so the
 * browser only ever talks to same-origin relative URLs (`/api/...`,
 * `/health`). Override with PROOFPATH_API_ORIGIN when the API runs elsewhere.
 */
const apiOrigin = process.env.PROOFPATH_API_ORIGIN ?? 'http://127.0.0.1:8000';

/**
 * When the backend is down, answer with RFC-7807 problem+json instead of the
 * default opaque 500 HTML page, so the dashboard can show actionable text.
 */
const problemOnProxyError: NonNullable<ProxyOptions['configure']> = (proxy) => {
  proxy.on('error', (_error, _request, response) => {
    const res = response as ServerResponse;
    if (res.headersSent) {
      return;
    }
    res.writeHead(502, { 'Content-Type': 'application/problem+json' });
    res.end(
      JSON.stringify({
        type: 'about:blank',
        title: 'Bad Gateway',
        status: 502,
        detail: `The ProofPath API is unreachable at ${apiOrigin}. Start it with \`make up\` (PostgreSQL + Redis), \`make migrate\`, then \`uvicorn proofpath.main:app --port 8000\`.`,
        instance: '/proxy',
      }),
    );
  });
};

export default defineConfig({
  plugins: [react()],
  server: {
    // Bind all interfaces so the app is reachable inside sandboxed previews.
    host: true,
    port: 5173,
    // Vite blocks unknown Host headers; allow the Arena/e2b preview domain
    // (leading dot = domain + all subdomains). Add your own proxy host here,
    // or set to true, if you serve this behind a different domain.
    allowedHosts: ['.e2b.app'],
    proxy: {
      '/api': {
        target: apiOrigin,
        changeOrigin: true,
        configure: problemOnProxyError,
      },
      '/health': {
        target: apiOrigin,
        changeOrigin: true,
        configure: problemOnProxyError,
      },
    },
  },
  preview: {
    host: true,
    port: 5173,
    allowedHosts: ['.e2b.app'],
  },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.{ts,tsx}'],
    setupFiles: ['src/test/setup.ts'],
  },
});
