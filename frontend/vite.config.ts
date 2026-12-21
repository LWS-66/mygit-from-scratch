import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// Fixed-offset fixtures in the renderer tests use Beijing time expectations.
// Pin the test process before Vitest starts its workers so the suite is
// deterministic on CI runners (which default to UTC); production formatting
// still uses the viewer's local timezone.
const nodeProcess = (
  globalThis as unknown as { process: { env: Record<string, string | undefined> } }
).process;
nodeProcess.env.TZ = "Asia/Shanghai";

// Base is "/" so that SPA routes such as /commit/<hash> and /tree/<rev> work
// behind the mygit web server, which serves `frontend/dist` and falls back to
// index.html for extension-less paths.
//
// During `npm run dev`, /api is proxied to the local mygit web server
// (http://127.0.0.1:8765 by default). The running app itself only ever uses
// relative "/api" URLs, so no host/port is baked into the bundle.
export default defineConfig({
  base: "/",
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: false,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8765",
        // The backend validates Host and expects its own loopback authority.
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    sourcemap: false,
    target: "es2022",
  },
  test: {
    environment: "jsdom",
    globals: false,
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    css: false,
    restoreMocks: true,
    testTimeout: 15000,
  },
});
