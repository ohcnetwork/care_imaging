# Local synthetic viewer performance baseline

These timestamped baselines predate the 2026-12-05 CARE UI chrome/font alignment.
They do not claim performance measurements of that later asset snapshot.

## Measured 544 KB case

Executed 2026-12-04T23:10:53.883808+00:00 to 2026-12-04T23:13:57.145055+00:00 through the real local CARE ingress. All eight phases and 44 viewer sessions passed; 704 browser frame payload hashes and all reconstructed geometry/voxel checks matched the generated originals. No viewer reported a page/console error, HTTP failure, or external request.

This evidence is from the upgraded Django 6.0.8 / DRF 3.18.2 / pydicom 3.0.2 / requests 2.33.0 runtime before the final official `python-magic` wheel compatibility swap and final gateway policy-validation batch. Those later changes were not measured by this run. The exact sampled versions, source state and timestamps are preserved; this table must not be relabelled as a benchmark of a later runtime batch.

Environment: AMD EPYC 7763; five visible/affinity CPUs with a four-core cgroup quota; 16 GiB cgroup memory; Chromium 156.0.8078.79 using SwiftShader; 1440 × 1000 viewport; loopback HTTP; one Chromium process tree per round. Archive/OS caches were already warm. Two samples per one-viewer condition and twenty per ten-viewer condition are descriptive, not confidence estimates.

| Concurrent contexts | Context | Samples | First image p50 / p95 (s) | Complete MPR p50 / p95 (s) | Peak Chrome RSS sum (GiB) | Peak API RSS (MiB) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | cold | 2 | 2.27 / 2.46 | 3.61 / 3.78 | 0.75 | 218.8 |
| 1 | warm | 2 | 1.59 / 1.60 | 2.80 / 2.92 | 0.79 | 218.8 |
| 10 | cold | 20 | 13.07 / 14.74 | 23.83 / 26.52 | 4.37 | 220.9 |
| 10 | warm | 20 | 13.36 / 16.70 | 25.89 / 28.03 | 4.32 | 221.0 |

Chrome memory is client/load-generator memory across multiple processes, including potentially repeated shared mappings. It is not CARE server or archive memory. No large-data, clinical-hardware, WAN, or capacity conclusion follows from this small phantom.

| Concurrent contexts | Context | Browser CPU, phase mean (%) | API CPU, phase mean (%) |
| --- | --- | ---: | ---: |
| 1 | cold | 145.5 | 16.4 |
| 1 | warm | 144.1 | 17.0 |
| 10 | cold | 188.5 | 26.2 |
| 10 | warm | 178.4 | 25.9 |

One core is 100%. CPU means are weighted by measured phase duration; these counters cover the sampled browser processes and CARE API only.

Each viewer retrieved 16 frames: 532,176 decoded multipart body bytes carrying 524,288 original pixel bytes, plus 42,130 metadata bytes, 847 scoped QIDO bytes and 1,353 configuration bytes. Application asset bodies totalled 7,938,448 decoded bytes per navigation. Decoded body size does not establish wire transfer or cache-hit behaviour. Per-request timing and full counters remain in the raw report.

### Preserved memory-guard stop

The initial ten-viewer run stopped at the original 4 GiB summed-Chrome-RSS test guard. Peak summed RSS was 4,432,998,400 bytes while cgroup estimated working set was 9,639,313,408 bytes and minimum host MemAvailable remained 11,993,559,040 bytes. This was a conservative client-process accounting ceiling; the evidence does not establish host memory exhaustion. The run is retained in `artifacts/performance/viewer-baseline-4g-guard.json` and excluded from percentiles. After reviewing those counters, the declared guard was changed to 6 GiB summed RSS while keeping the working-set/available-memory guards, and the complete benchmark was rerun. No application, archive, cache, or backend configuration was changed to obtain the successful result.

Sanitized review evidence: [viewer-performance-small.json](evidence/viewer-performance-small.json). Complete local logs and samples: `artifacts/performance/viewer-baseline.json` and `.log`.

## Measured 20 MiB case

Executed 2026-12-04T23:51:07.431557+00:00 to 2026-12-04T23:55:38.978319+00:00 on the final local runtime, including official `python-magic` 0.4.27 and the final gateway policy batch. All eight phases and 44 sessions passed; 1,760 original browser frame payload hashes, reconstructed geometry and known voxel values matched. No page/console error, HTTP failure or external request was reported. The CARE source commit was `da120d0dacf81c354d09d23acf4ae939ab8c97fb`, with a clean tracked host worktree. Exact installed versions, harness hash and conditions are retained in the report. These results and the earlier 544 KB batch do not establish latency scaling between datasets.

The same hardware/browser/loopback method applies. This run explicitly selected an **8 GiB summed-Chrome-RSS guard**, keeping the 90% estimated-cgroup-working-set, 512 MiB host-available-memory, fixed-PID and time guards. The default harness guard remains 6 GiB.

