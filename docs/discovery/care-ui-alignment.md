# CARE UI alignment evidence

Observed 2026-12-05. This report concerns the working CARE plugin and its isolated
viewer document. The CARE UI documentation site is a design reference; its
documentation layout is not the product layout to reproduce.

## Authoritative references

- Live reference: <https://careui.ohc.network/#get-started>.
- Official source: [`ohcnetwork/careui@f06d245b42dd5c58839dfeb0f2def2e7e40715a0`](https://github.com/ohcnetwork/careui/tree/f06d245b42dd5c58839dfeb0f2def2e7e40715a0).
- Tokens: [`src/index.css`](https://github.com/ohcnetwork/careui/blob/f06d245b42dd5c58839dfeb0f2def2e7e40715a0/src/index.css).
- Clinical typography: [`src/components/ui/typography.tsx`](https://github.com/ohcnetwork/careui/blob/f06d245b42dd5c58839dfeb0f2def2e7e40715a0/src/components/ui/typography.tsx).
- Component/install implementation: `src/components/ui/`,
  `scripts/generate-registry.ts`, and `src/components/get-started-page.tsx` at
  that same official commit.
- Host compatibility baseline: CARE frontend
  `ce84840af1d125808d0f202285c530648d00da0b`, including its
  `src/style/careui.css`, `components.json`, and documented
  `scripts/clone-component.ts`.

The live nested registry JSON matched the pinned official component source
byte-for-byte for all 14 inspected entries: button, input, textarea, badge,
table, card, tabs, select, dialog, label, field, alert, empty and typography.
This establishes the inspected source correspondence; it does not make a
mutable public URL an immutable dependency.

## Actual installation contract

CARE UI is source distribution, targeting React 19, TypeScript and Tailwind v4.
Components use Base UI primitives. The repository README still describes Radix;
the component imports and the current Get Started implementation are the more
precise evidence for the selected components.

The working registry URL is:

```text
https://careui.ohc.network/registry/care-ui/{name}/{name}.json
```

The CARE host already configures it as `@careui` in `components.json`.
Registry entries target `components/careui/`; the CARE host instead keeps its
compatible components under `@/components/ui/`. Import aliases and transitive
local components must be adapted deliberately when copying source.

The current Get Started page advertises `/r/button.json` and
`/r/typography.json`. Both returned HTTP 200 **HTML SPA fallback**, not JSON,
during this inspection. The nested paths above returned actual registry JSON.
Do not present the advertised short paths as a verified installation command.
For this plugin, prefer the pinned host's documented clone tool and existing
dependency conventions rather than running a mutable `shadcn@latest` installer.

## Host compatibility and actual gaps

All five already-vendored plugin primitives exactly matched their pinned host
counterparts. The differences from the current standalone registry are useful
host adaptations, not evidence that an independent replacement is required.

| Primitive | Host adaptation retained in the plugin |
| --- | --- |
| Button | Compatible variant aliases, responsive size overrides, semantic focus ring, typed exported variants |
| Input | Numeric/date interaction handling and responsive caller overrides |
| Textarea | Responsive font/line-height overrides |
| Badge | Translation, intrinsic wrapped height, compatible variants and child composition |
| Table | Host row-hover policy; the underlying semantic structure remains compatible |

The host and official CARE UI expose the same 189 custom-property names and 368
declarations. Values match after quote/whitespace normalization except the
host's deliberate sidebar focus-ring use of `primary-500` instead of
`indigo-400`. The host already loads Figtree Variable and Geist Mono Variable.
The plugin should inherit those fonts and semantic theme, preserve its
no-preflight CSS policy, and map the complete semantic aliases used by newly
cloned components. Card/popover surfaces, placeholder/soft foregrounds,
semantic radii and font aliases should not fall back to unrelated Tailwind
defaults.

The observed alignment gaps were in product composition: a separate branded
masthead, bespoke 26px/720-weight headings, custom tab/card/filter surfaces,
native selects, and native confirmation dialogs. The appropriate changes are
existing CARE UI typography, tabs, cards, select/field and dialog primitives
around the existing functioning workflows. They do not require a new theme,
design-system fork or host API.

Official compact clinical headings use PageTitle 30/36px bold, SectionTitle
24/32px semibold, SubsectionTitle 20/28px semibold, GroupTitle 18/28px medium,
DenseTitle 16/24px medium and EyebrowTitle 14/20px medium. Documentation/marketing
headings have a separate larger scale. Cards use gap/padding 24px by default
and 16px for the small variant. Base controls use 14px text, 40px desktop / 48px
mobile default button height, and 36px small controls. The radius token is
0.625rem; the live supported squircle button radius measured 10px, with the
ordinary medium-radius fallback derived as `radius - 2px`.

## Viewer chrome

The OHIF iframe is a separate document. It cannot inherit its parent document's
font-face definitions or CSS custom properties. Its independent chrome now maps
the verified CARE UI dark tokens: neutral background 14.5% OKLCH lightness,
soft surface 20.5%, muted surface 26.9%, foreground 98.5%, emerald primary
`oklch(76.5% .177 163.223)`, white 9% border and white 15% input border. Compact
controls follow the CARE UI toggle/control rhythm. The separate CARE IMAGING
brand becomes the plain title “Study viewer”. Validation/support information
remains visible. The redundant child `window.close()` control is removed;
the host CARE dialog/session controls and native browser close remain available.

The font subsets are the same unmodified Fontsource 5.3.0 Figtree and Geist Mono
Latin WOFF2 files already installed in the host. They are self-hosted, total
43,284 bytes, and retain both complete SIL OFL 1.1 licenses and individual
copyright notices under `viewer/upstream-build/fonts/`. Their package provenance
and SHA256 hashes are in its `manifest.json`. These static font artifacts are
separate from the installed JavaScript dependency inventory. Other scripts and
italic styles remain browser fallback until separately packaged and verified.
Both official npm tarballs were independently downloaded and matched the pinned
host lock's SHA512 integrity; their font and license bytes matched the vendored
copies exactly.

The source guard verifies an exact static-header-text substitution and removal
of that redundant child close button in the
workstation component and unchanged MPR, mode, session bootstrap, plugin config
and dependency-lock hashes. The alternate pinned OHIF build passed with
1,398 installed packages, 127 asset hashes, no forbidden inference identifiers
and no upstream runtime-source edits. Renderer, clinical pixels, geometry,
authorization, sessions, annotations and cache logic were not changed.
The source-preparation copy now excludes ignored `node_modules`, `dist` and
`__pycache__` directories. This fixes a real repeat-build `SameFileError` caused
by stale local workspace symlinks; it does not change the selected dependency
graph or upstream runtime sources. The failed copy log is retained separately.
Final static promotion used an atomic directory exchange, retained a full
rollback and ten prior fingerprinted assets for already-open tabs, then audited
all 137 active assets. Font CSS and both font binaries were retrieved through
the actual port-3000 ingress with HTTP 200 and exact manifest hashes. Functional
CARE journeys and the real MPR proof remain separate post-promotion evidence.
The proof harness supports `--skip-expiry` for this UI-only rerun; it records
expiry as `not_rerun` with null expiry-result fields. The prior dated expiry
evidence is retained instead of being relabelled as a fresh timer check.

## Reproducible local evidence

The read-only official source checkout is
`/workspace/integration/careui-reference`. Captured data is under ignored
`artifacts/design/careui-inspection/`:

- `official-{get-started,typography,button-dark}.png` and corresponding text
  snapshots: actual official pages, HTTP 200, zero page errors.
- `official-captures.json`: computed fonts, tokens and representative controls.
- `official-http-contract.json`: response types, status and hashes, including
  the short-path HTML fallback.
- `registry-comparison.json`, component registry JSON files and component diffs.
- `viewer-chrome-scope.json`: exact source-change guard.
- `viewer-build.log` and `ohif-careui-no-ai-graph.json`: real alternate build
  and dependency/asset audit.
- `viewer-promotion.json`, `viewer-live-fonts.json` and
  `ohif-careui-active-no-ai-graph.json`: atomic promotion, actual font retrieval
  and the complete active-asset audit, including retained old fingerprints.
- `font-package-verification.json`: official tarball integrity and byte-for-byte
  font/license provenance verification.

The standalone CARE UI README labels its project MIT but its pinned tree has no
LICENSE file. Its source is used here as reference, while copied runtime
components remain the CARE host's licensed MIT source and font artifacts retain
their own explicit OFL grants. This report does not substitute for final
distribution review.
