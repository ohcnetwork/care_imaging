# Native reporting host

The imaging plugin uses the reporting features in the following CARE FE pull requests.

| PR | CARE responsibility |
| --- | --- |
| [17607](https://github.com/ohcnetwork/care_fe/pull/17607) | Order actions, patient and facility context, report category |
| [17608](https://github.com/ohcnetwork/care_fe/pull/17608) | Rich text image figures and pairs |
| [17609](https://github.com/ohcnetwork/care_fe/pull/17609) | Saved attachments, review and illustrated PDF |
| [17611](https://github.com/ohcnetwork/care_fe/pull/17611) | Report panel, observations, local drafts, autosave and source-image callbacks |

The [integration manifest](series.json) pins the combined reporting code at
`6f8c5b4adc972fd687c7103571e5712a83d3e3c6`. This commit is a reproducible
test target while the PRs await merge. The original discovery checkout stays
at the revision in `hosts.lock.json`. To prepare a fresh test checkout, run
the following commands from the imaging repository.

```sh
python3 scripts/apply_host_patches.py --host care_fe
python3 scripts/apply_host_patches.py --host care_fe --check
```

The only active frontend patch disables unconfigured external telemetry for
the synthetic environment. Older patches 0001, 0003, 0004 and 0005 document
the previous prototype. Do not apply them to the native reporting host.
The remote works with the standard shared React provider. It uses the
`ServiceRequestActions` slot and embeds CARE's `renderReport` output. It
does not require a section picker or a separate draft comparison view.

Use an encounter-backed order and an activity configured for reports or
observations. Without a report renderer, the viewer can still open studies
and attach marked images to eligible existing drafts. The native report
panel and inline insertion require the renderer.

The panel uses standard CARE report updates and assumes one author at a time.
Results, Review and the panel share a local draft within the order. The imaging
plugin has separate [backend requirements](../care/README.md) for image
validation and finalization.
