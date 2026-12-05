import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const output = new URL(process.argv[2] ?? "../dist/", import.meta.url);

// Vite 8's minifier changes quotes before originjs's CSS placeholder pass.
// A successful bundler exit alone does not guarantee a callable remote.
const entry = await readFile(new URL("assets/remoteEntry.js", output), "utf8");
assert(
  !entry.includes("__v__css__"),
  "Federation CSS placeholder was not resolved; keep the validated minify:false configuration",
);
assert.match(
  entry,
  /dynamicLoadingCss\(\[/,
  "Remote must load an explicit emitted CSS array",
);
assert(
  !entry.includes("${__federation_expose_"),
  "Federation module placeholder was not resolved",
);
const manifestPath = entry.match(
  /__federation_import\(["'](\.\/__federation_expose_Manifest-[^"']+)["']\)/,
)?.[1];
assert(manifestPath, "Remote must resolve its actual manifest artifact");
const manifest = await readFile(
  new URL(`assets/${manifestPath.slice(2)}`, output),
  "utf8",
);
for (const subpath of [
  "use-sync-external-store/shim",
  "use-sync-external-store/shim/with-selector",
]) {
  assert(
    manifest.includes(`importShared("${subpath}")`),
    `Base UI must consume the host's official shared ${subpath} provider`,
  );
}
assert(
  !manifest.includes("require_shim("),
  "A bundled CommonJS store shim can load a second React runtime",
);
for (const notice of [
  "LICENSE",
  "NOTICE",
  "CARE-UI-LICENSE",
  "LICENSES/MulanPSL-2.0.txt",
  "LICENSES/shadcn-MIT.txt",
]) {
  const content = await readFile(new URL(notice, output), "utf8");
  assert(content.trim().length > 100, `Missing distribution notice: ${notice}`);
}
process.stdout.write(
  "Federation remote entry: CSS and module references resolved\n",
);