| Concurrent contexts | Context | Samples | First image p50 / p95 (s) | Complete MPR p50 / p95 (s) | Peak Chrome RSS sum (GiB) | Peak API RSS (MiB) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | cold | 2 | 2.58 / 2.71 | 6.81 / 7.11 | 1.02 | 232.4 |
| 1 | warm | 2 | 2.42 / 2.61 | 6.25 / 6.80 | 1.00 | 231.6 |
| 10 | cold | 20 | 12.96 / 18.26 | 34.15 / 43.58 | 6.50 | 237.1 |
| 10 | warm | 20 | 11.63 / 14.82 | 35.53 / 37.11 | 6.59 | 237.6 |

| Concurrent contexts | Context | Browser CPU, phase mean (%) | API CPU, phase mean (%) |
| --- | --- | ---: | ---: |
| 1 | cold | 111.9 | 22.6 |
| 1 | warm | 112.6 | 24.4 |
| 10 | cold | 189.5 | 46.5 |
| 10 | warm | 191.3 | 43.7 |

Each session retrieved 40 frames: 20,991,263 decoded multipart body bytes carrying 20,971,520 original pixel bytes, plus 110,272 metadata bytes, 699 QIDO bytes, 1,353 configuration bytes and 7,938,448 application asset bytes. Peak estimated shared-cgroup working set was 12,214,652,928 bytes; minimum host MemAvailable was 8,638,730,240 bytes. The API counter covers one Django development process; archive, database, ingress and Python driver CPU/RSS are outside those process totals.

The archive profile was Orthanc 1.13.1 / DICOMweb 1.24 / PostgreSQL index plugin 5.0 / S3 plugin 2.5.4 against SeaweedFS 4.56. Before this benchmark, the local provider's exhausted allocation-slot budget was raised from 8 to 64 slots at 16 MiB per segment, a nominal 1 GiB segment budget; all 252 preexisting originals' hashes/sizes were preserved. See [capacity recovery evidence](evidence/seaweed-capacity-recovery-local.json). The benchmark began after recovery, native-package cutover, clinical browser tests and edge relay completion. Provider, backend, archive, cache and application settings stayed fixed throughout its attempts. This bounded lab profile is not production sizing or durability evidence.

### Preserved 6 GiB guard stop

The first larger ten-context attempt stopped at the declared 6 GiB summed-Chrome-RSS guard after 30.212 seconds: peak summed RSS 6,948,859,904 bytes, estimated cgroup working set 11,707,957,248 bytes, and minimum host MemAvailable 9,530,245,120 bytes. The four preceding one-context phases passed. The incomplete original report, `artifacts/performance/viewer-baseline-20m.json`, is retained and excluded from latency summaries. A separate one-context-only run completed successfully as `viewer-baseline-20m-single.json`; it is also excluded from the table to keep one consistent final run.

Summed process RSS can count shared mappings repeatedly. After reviewing the separate physical-memory counters, one final full run explicitly selected 8 GiB for that measurement guard while retaining the other guards and all product settings. That run produced the table above. Neither guard stop establishes a server memory limit or host memory exhaustion, and the successful run does not establish production concurrency capacity.

The independent fixture used 40 durable receipts, explicit reconciliation and acquisition review, and a distinct clinical order and Study UID. It reconstructs `512 × 512 × 40` voxels at `1 × 1 × 2 mm`; original pixels total 20,971,520 bytes and DICOM files total 21,024,556 bytes. Original clinical-order readback and baseline fixture SHA256 checks remained unchanged. Preparation evidence is `artifacts/performance/generated-20m-20261204/preparation-proof.json`.

Sanitized review evidence: [viewer-performance-20m.json](evidence/viewer-performance-20m.json). Complete final report/log: `artifacts/performance/viewer-baseline-20m-8g-guard.json` and `.log`.

Exact executed final command, against the retained reviewed fixture:

```sh
.venv/bin/python tests/performance/viewer_baseline.py \
  --seed artifacts/performance/generated-20m-20261204/seed.json \
  --manifest artifacts/performance/generated-20m-20261204/manifest.json \
  --output-name viewer-baseline-20m-8g-guard.json --rounds 2 \
  --browser-rss-guard-gib 8
```

## Reproducible method and limits

The executable benchmark is `tests/performance/viewer_baseline.py`. A completed
report must have `timestamp_completed` and every phase marked successful. An
interrupted run is partial evidence, not a passing benchmark. Measurements are
saved under ignored `artifacts/performance/`; no credentials, patient names,
DICOM payloads or signed cookies are included in those reports.
The harness refuses an existing output filename so reruns preserve prior
measurements; choose a distinct `--output-name` for each new run.

The benchmark uses real CARE login and a fresh, authorized, HttpOnly-cookie
viewer grant for each viewer and phase. It opens the actual OHIF application
through the local CARE ingress; no API response or browser route is mocked.
The first image is timed at a real Cornerstone render event after checking
nonuniform grayscale canvas pixels. Complete loading is timed when all three
MPR planes have rendered, following an automated MPR selection immediately after
the first stack image. The last frame completion is also observed through
Playwright's network events. This is a defined interaction sequence, not a claim
that every clinical workstation preloads its entire study immediately.

