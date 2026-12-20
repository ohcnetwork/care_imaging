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
const sheet = entry.match(/dynamicLoadingCss\(\[["']([^"']+\.css)["']/)?.[1];
assert(sheet, "Missing emitted imaging stylesheet");
const css = await readFile(new URL("assets/" + sheet, output), "utf8");
// A late .hidden in CARE's utilities layer hides the desktop patient name
// even when the element has lg:flex. Likewise .flex overrides sm:hidden.
assert.match(css, /@layer components\.care-imaging\s*\{/);
assert.doesNotMatch(css, /@layer utilities\b/);
assert.doesNotMatch(
  css,
  /\.ci-worklist-layout\b/,
  "Legacy styles leaked into the viewer",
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
assert.doesNotMatch(
  entry + manifest,
  /@tanstack\/react-router/,
  "CARE owns navigation in the native workflow",
);
// The standard CARE host shares React but has no store-shim providers.
const storePath = manifest.match(
  /from "([.][/]_care-react-store-[^"]+\.js)"/,
)?.[1];
const store = storePath
  ? await readFile(new URL(`assets/${storePath.slice(2)}`, output), "utf8")
  : manifest;
assert.match(
  store,
  /\{ useSyncExternalStore \} = await importShared\("react"\)/,
);
assert.match(store, /useSyncExternalStoreWithSelector/);
assert.doesNotMatch(
  manifest + store,
  /importShared\("use-sync-external-store|require_shim\(|\brequire_react\(|react\.production\.js/,
  "Use CARE's shared React without a second React runtime or extra host shims",
);
for (const notice of [
  "LICENSE",
  "NOTICE",
  "CARE-UI-LICENSE",
  "LICENSES/MulanPSL-2.0.txt",
  "LICENSES/shadcn-MIT.txt",
  "LICENSES/use-sync-external-store-MIT.txt",
]) {
  assert.deepEqual(
    await readFile(new URL(notice, output)),
    await readFile(new URL(`../${notice}`, import.meta.url)),
    `Distribution notice differs from ${notice}`,
  );
}
assert.deepEqual(
  await readFile(new URL("locale/en.json", output)),
  await readFile(new URL("../src/locale/en.json", import.meta.url)),
  "The host must load the same English translations as the plugin",
);
process.stdout.write(
  "Federation remote entry: CSS and module references resolved\n",
);
