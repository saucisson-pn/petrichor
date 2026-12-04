import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The build is served by the API under /ui/ with no URL gap (RB-03):
// the asset base is /ui/ and the dev server proxies API calls.
export default defineConfig({
  base: "/ui/",
  plugins: [react()],
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
  server: {
    proxy: {
      "/v1": "http://localhost:8000",
    },
  },
});
