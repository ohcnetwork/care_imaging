import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";

const root = new URL("../", import.meta.url);
const sources = JSON.parse(
  await readFile(new URL("ui-sources.lock.json", root), "utf8"),
);
for (const source of [...sources.components, sources.state_variants]) {
  const content = await readFile(new URL(source.path, root));
  assert.equal(
    createHash("sha256").update(content).digest("hex"),
    source.sha256,
    `Review and record upstream compatibility/license changes before modifying ${source.path}`,
  );
}
process.stdout.write(
  `Verified ${sources.components.length} licensed CARE UI source files and state variants\n`,
);
