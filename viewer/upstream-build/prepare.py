"""Configure a disposable pinned OHIF source checkout; never patch runtime source."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

SOURCE_SHA = "164d3f6e5594978f4bea029b29dfc6f5f5677e22"
source = Path(sys.argv[1]).resolve()
config = Path(__file__).resolve().parent
actual = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
if actual != SOURCE_SHA:
    raise SystemExit(f"Expected upstream {SOURCE_SHA}; got {actual}")

# Workspace package selection is a build/dependency setting, not a source patch.
# All unselected upstream plugin packages are excluded from the resolved graph.
workspace = (source / "pnpm-workspace.yaml").read_text()
start = workspace.index("# Mirror")
workspace = "packages:\n" + "".join(f"  - {p}\n" for p in [
    "platform/app", "platform/core", "platform/ui", "platform/ui-next", "platform/i18n",
    "extensions/care-imaging", "modes/care-imaging",
]) + "\n" + workspace[start:]
workspace = workspace.replace("frozenLockfile: true", "frozenLockfile: false")
(source / "pnpm-workspace.yaml").write_text(workspace)
# A new isolated lock is required: retaining unused AI entries is not absence evidence.
lock = source / "pnpm-lock.yaml"
pinned_lock = config / "pnpm-lock.yaml"
if not pinned_lock.is_file():
    raise SystemExit("The reviewed CARE build lock is required")
shutil.copyfile(pinned_lock, lock)
for name, target in [("extension", "extensions"), ("mode", "modes")]:
    destination = source / target / "care-imaging"
    if destination.is_symlink():
        destination.unlink()
    if destination.exists():
        existing = json.loads((destination / "package.json").read_text())
        if not existing["name"].startswith("@care-imaging/"):
            raise SystemExit(f"Refusing to replace another package at {destination}")
    # Copy new plugin sources: symlinks outside the workspace make pnpm's frozen
    # local-dependency verification resolve relative links from the wrong root.
    shutil.copytree(
        config / name, destination, dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("node_modules", "dist", "__pycache__"),
    )
shutil.copyfile(config / "pluginConfig.json", source / "platform/app/pluginConfig.json")
root = json.loads((source / "package.json").read_text())
# No test browser downloads or optional telemetry install scripts are needed to build.
for name in ["cypress", "cypress-file-upload", "playwright-test-coverage", "@playwright/test"]:
    root.get("devDependencies", {}).pop(name, None)
root.pop("optionalDependencies", None)
root["devDependencies"].update({"dotenv": "16.6.1", "regenerator-runtime": "0.14.1"})
(source / "package.json").write_text(json.dumps(root, indent=2) + "\n")
(source / "version.txt").write_text("3.13.18-care-imaging\n")
(source / "commit.txt").write_text(SOURCE_SHA + "\n")
