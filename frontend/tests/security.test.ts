import assert from "node:assert/strict";
import test from "node:test";
import {
  safeViewerPath,
  trustedAPIURL,
  responseErrorMessage,
} from "../src/api/client";
import { formatClinicalDate } from "../src/lib/dates";

const origin = "https://care.example.test";

test("CARE permission and validation errors preserve actionable server reasons", () => {
  assert.equal(
    responseErrorMessage(
      { detail: "Report finalization requires an available study" },
      400,
    ),
    "Report finalization requires an available study",
  );
  assert.equal(
    responseErrorMessage([{ msg: "Review reason is required" }], 400),
    "Review reason is required",
  );
  assert.equal(
    responseErrorMessage({ reason: ["This field is required."] }, 400),
    "reason: This field is required.",
  );
  assert.equal(responseErrorMessage(null, 503), "CARE request failed (503)");
});

test("DICOM DA displays as a date without inventing acquisition time", () => {
  assert.equal(formatClinicalDate("20261204", "en-US"), "Dec 4, 2026");
  assert.equal(formatClinicalDate("1986-05-20", "en-US"), "May 20, 1986");
  assert.equal(formatClinicalDate("20260230", "en-US"), null);
  assert.equal(formatClinicalDate("invalid", "en-US"), null);
  assert.match(
    formatClinicalDate("2026-12-04T14:30:00Z", "en-US") ?? "",
    /Dec 4, 2026/,
  );
});

test("viewer launch accepts only the authorized same-origin mount", () => {
  assert.equal(
    safeViewerPath(
      "/imaging-viewer/12345678-abcd-4321-abcd-123456789abc/viewer?StudyInstanceUIDs=1.2.3",
      origin,
    ),
    "/imaging-viewer/12345678-abcd-4321-abcd-123456789abc/viewer?StudyInstanceUIDs=1.2.3",
  );
  for (const path of [
    "https://archive.example.test/",
    "//archive.example.test/imaging-viewer/",
    "/imaging-viewer/../admin",
    "/imaging-viewer/%2e%2e/admin",
    "/imaging-viewer/\\evil",
    "/imaging-viewer/#token",
    "/api/care_imaging/admin/",
  ]) {
    assert.throws(() => safeViewerPath(path, origin), undefined, path);
  }
});

test("CARE requests cannot redirect browser credentials to arbitrary destinations", () => {
  assert.equal(
    trustedAPIURL("/api/care_imaging/orders/", "", origin),
    `${origin}/api/care_imaging/orders/`,
  );
  assert.equal(
    trustedAPIURL(
      "/api/v1/patient/example/diagnostic_report/",
      "https://api.example.test",
      origin,
    ),
    "https://api.example.test/api/v1/patient/example/diagnostic_report/",
  );
  for (const path of [
    "https://evil.example/api/v1/",
    "//evil.example/api/v1/",
    "/api/care_imaging/../admin/",
    "/api/care_imaging/\\evil",
    "/orthanc/system",
  ]) {
    assert.throws(() => trustedAPIURL(path, "", origin), undefined, path);
  }
});
