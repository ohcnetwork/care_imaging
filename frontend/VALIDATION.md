# Verify the imaging remote

Run the [frontend checks](README.md#build-and-serve) before testing inside
CARE. Use synthetic studies and a report-enabled order with an encounter.

1. Open **View images** and confirm the patient and study match the order.
2. Open **Report** beside the scan. Enter findings, save a draft and reopen it.
3. Mark two different images. Insert both into the draft, pair the figures
   and check their captions and placement in the preview.
4. Use **Open source image** to check each saved frame and its annotations.
5. Verify that read-only users cannot attach images. Close the viewer and
   confirm the previous session can no longer fetch the study.

The [historical validation record](https://github.com/ohcnetwork/care_imaging/blob/2f1050ff58aa5a07a4521f43ce6018d0fb265a7d/frontend/VALIDATION.md)
covers earlier builds, including the standalone worklist.
