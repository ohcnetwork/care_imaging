# Local CARE browser journeys

These scripts accept only the generated, loopback CARE integration profile.
They use actual CARE authentication, clinical resources, uploads, archive
receipts and UI controls. No endpoint or image response is mocked.

To record the ordered walkthrough after the local integration is ready:

```sh
.venv/bin/python -m playwright install ffmpeg
.venv/bin/python tests/e2e/integrated_workflow.py \
  --seed artifacts/integration/seed-a.json \
  --output artifacts/demo/recording \
  --record-video
```

Authentication happens in a browser context without recording. Its browser
storage state transfers only in memory to a fresh recording context; passwords
are never typed on camera and the state is not written to a file. Both contexts
use `Asia/Kolkata`. The recording starts in CARE at 1440 × 1000, uses the real
ordered workflow, and adds paced CT stack/MPR navigation scenes after QC. It creates a
fresh synthetic clinical order and study, preserving earlier runs.

On success the ignored output directory contains `walkthrough.webm`,
`walkthrough.vtt` with observed step timestamps, and `video-recording.json`
with authentication safeguards, geometry checks and the video SHA256. The
raw recorder output remains in `raw-video/`. A failed run is labeled
`walkthrough-failed.webm`; do not present it as a successful demonstration.

For browser playback, preserve the raw WebM and convert without speed changes:

```sh
ffmpeg -i artifacts/demo/recording/walkthrough.webm \
  -c:v libx264 -pix_fmt yuv420p -crf 20 -preset medium \
  -movflags +faststart -an artifacts/demo/care-imaging-workflow.mp4
ffmpeg -v error -i artifacts/demo/care-imaging-workflow.mp4 -f null -
```

Review representative actual frames as well as the successful test result.
Videos, screenshots, private synthetic credentials and browser state are not
repository publication artifacts. The committed control-verification summary
is [careui-workflow-local.json](../../docs/evidence/careui-workflow-local.json).
