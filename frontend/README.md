# CARE Imaging frontend remote

Builds an ESM federation remote exposing `./manifest` as `care_imaging_fe`, using
the actual contract of CARE FE `ce84840af1d125808d0f202285c530648d00da0b` plus the
separate generic ServiceRequestActions patch. It is installed within CARE, not a
standalone clinical application. Released-host compatibility is not claimed.

```sh
npm ci
npm run typecheck
npm run lint
npm test
npm run build
npm run preview
```

Serve `dist/` through the same-origin `/plugs/care_imaging_fe/` mount. Enable only
in the isolated host with
`REACT_ENABLED_APPS=care/care_imaging_fe@/plugs/care_imaging_fe/assets/remoteEntry.js`.
Keep CARE_API_URL same origin for the authorized viewer HttpOnly cookie.

Routes begin `/facility/:facilityId/imaging`; technician, radiologist, studies,
reporting, reconciliation and operations all use real backend APIs. Import remains
receiving until explicit completeness review; QC is a separate workflow action.
Viewer launches a server-minted study session at `/imaging-viewer/`; its ID in the
URL is not the cookie credential. Expiry renewal repeats CARE authorization.

Clinical reports use CARE DiagnosticReport APIs and preserve category, code and
note on updates. Plain text conclusions are supported; structured observations
remain in core's existing report workflow. Finalization records actor/time and
locks content; an amendment creates a new preliminary version. Digital signature,
clinical certification and critical finding acknowledgement are not claimed.

No image data, viewer tokens, or report drafts are persisted by this remote in
localStorage or service worker caches. The existing CARE JWT is read according to
its inspected authentication contract. Server responses remain authoritative for
every permission, workflow gate, tenant and patient relationship.

The source reuse and third-party notices are in LICENSE and NOTICE (also documented in NOTICE.md); Vite includes the applicable license files in the asset distribution. CI/browsers must test
the remote inside the actual host; isolated URL-helper tests do not prove clinical
workflows or gateway enforcement.

Build note: the pinned originjs federation plugin requires `minify:false` with
Vite 8, because Rolldown minification changes the quote syntax before its CSS
reference pass. `scripts/verify-build.mjs` rejects unresolved CSS/module markers.
This uses the official plugin and build configuration without patching output.

Observed actual-host smoke: real CARE login, six authorized orders, embedded
viewer with nonuniform synthetic CT pixel validation, and 390px worklist with no
document overflow or page errors. Captures are under ignored artifacts/integration.
The report workspace also rendered a real preliminary CARE report beside the
validated CT image. Mutation workflows are evidenced by the separate integrated
E2E suite; read-only screenshots do not prove draft/final/amend actions.

API types: run `npm --prefix tools/schema ci` then `npm run generate:api` to
regenerate src/api/generated.ts from contracts/openapi.yaml using pinned
openapi-typescript 7.13.0 with its supported TypeScript 5.9.3 toolchain. The remote
application retains the exact host TypeScript 6 toolchain. Config, ingestion,
viewer-session, device and archive-health clients use generated schema aliases;
clinical view models and the inspected core DiagnosticReport contract are typed
explicitly. This is not a claim that all caller code is generated.

The existing PatientHomeActions slot links to a real patient imaging history
route. The `care_imaging_fe.studies` encounter widget explicitly opts into patient
history and can be placed using CARE workspace configuration; all study queries
still pass through the backend permission checks.
