import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev: proxy to the local gateway (docker compose up) so /api etc. work.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": "http://localhost:8080",
      "/stats": "http://localhost:8080",
      "/live": "http://localhost:8080",
    },
  },
});
