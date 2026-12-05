import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import federation from "@originjs/vite-plugin-federation";
import tailwindcss from "@tailwindcss/vite";
import path from "node:path";

export default defineConfig({
  plugins: [
    tailwindcss(),
    react(),
    federation({
      name: "care_imaging_fe",
      filename: "remoteEntry.js",
      exposes: { "./manifest": "./src/manifest.tsx" },
      shared: [
        "react",
        "react-dom",
        {
          "use-sync-external-store/shim": {
            import: false,
            requiredVersion: "1.7.0",
          },
        },
        {
          "use-sync-external-store/shim/with-selector": {
            import: false,
            requiredVersion: "1.7.0",
          },
        },
        "react-i18next",
        "@tanstack/react-query",
        "@tanstack/react-router",
      ],
    }),
  ],
  resolve: { alias: { "@": path.resolve(import.meta.dirname, "src") } },
  build: { target: "es2022", minify: false, cssCodeSplit: false },
  preview: { port: 4173, host: "127.0.0.1", strictPort: true },
});
