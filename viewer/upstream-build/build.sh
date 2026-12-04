#!/usr/bin/env bash
set -euo pipefail
config_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo_dir=$(cd "$config_dir/../.." && pwd)
source_dir=${OHIF_SOURCE:-/workspace/integration/ohif-upstream}
if [[ ! -d "$source_dir/.git" ]]; then
  git clone --depth 1 --branch v3.13.18 https://github.com/OHIF/Viewers.git "$source_dir"
fi
python "$config_dir/prepare.py" "$source_dir"
cd "$source_dir"
npm exec --yes --package=pnpm@12.23.0 -- pnpm install --frozen-lockfile --ignore-scripts
cd platform/app
OHIF_SOURCE="$source_dir" NODE_ENV=production PUBLIC_URL=/imaging-viewer/ \
  OHIF_DIST="${OHIF_DIST:-$source_dir/platform/app/dist}" \
  NODE_OPTIONS=--max-old-space-size=6144 \
  "$source_dir/node_modules/.bin/rspack" build --config "$config_dir/rspack.config.cjs"
mkdir -p "$repo_dir/artifacts/enterprise"
python "$config_dir/audit_graph.py" "$source_dir" > "${OHIF_GRAPH_REPORT:-$repo_dir/artifacts/enterprise/ohif-no-ai-graph.json}"
