# M0 discovery report

Date: 2026-12-04. Scope: first local review, no clinical implementation. The
requested architecture remains the roadmap. Source probes and the synthetic
interoperability experiment are different evidence classes.

## Outcome

The host has useful plugin registration, clinical ordering/reporting resources
and frontend routes, but several enterprise assumptions are not established.
M1 clinical expansion is stopped at these findings; no core source was silently
patched, and no old plugin was replaced or imported.

| Area | Evidence/result | Implication |
|---|---|---|
| Backend discovery | CARE `cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0`; eight source/method probes | `/api/{plug}/` exists, imaging can use `/api/care_imaging/`; no running imaging API |
| Frontend discovery | care_fe `ce84840af1d125808d0f202285c530648d00da0b`; eight source probes | `./manifest` ESM contract exists; release/develop router ABI differs |
| Clean-room boundary | Three repository checks | No clinical scaffold or excluded source in executable manifests/scripts; source fetching limited to two host URLs |
| Fresh-checkout reproduction | `scripts/fetch_hosts.py artifacts/fresh-host-references`; 19 probes pass against those references | Pins and release-source fetch work without pre-existing host clones |
| Tenant context | No verified resolver/router/auth binding/worker context in inspected source | Initial design is isolated CARE deployments and workers per tenant; not a runtime isolation pass |
| Reports | Actual selected host method bodies authorize/save changed final conclusion with permitted-user infrastructure doubles | Method-level report integrity gap; proposed real CARE regression unrun; core version/signing semantics need separate review |
| Order lifecycle | No demonstrated transactional order outbox contract | Separately review event hook or post-commit signal/outbox + reconciliation design |
| FE extension | Current action slot is in report item; released candidate lacks it | Separate generic order-level slot proposal; no DOM/override workaround |
| Viewer | Recent releases declare Cornerstone AI package | Older upstream release used for M0 only; maintained no-AI shipping baseline unresolved |
| Runtime experiment | Independently repeated `./scripts/proof.sh` exited 0: 16 STOW, 16 exact WADO hashes, frame bytes match, real OHIF render with no caught error toast; optional fonts blocked | A synthetic render is not host integration, security, clinical accuracy or durability acceptance |

Source logs are under ignored `artifacts/discovery/`; the committed tests and exact
pins reproduce them. No GitHub Actions run is claimed; local commands passed.
The [committed local evidence](evidence/2026-12-04-local.json) captures exact runtime
versions, image pins, results and hashes; [runtime proof](runtime-proof.md) records
failed packaging/startup assumptions and the corrected viewer query fixture.
One early fresh-checkout test was started before its fetch finished and failed
for missing release objects; after fetch completed, all 19 passed. CI sequences
fetch then tests. This was a harness invocation error, not a host contract failure.

## Deliverables and proposed changes

ADRs 0001–0004 describe source/ownership, tenant isolation, host integration gates
and archive/viewer selection. [Threat model](security/threat-model.md),
[API draft](architecture/api-draft.md), [conformance matrix](conformance/initial-matrix.md),
[decision log](decision-log.md) and [limitations](limitations.md) separate proposed
contracts from tested behavior. The CI workflow fetches exact read-only references
and runs the characterization tests; it does not pretend to test a clinical plugin.

The backend proposal protects final report content and defines the additional
clinical policy needed for versioned amendments and signatures. The frontend
proposal is an additive generic order action slot independent of reports. Core
patches/remote PRs are not included here. User permission to consider them is
recorded; they need concrete separate implementation review after selecting a
host baseline, not a silent edit to these reference checkouts.

## Review sequence before M1

1. Select a released CARE/FE pair, inspect that pair and reproduce install/disable,
   migrations and relevant/full host regression conventions in isolated synthetic
   environments. Do not infer release support from moving default branches.
2. Review the generic reporting and event integration proposals, clinical signing
   policy, FE slot and catalogue category conversion concern. Prove each with real
   host tests; keep changes independently reviewable.
3. Resolve maintainable no-AI viewer packaging and distribution licenses/SBOM.
   Validate the chosen PostgreSQL/S3 profile rather than extending filesystem
   proof results to enterprise storage.
4. Implement the small tenant-bound clinical slice with real permission/session/
   streaming controls, followed by two independently configured stacks using
   identical identifiers and adversarial access tests. Only then claim M1.

Retention/residency, provider/hardware selection, signature policy, SLOs and clinical
validation remain decisions requiring stakeholders and measured evidence. No
cross-tenant sharing, AI, external processing account, speculative archive backend
or modality/edge implementation has been introduced.
