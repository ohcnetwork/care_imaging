#!/usr/bin/env python3
"""Real CARE login/import/reconciliation/viewer/core-report browser journey.

No API request or browser route is mocked. Run only against the local synthetic
integration profile. The seed file contains local synthetic credentials and is
never copied into the evidence report. Each run creates a fresh generated study.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import time
from urllib.parse import urlsplit
import uuid

import pydicom
from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.generate_synthetic import generate  # noqa: E402


def read_seed(path):
    seed = json.loads(path.read_text())
    if seed.get("synthetic_only") is not True or not str(
        seed.get("tenant_id", "")
    ).startswith("synthetic-"):
        raise SystemExit(
            "An explicitly synthetic task-local deployment seed is required"
        )
    # Consume the dedicated requested/no-images/no-report order, preserving the
    # baseline clinical fixture for independent API and isolation checks.
    if seed.get("fresh_order_id"):
        seed.update(
            imaging_order_id=seed["fresh_order_id"],
            patient_id=seed["fresh_patient_id"],
            service_request_id=seed["fresh_service_request_id"],
            accession=seed["fresh_accession"],
        )
    required = {
        "username",
        "password",
        "facility_id",
        "patient_id",
        "service_request_id",
        "accession",
    }
    if not required.issubset(seed):
        raise SystemExit(
            "Synthetic seed manifest is missing required fields: "
            + ", ".join(sorted(required - set(seed)))
        )
    seed["imaging_order_id"] = seed.get("imaging_order_id") or seed.get("order_id")
    if not seed["imaging_order_id"]:
        raise SystemExit("Synthetic seed manifest must identify imaging_order_id")
    return seed


def synthetic_stack(seed, output, issuer):
    manifest = generate(output)
    study_uid, series_uid = (
        "2.25." + str(uuid.uuid4().int),
        "2.25." + str(uuid.uuid4().int),
    )
    paths = []
    for row in manifest["instances"]:
        path = output / row["path"]
        instance = pydicom.dcmread(path)
        instance.StudyInstanceUID, instance.SeriesInstanceUID = study_uid, series_uid
        instance.SOPInstanceUID = "2.25." + str(uuid.uuid4().int)
        instance.file_meta.MediaStorageSOPInstanceUID = instance.SOPInstanceUID
        instance.PatientID = seed["patient_id"]
        instance.IssuerOfPatientID = issuer
        instance.AccessionNumber = seed["accession"]
        instance.StudyDescription = "Synthetic CARE UI integration proof"
        instance.save_as(path, enforce_file_format=True)
        row.update(
            sop_uid=str(instance.SOPInstanceUID),
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            size=path.stat().st_size,
        )
        paths.append(str(path))
    manifest.update(study_uid=study_uid, series_uid=series_uid)
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return study_uid, paths


def successful_response(
    page, suffix, action, *, method="POST", expected=(200, 201, 204)
):
    with page.expect_response(
        lambda response: urlsplit(response.url).path.endswith(suffix)
        and response.request.method == method,
        timeout=120000,
    ) as pending:
        action()
    response = pending.value
    assert response.status in expected, (
        f"Unexpected HTTP {response.status} for {suffix}"
    )
    return None if response.status == 204 else response.json()


def care_api(page, path, *, method="GET", body=None):
    """Real same-origin CARE request using the host's existing signed-in token."""
    if not path.startswith("/api/"):
        raise ValueError("Expected an inspected CARE API path")
    return page.evaluate(
        """async ({path,method,body}) => {
          const response=await fetch(path, {method, headers:{
            Authorization:'Bearer '+localStorage.getItem('care_access_token'),
            'Content-Type':'application/json'
          }, body:body===null?undefined:JSON.stringify(body), cache:'no-store', redirect:'error'});
          if(!response.ok) throw new Error('CARE request failed: '+response.status+' '+path);
          return response.status===204?null:response.json();
        }""",
        {"path": path, "method": method, "body": body},
    )


