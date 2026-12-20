# Native CARE browser workflow

Start with the [native workflow guide](native-workflow.md) to prepare a
generated CARE order and transfer its study through the facility middleware.
Use only the isolated loopback deployments. The test updates the Procedure,
approves a report and completes the synthetic ServiceRequest.

After the relay verifies the upload, run the browser test from the repository
root with the matching fixture and receipt.

```sh
.venv/bin/python -m playwright install ffmpeg
.venv/bin/python tests/e2e/native_workflow.py \
  --fixture artifacts/native/source-a.json \
  --relay artifacts/native/relay-a.json \
  --output artifacts/native/workflow
```

The test signs in before recording and transfers session state in memory.
It uses real CARE authentication, clinical resources, archive receipts and
OHIF frames. Results are written to `artifacts/native/workflow/result.json`.

On success, the `video/` subdirectory contains `walkthrough.webm`,
`walkthrough.vtt` and `video-recording.json`. A failed run produces
`walkthrough-failed.webm`.

To convert a successful recording for browser playback, preserve the raw WebM.

```sh
cd artifacts/native/workflow/video
ffmpeg -i walkthrough.webm \
  -c:v libx264 -pix_fmt yuv420p -crf 20 -preset medium \
  -movflags +faststart -an care-imaging-workflow.mp4
ffmpeg -v error -i care-imaging-workflow.mp4 -f null -
```

Review the result and representative frames. Keep recordings, screenshots,
credentials and browser state out of Git. The [native workflow evidence](../../docs/evidence/native-care-local.json)
and [earlier custom workflow evidence](../../docs/evidence/careui-workflow-local.json)
describe separate test runs.
