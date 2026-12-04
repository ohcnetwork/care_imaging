# Generic order action extension

Base: `ohcnetwork/care_fe@ce84840af1d125808d0f202285c530648d00da0b`.
Local commit: `224a345` (full revision recorded in patch header).

Apply `0001-service-request-actions.patch` to a fresh checkout using `git am`.
This is a separate reviewable generic core change, not an imaging-specific fork.
It adds the typed `ServiceRequestActions` component slot once immediately after
the clinical order header, before reports exist. Props: serviceRequestId,
facilityId, patientId, readOnly. It leaves the existing singular
ServiceRequestAction report-item extension unchanged. Plugin components retain
existing independent suspense/error boundaries and absent contributions render
nothing through the inspected PLUGIN_Component implementation.

Validation observed locally:

- `npm ci --no-audit --no-fund`: passed against host package-lock.json.
- `npm run typecheck`: passed.
- Changed host files: Prettier + ESLint autofix passed; normal Husky commit checks passed.
- `npm run test:unit`: 44 passed, including two added source-structure regressions.
- `npm run build`: passed (Vite 43.03 seconds plus service-worker generation);
  upstream large-chunk warnings remain.

The two new source tests ensure one report-independent mount with typed context
and retention of the legacy slot. They do not replace browser validation of the
disabled and multiple-plugin cases, keyboard behavior or permissions. CARE
backend always remains authoritative. Full host Playwright regression coverage
and released-host backport remain separate gates.

Local isolated runtime uses the host's production preview on 127.0.0.1:4000,
with the new remote's preview on 127.0.0.1:4173 and the root task's same-origin
reverse proxy. No push, GitHub repository creation or publication occurred.

## Explicit telemetry opt-in

Apply `0002-opt-in-error-telemetry.patch` after the order-action patch. Local
commit `716e4a95eed41fec413cfabbe11d0bafa56b978b` removes the hardcoded upstream
Sentry destination for unconfigured deployments and quietly skips initialization
when configuration is absent. Explicitly configured telemetry deployments keep
their existing behavior. The need was observed by the synthetic browser test
blocking an attempted Sentry request after a host error.

Validation after this patch: both changed source files passed ESLint/Prettier;
normal Husky commit checks passed; all 46 host unit tests passed; production build
passed in 24.98 seconds; final host TypeScript check passed. The real browser
workflow separately checks that no external requests occur. Full host Playwright
regressions and independent release review remain gates.

`series.json` records exact source commits and final tree for deterministic local
patch application. Runtime `.env.local`, dependencies and built files are ignored
and are not part of either core patch.

## Nullable service-request encounters

Apply `0003-nullable-service-request-encounter.patch` after the preceding two
patches. A legitimate core request may have `encounter: null`; the pinned API
does not expose a separate authoritative patient field. This generic fix makes
the read type nullable, preserves such rows and renders unavailable identity
clearly. It guards header, questionnaire, list, printing and patient-sensitive
report/specimen actions instead of constructing patient URLs. The additive
plural slot now receives optional `patientId`; the existing singular slot stays
unchanged. No host backend field is assumed or added.

Validation: TypeScript passed; all 48 host unit tests passed, including null and
encounter-backed identity regressions; ESLint completed with zero errors
(existing warnings retained); normal Husky hooks passed. Production build passed
with `npm run build:react -- --outDir
/workspace/care_imaging/artifacts/frontend/host-null-build`, keeping active assets
untouched until the coordinated static promotion. Exact revisions and trees are
recorded in `series.json`. Browser read-only verification remains a separate
recorded check after the final runtime cutover.
