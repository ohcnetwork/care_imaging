#!/usr/bin/env python3
"""Create isolated pinned host worktrees and apply the reviewed local patch series.

Existing edits are refused, never reset. The original host source trees stay at
their discovery revisions. Exact resulting Git trees are verified independently
of commit timestamps and local committer identities.
"""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def git(path, *args):
    return subprocess.check_output(["git", "-C", str(path), *args], text=True).strip()


def apply(name, integration, check_only):
    series_dir = ROOT / "host-changes" / name
    series = json.loads((series_dir / "series.json").read_text())
    reference = ROOT.parent / "host-references" / name
    target = integration / name
    if target.resolve() == reference.resolve():
        raise RuntimeError("Refusing to patch the read-only reference checkout")
    if not target.exists():
        if check_only:
            raise RuntimeError(f"Missing isolated {name} worktree")
        target.parent.mkdir(parents=True, exist_ok=True)
        # The reporting integration can advance independently of the frozen
        # discovery checkout. Never retarget that checkout or its worktrees.
        host = json.loads((ROOT / "hosts.lock.json").read_text())[name]
        base = series["base_commit"]
        if base == host["commit"]:
            git(reference, "worktree", "add", "--detach", str(target), base)
        else:
            with tempfile.TemporaryDirectory(dir=target.parent) as staging:
                git(staging, "init", "--quiet")
                git(staging, "fetch", "--no-tags", "--depth=1", host["url"], base)
                git(staging, "checkout", "--quiet", "--detach", base)
                Path(staging).rename(target)
    if git(target, "status", "--porcelain"):
        raise RuntimeError(
            f"Refusing to change dirty {name} worktree; preserve and review its edits"
        )
    tree = git(target, "rev-parse", "HEAD^{tree}")
    if tree == series["integration_tree"]:
        print(f"{name}: verified integration tree {tree}")
        return
    if check_only:
        raise RuntimeError(f"{name}: tree does not match the reviewed patch series")
    if git(target, "rev-parse", "HEAD") != series["base_commit"]:
        raise RuntimeError(f"Refusing to patch unexpected {name} revision")
    patches = [str(series_dir / patch) for patch in series["patches"]]
    git(
        target,
        "-c",
        "user.name=Codex",
        "-c",
        "user.email=codex@local.invalid",
        "am",
        *patches,
    )
    tree = git(target, "rev-parse", "HEAD^{tree}")
    if tree != series["integration_tree"]:
        raise RuntimeError(
            f"{name}: applied tree differs from the reviewed integration tree"
        )
    print(f"{name}: applied and verified {len(patches)} patches, tree {tree}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--integration", type=Path, default=ROOT.parent / "integration")
    parser.add_argument("--host", choices=["care", "care_fe"])
    args = parser.parse_args()
    for name in [args.host] if args.host else ["care", "care_fe"]:
        apply(name, args.integration.resolve(), args.check)


if __name__ == "__main__":
    main()
