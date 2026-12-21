# CARE Imaging

Open a study from a CARE service request, review the images and add marked views
to a diagnostic report. CARE manages orders, procedures, observations and
reports. A private Orthanc archive stores the original DICOM files.

## Components

| Directory | What it does |
| --- | --- |
| [backend](backend/README.md) | Connects orders to studies, checks access and issues short-lived viewer sessions. |
| [frontend](frontend/README.md) | Adds **View images** to CARE and opens the report editor beside the study. |
| [viewer](viewer/README.md) | Builds the OHIF viewer with measurement, annotation and image capture tools. |
| [edge](edge/README.md) | Runs at the facility to transfer acquisitions and retry interrupted uploads. |

## Setup

1. Install the backend in CARE and configure its private archive, patient
   identifier issuer and activity-to-modality mapping.
2. Serve the viewer and frontend on the CARE origin. Enable the frontend plugin
   in CARE FE. The report panel uses CARE's `renderReport` callback.
3. For automatic transfers, enroll the facility device and configure the edge
   process for its locations.

The backend works with upstream CARE. No patch installation step is required.
See [backend tests](backend/tests/README.md) and [frontend checks](frontend/VALIDATION.md)
for local verification.

## Optional CareAI

The default installation runs independently. Viewing, manual annotations,
measurements and report editing require no AI service, model or token.
The same release includes an optional [backend module](backend/src/care_imaging/ai/)
and a [frontend module](frontend/src/features/ai/) loaded on demand.

| Deployment | Configuration |
| --- | --- |
| Standard imaging | Leave both AI policy settings unset. |
| Local CT only | Register installed processors and enable them in the [example policy](backend/ai-policy.example.json). No gateway is needed. |
| Gateway or mixed | Assign models to an inference account and list the allowed tasks per modality alongside any local processors. |

The [deployment guide](backend/README.md#deployment-policy) covers workflow
selection and defaults. CareAI requires a host with
`supportsReportAssistant`. Local model workers and weights are installed
separately. The clinician reviews the output in the existing report editor.

## Review a study

Open an encounter-backed imaging order and choose **View images**. Use **Report**
to open or create a draft. Mark a slice and choose **Add to report**. Review
any measurements before including them. In the editor, **Pair with next** places
two adjacent figures side by side. **Open source image** returns to the saved
view. Preview the report and approve it from the CARE order.

The [workflow guide](backend/workflow.md) covers supported images, report
attachments, API access and limitations. An upload alone never completes a
procedure. The [earlier demo and test records](https://github.com/ohcnetwork/care_imaging/tree/2f1050ff58aa5a07a4521f43ce6018d0fb265a7d/docs)
describe a previous integration.

[License](LICENSE) · [Backend notices](backend/NOTICE) · [Frontend notices](frontend/NOTICE) · [Edge notices](edge/NOTICE)
