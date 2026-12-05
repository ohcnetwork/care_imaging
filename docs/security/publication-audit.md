# Source publication audit

The [audit record](../evidence/source-publication-audit.json) identifies the
reviewed Git refs, reachable-history counts, working-tree snapshot, commands and
log/report hashes. This is an internal review for the authorized external push to the existing
private repository. The audit performs no repository write or visibility change.
It does not approve a clinical deployment, certify the software or clear distribution of
built containers, codecs or a complete workstation bundle.

## Coverage and findings

The audit enumerates every Git-reachable blob and commit/tag object across all
refs, including file versions removed from the current tree. It separately scans
publishable current files, including non-ignored additions. Ignored runtime
outputs, private credentials, dependency installations and built artifacts are
not publication inputs.

Two complementary checks run:

- Official Gitleaks **8.30.1**, with its default rule set, all refs, full history,
  decoding depth 20, archive depth 3, ignored allow-comments and fully redacted
  JSON/log output. The upstream release archive checksum is verified; separate
  release-signature verification is not claimed.
- [A read-only local auditor](audit_publication.py), which compares known generated
  passwords, signing keys, captured JWTs and their encodings in memory, checks
  private-key/token patterns and inventories binary/artifact paths. It writes no
  secret values or secret-value hashes. Its exit status means the audit ran;
  findings require review and are not automatically approved.

The one Gitleaks alert in the original implementation history is a source-file
SHA256 in `docs/evidence/integrated-security-local.json`, introduced by
`03dcee7225924a015bdb0b8e4a89a69d39dd6b24`. The value was independently verified
against the referenced `tests/security/test_imaging_api.py` bytes at that commit.
It is recorded as a reviewed false positive, without a broad suppression rule.

Exact-match hits for fixed S3 access identifiers are reviewed separately from
passwords and secret keys. Those identifiers already occur as synthetic
source labels; their authentication secrets remain private. The local database
profile also intentionally documents disposable synthetic development passwords.
Neither profile is a production credential convention.

Previously documented Django lab signing defaults were active in the preview.
Before publication, the runtime was changed to private distinct per-tenant key
files with restrictive permissions and fail-closed loading. Old access/refresh
JWTs were rejected after rotation and fresh authorization was verified. See
[the separate runtime evidence](../evidence/private-signing-local.json). Historical
lab defaults are retained as reviewed obsolete examples; the audit does not
claim they never appeared in source.

No runtime DICOM, image captures, database dumps, dependency installations or
built application archives belong in this source history. The only reviewed
binary-source exception is the exact pair of unmodified Latin WOFF2 font assets
listed in the [font manifest](../../viewer/upstream-build/fonts/manifest.json).
Their bytes and accompanying OFL texts were compared with the official pinned
Fontsource packages installed by the CARE host.

The audit restored exact frozen host MIT notices to both
[CARE](../../host-changes/care/UPSTREAM-LICENSE) and
[CARE frontend](../../host-changes/care_fe/UPSTREAM-LICENSE) source-patch bundles.
Their READMEs identify the source commits. CARE UI/shadcn and font notices remain
separate from CARE Imaging's MIT grant. Upstream Orthanc/plugins, OHIF,
Cornerstone and dependency artifacts retain their own licenses; complete binary
and container notice/source obligations remain release gates.

## Reproduction

Use a fresh private audit output directory. These commands never print generated
secret values. Run again after source changes and immediately before publication.
A scanner finding or unexpected binary requires review; do not interpret an exit
code of 1 as a clean result or silently suppress new findings.

Install the pinned Linux x64 tool from its official release, retaining the archive
and checksum output under ignored `artifacts/`:

```sh
umask 077
imaging_audit_dir=artifacts/publication-audit
mkdir -p "$imaging_audit_dir/bin"
chmod 700 "$imaging_audit_dir"
curl -fL https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz -o "$imaging_audit_dir/gitleaks_8.30.1_linux_x64.tar.gz"
printf '%s  %s\n' 551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb "$imaging_audit_dir/gitleaks_8.30.1_linux_x64.tar.gz" | sha256sum --check
tar -xzf "$imaging_audit_dir/gitleaks_8.30.1_linux_x64.tar.gz" -C "$imaging_audit_dir/bin" gitleaks
chmod 700 "$imaging_audit_dir/bin/gitleaks"
```

Scan all reachable history and known private generated values:

```sh
python docs/security/audit_publication.py --output artifacts/publication-audit/custom-report.json
env -u GITLEAKS_CONFIG -u GITLEAKS_CONFIG_TOML artifacts/publication-audit/bin/gitleaks git . --log-opts='--all --full-history' --ignore-gitleaks-allow --max-decode-depth 20 --max-archive-depth 3 --redact=100 --no-banner --no-color --report-format json --report-path artifacts/publication-audit/gitleaks-history.json > artifacts/publication-audit/gitleaks-history.log 2>&1
```

The local auditor defaults to `artifacts/` for private comparison inputs. A fresh
clone does not contain those values. Use `--secret-root` for an authorized local
private fixture directory; a scan with an empty catalog does not establish exact
matching against deployed credentials. The independent scanner still covers
unknown token formats recognized by its rules.

For a separate working-tree scan, copy only publishable files into a **new**
snapshot, preserving no stale files from an earlier scan:

```sh
export IMAGING_AUDIT_SNAPSHOT="$(mktemp -d artifacts/publication-audit/publishable.XXXXXX)"
python - <<'PY'
import os
from pathlib import Path
import subprocess
root = Path.cwd()
out = Path(os.environ['IMAGING_AUDIT_SNAPSHOT'])
paths = subprocess.check_output(['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z']).split(b'\0')
for item in paths:
    if not item:
        continue
    path = Path(item.decode())
    source = root / path
    if source.is_symlink():
        raise RuntimeError('Review a publishable symlink before scanning')
    if source.is_file():
        target = out / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
PY
env -u GITLEAKS_CONFIG -u GITLEAKS_CONFIG_TOML artifacts/publication-audit/bin/gitleaks dir "$IMAGING_AUDIT_SNAPSHOT" --ignore-gitleaks-allow --max-decode-depth 20 --max-archive-depth 3 --redact=100 --no-banner --no-color --report-format json --report-path artifacts/publication-audit/gitleaks-working.json > artifacts/publication-audit/gitleaks-working.log 2>&1
```

A generated, nonfunctional fixture repository additionally checked scanner
sensitivity: raw and Base64 values deleted from its current tree were found in
history, and Gitleaks identified a deleted GitHub-shaped test token. That fixture,
its private values and its logs remain ignored.

## Practical limits

Matching known local values does not enumerate credentials outside the selected
private input directory. Decoding and archive traversal are bounded. No scanner
can prove the absence of every unknown secret or determine whether arbitrary
clinical prose is real. Fixture provenance, source review and the explicit
binary/path inventory complement the token checks. Unreachable/reflog-only Git
objects are outside normal source-push scope. Source publication does not change
the clinical, isolation, operational or artifact-distribution gates in
[limitations](../limitations.md).
