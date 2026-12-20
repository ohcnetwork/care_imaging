# ADR 0008 — CARE UI components and the host React sharing contract

Status: accepted for the local integration, 2026-12-05. This changes presentation
and module packaging, not clinical policy or the image-processing profile.

The user requested alignment with [CARE UI](https://careui.ohc.network/#get-started).
The previous imaging masthead, typography and several custom controls gave the
plugin a separate visual identity. Use the actual CARE UI primitives and semantic
theme already consumed by the pinned CARE frontend.

The design reference is official `ohcnetwork/careui` commit
`f06d245b42dd5c58839dfeb0f2def2e7e40715a0`. Live registry entries, tokens and
typography were inspected; the working component registry uses nested
`/registry/care-ui/<name>/<name>.json` paths. Source reuse is from the licensed,
compatible pinned CARE frontend copies. Its MIT notice and existing compatibility
fixes are retained. The separate CARE UI repository declares MIT in its README
but lacks a full license file at that snapshot; it is used as the design reference,
not an additional source-code distribution dependency. See the
[source comparison](../discovery/care-ui-alignment.md).

Use CARE UI tabs, frames/cards, typography, fields, input groups, selects,
empty/alert states and dialogs. Preserve server permissions, report finality,
reconciliation and viewer grant behavior. The medical viewport remains dark;
its surrounding chrome uses the verified CARE UI dark tokens and self-hosted
Figtree/Geist fonts with their exact SIL OFL notices. No upstream OHIF runtime,
geometry, loader or session code is forked. Remove the redundant child
`window.close()` control; the actual CARE End session action remains authoritative.

## Current integration

CARE FE exposes React through federation. The plugin uses that provider
for both the native store hook and the official selector by compiling the
Base UI store imports to ESM at build time. The [current reporting
host](../../host-changes/care_fe/README.md) requires no shim providers.

## Historical federation gap and host workaround

The first actual-host browser run caught a blank plugin. Base UI's store utility
imports the official CommonJS `use-sync-external-store` adapters. Their internal
`require('react')` escaped the existing ESM React sharing and produced a second
React dispatcher. Build success alone did not demonstrate working integration.

The smallest generic host change shares the two official adapter entry points,
`use-sync-external-store/shim` and `use-sync-external-store/shim/with-selector`,
at the existing exact version **1.7.0**. The remote consumes them with
`import:false` and the same required version. No React internals, third-party
source, global dispatcher or host DOM is monkeypatched.

This is the separate fourth [CARE frontend patch](../../host-changes/care_fe/README.md),
commit `f8abdaa924c162a44d69cafdafa28ff7513d91ef`; the complete four-patch
host tree is `84cff8c5c41f4acfd9b025bc822231c306610d7e`. The host suite passed
50 tests, type checking, lint and a production build. A fresh exact-base patch
application reproduced the tree. Remote type/lint/unit/build and emitted-sharing
guards passed. Actual-host checks additionally verify that the adapter's native
hook is the same function as the host React hook.

## Validation scope

Keep failed browser/build attempts as failures with retained private logs.
Current clinical and presentation browser evidence must use fresh logins and the
promoted host, remote and viewer assets. Existing latency and real-time expiry
measurements retain their original source/asset scope; style-only changes do not
turn them into newly executed measurements. Additional modalities and clinical
approval remain outside this decision.

The [current functional record](../evidence/careui-workflow-local.json) passed
ordered and patient-only import/report journeys, Staff authority separation,
normal service-worker cache exclusion and actual CT/MPR pixel/geometry checks.
