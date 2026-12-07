# CARE Imaging frontend remote

Builds an ESM federation remote exposing `./manifest` as `care_imaging_fe`, using
the actual contract of CARE FE `ce84840af1d125808d0f202285c530648d00da0b` plus the
separate generic patches recorded in `host-changes/care_fe/series.json`. It is installed within CARE, not a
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

The default manifest contributes only `ServiceRequestActions`: **View images** in
the native CARE order header, before, during and after report creation. The
singular report-form slot disappears after the last report is finalized, so the
existing generic order-level slot preserves image access without duplicates.
CARE owns its service worklist, clinical
order, report creation, rich-text editor, observations and report review. The
remote registers no navigation, independent worklist, report editor or routes.

The action resolves images using the authorized native ServiceRequest UUID at
`/api/care_imaging/native/service-requests/{id}/images/`. One available study opens
directly; multiple studies have an explicit chooser. Empty, receiving and
quarantined acquisitions remain visible without implying successful receipt.
Viewer sessions use the existing authorized `/studies/{id}/viewer-sessions/`
endpoint and same-origin `/imaging-viewer/` gateway. Closing the dialog or ending
the session revokes the grant; expiry renewal repeats CARE authorization.

Procedure association is secondary and does not gate image access. Only native
Procedure records from the same authorized encounter can be selected. **Record
procedure in CARE** opens the existing native Procedure questionnaire in a new
tab, preserving the report draft. Refresh the choices after recording. Missing
encounter context is shown explicitly; the plugin does not invent an encounter,
Procedure lifecycle or custom Procedure editor. Clinical status remains in CARE.

The separate generic host report-category correction uses actual ServiceRequest
classification: imaging reports use `RAD`, laboratory uses `LAB`. A valid native
ActivityDefinition report-code or observation configuration is still required to
show CARE's report-creation controls. This remote does not create fake report
codes, specimens or observations to bypass that gate.

Historical `App`, worklist and custom report-editor source is preserved, with its
former manifest in `src/legacyManifest.tsx`; it is not exported by the federation
entry or registered in the default product. Previous dated validation describes
that older surface and is not proof of the native-only workflow.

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

Historical actual-host smoke: real CARE login, six authorized orders, embedded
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

The native action composes the licensed host CARE UI implementation: Button,
Dialog, Select, labels, status badges and empty/error states. The remote
inherits host Figtree, Geist Mono and semantic light/dark/accessibility tokens.
It adds no global preflight, font bundle or separate imaging theme. The official
CARE UI site is the design reference; its documentation website is not copied.
`ui-sources.lock.json` records the exact licensed CARE host source and hashes;
`npm run verify:ui` checks them without needing a host checkout.

The Base UI store controls require the generic core federation providers in
`host-changes/care_fe/0004-share-external-store-shims.patch`. Both official
`use-sync-external-store` 1.7.0 shim entry points are exported by the pinned host
and consumed by the remote with `import:false`. This prevents CommonJS store
consumers from loading another React runtime. No React internals or upstream
component sources are patched; the real CARE browser journeys verify this
shared-runtime contract. The final host commit/tree is in the patch series file.
