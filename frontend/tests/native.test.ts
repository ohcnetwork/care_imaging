import assert from "node:assert/strict";
import test from "node:test";
import {
  allowsAssistant,
  canViewNativeStudy,
  matchesOrder,
  nativeImageSummary,
  nativeProcedurePath,
  sameEncounterProcedures,
  type NativeRequestImages,
  type NativeStudy,
} from "../src/api/native";

const study = {
  availability: "available",
  instance_count: 16,
  acquisition_completeness: "confirmed",
} as NativeStudy;

test("study assistance requires an explicit deployment opt-in for an available modality", () => {
  const ct = { ...study, modality: "CT" };
  const policy = { assistant_modalities: ["CT", "MR"] };
  assert.equal(allowsAssistant({}, ct), false);
  assert.equal(allowsAssistant({ assistant_modalities: [] }, ct), false);
  assert.equal(allowsAssistant(policy, { ...ct, modality: "DX" }), false);
  assert.equal(
    allowsAssistant(policy, { ...ct, availability: "receiving" }),
    false,
  );
  assert.equal(allowsAssistant(policy, { ...ct, instance_count: 0 }), false);
  assert.equal(allowsAssistant(policy, ct), true);
});

test("failed and empty image lookups have distinct next steps", () => {
  assert.equal(nativeImageSummary(undefined).state, "error");
  assert.equal(nativeImageSummary([]).state, "empty");
});

test("image counts alone never signal a complete acquisition", () => {
  assert.equal(nativeImageSummary([study]).state, "available");
  for (const acquisition_completeness of ["unconfirmed", undefined] as const) {
    assert.deepEqual(
      nativeImageSummary([{ ...study, acquisition_completeness }]),
      {
        state: "unconfirmed",
        available: 1,
      },
    );
  }
  assert.deepEqual(nativeImageSummary([{ ...study, instance_count: 0 }]), {
    state: "unavailable",
    available: 0,
  });
});

test("mixed results count only viewable studies and surface blocked images", () => {
  const receiving = { ...study, availability: "receiving" };
  const quarantined = { ...study, availability: "quarantined" };
  assert.deepEqual(nativeImageSummary([study, receiving]), {
    state: "receiving",
    available: 1,
  });
  assert.deepEqual(nativeImageSummary([receiving, study, quarantined]), {
    state: "review",
    available: 1,
  });
  for (const availability of [
    "archived-hidden",
    "incomplete",
    "unavailable",
    "unknown",
  ]) {
    assert.deepEqual(nativeImageSummary([study, { ...study, availability }]), {
      state: "unavailable",
      available: 1,
    });
  }
});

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

test("the imaging response must match the CARE order, facility and patient", () => {
  const order = {
    id: "request",
    title: "MRI",
    status: "active",
    encounter_id: null,
    patient: { id: "patient", name: "Demo" },
    facility: { id: "facility", name: "Clinic" },
  };
  const props = {
    serviceRequestId: "request",
    patientId: "patient",
    facilityId: "facility",
  };
  assert.equal(matchesOrder(order, props), true);
  for (const key of Object.keys(props)) {
    assert.equal(matchesOrder(order, { ...props, [key]: "other" }), false);
  }
  assert.equal(
    matchesOrder({ ...order, id: "" }, { ...props, serviceRequestId: "" }),
    false,
  );
});
