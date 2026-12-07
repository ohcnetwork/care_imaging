# CARE Imaging engineering constraints

Start with the evidence and open gates in README.md and docs/limitations.md.
Keep each change independently reviewable. M0 remains historical evidence. The
user subsequently authorized the complete local CARE integration. Implementation
now proceeds on `m1-integrated-care`, with isolated host worktrees under
`/workspace/integration`; the original host reference trees stay unchanged.

On 2026-12-05 the user additionally requested matching the official CARE UI
design system and pushing the finished repository to their organization. This
authorizes source-repository publication after UI verification and a history
secret/data audit. It does not authorize production deployment or clinical data
migration. Preserve the previous evidence as its dated validation scope.

On 2026-12-07 the user narrowed the product to a small facility middleware and
CARE's native ServiceRequest, Procedure and DiagnosticReport flow. Work now
proceeds on `simplify-native-care-flow`. Keep the archive, custody and viewer
security boundaries, but do not introduce another clinical worklist, report
editor or procedure state machine in the default UI. Preserve historical code,
tables, data and evidence without destructive migrations. Routine configured
image transfers should be automatic; setup and genuine exceptions may require
operator attention. Native procedures are documented in CARE, never completed
merely because image upload succeeded.

- Do not access, copy, import, fork or depend on care_radiology,
  care_radiology_fe, care_radiology_dicom_enabler or care-ecosystem/Viewers.
- Host references are read-only, pinned, and outside this repository. Read their
  AGENTS.md/CLAUDE.md before working on the respective host.
- No patient data, production operations, deployment, push, public publication,
  or destructive operations without explicit user authorization.
- No speculative host API, tenant context, permissions or UI slots. New generic
  host changes live in separate host worktrees/commits with real regression tests.
- Do not run host plugin installers against existing deployments or change their
  plugin lists. Do not load host production databases or credentials.
- Use generated fixtures only. Keep runtime output under ignored artifacts/.
- Evidence must distinguish source characterization, runtime observation and
  untested design. Passing M0 tests does not imply M1 security or conformance.
- Run `python -m unittest discover -s tests/discovery -v` after discovery changes;
  see README.md for pinned host checkout and real runtime proof commands.
