import assert from "node:assert/strict";
import test from "node:test";
import {
  hasConfiguredProtocol,
  hasOrderPermission,
} from "../src/api/permissions";
import type { Order } from "../src/api/types";

const order = { modality: "CT" } as Order;
test("resource-specific permissions override broader facility grants", () => {
  assert.equal(
    hasOrderPermission(
      { ...order, permissions: { can_import_imaging: false } },
      { can_import_imaging: true },
      "can_import_imaging",
    ),
    false,
  );
  assert.equal(
    hasOrderPermission(
      { ...order, permissions: { can_manage_imaging_workflow: true } },
      undefined,
      "can_manage_imaging_workflow",
    ),
    true,
  );
  assert.equal(
    hasOrderPermission(order, undefined, "can_write_diagnostic_report"),
    false,
  );
});
test("unconfigured protocol is never assigned a guessed modality", () => {
  assert.equal(hasConfiguredProtocol({ ...order, modality: "" }), false);
  assert.equal(
    hasConfiguredProtocol({ ...order, protocol_configured: false }),
    false,
  );
  assert.equal(hasConfiguredProtocol(order), true);
});
