# Separate CARE proposal: final DiagnosticReport integrity

Status: proposed, no core changes or installed-host tests performed.
Discovery target: CARE `cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0`.
This is a generic clinical reporting constraint, independent of imaging.

## Concrete problem

An authorized writer may update `conclusion`, `note`, `category`, `code`, and
status on a final report. `DiagnosticReportViewSet.authorize_update` checks
write access; `EMRUpdateMixin.perform_update` saves. Final observation upsert
has a guard, but report content has no corresponding guard. Global JSON history
does not establish an immutable signed report version.

M0 executes these two unchanged host method bodies with infrastructure doubles
in `tests/discovery/test_backend_contract.py`, proving their method behavior.
The proposed host API regression file is
[`test_diagnostic_report_final_content.py`](test_diagnostic_report_final_content.py).
It remains unexecuted and should fail on the discovery revision; this prediction
must be checked using the host test environment before implementation.

## Small first core change

Implement a dedicated report update operation that loads and locks persisted
state inside one DB transaction before checking final status and saving. Block
changes to final content and status demotion across PATCH, PUT, batch/import,
and observation update paths. Keep ordinary registered/partial/preliminary
edits and current authorization rules. Do not infer the previous status from an
already deserialized/mutated instance or protect only the frontend.

The scope and exact server error mapping require core maintainers' review.
Proposed tests use CARE's existing validation error convention (400).

## Acceptance tests in an isolated host worktree

Recommended target:
`care/emr/tests/test_diagnostic_report_final_content.py`.

```sh
make test path="care.emr.tests.test_diagnostic_report_final_content"
make test path="care.emr.tests.test_diagnostic_report_api"
make checkmigration
make test
```

Required observations:

- A permitted writer, including superuser, cannot change final conclusion,
  clinical note/code/category, or demote status; persisted version unchanged.
- Permitted preliminary edits still succeed; unauthorized edits fail as before.
- Direct observation CRUD and report upsert cannot bypass final immutability.
- Two concurrent finalize/edit requests serialize; no post-final content wins.
- A no-op retry is either idempotently accepted or consistently rejected under
  a documented policy without changing author/signature/version evidence.

The stored proposal contains the first two final-content regression cases only;
the other cases require the maintained core change and actual host execution.

## Subsequent clinical policy and versioning work

A content guard does not implement signing or amendments. Core must separately
define who may sign, which authentication constitutes a signature, retained
author/time/content digest, immutable prior versions, amendment/correction reason
and replacement relationships, and communicated-results behavior. Add versioned
amend/correct APIs and concurrency/permissions tests once clinical stakeholders
approve that policy. Imaging links should reference report/version evidence
without duplicating or becoming an alternate authority for report content.

Until these are implemented and tested, M1 cannot claim immutable signed final
reports, amendments, or a complete report verification workflow. No permission
override registered by the imaging plugin should silently reinterpret all core
diagnostic reporting policy.
