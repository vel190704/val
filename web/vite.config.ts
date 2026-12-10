import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// STUDIO_API_URL: where the FastAPI server is (Docker: http://api:8000).
const api = process.env.STUDIO_API_URL ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  build: { chunkSizeWarningLimit: 1500 }, // local app; Remotion + React are one ~630 kB chunk
  server: {
    host: process.env.VITE_HOST ?? "127.0.0.1",
    port: 5173,
    proxy: { "/api": { target: api, changeOrigin: false } },
  },
  preview: { host: process.env.VITE_HOST ?? "127.0.0.1", port: 4173, proxy: { "/api": { target: api } } },
});
