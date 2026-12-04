# ADR 0004: Pin upstream artifacts and bound the runtime proof

Status: accepted for synthetic M0; enterprise shipping pins unresolved.
Date: 2026-12-04.

## Archive

Select Orthanc as the only initial archive implementation behind a narrow typed
network interface. Do not implement a second backend, SQL adapter, raw bucket
adapter or custom PACS. DICOMweb supplies standard STOW/QIDO/WADO operations;
Orthanc REST supplies supported index/change/admin operations. Purge is a separate
capability with retention/hold safeguards, not a general admin proxy.

Enterprise candidate `orthancteam/orthanc:26.11.1` is pinned by registry digest in
[upstream review](../discovery/upstreams.md), with exact component releases. Its
local Docker extraction failed due to storage exhaustion. This image/profile was
**not run**; do not count packaging documentation as a provider/durability test.

The smaller official distribution selected for the local feasibility proof is:

`jodogne/orthanc-plugins:1.13.1@sha256:fcce4cfa93f6e98da82457a43c70b580b3ae6d07e9bbbcb837aee656309e03fa`

Its actual enabled plugin versions must be captured at runtime. This substitution
tests only synthetic single-archive interoperability with SQLite/filesystem.
It does not establish equivalence to the enterprise PostgreSQL+S3 image/profile.
See [runtime proof](../runtime-proof.md) for actual successful and failed commands.

Enterprise storage remains Orthanc-managed PostgreSQL index plus S3-compatible
object storage, one DB role/bucket/service identity per tenant. AWS and MinIO are
not declared supported until exact provider/version/configuration, failure modes,
hash checks and consistent independent restore are tested. No object lifecycle
expiration is applied to archive-managed live objects. Start one archive writer
per tenant and cap DB pools; scaling needs its own evidence.

## Viewer and no-AI requirement

Use upstream OHIF configuration/modes/extensions, with no viewer fork. Recent
OHIF includes `@cornerstonejs/ai` in its declared dependencies. Normal viewing
without an AI service does not satisfy the stricter no-AI-dependency requirement.

For M0 only, use the inspected older upstream artifact:

`ohif/app:v3.9.3@sha256:923bd7badd4b727adf4fea4d1fc02f825b005bc91e0e3715868c24695ba9dfc6`

Source commit `b7b53be671057e6fec1fd0055ed34882475d792e`; resolved Cornerstone3D
`2.2.20`. Its source lock lacks the inspected AI/ONNX/transformer package entries.
This bounded inspection does not replace complete artifact-level SBOM/security
review. The old amd64 build is not approved for clinical shipping. Select a
maintained no-AI upstream distribution or resolve the requirement explicitly
before advancing M1 viewer packaging; do not silently ship this old version.

## Security and acceptance boundary

The local same-origin stream proxy has a fixed generated-study allowlist, local
credentials and loopback-only HTTP ports. It is not CARE authorization and must
never serve patient data. M1 must implement a real tenant/user/archive/study-bound
session and authorize every metadata/frame/bulk/export request, with trusted
internal streaming and tested cache/URI/header behavior. The simplest adequate
ingress-based boundary is preferred to a new general-purpose service.

M0 supports only its generated single-frame monochrome CT Explicit VR Little
Endian profile. The experiment cannot validate MPR, quantitative accuracy,
compressed transfer syntaxes, modality networking, storage commitment, MPPS,
clinical report linkage, durability, benchmark workloads or security controls.
Upstream license/notice/source obligations remain separate from new MIT code.
