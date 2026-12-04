# Frontend validation record

Local synthetic environment, 2026-12-04. The host is CARE FE at
`ce84840af1d125808d0f202285c530648d00da0b` plus the two ordered generic patches in
`host-changes/care_fe/series.json`. No released-host compatibility or clinical
certification is claimed.

| Check | Observed result | Evidence |
|---|---|---|
| Remote TypeScript | Passed | `artifacts/frontend/validation-final-recovery.log` |
| Remote ESLint | Passed | Same log |
| URL, DICOM date and server-error unit checks | 4 passed | Same log |
| Remote production federation build | Passed; explicit emitted CSS/module references verified | Same log, `scripts/verify-build.mjs` |
| Host TypeScript after both patches | Passed | `artifacts/frontend/host-typecheck-final.log` |
| Host unit suite | 46 passed, including 4 new regressions | Actual command stdout; patch README records command |
| Host production build | Passed; upstream large-chunk warnings | Actual command stdout; build duration 24.98 seconds after telemetry patch |
| Real CARE login and worklist | Passed, six real authorized synthetic orders | `artifacts/integration/care-worklist.png` |
| Actual core report and scoped images together | Rendered preliminary CARE report beside pixel-validated synthetic CT | `artifacts/integration/care-report-workspace.png` |
| Actual scoped study viewer | Nonuniform synthetic CT pixels validated using the integrated test's `rendered_canvas` helper | `artifacts/integration/care-study-viewer.png` |
| 390px worklist | No document overflow, no browser page errors; table scrolls within its own container | `artifacts/integration/care-worklist-mobile.png` |
| Reconciliation and operations | Real authorized API queries rendered without alerts or page errors | `artifacts/integration/care-reconciliation.png`, `care-admin.png` |

These screenshots are read-only observations. They do not establish that schedule,
assignment, transition, QC, legal hold, report finalization or amendment actions
have been exercised. The separate actual-host browser workflow in
`tests/e2e/integrated_workflow.py` owns mutation evidence, failures and screenshots.
Do not infer its result from this record. No browser API response was mocked in
the observations above.

Source-structure tests for the generic slot preserve the singular report slot and
ensure one report-independent mount. Full disabled/multiple-plugin browser
regressions, the entire host Playwright suite, clinical accessibility review,
all supported languages, and clinical review of finalization policy remain gates.
The optional patient-history widget and dedicated history route are implemented
against the inspected real extension/API contracts; their host placement is not
part of the screenshots above.

Reproduce remote checks:

```sh
cd frontend
npm ci
npm --prefix tools/schema ci
npm run generate:api
npm run typecheck
npm run lint
npm test
npm run build
```

`generated.ts` comes from the actual validated OpenAPI document. The generator's
isolated TypeScript 5 toolchain satisfies its upstream peer requirements; the
application continues to use the pinned host TypeScript 6 toolchain. Selected API
response aliases are generated. Clinical view models and the core reporting
client remain explicitly typed. No placeholder is used to claim generation of
all client implementation code.

The official originjs federation plugin's CSS-reference pass fails with the Vite
8 minifier quote transformation. `minify:false` is the validated configuration;
the build guard prevents a successful bundler exit from concealing an unusable
remote. This changes build configuration, with no upstream fork or output patch.

Final recovery build also retains an acknowledged core report ID before attempting
the separate study-link write. A failed link can be retried without another core
create/finalize request. The initial draft path checks the current core list before
POST. This is not distributed draft-create idempotency; the host has no inspected
general idempotency-key contract. Fault-injection browser evidence remains owned
by the integrated test suite.
