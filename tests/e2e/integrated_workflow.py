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
import re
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


def select_care_option(page, control, *, label):
    """Use the visible CARE Select trigger and its portalled option popup."""
    expect(control).to_have_attribute("data-slot", "select-trigger")
    expect(control).to_be_enabled()
    control.click()
    option = page.get_by_role("option", name=label, exact=isinstance(label, str))
    expect(option).to_be_visible()
    option.click()
    expect(control).to_be_focused()
    expect(page.get_by_role("listbox")).to_have_count(0)


def shared_react_evidence(page):
    """Read public framework exports through the inspected federation providers."""
    evidence = page.evaluate("""async () => {
      const scope = globalThis.__federation_shared__.default;
      async function provider(name) {
        const versions = Object.keys(scope[name]);
        const module = await (await scope[name][versions[0]].get())();
        return { versions, module };
      }
      const react = await provider('react');
      const reactHook = react.module.useSyncExternalStore ?? react.module.default?.useSyncExternalStore;
      const entry = performance.getEntriesByType("resource").find(({name}) => {
        const url = new URL(name);
        return url.origin === location.origin &&
          url.pathname.includes("/assets/_care-react-store-") && url.pathname.endsWith(".js");
      });
      if (!entry) throw new Error("Imaging did not load the React store adapter");
      const store = await import(entry.name);
      return { react_versions: react.versions,
        native_use_sync_external_store_is_shared:
          typeof reactHook === "function" && Object.values(store).includes(reactHook) };
    }""")
    assert evidence["native_use_sync_external_store_is_shared"], evidence
    return evidence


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


