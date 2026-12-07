# Frontend validation record

The default manifest was subsequently simplified to the native CARE
`ServiceRequestActions` integration. The dated worklist/custom-report evidence
below describes the previous product surface. It does not validate the new
native-only flow; the separate `tests/e2e/native_workflow.py` result must be
consulted for that claim. Source and clinical data are preserved.

Native-only source checks, 2026-12-07:

- Remote TypeScript, ESLint, all 9 unit tests, 24 licensed UI-source checks,
  production federation build and emitted reference/license checks passed.
  Log: `artifacts/frontend/native-default-validation.log`.
- The served remote entry matched the alternate candidate after promotion;
  previous distributions and their hashed assets were retained. Checkpoint:
  `artifacts/frontend/native-promotion.json`.
- The separately committed generic host category correction
  `69f128921c3bfd7c0558dfe08d1635b0dae9441f` passed 53 host unit tests,
  TypeScript, changed-file lint and an alternate production build. Logs:
  `artifacts/frontend/native-category-{unit,typecheck,eslint,build}.log`.
- These checks do not prove native clinical order/report/image behavior. The
  actual native browser journey owns that evidence; previous videos and
  independent worklist/report captures describe the earlier interface.

Local synthetic environment, 2026-12-04. The host is CARE FE at
`ce84840af1d125808d0f202285c530648d00da0b` plus the two ordered generic patches in
`host-changes/care_fe/series.json`. No released-host compatibility or clinical
certification is claimed.

| Check                                         | Observed result                                                                               | Evidence                                                                  |
| --------------------------------------------- | --------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------- |
| Remote TypeScript                             | Passed                                                                                        | `artifacts/frontend/validation-final-recovery.log`                        |
| Remote ESLint                                 | Passed                                                                                        | Same log                                                                  |
| URL, DICOM date and server-error unit checks  | 4 passed                                                                                      | Same log                                                                  |
| Remote production federation build            | Passed; explicit emitted CSS/module references verified                                       | Same log, `scripts/verify-build.mjs`                                      |
| Host TypeScript after both patches            | Passed                                                                                        | `artifacts/frontend/host-typecheck-final.log`                             |
| Host unit suite                               | 46 passed, including 4 new regressions                                                        | Actual command stdout; patch README records command                       |
| Host production build                         | Passed; upstream large-chunk warnings                                                         | Actual command stdout; build duration 24.98 seconds after telemetry patch |
| Real CARE login and worklist                  | Passed, six real authorized synthetic orders                                                  | `artifacts/integration/care-worklist.png`                                 |
| Actual core report and scoped images together | Rendered preliminary CARE report beside pixel-validated synthetic CT                          | `artifacts/integration/care-report-workspace.png`                         |
| Actual scoped study viewer                    | Nonuniform synthetic CT pixels validated using the integrated test's `rendered_canvas` helper | `artifacts/integration/care-study-viewer.png`                             |
| 390px worklist                                | No document overflow, no browser page errors; table scrolls within its own container          | `artifacts/integration/care-worklist-mobile.png`                          |
| Reconciliation and operations                 | Real authorized API queries rendered without alerts or page errors                            | `artifacts/integration/care-reconciliation.png`, `care-admin.png`         |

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

Final source verification (2026-12-04): generated the API from the final validated
OpenAPI document; `npm run typecheck`, `npm run lint` and all 6 focused tests passed.
The added regressions cover resource-specific permission precedence and absent
protocol configuration. A separate Vite output in
`artifacts/frontend/remote-final-build` passed the federation-reference and
required-notice checks; active assets were kept unchanged until the coordinated
runtime promotion. Logs are under `artifacts/frontend/final-*.log`.

The order UI uses the server's per-order workflow, report and import permissions.
An explicitly unconfigured protocol displays “Modality not configured” and blocks
schedule/import controls. It does not infer modality from a procedure title.
Read-only report access disables draft/final/amend controls; server enforcement
remains authoritative. The browser mutation suites provide separate evidence for
the real permission and clinical workflows.

