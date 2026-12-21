# CARE Imaging frontend

The `care_imaging_fe` remote adds **View images** to CARE's service request
header through `ServiceRequestActions`. CARE provides the order, patient and
facility IDs and read-only state. The action checks those IDs against the
imaging API response before showing the study.

An order with one available study opens directly. With several available
studies, users choose one. Procedure association is optional and limited to
the same encounter. CARE owns procedure documentation and report approval.

## Reporting beside the viewer

CARE can supply [`renderReport`](src/features/native/reportPanel.ts) to show
its editor, observations and preview next to the study. Enable reports or
observations on the activity definition and use an order with an encounter.

**Add to report** attaches a marked image to a preliminary report. The plugin
passes the attachment ID, report ID, caption and optional heading to the
editor. CARE acknowledges the insertion. **Open source image** restores the
saved view for a figure from the current study. Without `renderReport`,
clinicians can still view studies and attach images to eligible drafts.

## Optional CareAI in the preliminary report

The viewer, manual marks and CARE reporting work without AI. Leave the
[deployment policy](../backend/README.md#deployment-policy) unset to use
the standalone workflow. No frontend setting or separate build is needed.

CARE Imaging loads the [assistant](src/features/ai/) only for a writable
study when the host provides `renderReport` and `supportsReportAssistant`,
the study has an [authorized session](../backend/workflow.md), and the
order's `assistant_modalities` includes the selected modality. Otherwise
there are no assistant controls or model discovery requests. If the
optional module or model catalog is unavailable, the viewer and native
report editor remain usable.

The first eligible workflow in the deployment policy is the default.
When multiple choices are available, the **CareAI model** menu groups
them by task and identifies each provider and model. The picker locks
during requests. Changing models keeps the draft and starts with the
selected model's own image progress. Opening **Report** or choosing a
model alone sends no images or notes to a provider.

Only models approved for image findings show **Draft with CareAI**. A
notes-only model can still format text using **Enhance**. The server's
`can_draft` flag controls this action. For a local-only workflow, choose
a separately approved notes model if one is available. Refresh the order
page after a deployment change.

- Under **Report tools**, **Draft with CareAI** sends batches of verified
  grayscale previews to the configured provider. CARE adds suggested findings and linked illustrations
  directly to the editable preliminary report after all batches finish.
  Repeated descriptions within a series use a representative image.
  A supplied region becomes an arrow on the source. An empty region adds
  no mark. Open the linked image to verify the location and adjust marks.
- With **Lung nodule report · Local** selected, **Draft with CareAI** runs
  MONAI detection, TotalSegmentator segmentation and MedGemma drafting in
  a single request on the original series. The processor requires a unique
  match between the top candidate and the mask. Review the estimated mask
  volume, the contour on the largest cross-section and the linked images
  before editing the findings and impression. A failed match leaves the
  draft unchanged. The standalone CT tools remain available when enabled.
- Under **Local CT**, **Find and mark candidates** runs the clinic’s
  [detection processor](../backend/README.md#optional-local-3d-ct-findings)
  on the original CT series in one request. CARE binds returned marks
  to the source instances by UID. On a wide display it opens the target
  alongside the draft. When the processor supplies a key image group, the
  report pairs the target and up to three unmarked context slices in viewer
  order. Captions show each image number and its distance above or below
  the target. The distance measures the separation between slice planes.
  Each **Open source image** button restores its own view.
- **Outline and estimate volume** runs an independent segmentation processor.
  The outline on the target image is an axial cross-section. The reference
  processor estimates the volume using the voxels in the 3D mask. Toggle
  **Hide outline** to review the original boundary or capture a new view.
  The outline follows zoom and rotation. It appears on the referenced slice
  only, and reopens with its linked report image. Moving an arrow does not
  redraw the predicted outline or recalculate the estimate.
- For an empty report the CT series provides the image count and spacing
  under **Technique**. In an existing report, CARE inserts findings and
  figures without replacing authored sections. The clinician can edit
  captions, swap or stack figures and write an impression before approval.
- **Enhance** formats text already in the editor. The provider receives the
  visible text. The editor preserves existing wording, images and links.
- **Stop** cancels pending work. A submitted request can still finish.
  After a session renewal, reselect the same model to resume completed
  batches on the same report and study. Ending the session clears in-memory progress.

These suggestions can contain errors or miss abnormalities. No suggestions
does not establish a normal study. Review all originals and edit the preliminary
report before approval. CARE controls autosave, preview and approval.
Provider credentials stay on the servers. Older hosts and unconfigured
deployments keep the normal viewer and reporting workflow.

## Build and serve

Use Node.js 24 from this directory.

```sh
npm ci
npm run lint
npm test
npm run build
npm run preview
```

Serve `dist/` at `/plugs/care_imaging_fe/` and configure CARE FE with
`REACT_ENABLED_APPS=care/care_imaging_fe@/plugs/care_imaging_fe/assets/remoteEntry.js`.
Keep the CARE API and `/imaging-viewer/` on the same origin so the browser
can send the study's HttpOnly session cookie.

The remote shares CARE's React, theme and fonts. The build verifies the
[CARE UI sources](ui-sources.lock.json), checks TypeScript and tests the
emitted federation references. Keep `minify: false` until the federation
plugin supports Vite's minified CSS references.

To update API types from [OpenAPI](../backend/openapi.yaml), run
`npm --prefix tools/schema ci` and `npm run generate:api`. See
[validation](VALIDATION.md) for checks inside CARE.
