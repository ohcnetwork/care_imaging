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
