"""Fetch only pinned public hosts into fresh, read-only-reference checkouts.

No plugin installer, submodule update, host setup script or clinical service runs.
An existing checkout must match exactly and be clean; it is never reset/cleaned.
"""

import argparse
import json
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]


def git(path, *args):
    return subprocess.check_output(
        ["git", "-C", str(path), *args], text=True
    ).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    lock = json.loads((ROOT / "hosts.lock.json").read_text())
    args.destination.mkdir(parents=True, exist_ok=True)
    for name in ("care", "care_fe"):
        entry = lock[name]
        path = args.destination / name
        if path.exists():
            if git(path, "rev-parse", "HEAD") != entry["commit"]:
                raise SystemExit(f"Refusing to modify existing {path}: wrong commit")
            if git(path, "status", "--porcelain"):
                raise SystemExit(f"Refusing to modify existing {path}: working tree dirty")
        else:
            path.mkdir()
            git(path, "init", "--quiet")
            git(path, "remote", "add", "origin", entry["url"])
            git(path, "fetch", "--depth=1", "origin", entry["commit"])
            git(path, "checkout", "--detach", "--quiet", "FETCH_HEAD")
        # Release source is inspected with git show, never checked out over the
        # discovery tree. This is also required on a fresh CI checkout.
        if release := entry.get("release"):
            available = subprocess.run(
                ["git", "-C", str(path), "cat-file", "-e", release["commit"] + "^{commit}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            if available.returncode:
                git(path, "fetch", "--depth=1", "origin", release["commit"])
        print(f"{name}: {git(path, 'rev-parse', 'HEAD')}")


if __name__ == "__main__":
    main()
