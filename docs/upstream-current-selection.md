# Maintained OHIF selection without an inference dependency

The M0 proof's OHIF 3.9.3 image remains historical evidence. The integrated local
CARE workstation uses official OHIF **3.13.18**, source commit
`164d3f6e5594978f4bea029b29dfc6f5f5677e22`, with Cornerstone3D core/tools/DICOM
image loader **5.6.8**. It uses a new CARE mode and layout/data-source extension,
loaded through OHIF's normal plugin registry. No existing radiology repository
or care-ecosystem viewer is involved.

The standard upstream Cornerstone extension declares `@cornerstonejs/ai`. The
standard default extension imports that extension's utilities, and the standard
PWA build copies ONNX runtime binaries unconditionally. Disabling an AI tool in
configuration would therefore leave the dependency and inference assets present.
That approach was rejected.

`viewer/upstream-build/prepare.py` selects only upstream app, core, UI, UI-next,
and i18n workspace packages plus the new CARE extension/mode. It changes build
settings and package selection in a disposable checkout; it does not modify the
upstream runtime sources. Its fresh resolved lock is committed separately from
the upstream all-extensions lock. The custom rspack configuration reuses the
upstream base bundler and plugin import generator, with explicit assets; it emits
no ONNX copy, service worker, or browser image persistence. This is a configured
upstream application build, not a maintained fork.

The installed dependency graph and shipped assets are checked by
`viewer/upstream-build/audit_graph.py`. It fails on `@cornerstonejs/ai`, ONNX
runtime, Transformers, TensorFlow, and a generated service worker; records exact
installed package versions, asset hashes and the lock hash; and rejects tracked
changes outside the six allowed upstream build-setting/version files. This is
concrete dependency evidence for known inference packages, not an independent
security assessment or proof of the absence of every possible machine-learning
algorithm in general-purpose dependencies. Complete license and vulnerability
review remains a release gate. Upstream MIT notices for OHIF and the selected
Cornerstone packages are copied into the output; the complete transitive notice
inventory is still required before distribution.

The extension obtains the study UID from authorized in-memory CARE session
configuration and constructs only the same-origin, session-scoped DICOMweb root.
It does not use a study UID or credential in the launch URL, metadata PACS URLs,
query-provided configuration, or local storage. Only validated study/series/SOP
UIDs are used to derive frame paths. Browser cache policy remains no-store on the
CARE gateway. The custom layout fetches real DICOMweb metadata into memory and
uses the real Cornerstone image loader and tools; it does not use OHIF's default
display-set jobs or pretend those jobs are implemented. A public OHIF prefetch
cache/event adapter binds the existing service to real Cornerstone events, with
prefetch disabled for this profile.

The current declared viewing profile is **single-frame MONOCHROME2 CT**. It offers
series selection, stack navigation, window/level, zoom, pan, reset, and temporary
length annotations. Other SOP classes/multiframe data are visibly rejected.
It also offers guarded axial/coronal/sagittal MPR for complete, uniformly spaced
CT series with consistent frame of reference, orientation, dimensions, and pixel
spacing. Duplicate slice positions, gantry tilt, nonuniform spacing, inconsistent
geometry, fewer than three or more than 512 images, dimensions over 1024, and
estimated volumes over 128 MiB are rejected with a visible return-to-stack
message. The reconstruction uses the real upstream streaming volume loader with
two concurrent prefetch requests. MPR measurement tools remain disabled pending
clinical calibration validation. The passing generated profile reconstructs
`128 × 128 × 16` voxels at `1 × 1 × 2 mm`, origin `[0,0,0]`, with identity direction
cosines; actual model voxel probes match the generated phantom's values
`-1000, 0, 8, 15`. All three orthogonal planes render, and moving the axial plane
changes the pixels. This validates that synthetic case, not arbitrary CT geometry
or diagnostic measurement accuracy.
Temporary annotations are cleared on series changes and component teardown;
image metadata, annotations, and pixel cache are cleared when the session ends.
Annotations are not saved to the clinical record or represented as interoperable
SR. Clinical calibration, 3D rendering, compressed profiles, MR/DX/CR/US, priors,
persistent measurements, hanging protocols, SR/SEG/PR and diagnostic validation
remain separate unpassed gates.

