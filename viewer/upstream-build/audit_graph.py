"""Fail closed on inference dependencies in the installed graph and shipped assets."""
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

source = Path(sys.argv[1]).resolve()
if not (source / "node_modules/@cornerstonejs/core/package.json").is_file():
    raise SystemExit("Install the frozen build dependencies before auditing the installed graph")
expected_sha = "164d3f6e5594978f4bea029b29dfc6f5f5677e22"
actual_sha = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
if actual_sha != expected_sha:
    raise SystemExit("The upstream source revision changed")
build_settings = {"package.json", "pnpm-workspace.yaml", "pnpm-lock.yaml",
                  "platform/app/pluginConfig.json", "version.txt", "commit.txt"}
changed = subprocess.check_output(["git", "-C", str(source), "diff", "--name-only"], text=True).splitlines()
if set(changed) - build_settings:
    raise SystemExit(f"Upstream runtime source was changed: {set(changed) - build_settings}")
dist = Path(os.environ.get("OHIF_DIST", source / "platform/app/dist")).resolve()
forbidden = re.compile(r"@cornerstonejs/ai|onnxruntime|@xenova/transformers|@huggingface/transformers|@tensorflow/", re.I)
lock = source / "pnpm-lock.yaml"
matches = forbidden.findall(lock.read_text())
if matches:
    raise SystemExit(f"Inference dependencies in resolved lock: {sorted(set(matches))}")
packages = {}
for package_json in (source / "node_modules").rglob("package.json"):
    folder = package_json.parent
    if not (folder.parent.name == "node_modules" or
            (folder.parent.name.startswith("@") and folder.parent.parent.name == "node_modules")):
        continue
    try:
        package = json.loads(package_json.read_text())
    except (ValueError, OSError):
        continue
    name = package.get("name", "")
    if forbidden.search(name):
        raise SystemExit(f"Forbidden installed package: {name}")
    if name and package.get("version"):
        packages[f"{name}@{package['version']}"] = True
if not (dist / "index.html").is_file():
    raise SystemExit("Viewer was not built")
assets = []
for asset in sorted(dist.rglob("*")):
    if not asset.is_file():
        continue
    relative = str(asset.relative_to(dist))
    if forbidden.search(relative) or relative == "sw.js":
        raise SystemExit(f"Forbidden inference/service-worker artifact: {relative}")
    if asset.suffix in {".js", ".json", ".html"} and forbidden.search(asset.read_text(errors="replace")):
        raise SystemExit(f"Forbidden inference identifier in built asset: {relative}")
    assets.append({"path": relative, "bytes": asset.stat().st_size,
                   "sha256": hashlib.sha256(asset.read_bytes()).hexdigest()})
result = {"upstream": "OHIF/Viewers", "sha": "164d3f6e5594978f4bea029b29dfc6f5f5677e22",
          "version": "3.13.18", "cornerstone": "5.6.8",
          "lock_sha256": hashlib.sha256(lock.read_bytes()).hexdigest(),
          "installed_packages": sorted(packages), "assets": assets,
          "forbidden_matches": [], "scope": "Known inference packages/identifiers; not a full license or security review"}
result["upstream_changed_files"] = changed
result["upstream_runtime_source_changes"] = []
print(json.dumps(result, indent=2))
