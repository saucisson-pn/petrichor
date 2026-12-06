import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const API_DEV_TARGET = "http://127.0.0.1:8080";

// The build is served by the API under /ui/ with no URL gap (RB-03).
export default defineConfig({
  root: "web",
  base: "/ui/",
  plugins: [react(), tailwindcss()],
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
  server: {
    proxy: {
      "/v1": API_DEV_TARGET,
    },
  },
});
