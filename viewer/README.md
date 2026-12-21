# CARE study viewer

Use Node.js 24, npm, Python 3 and Git. From the repository root, run the
profile tests and build the viewer.

```sh
node --test viewer/upstream-build/profile.test.mjs
bash viewer/upstream-build/build.sh
```

The [build](upstream-build/build.sh) prepares a disposable OHIF 3.13.18
checkout in `artifacts/ohif-upstream`, verifies its revision and installs
the frozen dependency graph. Set `OHIF_SOURCE` to use a different disposable
checkout. Build output goes to `platform/app/dist` inside that checkout
unless you set `OHIF_DIST` to an absolute path.

## Serve the viewer

Set these [backend](../backend/README.md) options.

```sh
export CARE_IMAGING_VIEWER_BOOTSTRAP_CONFIG=true
export CARE_IMAGING_OHIF_SOURCE_NAMESPACE=@care-imaging/ohif-extension.dataSourcesModule.scopedDicomweb
```

Serve the assets on the CARE origin under `/imaging-viewer/`. Return the
built `index.html` for `/imaging-viewer/{session}/viewer`. Preserve the
same-origin referrer so the gateway can resolve the session for the
`/imaging-viewer/app-config.js` request.

Proxy that request to `/api/care_imaging/viewer/{session}/config.js` with
the session cookie. Reject missing or invalid session paths. The
[backend](../backend/src/care_imaging/viewer.py) authorizes access and
generates the configuration per session. Keep it uncached and route all
DICOMweb requests through CARE.

## Review an outlined report image

On a CT image restored from CARE, a model outline can appear beside the
editable arrow. The viewer projects the normalized boundary into the
camera on each render. It is visible only on the referenced source and
is hidden while a different frame is loading or an MPR is open. Use
**Hide outline** to inspect the pixels and **Show outline** to compare.
The model outline is read-only. Hide it before adding a separate manual
capture. These controls do not run a model in the browser.