def rendered_canvas(frame):
    frame.wait_for_function(
        """() => [...document.querySelectorAll('canvas')].some(canvas => {
      if(canvas.width<200 || canvas.height<200) return false;
      const context=canvas.getContext('2d'); if(!context) return false;
      try { const pixels=context.getImageData(0,0,canvas.width,canvas.height).data;
        const levels=new Set(); let bright=0, min=255, max=0;
        for(let i=0;i<pixels.length;i+=68) {
          if(pixels[i]===pixels[i+1] && pixels[i+1]===pixels[i+2] && pixels[i+3]>0) {
            levels.add(pixels[i]); min=Math.min(min,pixels[i]); max=Math.max(max,pixels[i]);
            if(pixels[i]>30) bright++;
          }
        }
        return levels.size>30 && bright>500 && min<10 && max>240;
      } catch { return false; }
    })""",
        timeout=120000,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:3000")
    parser.add_argument("--seed", type=Path, required=True)
    parser.add_argument("--issuer", default="E2E-SYNTHETIC-REQUIRES-REVIEW")
    parser.add_argument(
        "--inject-link-failure",
        action="store_true",
        help="Abort one real provenance-link network request to verify recovery without duplicate reports",
    )
    parser.add_argument(
        "--output", type=Path, default=ROOT / "artifacts/integrated-e2e"
    )
    args = parser.parse_args()
    if urlsplit(args.base_url).hostname not in {"localhost", "127.0.0.1"}:
        raise SystemExit(
            "This test only accepts a loopback synthetic integration origin"
        )
    seed = read_seed(args.seed)
    args.output.mkdir(mode=0o700, parents=True, exist_ok=True)
    base = args.base_url.rstrip("/")
    worklist = f"/facility/{seed['facility_id']}/imaging"
    started = time.monotonic()
    with sync_playwright() as playwright:
        executable = os.environ.get("CHROMIUM_EXECUTABLE") or shutil.which("chromium")
        launch_options = {
            "headless": True,
            "args": [
                "--no-sandbox",
                "--use-gl=angle",
                "--use-angle=swiftshader",
                "--enable-unsafe-swiftshader",
            ],
        }
        if executable:
            launch_options["executable_path"] = executable
        browser = playwright.chromium.launch(**launch_options)
        context = browser.new_context(
            viewport={"width": 1600, "height": 1100}, service_workers="block"
        )
        external, page_errors, frame_responses, ingestions, link_faults = (
            [],
            [],
            [],
            [],
            [],
        )

        def guard(route):
            parsed = urlsplit(route.request.url)
            if (
                args.inject_link_failure
                and not link_faults
                and route.request.method == "POST"
                and parsed.path.startswith("/api/care_imaging/studies/")
                and parsed.path.endswith("/report-links/")
            ):
                # Deliberate transport failure; no response or server data is
                # fabricated. The preceding core report POST remains real.
                link_faults.append(True)
                route.abort("connectionfailed")
                return
            if parsed.scheme in {"http", "https"} and parsed.hostname not in {
                "localhost",
                "127.0.0.1",
            }:
                external.append(parsed.hostname)
                route.abort()
            else:
                route.continue_()

        context.route("**/*", guard)
        page = context.new_page()
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        page.on("dialog", lambda dialog: dialog.accept())
        frame_paths = []

        def response_observer(response):
            path = urlsplit(response.url).path
            if "/care_imaging/viewer/" in path and "/frames/" in path:
                frame_responses.append(response.status)
                frame_paths.append(path)
            if (
                path == "/api/care_imaging/ingestions/"
                and response.request.method == "POST"
                and response.status == 201
            ):
                ingestions.append(response.json())

        page.on("response", response_observer)
        try:
            page.goto(base + "/login", wait_until="domcontentloaded")
            page.locator("#username").fill(seed["username"])
            page.locator("#password").fill(seed["password"])
            successful_response(
                page,
                "/api/v1/auth/login/",
                lambda: page.get_by_role("button", name="Sign in", exact=True).click(),
                expected=(200,),
            )
            print("Verified real CARE login", flush=True)
            assert (
                care_api(page, "/api/care_imaging/config/")["tenant"]["id"]
                == seed["tenant_id"]
            )
            # Every run creates a new clinical order through the actual host
            # catalogue API; prior successful/partial subjects remain intact.
            core_root = f"/api/v1/facility/{seed['facility_id']}/service_request/"
            source_order = care_api(page, core_root + seed["service_request_id"] + "/")
            clinical_order = care_api(
                page,
                core_root + "apply_activity_definition/",
                method="POST",
                body={
                    "activity_definition": source_order["activity_definition"]["slug"],
                    "encounter": source_order["encounter"]["id"],
                    "service_request": {
                        "status": "active",
                        "intent": "order",
                        "priority": "stat",
                        "requester": seed["user_id"],
                        "note": "Generated synthetic UI integration run; no patient diagnosis",
                    },
                },
            )
            seed["service_request_id"] = clinical_order["id"]
            orders = care_api(
                page,
                "/api/care_imaging/orders/?service_request=" + clinical_order["id"],
            )
            assert orders["count"] == 1, (
                "Authorized host order must generate one fulfillment"
            )
            order = orders["results"][0]
            seed["imaging_order_id"], seed["accession"] = (
                order["id"],
                order["accession"],
            )
            study_uid, files = synthetic_stack(
                seed, args.output / ("fixture-" + uuid.uuid4().hex), args.issuer
            )
            (args.output / "subject.json").write_text(
                json.dumps(
                    {
                        key: seed[key]
                        for key in (
                            "facility_id",
                            "patient_id",
                            "service_request_id",
                            "imaging_order_id",
                            "accession",
                        )
                    },
                    indent=2,
                )
                + "\n"
            )
            print(
                "Created authorized clinical order through actual CARE catalogue API",
                flush=True,
            )
            page.goto(base + worklist)
            expect(page.get_by_test_id("imaging-root")).to_be_visible(timeout=60000)
            row = page.get_by_test_id("order-row-" + seed["imaging_order_id"])
            expect(row).to_be_visible()
            # Verify the generic core extension before any DiagnosticReport exists.
            page.goto(
                base
                + f"/facility/{seed['facility_id']}/service_requests/{seed['service_request_id']}"
            )
            # The actual host's exact service-request route is supplied in the
            # seed when it differs from the discovery candidate above.
            if seed.get("service_request_path"):
                page.goto(base + seed["service_request_path"])
            expect(
                page.get_by_role("link", name="Open images and report", exact=True)
            ).to_be_visible(timeout=60000)
            page.locator("#app-loading").wait_for(state="hidden")
            page.screenshot(
                path=str(args.output / "care-order-extension.png"), full_page=True
            )
            print("Verified core clinical order extension before reporting", flush=True)
            page.goto(base + worklist)
            page.get_by_test_id("order-select").select_option(seed["imaging_order_id"])
            page.get_by_test_id("upload-files").set_input_files(files)
            page.get_by_test_id("upload-submit").click()
            expect(
                page.get_by_role("button", name="Complete import", exact=True)
            ).to_be_visible(timeout=180000)
            assert len(ingestions) == len(files), (
                "Not every UI upload returned a real receipt"
            )
            print(
                "Uploaded sixteen generated DICOM instances through CARE UI", flush=True
            )
            ids = {item["study_id"] for item in ingestions if item.get("study_id")}
            assert len(ids) == 1, "Uploaded stack must resolve to one study"
            study_id = ids.pop()
            cases = {item["case_id"] for item in ingestions if item.get("case_id")}
            if cases:
                page.goto(base + worklist + "/reconciliation")
                for case_id in cases:
                    card = page.get_by_test_id("reconciliation-case-" + case_id)
                    card.get_by_test_id("reconciliation-order").select_option(
                        seed["imaging_order_id"]
                    )
                    card.get_by_test_id("reconciliation-reason").fill(
                        "Generated fixture identity, issuer and accession verified against the synthetic CARE order"
                    )
                    successful_response(
                        page,
                        f"/reconciliation/{case_id}/resolve/",
                        lambda card=card: card.get_by_test_id(
                            "reconciliation-resolve"
                        ).click(),
                    )
            page.goto(base + worklist + "/studies/" + study_id)
            page.get_by_label("Completeness review reason", exact=True).fill(
                "All sixteen generated CT instances received and checked"
            )
            successful_response(
                page,
                f"/studies/{study_id}/finalize/",
                lambda: page.get_by_role(
                    "button", name="Confirm acquisition complete", exact=True
                ).click(),
            )
            print("Verified reconciliation and acquisition completeness", flush=True)
            issued_session = successful_response(
                page,
                f"/studies/{study_id}/viewer-sessions/",
                lambda: page.get_by_test_id("launch-viewer").click(),
            )
            viewer = page.get_by_test_id("viewer-frame")
            expect(viewer).to_be_visible(timeout=30000)
            iframe = viewer.element_handle().content_frame()
            rendered_canvas(iframe)
            assert frame_responses and all(status == 200 for status in frame_responses)
            expected_sops = {
                str(pydicom.dcmread(path, stop_before_pixels=True).SOPInstanceUID)
                for path in files
            }
            assert all(
                f"/viewer/{issued_session['id']}/dicomweb/studies/{study_uid}/" in path
                and any(f"/instances/{sop}/frames/" in path for sop in expected_sops)
                for path in frame_paths
            )
            page.locator("#app-loading").wait_for(state="hidden")
            page.screenshot(
                path=str(args.output / "care-ohif-render.png"), full_page=True
            )
            print("Verified actual OHIF pixels inside CARE iframe", flush=True)
            page.goto(base + worklist)
            page.get_by_test_id("order-row-" + seed["imaging_order_id"]).get_by_role(
                "button", name="Manage", exact=True
            ).click()
            manage = page.get_by_role("region", name="Manage imaging order", exact=True)
            for status in ("arrived", "acquiring", "acquired", "qc"):
                manage.get_by_label("Next status").select_option(status)
                manage.get_by_label("Transition reason", exact=True).fill(
                    "Synthetic clinical workflow verification"
                )
                successful_response(
                    page,
                    f"/orders/{seed['imaging_order_id']}/transition/",
                    lambda: manage.get_by_role(
                        "button", name="Update status", exact=True
                    ).click(),
                )
                expect(
                    manage.get_by_label("Transition reason", exact=True)
                ).to_have_value("")
            manage.get_by_label("Transition reason", exact=True).fill(
                "All generated image geometry and acquisition completeness reviewed for synthetic QC"
            )
            successful_response(
                page,
                f"/orders/{seed['imaging_order_id']}/qc/",
                lambda: manage.get_by_role(
                    "button", name="Approve QC", exact=True
                ).click(),
            )
            expect(manage.get_by_label("Transition reason", exact=True)).to_have_value(
                ""
            )
            manage.get_by_label("Next status").select_option("reporting")
            manage.get_by_label("Transition reason", exact=True).fill(
                "Synthetic QC complete; ready for interpretation"
            )
            successful_response(
                page,
                f"/orders/{seed['imaging_order_id']}/transition/",
                lambda: manage.get_by_role(
                    "button", name="Update status", exact=True
                ).click(),
            )
            page.goto(base + worklist + f"/orders/{seed['imaging_order_id']}/report")
            if page.get_by_label("Study for interpretation", exact=True).count():
                page.get_by_label("Study for interpretation", exact=True).select_option(
                    study_id
                )
            conclusion = "Synthetic phantom reviewed. This generated study has no clinical interpretation."
            page.get_by_label("Conclusion", exact=True).fill(conclusion)
            draft = successful_response(
                page,
                "/diagnostic_report/",
                lambda: page.get_by_role(
                    "button", name="Save draft", exact=True
                ).click(),
            )
            report_id = draft["id"]
            if args.inject_link_failure:
                retry = page.get_by_role("button", name="Retry study link", exact=True)
                expect(retry).to_be_visible()
                report_list = f"/api/v1/patient/{seed['patient_id']}/diagnostic_report/?service_request={seed['service_request_id']}"
                assert care_api(page, report_list)["count"] == 1
                linked = successful_response(
                    page, f"/studies/{study_id}/report-links/", retry.click
                )
                assert (
                    linked["report_id"] == report_id and linked["study_id"] == study_id
                )
                assert len(link_faults) == 1
                assert care_api(page, report_list)["count"] == 1
                print(
                    "Verified provenance-link network failure recovery without duplicate report",
                    flush=True,
                )
            expect(
                page.get_by_role("button", name="Finalize report", exact=True)
            ).to_be_enabled()
            final = successful_response(
                page,
                f"/diagnostic_report/{report_id}/",
                lambda: page.get_by_role(
                    "button", name="Finalize report", exact=True
                ).click(),
                method="PUT",
            )
            assert final["status"] == "final" and final["conclusion"] == conclusion
            expect(page.get_by_label("Conclusion", exact=True)).to_have_attribute(
                "readonly", ""
            )
            expect(
                page.get_by_role("button", name="Amend report", exact=True)
            ).to_be_enabled()
            page.locator("#app-loading").wait_for(state="hidden")
            page.screenshot(
                path=str(args.output / "care-final-report.png"), full_page=True
            )
            print(
                "Verified clinical QC progression and core report finalization",
                flush=True,
            )
            page.get_by_role("button", name="Amend report", exact=True).click()
            page.get_by_label("Amendment reason", exact=True).fill(
                "Correct generated transcription for versioning verification"
            )
            amendment = successful_response(
                page,
                f"/diagnostic_report/{report_id}/amend/",
                lambda: page.get_by_role(
                    "button", name="Create amendment", exact=True
                ).click(),
            )
            assert amendment["id"] != report_id and amendment["supersedes"] == report_id
            expect(page.get_by_label("Conclusion", exact=True)).to_be_editable()
            page.get_by_label("Conclusion", exact=True).fill(
                conclusion + " Amendment recorded."
            )
            saved_amendment = successful_response(
                page,
                f"/diagnostic_report/{amendment['id']}/",
                lambda: page.get_by_role(
                    "button", name="Save draft", exact=True
                ).click(),
                method="PUT",
            )
            assert (
                saved_amendment["revision"] == 2
                and saved_amendment["status"] == "preliminary"
                and saved_amendment["conclusion"] == conclusion + " Amendment recorded."
            )
            persisted_amendment = care_api(
                page,
                f"/api/v1/patient/{seed['patient_id']}/diagnostic_report/{amendment['id']}/",
            )
            assert (
                persisted_amendment["revision"] == 2
                and persisted_amendment["conclusion"]
                == conclusion + " Amendment recorded."
            )
            original = page.evaluate(
                """async path => {
                  const response=await fetch(path, {headers:{
                    Authorization:'Bearer '+localStorage.getItem('care_access_token')
                  }, cache:'no-store'});
                  if(!response.ok) throw new Error('Original report verification failed');
                  return response.json();
                }""",
                f"/api/v1/patient/{seed['patient_id']}/diagnostic_report/{report_id}/",
            )
            assert (
                original["status"] == "final" and original["conclusion"] == conclusion
            )
            page.locator("#app-loading").wait_for(state="hidden")
            page.screenshot(
                path=str(args.output / "care-amendment.png"), full_page=True
            )
            assert not page_errors, (
                "Uncaught browser errors occurred; inspect ignored local diagnostics"
            )
            assert not external, "Unexpected external network requests occurred"
            report = {
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "scope": "Local synthetic CARE UI integration; not clinical validation or production security approval",
                "browser": browser.version,
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "uploaded_instances": len(ingestions),
                "manual_reconciliation_cases": len(cases),
                "successful_gateway_frame_requests": len(frame_responses),
                "core_final_report_preserved": True,
                "amendment_revision": saved_amendment["revision"],
                "study_uid": study_uid,
                "external_request_hosts_attempted": sorted(set(external)),
                "uncaught_browser_errors": page_errors,
                "injected_provenance_link_network_failures": len(link_faults),
                "screenshots": {
                    path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in args.output.glob("*.png")
                    if path.name != "failure.png"
                },
            }
            (args.output / "result.json").write_text(
                json.dumps(report, indent=2) + "\n"
            )
            print(json.dumps(report, indent=2))
        except Exception:
            page.screenshot(path=str(args.output / "failure.png"), full_page=True)
            (args.output / "failure-page.txt").write_text(
                page.locator("body").inner_text()
            )
            (args.output / "failure-errors.json").write_text(
                json.dumps(
                    {"page_errors": page_errors, "external_hosts": external}, indent=2
                )
            )
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    main()