Cases run at one and ten concurrent browser contexts. Each round uses a new
Chromium process tree. Cold means new incognito contexts with fresh browser
asset caches; archive, operating-system and infrastructure caches remain warm
from earlier validation. Warm reuses the browser contexts and any asset cache
permitted by ingress policy, opens new pages, and obtains new study sessions.
It does not override cache policy or assume a cache hit. Patient images remain
no-store; each viewer must retrieve every original frame again. Contexts share a
browser process tree, so this does not simulate ten separate physical machines.
Benchmark contexts block service workers; the actual host worker's imaging-cache
exclusion is a separate security check.
The default two rounds give two observations at concurrency one and twenty at
concurrency ten; the nearest-rank p95 is descriptive with these small samples.

The browser uses headless Chromium with SwiftShader software WebGL at
1440 × 1000 CSS pixels. The traffic is loopback HTTP with no WAN shaping or
clinical network latency. The report records the exact browser, installed host
dependencies, host source commit/dirty state, harness hash, OS/CPU model,
visible/affinity CPUs, cgroup CPU quota and memory limits. Authorization setup
and browser startup are excluded from rendering timers. Instrumentation includes
canvas pixel readbacks and 0.5-second resource sampling.

CPU counters come from `/proc` for Chromium processes reported by CDP and the
tracked CARE A Django development process. One fully occupied CPU core is 100%;
percentages may exceed 100%. Chromium RSS is summed across those processes and
can count shared mappings multiple times. Raw cgroup memory, inactive file
cache, estimated working set (`memory.current - inactive_file`) and host
`MemAvailable` are recorded separately. Reclaimable extraction/build file cache
is not called browser memory. The test stops if estimated working set exceeds
90% of the cgroup limit, host available memory falls below 512 MiB, Chromium's
summed RSS exceeds the selected ceiling (6 GiB by default), a runtime PID changes,
or a phase exceeds its time bound. `--browser-rss-guard-gib 8` is an explicit
alternative used only for the recorded final larger case; it is retained in
the result metadata and does not change the physical-memory guards.
It never stops, restarts, tunes or resets the backend/archive to obtain a result.

After the timed phase, response bodies are counted by category: frames,
metadata, exact scoped QIDO, authorized configuration and application assets.
Sizes are decoded body bytes, not compressed HTTP wire bytes. Each multipart
frame payload's SHA256 must match the original generated DICOM `PixelData`.
Per-category request-start-to-response-end timing is retained where Chromium
provides it. These counters do not measure internal Orthanc/S3 operations,
PostgreSQL connections, storage costs, or idle infrastructure costs.

Run against the existing generated 16-instance, 544,000-byte DICOM phantom:

```sh
mkdir -p artifacts/performance
.venv/bin/python tests/performance/viewer_baseline.py \
  --rounds 2 > artifacts/performance/viewer-baseline.log 2>&1
```

Its default evidence file is
`artifacts/performance/viewer-baseline.json`.

An optional larger preparation command creates a new 40-instance, 512 × 512 × 40
mathematical CT case with 20 MiB of original pixels. It uses the actual CARE
catalogue action to create its own new ServiceRequest and fulfillment; assigns
new Study/Series/SOP/Frame-of-Reference UIDs; uploads original DICOM instances;
checks durable receipts; explicitly resolves its synthetic identifier mismatch;
and reviews complete acquisition before making the study available. It does
not overwrite the original order, report, study, patient fields or fixture files.
Its credentials remain in a private seed file outside Git. Preparation is an
append-only synthetic test operation, not an existing-patient migration.

```sh
perf_case="$PWD/artifacts/performance/generated-20m-$(date -u +%Y%m%dT%H%M%SZ)"
.venv/bin/python tests/performance/prepare_dataset.py \
  --output "$perf_case"
.venv/bin/python tests/performance/viewer_baseline.py \
  --seed "$perf_case/seed.json" \
  --manifest "$perf_case/manifest.json" \
  --output-name viewer-baseline-20m.json --rounds 2
```

Preparation refuses a nonempty output directory and leaves partial synthetic
evidence intact if an operation fails. Do not run it against production or reuse
its directory as a cleanup target. A successful larger benchmark must retain
its own preparation and viewer evidence; the existence of this command is not
an acceptance claim.

After an interruption, `--resume` explicitly reuses the retained originals'
Study/Series/SOP identifiers and their original authorized synthetic order. It
does not replace existing DICOM files or silently create a new order. Replayed
uploads use content-derived idempotency keys, existing same-SOP bytes are
verified by the real ingestion API, and all still-open cases for that exact
study are reviewed before availability. A completed fixture is never imported
again by this command. The first local preparation attempt stopped on HTTP 502
during an announced archive/web quiescence window; those four generated files
were retained, with no automatic retry or completed-fixture claim.

The proposed 300 MB/1 GB cases, concurrent ingestion, constrained WAN,
multiframe/MR data, cold archive/OS caches, p95 confidence intervals, clinical
measurements and independent clinical/security performance review are not
covered. In particular, the present MPR profile rejects estimated volumes over
128 MiB, so a 1 GB MPR workload must not be represented as supported. No SLA,
capacity commitment, diagnostic validation, production latency promise or cost
claim follows from these local synthetic results.
