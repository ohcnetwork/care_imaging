# Native reporting host

The imaging plugin uses the reporting features in the following CARE FE pull requests.

| PR | CARE responsibility |
| --- | --- |
| [17607](https://github.com/ohcnetwork/care_fe/pull/17607) | Order actions, patient and facility context, report category |
| [17608](https://github.com/ohcnetwork/care_fe/pull/17608) | Rich text image figures and pairs |
| [17609](https://github.com/ohcnetwork/care_fe/pull/17609) | Saved attachments, review and illustrated PDF |
| [17611](https://github.com/ohcnetwork/care_fe/pull/17611) | Report panel, observations, local drafts, autosave and source-image callbacks |

The [integration manifest](series.json) pins the [combined reporting commit](https://github.com/ohcnetwork/care_fe/commit/6f8c5b4adc972fd687c7103571e5712a83d3e3c6).
The original discovery checkout stays at the revision in
[`hosts.lock.json`](../../hosts.lock.json). To prepare a fresh test checkout,
run the following commands from the imaging repository.

```sh
python3 scripts/apply_host_patches.py --host care_fe
python3 scripts/apply_host_patches.py --host care_fe --check
```

The [telemetry patch](0002-opt-in-error-telemetry.patch) keeps external error
reporting off in the synthetic environment unless configured. The
[prototype patches](https://github.com/ohcnetwork/care_imaging/tree/2f1050ff58aa5a07a4521f43ce6018d0fb265a7d/host-changes/care_fe)
remain available in Git history.

The remote uses the standard shared React provider, registers the
`ServiceRequestActions` slot and embeds CARE's `renderReport` output.

Use an encounter-backed order and an activity configured for reports or
observations. Without a report renderer, the viewer can still open studies
and attach marked images to eligible existing drafts. The native report
panel and inline insertion require the renderer.

The panel uses standard CARE report updates and assumes one author at a time.
Results, Review and the panel share a local draft within the order. The imaging
plugin has separate [backend requirements](../care/README.md) for image
validation and finalization.