Build from a clean disposable checkout:

```sh
OHIF_SOURCE=/workspace/integration/ohif-upstream bash viewer/upstream-build/build.sh
```

The script verifies the exact official source commit, installs with pnpm 12.23.0
and the frozen curated lock, builds immutable static assets under
`/workspace/integration/ohif-upstream/platform/app/dist`, then writes the graph
report to `artifacts/enterprise/ohif-no-ai-graph.json`. Node 24 is required.
Lifecycle install scripts are disabled. The selected node_modules occupied about
576 MB in the first install; this is an observation on this environment, not a
capacity guarantee. Build warnings identify a circular worker chunk and oversized
entry assets; size/performance optimization remains open.

The completed build audit recorded 1,398 installed package versions and the
shipped asset hashes. The task-owned build `node_modules` directories were later
removed to relieve workspace disk pressure; static assets, copied notices,
sources, frozen lock and recorded evidence were retained. Runtime viewing does
not need those build directories. Rebuilding reinstalls the frozen graph before
auditing it; the audit command refuses to describe an absent installation as a
verified installed graph.

The unified local ingress serves assets at `/imaging-viewer/`. A real launch is
`/imaging-viewer/{sessionUUID}/viewer`; an HttpOnly cookie authorizes the backend
configuration and every DICOMweb request. The configuration endpoint is
`/api/care_imaging/viewer/{sessionUUID}/config.js`; the shared `app-config.js`
route resolves the UUID from the same-origin launch Referer and the backend still
validates the cookie and session. The data source namespace is
`@care-imaging/ohif-extension.dataSourcesModule.scopedDicomweb`.

Run the real integration proof with generated seed data and the local CARE
processes running:

```sh
.venv/bin/python viewer/upstream-build/proof.py
# Also reconstruct and verify every original frame and known phantom geometry:
.venv/bin/python viewer/upstream-build/proof.py --mpr
```

This performs real CARE login, obtains a real study-scoped viewer session, then
loads the actual built OHIF app through the unified ingress. Its assertions cover
nonuniform grayscale canvas pixels, successful frame retrieval, slice navigation,
zoom changing rendered pixels, temporary length create/clear, and absence of
unexplained UI/console/HTTP/external-network failures. The JSON result and screenshot
are saved only after those assertions pass. See
`artifacts/enterprise/care-modern-ohif-proof.json` and `care-modern-ohif.png` for
executed evidence. If the command fails, it writes failure artifacts and does not
produce a passing result. These tests do not establish diagnostic accuracy,
clinical calibration, modality conformance, or a performance SLO.

The MPR proof additionally checks SHA256 equality of all 16 actual browser WADO
multipart frame payloads against the original generated DICOM `PixelData`, volume
dimensions/spacing/origin/direction, known voxel values, nonuniform grayscale
pixels in each orthogonal viewport, and actual plane navigation. Its screenshot
is `artifacts/enterprise/care-modern-ohif-mpr.png`. The expiry test advances the
browser clock and verifies removal of visible canvases; backend expiry and
revocation must also pass their independent server-side tests.

For a running preview, set `OHIF_DIST` to an alternate output directory and
`OHIF_GRAPH_REPORT` to its separate audit output before building. The initial MPR
candidate was tested on loopback port 4175 against the real CARE API/session
gateway, then promoted with Linux `renameat2(RENAME_EXCHANGE)` while retaining
four old fingerprinted assets for already-open tabs. The actual port 3000 proof
then passed under the ingress's strict same-origin CSP without `unsafe-eval`.
The temporary 4175 harness was stopped. The candidate failure during a planned
7.345-second archive/web quiescence window remains recorded separately; the
viewer rejected the incomplete volume instead of displaying it as available.
