# Local synthetic archive / upstream viewer proof

This is an M0 feasibility fixture, not a CARE plugin, a viewer-session authorization implementation, or a production deployment. It accepts **generated test data only**. It contains no real patient input, no order/report linking, no clinical claim, and no tenant isolation claim.

Run from the new monorepo:

```sh
./scripts/proof.sh
```

Prerequisites: Linux/amd64 (the selected OHIF image architecture; other platforms untested), Docker/Compose with the managed `/var/run/docker.sock` endpoint, `uv`, Python 3.12+, and an installed compatible `chromium` executable (or set `CHROMIUM_EXECUTABLE`). This run used system Chromium; the browser version is recorded in the evidence. Dependency hashes are locked in `requirements-proof.lock`. Container images are pinned by digest in `deploy/compose/synthetic.yaml`. Ports 8042 and 3000 must be free. The script installs only proof dependencies into `.venv`.

The command generates a deterministic 16-slice, 128 × 128 mathematical CT phantom (Explicit VR Little Endian), creates randomly generated local credentials with mode 0600 in ignored `artifacts/runtime/`, starts the two containers, uploads one small instance per STOW request, checks QIDO/metadata counts, verifies every WADO Part10 SHA256, checks frame bytes, and launches upstream OHIF with a same-origin data source. The browser probe requires successful frame responses and a nonuniform grayscale canvas of viewport size. Its screenshot and measured canvas values are saved under `artifacts/`. Browser network interception blocks nonlocal requests and records attempts that reach interception. The prebuilt upstream image attempts three optional Google font stylesheet loads, which CSP blocks before network interception; those failures and expected console messages are explicitly recorded. Rendering uses system fallback fonts. Unknown console errors, failed HTTP responses, uncaught exceptions, and caught error toasts fail the probe. Service workers are blocked during the probe.

Both host ports bind to loopback. Services share a dedicated Docker bridge. Egress is not restricted by this Compose fixture; browser tests independently reject external requests. Orthanc requires random Basic credentials, DICOM listening is disabled, and only its DICOMweb shared library is loaded. The viewer's local nginx proxy only allows GET requests under the one hardcoded synthetic Study UID. OHIF also requests scoped-study QIDO and an automatic patient-prior query; the fixture accepts only their exact supported parameter shapes and replaces every upstream QIDO query with the fixed Study UID. It rejects unknown/duplicate/mixed parameters and wrong identities. This lets OHIF populate its browser while returning only the single fixture; it does not demonstrate actual prior-study access. Broad QIDO and common administrative paths return 403; all Orthanc administrative requests still require Basic auth. This fixed test-study rule does not authenticate a CARE user or bind a tenant and **must not be repurposed as the production gateway**. The browser receives no archive credential. The fixture is not offered as a public preview.

Artifacts:

- `artifacts/synthetic/manifest.json`: provenance, deterministic identifiers, file sizes and SHA256s.
- `artifacts/archive-proof.json`: runtime versions and archive smoke results.
- `artifacts/viewer-proof.json`: browser version, frame requests, canvas values and elapsed local navigation/render observation.
- `artifacts/ohif-synthetic.png`: actual upstream OHIF screenshot of the phantom.

Stop the task-owned containers without deleting their synthetic volume:

```sh
env -u DOCKER_HOST -u DOCKER_CONTEXT -u DOCKER_TLS -u DOCKER_TLS_VERIFY -u DOCKER_CERT_PATH \
  docker --host=unix:///var/run/docker.sock compose -f deploy/compose/synthetic.yaml stop
```

The archive volume persists and repeated runs use identical SOP UIDs. The probe expects identical duplicate submission to return `AlreadyStored` with no added instances. No destructive cleanup is part of the proof command.

The pinned OHIF image entrypoint tries to regenerate nginx configuration. The fixture invokes its upstream nginx binary directly with the mounted configuration and runs the nginx master as container root so it can read the mode-0600 credential configuration. Its standard worker user remains nginx. Container-root startup, egress policy, resource limits and all enterprise hardening remain release work; no non-root deployment claim is made.

## Packaging limitation encountered

The first attempt to extract `orthancteam/orthanc:26.11.1` failed with `failed to register layer ... no space left on device` on this environment's VFS Docker storage driver. Its many layers caused excessive intermediate storage. No daemon configuration was changed. The fixture instead uses the smaller, upstream-documented `jodogne/orthanc-plugins:1.13.1` distribution with an immutable digest. Only `libOrthancDicomWeb.so` is enabled; unused bundled plugins are not runtime requirements. Enterprise OrthancTeam packaging, PostgreSQL, S3 and provider compatibility remain untested. The image source's plugin build can follow mainline; the immutable digest and observed runtime version are the proof contract.

OHIF 3.10 and later candidates reviewed declared `@cornerstonejs/ai`. The proof therefore uses upstream OHIF 3.9.3, whose reviewed source lock has no `@cornerstonejs/ai`, ONNX or transformers entries. This older image proves the rendering path only. It requires vulnerability/SBOM review or a documented current upstream build excluding AI dependencies before selection for clinical distribution. This task does not claim that dependency-name inspection is a complete SBOM or license audit.

## Deliberate evidence limits

SQLite + filesystem success and a successful HTTP store response are not verified enterprise custody or Storage Commitment. No PostgreSQL/S3, backup/restore, two-tenant deployment, ingestion quarantine, conflicting-SOP policy, malformed/oversized upload validation, signed session, CARE auth, report, MPPS/MWL, compressed transfer syntax, multiframe, MPR/3D, calibrated measurement or diagnostic validation is proven. Software WebGL and a 544 KB phantom are not the proposed workload benchmark. Only the checks in the executable probes and captured evidence can be claimed.

## Observed local evidence (2026-12-04 UTC)

The independently repeated full `./scripts/proof.sh` command exited 0. Its
[committed evidence snapshot](evidence/2026-12-04-local.json) preserves runtime
results, image pins, screenshot hash and local log hashes. Local raw logs are
`artifacts/proof-final.log` and `artifacts/discovery/final-source-probes.log`.

The successful revised run used Orthanc 1.13.1 and DICOMweb 1.24, with SQLite/filesystem. STOW accepted 16 generated instances, QIDO found one series and 16 instances, all 16 WADO Part10 SHA256s matched, individual frame PixelData matched, anonymous admin returned 401, and identical duplicate submission returned `AlreadyStored` without increasing the count. Total fixture size was 544,000 bytes.

The independently repeated OHIF 3.9.3 run in Chromium 156.0.8078.79 retrieved 16 successful frame responses and rendered a 1110 × 939 canvas with 218 sampled grayscale levels, minimum 0 and maximum 255. No HTTP errors, unknown console errors, uncaught exceptions or caught error toast remained. Three optional Google font requests were blocked by CSP and used fallback fonts. The measured 4.933 seconds from navigation to sampled canvas is one local software-WebGL observation, not a benchmark or SLO. Exact rerun values remain in the generated evidence.

The first render probe incorrectly missed OHIF's caught errors: broad query rejection produced an error toast even though the phantom rendered. Visual inspection found this; the probe now checks failed HTTP responses, console errors and visible error text. The query handling above corrected the synthetic fixture, and the revised screenshot was inspected again. This correction does not establish production viewer-session authorization.