The distributable includes the new-code MIT license, retained Open Healthcare
Network copyright, CARE UI license and Mulan license/notice through Vite's public
asset support. This is separate from licensing the installed upstream packages.

Fresh presentation captures after final source/static promotion use an actual
Asia/Kolkata browser context: care-final-worklist.png, care-final-mobile.png,
care-final-report.png and care-final-MPR.png under artifacts/integration. All
four were visually inspected. The baseline report deep link shows a real
preliminary CARE report beside the actual synthetic CT stack and three MPR
planes. Basic keyboard search, a 390px viewport without document overflow,
core order entry, patient history action/route and the encounter's actual See
Details action passed. This is not a full accessibility or diagnostic validation.

The first capture harness expected a link where the actual encounter table has a
button; that assertion was corrected, and the retained failed attempt is labeled
in artifacts/frontend. A later nullable-request browser check encountered an
older fixture with no resolvable ActivityDefinition, before reaching the nullable
identity branch. After provider recovery, the complete read-only UI proof passed
at 2026-12-04T23:46:26 UTC in an Asia/Kolkata context. Ten checks included an
existing valid-AD encounterless request, patient history action/route,
core/encounter entry buttons and reconciliation/admin without alerts. No page
errors or external requests occurred. The result and log are
`artifacts/integration/care-final-ui-proof.json` and
`artifacts/frontend/final-ui-proof.log`; the earlier failed attempts remain.
The optional configurable encounter widget was not enabled through a newly edited
workspace, so workspace-configuration behavior remains unverified.

CARE UI alignment phase (2026-12-05) uses the real plugin and the official design
reference at https://careui.ohc.network/#get-started. All 24 UI component/helper
files in ui-sources.lock.json are exact licensed pinned CARE host copies;
`npm run verify:ui` checks their hashes. The remote reuses host fonts and themes,
adds the matching semantic aliases/state variants, and removes its separate
masthead and table/control typography overrides. Actual CARE UI Tabs, Frame,
Card, Select/FilterSelect, Label/FieldSet, InputGroup, Dialog/AlertDialog and
empty/error/typography primitives replace the corresponding custom surfaces.

The first real-browser attempt found a genuine second-React dispatcher failure
through the official CommonJS external-store shim. The prior working remote was
restored while the generic host-sharing fix was implemented as a fourth separate
core frontend patch. Host commit f8abdaa924c162a44d69cafdafa28ff7513d91ef, tree
84cff8c5c41f4acfd9b025bc822231c306610d7e, exports both official 1.7.0 shim subpaths;
the remote consumes them with import:false. All 50 host unit tests, TypeScript,
ESLint and independent four-patch tree reproduction passed. The remote build
guard follows its actual manifest artifact and rejects a locally bundled CJS
shim, in addition to checking federation references and distributed notices.
Historical benchmark and earlier UI evidence remain scoped to their dated
builds; final functional/capture evidence for this phase is recorded separately.

Final CARE UI browser gates passed on the shared-shim build: actual ordered
workflow (81.496s), patient-only unordered import (25.897s), Staff arrival with
clinical controls read-only, service-worker-allowed cache exclusion, and real
CT/MPR rendering, frame hashes, measurement and navigation. The browser confirmed
that the shared shim exports the same public useSyncExternalStore hook as CARE's
React provider. There were no page, console or external-request errors. The
sanitized aggregate is docs/evidence/careui-workflow-local.json. MPR verification
explicitly used --skip-expiry; earlier expiry evidence retains its original scope.

The final layout-only correction keeps the Actions header/cells visible at the
right table edge. Source/type/lint/6 tests/build guards passed again, followed by
all 10 read-only presentation checks plus an actual button/table bounds assertion.
Six real screenshots were saved and visually inspected under ignored
artifacts/integration/careui-final-*: worklist, mobile, report, MPR, status menu,
and Manage order dialog. The presentation context uses Asia/Kolkata and no
clinical records were mutated. Final remoteEntry SHA256 is
3d45a64fe5a46ed29356d5d3ba89b75c66dd95ce0c659586ba9afb1c35cc5122.
These checks are separate from a comprehensive accessibility or clinical review.
