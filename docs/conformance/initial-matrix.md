# Initial conformance and validation matrix

M0 discovery, 2026-12-04. This is an evidence inventory and test plan, not a DICOM conformance statement or certification. The runtime proof's saved logs/results are authoritative for executed rows. Upstream documentation alone cannot pass an acceptance gate.

| Area | Candidate component / profile | Current evidence | Remaining gate |
| --- | --- | --- | --- |
| DICOMweb STOW-RS | `jodogne/orthanc-plugins:1.13.1`, runtime core 1.13.1 + DICOMweb 1.24, Explicit VR LE CT | Runtime proof observed STOW of 16 generated instances; Orthanc Team 26.11.1 image could not be extracted | Check durable receipt and identical/conflicting SOP policy in application ingestion |
| QIDO-RS study/series/instances | Same fallback | Runtime proof observed one series and 16 instances | Tenant/study-scoped authorization, deny broad QIDO |
| WADO-RS metadata and frames | Same fallback | Runtime proof observed metadata and exact frame bytes | Content negotiation, range/multipart, cancellation, PHI caching, URI rewrite |
| Original DICOM retrieval | Same fallback | Runtime proof observed byte-identical retrieval of all 16 instances | Hash after restart and index/object restore; original provenance policy |
| Rendering | OHIF 3.9.3 / Cornerstone3D 2.2.20, synthetic CT | Revised real frame/canvas proof passed (16 frame responses, 218 grayscale levels); caught error fixed in synthetic scoped-QIDO fixture; three optional external font loads blocked by CSP and documented. Older build is not shipping-approved | Maintained no-AI build decision, security/SBOM, orientation/windowing/calibration review |
| Compressed / multiframe / other modalities | No validated profile | Not tested | Lawful fixtures for each syntax/SOP/modality and visible unsupported state |
| MPR / 3D / priors / SR / SEG / PR | No validated profile | Not tested | Known geometry and interoperability/round-trip tests |
| PostgreSQL index | Upstream plugin 11.0 | Upstream release/build manifest only | Pin database image/provider, real index persistence/restart/restore/failure tests |
| S3 storage | Upstream AWS S3 plugin 2.5.4 | Upstream documents MinIO endpoint support | Pin provider; bucket credentials/isolation, original hash, durability, recovery, backup/hold tests |
| C-ECHO / C-STORE | Orthanc core | Upstream documented only | M3 DCMTK/pynetdicom simulator, representative equipment, TLS/network policy |
| MWL C-FIND / REST worklists | Upstream Worklists 1.0.0 | Upstream source/license documented only | M3 station/issuer/timezone/cancellation/offline tests; no draft orders |
| Storage commitment | Core async Push Model SCU/SCP | Upstream default checks index presence/class; SCU report state RAM-only | M3 actual N-ACTION/N-EVENT-REPORT plus object loss/restart/recovery and durable custody policy |
| MPPS | No supported selection | Gap; not tested | Small upstream-supported/pynetdicom integration contract proposal then simulator/hardware testing |
| IHE Scheduled Workflow | No completed integration | Mapping proposed only | Actor/transaction mapping after MWL, order, MPPS, acquisition and report evidence |
| Tenant isolation | Separate CARE runtime and archive per tenant proposed | Host discovery separate; runtime proof is not CARE isolation | M1 identical patient/accession/UID concurrent tests through all APIs/jobs and gateway |
| Viewer access policy | CARE session + private gateway proposed | Not implemented by upstream viewer/archive | M1 token/cookie binding, revocation, study membership, SSRF/routes/method bypass tests |
| Regulatory/diagnostic use | None | No clinical validation or certification | Independent security and clinical validation plus applicable assessment |

Any upstream capability not exercised here remains unvalidated for CARE Imaging. Do not infer complete enterprise modality support, compliant storage commitment, diagnostic accuracy, SLA/RPO/RTO, or secure multi-tenancy from a synthetic upload/render demonstration.
