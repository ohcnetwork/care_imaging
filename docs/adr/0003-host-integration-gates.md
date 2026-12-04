# ADR 0003: Use verified host contracts; propose gaps separately

Status: proposed M1 gates, no core patch applied.
Date: 2026-12-04.

## Decision and evidence

The backend plugin loader mounts `api/{plug}/` and installs each configured app.
Thus `care_imaging` can mount `/api/care_imaging/` if its package provides the
actual host-required app/URLs. It has not been installed. Permissions must use
CARE's real handler registration and object authorization, not a duplicate user
system. Read the pinned backend/frontend discovery reports for source references,
CI conventions and release-vs-develop differences.

ServiceRequest and DiagnosticReport are clinical sources of truth. Do not create
a fake order for an unmatched external study. Do not complete ServiceRequest on
an image timer, MPPS-completed event or archive callback. Quarantine ambiguous
patient/order mappings until authorized reconciliation.

No durable ServiceRequest lifecycle outbox contract was demonstrated. A proposed
generic core addition is a transactional lifecycle event with old/new status,
resource identity, actor and idempotency identity; insert it in the same DB
transaction, dispatch after commit, reconcile failures, never emit on rollback.
If signals are chosen instead, characterize all create/update/bulk/transaction
paths and implement reconciliation before claiming reliable delivery. Test
draft-to-active, repeated updates, rollback, worker crash and replay. Keep this
core change in its own review.

The inspected report update path does not demonstrate immutable final content,
versioned amendment, or clinical signature semantics. A generic reporting change
must establish these in core; plugin UI gates alone cannot protect core report
endpoints. Tests must attempt authorized direct PATCH/PUT of final content and
status, concurrent signing, repeated signing and amendments with actor/reason.
The expected result is immutable signed content and a distinct version with
provenance for a permitted amendment. Existing records require a separately
approved migration policy. No such migration is part of M0.

Frontend registration/routes must target one tested host contract. Existing
generic page/extension slots can host imaging pages; an absent inline ordering
or report workspace slot must be proposed as a generic typed extension point
with disabled-plugin and multiple-plugin tests. Do not manipulate host DOM,
hide controls with CSS or override clinical pages to bypass missing contracts.

## Release compatibility

Default-branch SHAs are frozen discovery snapshots, not a released compatibility
matrix. Latest release candidates are recorded separately. M1 must choose an
actual compatible release pair or explicitly approve separately reviewed core
changes, then run install/disable, migrations, regression and FE integration
tests. Until then no package metadata should claim supported CARE versions.