def viewer_design_evidence(frame):
    """Observe loaded fonts and computed styles without changing viewer state."""
    evidence = frame.evaluate("""async () => {
      await document.fonts.ready;
      const root = document.querySelector('[data-testid="care-ohif-workstation"]');
      const button = root.querySelector('button');
      const style = getComputedStyle(root), control = getComputedStyle(button);
      return {
        font_family: style.fontFamily,
        background: style.backgroundColor,
        button_radius: control.borderRadius,
        button_corner_shape: control.getPropertyValue('corner-shape'),
        supports_superellipse: CSS.supports('corner-shape', 'superellipse(1.6)'),
        font_faces: [...document.fonts].filter(face => /Figtree|Geist/.test(face.family)).map(face => ({family:face.family,status:face.status}))
      };
    }""")
    assert "Figtree" in evidence["font_family"], evidence
    # CSS optimizers may serialize the same neutral CARE token in Display P3.
    background = evidence["background"]
    p3 = re.fullmatch(r"color\(display-p3 ([0-9.]+) ([0-9.]+) ([0-9.]+)\)", background)
    equivalent_p3 = bool(
        p3 and all(abs(float(channel) - 0.03939) < 0.00002 for channel in p3.groups())
    )
    assert background == "oklch(0.145 0 0)" or equivalent_p3, evidence
    evidence["matches_neutral_care_background_token"] = True
    assert evidence["button_radius"] == (
        "10px" if evidence["supports_superellipse"] else "8px"
    ), evidence
    for family in ("Figtree", "Geist"):
        assert any(
            family in face["family"] and face["status"] == "loaded"
            for face in evidence["font_faces"]
        ), evidence
    return evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:3000")
    parser.add_argument("--seed", type=Path, required=True)
    parser.add_argument("--issuer", default="E2E-SYNTHETIC-REQUIRES-REVIEW")
    parser.add_argument(
        "--record-video",
        action="store_true",
        help="Record a paced real walkthrough after off-camera authentication",
    )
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
        if args.record_video:
            launch_options["slow_mo"] = 100
        browser = playwright.chromium.launch(**launch_options)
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

        recorder = None
        if args.record_video:
            from recording import WalkthroughRecording

            recorder = WalkthroughRecording(args.output)
            context = recorder.authenticated_context(
                browser, base, seed, worklist, guard
            )
        else:
            context = browser.new_context(
                viewport={"width": 1600, "height": 1100}, service_workers="block"
            )
        context.route("**/*", guard)
        page = context.new_page()
        if recorder:
            recorder.attach(page)
        passed = False

        def scene(title, seconds=2.5):
            if recorder:
                recorder.scene(page, title, seconds)

        console_errors = []
        expected_transport_console_errors = []
        page.on("pageerror", lambda error: page_errors.append(str(error)))

        def observe_console(message):
            if message.type != "error":
                return
            path = urlsplit(message.location.get("url", "")).path
            if (
                args.inject_link_failure
                and path.startswith("/api/care_imaging/studies/")
                and path.endswith("/report-links/")
                and "net::ERR_CONNECTION_FAILED" in message.text
            ):
                expected_transport_console_errors.append(message.text)
            else:
                console_errors.append(message.text)

        page.on("console", observe_console)
        native_dialogs = []

        def reject_native_dialog(dialog):
            native_dialogs.append(dialog.type)
            dialog.dismiss()

        page.on("dialog", reject_native_dialog)
        frame_paths = []
        viewer_fonts = []

        def response_observer(response):
            path = urlsplit(response.url).path
            if path.startswith("/imaging-viewer/") and path.endswith(".woff2"):
                viewer_fonts.append(
                    {
                        "path": path,
                        "status": response.status,
                        "sha256": hashlib.sha256(response.body()).hexdigest(),
                    }
                )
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
            if recorder:
                page.goto(base + worklist)
                expect(page.get_by_test_id("imaging-root")).to_be_visible(timeout=60000)
                scene("CARE technician worklist", 3)
            else:
                page.goto(base + "/login", wait_until="domcontentloaded")
                page.locator("#username").fill(seed["username"])
                page.locator("#password").fill(seed["password"])
                successful_response(
                    page,
                    "/api/v1/auth/login/",
                    lambda: page.get_by_role(
                        "button", name="Sign in", exact=True
                    ).click(),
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
            framework = shared_react_evidence(page)
            row = page.get_by_test_id("order-row-" + seed["imaging_order_id"])
            expect(row).to_be_visible()
            row.scroll_into_view_if_needed()
            scene("A newly authorized clinical imaging order", 3)
            navigation = page.get_by_role(
                "navigation", name="Imaging navigation", exact=True
            )
            navigation.get_by_role("tab", name="Radiologist", exact=True).click()
            page.wait_for_url(base + worklist + "/radiologist")
            scene("Radiologist worklist")
            expect(
                navigation.get_by_role("tab", name="Radiologist", exact=True)
            ).to_have_attribute("aria-selected", "true")
            navigation.get_by_role("tab", name="Technician", exact=True).click()
            page.wait_for_url(base + worklist)
            expect(
                navigation.get_by_role("tab", name="Technician", exact=True)
            ).to_have_attribute("aria-selected", "true")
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
            scene("Clinical service request linked to imaging", 3)
            page.screenshot(
                path=str(args.output / "care-order-extension.png"), full_page=True
            )
            print("Verified core clinical order extension before reporting", flush=True)
            page.goto(base + worklist)
            select_care_option(
                page,
                page.get_by_test_id("order-select"),
                label=re.compile(re.escape(seed["accession"])),
            )
            scene("Select the authorized clinical order")
            page.get_by_test_id("upload-files").set_input_files(files)
            scene("Sixteen generated DICOM files ready for import")
            page.get_by_test_id("upload-submit").click()
            expect(
                page.get_by_role("button", name="Complete import", exact=True)
            ).to_be_visible(timeout=180000)
            assert len(ingestions) == len(files), (
                "Not every UI upload returned a real receipt"
            )
            scene("Archive receipts received; identity review required", 3)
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
                    card.scroll_into_view_if_needed()
                    scene("Review patient identity and accession", 3)
                    select_care_option(
                        page,
                        card.get_by_test_id("reconciliation-order"),
                        label=re.compile(re.escape(seed["accession"])),
                    )
                    card.get_by_test_id("reconciliation-reason").fill(
                        "Generated fixture identity, issuer and accession verified against the synthetic CARE order"
                    )
                    scene("Document the verified clinical match")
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
            scene("Acquisition completeness reviewed", 3)
            issued_session = successful_response(
                page,
                f"/studies/{study_id}/viewer-sessions/",
                lambda: page.get_by_test_id("launch-viewer").click(),
            )
            viewer = page.get_by_test_id("viewer-frame")
            expect(viewer).to_be_visible(timeout=30000)
            iframe = viewer.element_handle().content_frame()
            rendered_canvas(iframe)
            scene("Real CT pixels rendered inside CARE")
            design = viewer_design_evidence(iframe)
            assert len(viewer_fonts) >= 2 and all(
                item["status"] == 200 for item in viewer_fonts
            ), viewer_fonts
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
            successful_response(
                page,
                f"/viewer-sessions/{issued_session['id']}/revoke/",
                lambda: page.get_by_role(
                    "button", name="End session", exact=True
                ).click(),
                expected=(204,),
            )
            expect(page.get_by_test_id("viewer-frame")).to_have_count(0)
            assert iframe.is_detached(), (
                "Ending the CARE viewer session retained its iframe"
            )
            page.goto(base + worklist)
            page.get_by_test_id("order-row-" + seed["imaging_order_id"]).get_by_role(
                "button", name="Manage", exact=True
            ).click()
            manage = page.get_by_role("dialog", name="Manage imaging order", exact=True)
            for status in ("arrived", "acquiring", "acquired", "qc"):
                select_care_option(
                    page, manage.get_by_label("Next status"), label=status
                )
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
                scene("Fulfillment status: " + status)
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
            scene("Technician quality control approved", 3)
            select_care_option(
                page, manage.get_by_label("Next status"), label="reporting"
            )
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
            scene("Hand off the QC-reviewed study for reporting", 3)
            if recorder:
                page.goto(base + worklist + "/studies/" + study_id)
                second_session = successful_response(
                    page,
                    f"/studies/{study_id}/viewer-sessions/",
                    lambda: page.get_by_test_id("launch-viewer").click(),
                )
                page.get_by_test_id("viewer-frame").scroll_into_view_if_needed()
                second_frame = (
                    page.get_by_test_id("viewer-frame").element_handle().content_frame()
                )
                rendered_canvas(second_frame)
                recorder.show_mpr(page, second_frame)
                successful_response(
                    page,
                    f"/viewer-sessions/{second_session['id']}/revoke/",
                    lambda: page.get_by_role(
                        "button", name="End session", exact=True
                    ).click(),
                    expected=(204,),
                )
                expect(page.get_by_test_id("viewer-frame")).to_have_count(0)
            page.goto(base + worklist + f"/orders/{seed['imaging_order_id']}/report")
            if page.get_by_label("Study for interpretation", exact=True).count():
                select_care_option(
                    page,
                    page.get_by_label("Study for interpretation", exact=True),
                    label="CT · 16 instances",
                )
            conclusion = "Synthetic phantom reviewed. This generated study has no clinical interpretation."
            page.get_by_label("Conclusion", exact=True).fill(conclusion)
            scene("Write the synthetic report conclusion", 3)
            draft = successful_response(
                page,
                "/diagnostic_report/",
                lambda: page.get_by_role(
                    "button", name="Save draft", exact=True
                ).click(),
            )
            report_id = draft["id"]
            scene("Draft saved in the core CARE report workflow", 3)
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
            page.get_by_role("button", name="Finalize report", exact=True).click()
            final_confirmation = page.get_by_role("alertdialog")
            expect(final_confirmation).to_be_visible()
            scene("Confirm report finalization", 3)
            final = successful_response(
                page,
                f"/diagnostic_report/{report_id}/",
                lambda: final_confirmation.get_by_role(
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
            scene("Final report content is locked", 3)
            page.locator("#app-loading").wait_for(state="hidden")
            page.screenshot(
                path=str(args.output / "care-final-report.png"), full_page=True
            )
            print(
                "Verified clinical QC progression and core report finalization",
                flush=True,
            )
            page.get_by_role("button", name="Amend report", exact=True).click()
            amendment_dialog = page.get_by_role(
                "dialog", name="Amend report", exact=True
            )
            expect(amendment_dialog).to_be_visible()
            amendment_dialog.get_by_label("Amendment reason", exact=True).fill(
                "Correct generated transcription for versioning verification"
            )
            scene("Create an auditable report amendment", 3)
            amendment = successful_response(
                page,
                f"/diagnostic_report/{report_id}/amend/",
                lambda: amendment_dialog.get_by_role(
                    "button", name="Create amendment", exact=True
                ).click(),
            )
            assert amendment["id"] != report_id and amendment["supersedes"] == report_id
            expect(page.get_by_label("Conclusion", exact=True)).to_be_editable()
            page.get_by_label("Conclusion", exact=True).fill(
                conclusion + " Amendment recorded."
            )
            scene("Amend the new report version", 3)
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
            scene("Amendment saved; the original final report remains unchanged", 4)
            page.locator("#app-loading").wait_for(state="hidden")
            page.screenshot(
                path=str(args.output / "care-amendment.png"), full_page=True
            )
            assert not page_errors, (
                "Uncaught browser errors occurred; inspect ignored local diagnostics"
            )
            assert not external, "Unexpected external network requests occurred"
            assert not console_errors, "Browser console errors occurred"
            assert not native_dialogs, (
                "A native browser dialog bypassed the CARE UI confirmation"
            )
            report = {
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "scope": "Local synthetic CARE UI integration; not clinical validation or production security approval",
                "ui_phase": "official-care-ui-registry",
                "care_select_portals_used": True,
                "care_manage_dialog_used": True,
                "care_tabs_route_navigation_used": True,
                "framework_sharing": framework,
                "care_report_confirmation_dialogs_used": True,
                "native_browser_dialogs": native_dialogs,
                "viewer_design": design,
                "self_hosted_viewer_font_responses": viewer_fonts,
                "host_end_session_revoked_and_detached_iframe": True,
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
                "browser_console_errors": console_errors,
                "expected_injected_transport_console_errors": expected_transport_console_errors,
                "injected_provenance_link_network_failures": len(link_faults),
                "video_recorded": bool(recorder),
                "video_mpr": recorder.mpr if recorder else None,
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
            passed = True
        except Exception:
            page.screenshot(path=str(args.output / "failure.png"), full_page=True)
            (args.output / "failure-page.txt").write_text(
                page.locator("body").inner_text()
            )
            (args.output / "failure-errors.json").write_text(
                json.dumps(
                    {
                        "page_errors": page_errors,
                        "console_errors": console_errors,
                        "external_hosts": external,
                    },
                    indent=2,
                )
            )
            raise
        finally:
            try:
                context.close()
                if recorder:
                    recorder.finish(passed=passed)
            finally:
                browser.close()


if __name__ == "__main__":
    main()
