"""Private test-only worker for an actual SIGKILL/restart protocol boundary check."""

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "edge/src"))
from care_imaging_edge.mwl import start_mwl

server = start_mwl(
    state_dir=Path(sys.argv[1]),
    station_aet="CARE_SYNTH",
    host="127.0.0.1",
    port=4244,
    ae_title="CARE_WORKLIST",
    allowed_calling_aets=["CARE_SYNTH"],
    allowed_cidrs=["127.0.0.1/32"],
    upstream_host="127.0.0.1",
    upstream_port=4243,
)
print("ready", flush=True)
try:
    while True:
        time.sleep(1)
finally:
    server.shutdown()
