import { defineConfig, esmExternalRequirePlugin } from "vite";
import { build } from "rolldown";
import react from "@vitejs/plugin-react";
import federation from "@originjs/vite-plugin-federation";
import tailwindcss from "@tailwindcss/vite";
import { cpSync } from "node:fs";
import path from "node:path";

export default defineConfig({
  plugins: [
    tailwindcss(),
    react(),
    {
      name: "care-imaging-assets",
      writeBundle({ dir }) {
        if (!dir) return;
        for (const name of ["LICENSE", "NOTICE", "CARE-UI-LICENSE"]) {
          cpSync(name, path.join(dir, name));
        }
        cpSync("src/locale", path.join(dir, "locale"), { recursive: true });
      },
    },
    {
      // CARE shares React via federation, not the two CommonJS shims
      // imported by Base UI. Convert just those imports to one ESM module.
      name: "care-react-store",
      enforce: "pre",
      resolveId(id) {
        if (/^use-sync-external-store\/shim(?:\/with-selector)?$/.test(id))
          return "\0care-react-store";
      },
      async load(id) {
        if (id !== "\0care-react-store") return;
        const result = await build({
          input: path.resolve(
            import.meta.dirname,
            "scripts/external-store.mjs",
          ),
          platform: "browser",
          write: false,
          plugins: [esmExternalRequirePlugin({ external: ["react"] })],
          transform: { define: { "process.env.NODE_ENV": '"production"' } },
        });
        return result.output[0].code;
      },
    },
    federation({
      name: "care_imaging_fe",
      filename: "remoteEntry.js",
      exposes: { "./manifest": "./src/manifest.tsx" },
      shared: ["react", "react-dom", "react-i18next", "@tanstack/react-query"],
    }),
  ],
  resolve: { alias: { "@": path.resolve(import.meta.dirname, "src") } },
  build: {
    target: "es2022",
    minify: false,
    cssCodeSplit: false,
    // The host chooses the remote mount. Keep deferred imports relative
    // to the manifest instead of preloading from the host's /assets/.
    modulePreload: false,
  },
  preview: { port: 4173, host: "127.0.0.1", strictPort: true },
});
