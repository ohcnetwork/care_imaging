import assert from "node:assert/strict";
import test from "node:test";
import {
  canViewNativeStudy,
  nativeProcedurePath,
  sameEncounterProcedures,
  type NativeRequestImages,
  type NativeStudy,
} from "../src/api/native";

test("native image launch waits for available nonempty acquisition evidence", () => {
  const study = {
    availability: "available",
    instance_count: 16,
  } as NativeStudy;
  assert.equal(canViewNativeStudy(study), true);
  assert.equal(canViewNativeStudy({ ...study, instance_count: 0 }), false);
  for (const availability of [
    "receiving",
    "quarantined",
    "incomplete",
    "unavailable",
    "archived_hidden",
  ]) {
    assert.equal(
      canViewNativeStudy({ ...study, availability }),
      false,
      availability,
    );
  }
});

test("Procedure choices preserve authorized encounter context and exclude entered-in-error records", () => {
  const data = {
    service_request: { encounter_id: "same-encounter" },
    procedures: [
      { id: "completed", encounter: "same-encounter", status: "completed" },
      { id: "unknown", encounter: "same-encounter", status: "unknown" },
      { id: "other", encounter: "other-encounter", status: "completed" },
      { id: "error", encounter: "same-encounter", status: "entered_in_error" },
    ],
  } as NativeRequestImages;
  assert.deepEqual(
    sameEncounterProcedures(data).map((procedure) => procedure.id),
    ["completed", "unknown"],
  );
  assert.deepEqual(
    sameEncounterProcedures({
      ...data,
      service_request: { ...data.service_request, encounter_id: null },
    }),
    [],
  );
});

test("recording links use the actual native Procedure questionnaire and never invent missing encounters", () => {
  const data = {
    service_request: {
      patient: { id: "patient" },
      facility: { id: "facility" },
      encounter_id: "encounter",
    },
  } as NativeRequestImages;
  assert.equal(
    nativeProcedurePath(data),
    "/facility/facility/patient/patient/encounter/encounter/questionnaire/procedure?return_page=updates",
  );
  assert.equal(
    nativeProcedurePath({
      ...data,
      service_request: { ...data.service_request, encounter_id: null },
    }),
    null,
  );
});
