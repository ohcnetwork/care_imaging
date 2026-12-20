# Integrated local build review

This review records the earlier custom imaging workflow. The user subsequently
requested the simpler native CARE workflow in ADR 0009. Its screenshots, video,
test totals and performance measurements retain their original scope; they are
not evidence for the new default frontend or automatic middleware recovery.

The new package runs inside isolated, actual CARE backend/frontend hosts. It
does not replace an existing installation. All clinical records and images in
this workspace were generated for this task. Source-repository publication was
subsequently authorized; production deployment and clinical migration were not.

The review entry points are the [backend](../backend/README.md),
[frontend validation](../frontend/VALIDATION.md),
[current interoperability profile](conformance/current-profile.md),
[decision log](decision-log.md) and [limitations](limitations.md).
The actual API is the validated [OpenAPI contract](../contracts/openapi.yaml).

## Host and package boundaries

CARE base `cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0` and CARE FE base
`ce84840af1d125808d0f202285c530648d00da0b` remain untouched in their reference
directories. Generic fixes are separate ordered patches under
`host-changes/care/` and `host-changes/care_fe/`; their manifests pin the resulting
Git trees. They are local review artifacts, not published pull requests or a
claim of compatibility with a released host pair.

The independently installable MIT Python package, ESM federation artifact and
optional Linux edge package have distinct build/notice boundaries. Upstream
Orthanc/plugins, OHIF, Cornerstone and storage artifacts retain their licenses.
The modern OHIF build uses supported package/mode/extension configuration and a
frozen dependency graph without the known inference packages; upstream runtime
source is unchanged.

Separate CARE deployments use different databases, signing keys, archive
identities, PostgreSQL index databases, buckets and credentials. Identical
patient/accession/DICOM identifiers deliberately occur in both. This proves the
separate-deployment profile; it does not establish shared-runtime database
switching or a production service-identity boundary on this shared development OS.

## Executed evidence

| Check | Result and authoritative record |
|---|---|
| Final frozen CARE core | 3,004 tests passed in 400.332 s; [sanitized result and log hashes](evidence/care-core-local.json) |
| Backend package | 34 real CARE/PostgreSQL tests passed in 22.040 s; `artifacts/backend-final-tests.log`; validated schema, migration drift check and licensed wheel |
| Independent plugin security | 46 PostgreSQL/real-archive regression cases passed in 21.381 s; final network/browser records under `docs/evidence/integrated-security-local.json` |
| CARE frontend | 50 host tests, typecheck, zero lint errors and production build; exact four-patch replay in the FE series manifest |
| Remote frontend | Six focused tests, generated API types, typecheck/lint, federation/CSS/notice checks and production build; frontend validation record |
| Final CARE screens and entry points | [Ten real UI checks and screenshot hashes](evidence/care-frontend-local.json), including actual stack/MPR, mobile overflow, patient history, nullable clinical order and administration |
| Host source/clean-room boundary | 19 characterization tests; original reference worktrees unchanged; no excluded radiology repository imported |
| Local orchestration and chart | 23 safety/key-lifecycle/template checks passed after the CARE UI follow-up (`artifacts/operations-careui-final.log`); prepared `up` preserves healthy components and data |
| Maintained storage | [SeaweedFS local proof](evidence/seaweed-local.json), [archive isolation](evidence/seaweed-isolation.json), [guarded synthetic copy](evidence/seaweed-synthetic-copy.json), [CARE receipt/link audit](evidence/seaweed-care-audit.json) |
| Current-provider recovery | [113 original hashes, 84 receipts and captured clinical links restored into new resources](evidence/seaweed-restore-local.json); B unchanged; ciphertext tampering rejected |
| Storage capacity failure/recovery | [Bounded provider correction and same-original edge recovery](evidence/seaweed-capacity-recovery-local.json); all 252 existing originals kept identical hashes; operator retry required |
| Edge interoperability | [Declared Linux simulator roles and limitations](evidence/edge-local.json); real protocols do not establish equipment qualification or durable Storage Commitment |
| Viewer performance | [Measured workload and retained failures](performance-baseline.md): 1/10 actual authorized viewers on both CT sizes; [larger-case evidence](evidence/viewer-performance-20m.json) contains 44 sessions and 1,760 frame checks under the declared 8 GiB browser guard; no production latency/capacity promise |
| CARE UI follow-up | [Source and token comparison](discovery/care-ui-alignment.md), [federation decision](adr/0008-care-ui-and-react-sharing.md), [actual UI workflows/Staff/cache/MPR](evidence/careui-workflow-local.json); previous latency/expiry runs retain their earlier asset scope |
| Private demo signing | [Persistent tenant keys and verified rotation](evidence/private-signing-local.json); old access/refresh tokens rejected, fresh tenant-scoped viewing works; 16 focused checks |

Logs and originals are intentionally ignored under `artifacts/`; sanitized
evidence includes their hashes. Interrupted runs, rejected snapshot candidates
and guard-stopped benchmarks remain preserved separately and are excluded from
passing outcomes. Source characterization, runtime observations and unexecuted
production gates are kept distinct.

## Local operation

```sh
bash scripts/integration.sh status
bash scripts/integration.sh up
python scripts/apply_host_patches.py --check
```

The configured owner-only Cloud preview is on port 3000. Its private access note
is `artifacts/integration/demo-access.md`. The existing synthetic catalogue has
six explicitly configured CT activities; other imaging activities show an
unconfigured protocol and cannot enter acquisition by guessing modality.

`up` preserves healthy processes and data. The full clean-machine `setup` has
not been independently executed; component builds and prepared-runtime replay
are the demonstrated scope. See the [orchestration runbook](runbooks/integration.md).

## Remaining release gates

Clinical/operational owners must establish report signing and critical-results
policy, retention/residency, representative modality equipment and diagnostic
calibration. Production service identities, TLS/mTLS, encrypted edge custody,
Kubernetes/CNI enforcement, off-host/cluster-loss recovery, full artifact license
and vulnerability review, signed releases and independent security review remain
gates. Broad modality/transfer-syntax support, persistent SR/SEG annotations,
governed export/purge and cross-tenant exchange are not functioning features of
this build. The accepted image profile is bounded single-frame uncompressed CT.
