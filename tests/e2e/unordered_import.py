#!/usr/bin/env python3
"""Actual CARE UI unordered DICOM import, patient search/review and viewing.

Confirms that reconciling an external study does not manufacture a clinical
ServiceRequest or ImagingOrder. Only generated DICOM and task-local seed data.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import time
from urllib.parse import urlsplit
import uuid

from playwright.sync_api import expect, sync_playwright
from pydicom import dcmread

from integrated_workflow import (
    care_api,
    rendered_canvas,
    select_care_option,
    successful_response,
    synthetic_stack,
)


ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:3000")
    parser.add_argument(
        "--seed", type=Path, default=ROOT / "artifacts/integration/seed-a.json"
    )
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/unordered-e2e")
    args = parser.parse_args()
    if urlsplit(args.base_url).hostname not in {"localhost", "127.0.0.1"}:
        raise SystemExit("Only a task-local loopback synthetic deployment is permitted")
    seed = json.loads(args.seed.read_text())
    if seed.get("synthetic_only") is not True or not str(
        seed.get("tenant_id", "")
    ).startswith("synthetic-"):
        raise SystemExit("An explicitly synthetic seed manifest is required")
    args.output.mkdir(mode=0o700, parents=True, exist_ok=True)
    fixture_seed = {**seed, "accession": "EXT" + uuid.uuid4().hex[:13].upper()}
    study_uid, files = synthetic_stack(
        fixture_seed,
        args.output / ("fixture-" + uuid.uuid4().hex),
        "UNORDERED-SYNTHETIC",
    )
    base = args.base_url.rstrip("/")
    worklist = f"/facility/{seed['facility_id']}/imaging"
    started = time.monotonic()
    with sync_playwright() as playwright:
        options = {
            "headless": True,
            "args": [
                "--no-sandbox",
                "--use-gl=angle",
                "--use-angle=swiftshader",
                "--enable-unsafe-swiftshader",
            ],
        }
        if executable := os.environ.get("CHROMIUM_EXECUTABLE") or shutil.which(
            "chromium"
        ):
            options["executable_path"] = executable
        browser = playwright.chromium.launch(**options)
        context = browser.new_context(
            viewport={"width": 1600, "height": 1100}, service_workers="block"
        )
        external, errors, ingestions, frames, frame_paths = [], [], [], [], []

        def guard(route):
            parsed = urlsplit(route.request.url)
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
        console_errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on(
            "console",
            lambda message: console_errors.append(message.text)
            if message.type == "error"
            else None,
        )

        def observe(response):
            path = urlsplit(response.url).path
            if (
                path == "/api/care_imaging/ingestions/"
                and response.request.method == "POST"
                and response.status == 201
            ):
                ingestions.append(response.json())
            if "/api/care_imaging/viewer/" in path and "/frames/" in path:
                frames.append(response.status)
                frame_paths.append(path)

        page.on("response", observe)
        try:
            page.goto(base + "/login")
            page.locator("#username").fill(seed["username"])
            page.locator("#password").fill(seed["password"])
            successful_response(
                page,
                "/api/v1/auth/login/",
                lambda: page.get_by_role("button", name="Sign in", exact=True).click(),
                expected=(200,),
            )
            assert (
                care_api(page, "/api/care_imaging/config/")["tenant"]["id"]
                == seed["tenant_id"]
            )
            patient = care_api(
                page,
                f"/api/v1/patient/{seed['patient_id']}/?facility={seed['facility_id']}",
            )
            identifier = patient["instance_identifiers"][0]
            core_order = care_api(
                page,
                f"/api/v1/facility/{seed['facility_id']}/service_request/{seed['service_request_id']}/",
            )
            # The host requires an authorized encounter context; show_all=true
            # expands to every ServiceRequest for that patient in the facility,
            # including other/null encounters, before applying the patient filter.
            core_list = f"/api/v1/facility/{seed['facility_id']}/service_request/?encounter={core_order['encounter']['id']}&show_all=true&patient={seed['patient_id']}"
            imaging_list = f"/api/care_imaging/orders/?patient={seed['patient_id']}"
            before_core = care_api(page, core_list)["count"]
            before_imaging = care_api(page, imaging_list)["count"]
            page.goto(base + worklist)
            select_care_option(
                page,
                page.get_by_test_id("order-select"),
                label="Unmatched import — reconciliation required",
            )
            page.get_by_label("Import reason", exact=True).fill(
                "Generated external CT with no local clinical order; verify synthetic identity before use"
            )
            page.get_by_test_id("upload-files").set_input_files(files)
            page.get_by_test_id("upload-submit").click()
            expect(
                page.get_by_role("button", name="Complete import", exact=True)
            ).to_be_visible(timeout=180000)
            assert len(ingestions) == 16
            assert all(row["state"] == "quarantined" for row in ingestions)
            study_ids = {row["study_id"] for row in ingestions}
            cases = {row["case_id"] for row in ingestions if row.get("case_id")}
            assert len(study_ids) == 1 and len(cases) == 1
            study_id, case_id = study_ids.pop(), cases.pop()
            page.goto(base + worklist + "/reconciliation")
            card = page.get_by_test_id("reconciliation-case-" + case_id)
            select_care_option(
                page,
                card.get_by_test_id("reconciliation-target"),
                label="External study — patient only",
            )
            select_care_option(
                page,
                card.get_by_test_id("reconciliation-patient-identifier-type"),
                label=identifier["config"]["config"]["display"],
            )
            card.get_by_test_id("reconciliation-patient-identifier").fill(
                identifier["value"]
            )
            successful_response(
                page,
                "/api/v1/patient/search/",
                lambda: card.get_by_role(
                    "button", name="Search CARE patients", exact=True
                ).click(),
            )
            card.get_by_role(
                "button", name=re.compile(r"^(Select patient|Verify patient)$")
            ).first.wait_for(state="visible")
            if card.get_by_role("button", name="Select patient", exact=True).count():
                card.get_by_role("button", name="Select patient", exact=True).click()
            else:
                card.get_by_role("button", name="Verify patient", exact=True).click()
                card.get_by_test_id("reconciliation-patient-birth-year").fill(
                    str(patient.get("year_of_birth") or patient["date_of_birth"][:4])
                )
                card.get_by_role("button", name="Verify identity", exact=True).click()
            expect(
                card.get_by_test_id("reconciliation-selected-patient")
            ).to_be_visible()
            card.get_by_test_id("reconciliation-reason").fill(
                "Generated source patient identifier, issuer and demographics explicitly verified against the synthetic CARE record"
            )
            resolved = successful_response(
                page,
                f"/reconciliation/{case_id}/resolve/",
                lambda: card.get_by_test_id("reconciliation-resolve").click(),
            )
            assert resolved["study"]["patient"]["id"] == seed["patient_id"]
            assert resolved["study"]["order_ids"] == []
            page.goto(base + worklist + "/studies/" + study_id)
            page.get_by_label("Completeness review reason", exact=True).fill(
                "All sixteen external generated CT slices received and reviewed"
            )
            successful_response(
                page,
                f"/studies/{study_id}/finalize/",
                lambda: page.get_by_role(
                    "button", name="Confirm acquisition complete", exact=True
                ).click(),
            )
            issued_session = successful_response(
                page,
                f"/studies/{study_id}/viewer-sessions/",
                lambda: page.get_by_test_id("launch-viewer").click(),
            )
            viewer = page.get_by_test_id("viewer-frame")
            expect(viewer).to_be_visible()
            rendered_canvas(viewer.element_handle().content_frame())
            assert frames and all(code == 200 for code in frames)
            expected_sops = {
                str(dcmread(path, stop_before_pixels=True).SOPInstanceUID)
                for path in files
            }
            assert all(
                f"/viewer/{issued_session['id']}/dicomweb/studies/{study_uid}/" in path
                and any(f"/instances/{sop}/frames/" in path for sop in expected_sops)
                for path in frame_paths
            )
            study = care_api(page, f"/api/care_imaging/studies/{study_id}/")
            assert (
                study["patient"]["id"] == seed["patient_id"]
                and study["order_ids"] == []
            )
            assert care_api(page, core_list)["count"] == before_core
            assert care_api(page, imaging_list)["count"] == before_imaging
            assert not errors and not external and not console_errors
            page.locator("#app-loading").wait_for(state="hidden")
            page.screenshot(
                path=str(args.output / "care-unordered-study.png"), full_page=True
            )
            result = {
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "scope": "Actual synthetic CARE unordered import/patient-search/review/viewer; no fabricated clinical order",
                "ui_phase": "official-care-ui-registry",
                "care_select_portals_used": True,
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "uploaded_instances": len(ingestions),
                "all_instances_quarantined_before_identity_review": True,
                "verified_patient_id": seed["patient_id"],
                "study_id": study_id,
                "study_uid": study_uid,
                "linked_order_count": 0,
                "clinical_order_count_unchanged": True,
                "imaging_order_count_unchanged": True,
                "successful_frame_requests": len(frames),
                "external_hosts_attempted": external,
                "uncaught_browser_errors": errors,
                "browser_console_errors": console_errors,
                "screenshots": {
                    path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in args.output.glob("*.png")
                    if path.name != "failure.png"
                },
            }
            (args.output / "result.json").write_text(
                json.dumps(result, indent=2) + "\n"
            )
            print(json.dumps(result, indent=2))
        except Exception:
            page.screenshot(path=str(args.output / "failure.png"), full_page=True)
            (args.output / "failure-page.txt").write_text(
                page.locator("body").inner_text()
            )
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    main()
