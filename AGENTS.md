# CARE Imaging engineering constraints

Start with the evidence and open gates in README.md and docs/limitations.md.
Keep each change independently reviewable. M0 remains historical evidence. The
user subsequently authorized the complete local CARE integration. Implementation
now proceeds on `m1-integrated-care`, with isolated host worktrees under
`/workspace/integration`; the original host reference trees stay unchanged.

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
