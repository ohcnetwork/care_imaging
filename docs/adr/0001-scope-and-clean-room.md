# ADR 0001: M0 boundary, ownership and clean-room source

Status: accepted for discovery; clinical implementation gated.
Date: 2026-12-04.

## Context

CARE Imaging is new independently maintained code. Existing plugins, clinical
records and host checkouts must remain untouched. The requested enterprise
features are a roadmap, not evidence of current behavior. The first change must
prove host contracts and image interoperability before creating the full tree.

## Decision

Use a small modular monolith in a local `care_imaging` monorepo. Reserve Python
package `care_imaging` and remote slug `care_imaging_fe`; organization/package
availability is unverified. Backend and frontend will be independent artifacts
only after install/disable compatibility is tested. Do not create an organization
repository or publish artifacts during M0.

CARE remains authoritative for clinical identity, ServiceRequest, DiagnosticReport,
access policy and workflow. Orthanc owns image hierarchy, archive identifiers,
networking and storage. Use only its documented network interfaces. OHIF remains
upstream, configured rather than forked; Cornerstone supplies rendering. No
custom PACS, direct SQL/object-key access, S3-to-browser path or AI dependency.
No additional backend, edge agent, microservice, Helm or clinical UI is scaffolded
merely because it appears in the long-term specification.

The allowed source set is CARE/core FE, official Orthanc/OHIF/Cornerstone and
well-maintained dependencies. The four excluded radiology repositories must not
be fetched, imported or used for implementation. Reading host extension loader
source is permitted; executing installed third-party plugins is not needed here.

New original code is MIT. Upstream images/assets retain their own licenses;
this license does not relicense Orthanc or plugins. Shipping a distribution
requires component notices, corresponding-source/offer review where applicable,
SBOM and license/vulnerability review. See upstream discovery.

## Consequences and gates

M0 source probes are characterization tests. The local synthetic viewer proof is
an interoperability experiment, not a secure CARE workflow. No clinical or
tenant-isolation claim follows from it. Findings and failed assumptions go in
the decision log and limitations list. M1 starts only after separately reviewing
generic host gaps and agreeing a released compatibility baseline; it must add
real authz and isolation tests before exposing clinical data.
