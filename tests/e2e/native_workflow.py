#!/usr/bin/env python3
"""Real native CARE report / Procedure / OHIF journey using fresh synthetic data.

Prerequisites: ``native_fixture.prepare`` has created a fresh synthetic subject,
the explicit protocol map includes its ActivityDefinition, and the small edge
middleware has uploaded generated DICOM for its native ServiceRequest. No API
response, image, permission or clinical resource is mocked. Authentication occurs
in an unrecorded browser context; recorded state stays only in process memory.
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
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/e2e"))
from integrated_workflow import rendered_canvas  # noqa: E402
from recording import WalkthroughRecording  # noqa: E402


def load_fixture(path):
    value = json.loads(path.read_text())
    if value.get("synthetic_only") is not True or not str(
        value.get("tenant_id", "")
    ).startswith("synthetic-"):
        raise RuntimeError("Only an explicitly generated synthetic fixture is accepted")
    return value


def api(page, path, *, method="GET", body=None, expected=(200,)):
    if not path.startswith("/api/") or path.startswith("//"):
        raise ValueError("Expected an inspected same-origin CARE API path")
    response = page.evaluate(
        """async ({path,method,body}) => {
          const response = await fetch(path, {method, cache:'no-store', redirect:'error',
            headers:{Authorization:'Bearer '+localStorage.getItem('care_access_token'),
              'Content-Type':'application/json'},
            body:body===null?undefined:JSON.stringify(body)});
          const text = await response.text();
          return {status:response.status, body:text?JSON.parse(text):null};
        }""",
        {"path": path, "method": method, "body": body},
    )
    assert response["status"] in expected, (
        f"Unexpected HTTP {response['status']} for {method} {path}"
    )
    return response["body"]


def observed_response(page, path, action, *, method="POST", expected=(200, 201)):
    with page.expect_response(
        lambda response: urlsplit(response.url).path == path
        and response.request.method == method,
        timeout=120000,
    ) as pending:
        action()
    response = pending.value
    assert response.status in expected, f"Unexpected HTTP {response.status} at {path}"
    return response.json()


def wait_report(page, path, *, conclusion, status):
    for _ in range(60):
        report = api(page, path)
        if report["status"] == status and conclusion in (
            report.get("conclusion") or ""
        ):
            return report
        page.wait_for_timeout(250)
    raise AssertionError(
        "The native CARE report did not reach the expected persisted state"
    )


def linked_procedure(images, study_id):
    return next(
        (
            row.get("procedure_id")
            for row in images["associations"]
            if row["study_id"] == study_id
        ),
        None,
    )


def run(args):
    expect.set_options(timeout=60000)
    parsed = urlsplit(args.origin)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"localhost", "127.0.0.1"}
        or parsed.username
        or parsed.password
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise RuntimeError("Only a task-local loopback CARE origin is accepted")
    seed, fixture = load_fixture(args.seed), load_fixture(args.fixture)
    relay = json.loads(args.relay.read_text())
    if relay.get("synthetic_only") is not True or relay.get("status") != "passed":
        raise RuntimeError(
            "A passed actual synthetic middleware receipt proof is required"
        )
    if relay["service_request_id"] != fixture["service_request_id"]:
        raise RuntimeError(
            "Middleware proof must identify the same fresh native CARE request"
        )
    assert relay["all_central_receipt_hashes_and_sizes_match"] is True
    assert seed["tenant_id"] == fixture["tenant_id"]
    assert seed["facility_id"] == fixture["facility_id"]
    previous = None
    resumed_report = None
    if args.resume_from:
        previous = load_fixture(args.resume_from)
        assert previous["tenant_id"] == fixture["tenant_id"]
        assert previous["service_request_id"] == fixture["service_request_id"]
        assert previous["study_id"] == relay["study_id"]
        assert previous["checks"]["upload_did_not_complete_native_procedure"] is True
        assert previous["checks"].get(
            "native_procedure_linked_from_actual_core_record"
        ) or previous["checks"].get(
            "native_procedure_link_confirmed_from_actual_core_record"
        )
    origin = args.origin.rstrip("/")
    args.output.mkdir(mode=0o700, parents=True, exist_ok=True)
    worklist = f"/facility/{fixture['facility_id']}/service_requests/{fixture['service_request_id']}"
    images_path = f"/api/care_imaging/native/service-requests/{fixture['service_request_id']}/images/"
    procedure_path = (
        f"/api/v1/patient/{fixture['patient_id']}/procedure/{fixture['procedure_id']}/"
    )
    report_root = f"/api/v1/patient/{fixture['patient_id']}/diagnostic_report/"
    errors, external, frame_responses, grants = [], [], [], []
    recorder = WalkthroughRecording(args.output / "video")
    passed = False
    result = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "synthetic_only": True,
        "scope": "Fresh native CARE ServiceRequest, Procedure, DiagnosticReport and real OHIF browser journey",
        "tenant_id": fixture["tenant_id"],
        "service_request_id": fixture["service_request_id"],
        "checks": {},
        "limitations": [
            "The middleware upload is proven separately by the real relay test.",
            "The native Procedure fixture starts unknown and is explicitly documented completed through the real core API.",
            "This generated CT workflow is not clinical validation or certification.",
        ],
    }
    if previous:
        result["scope"] = (
            "Resumed native CARE images and existing preliminary report browser journey"
        )
        result["prior_evidence"] = {
            "path": str(args.resume_from),
            "sha256": hashlib.sha256(args.resume_from.read_bytes()).hexdigest(),
            "passed": previous["passed"],
            "observed_checks": previous["checks"],
        }
        result["limitations"][1] = (
            "This recording resumes a completed Procedure and existing preliminary report; "
            "the earlier upload/unchanged-Procedure and first report evidence is preserved separately."
        )

    def guard(route):
        url = urlsplit(route.request.url)
        if url.scheme in {"http", "https"} and url.hostname not in {
            "localhost",
            "127.0.0.1",
        }:
            external.append(url.scheme + "://" + str(url.hostname))
            route.abort("blockedbyclient")
        else:
            route.continue_()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=True,
            executable_path=os.environ.get("CHROMIUM_EXECUTABLE")
            or shutil.which("chromium"),
            args=[
                "--no-sandbox",
                "--use-gl=angle",
                "--use-angle=swiftshader",
                "--enable-unsafe-swiftshader",
            ],
        )
        result["browser_version"] = browser.version
        unrecorded = browser.new_context(
            viewport={"width": 1440, "height": 1000}, service_workers="block"
        )
        unrecorded.set_default_timeout(60000)
        unrecorded.route("**/*", guard)
        try:
            login = unrecorded.new_page()
            login.goto(origin + "/login", wait_until="domcontentloaded")
            login.locator("#username").fill(seed["username"])
            login.locator("#password").fill(seed["password"])
            observed_response(
                login,
                "/api/v1/auth/login/",
                lambda: login.get_by_role("button", name="Sign in", exact=True).click(),
            )
            login.wait_for_url(origin + "/")
            foreign_seed = load_fixture(args.foreign_seed)
            if foreign_seed["tenant_id"] == seed["tenant_id"]:
                raise RuntimeError(
                    "The foreign fixture must belong to a different synthetic deployment"
                )
            foreign_origin = args.foreign_origin.rstrip("/")
            foreign_url = urlsplit(foreign_origin)
            if (
                foreign_url.scheme != "http"
                or foreign_url.hostname not in {"localhost", "127.0.0.1"}
                or foreign_url.path
            ):
                raise RuntimeError(
                    "Only a separate task-local loopback synthetic origin is accepted"
                )
            foreign_login = unrecorded.request.post(
                foreign_origin + "/api/v1/auth/login/",
                data={key: foreign_seed[key] for key in ("username", "password")},
            )
            assert foreign_login.status == 200
            foreign_token = foreign_login.json()["access"]
            rejected = unrecorded.request.get(
                origin + images_path,
                headers={"Authorization": "Bearer " + foreign_token},
            )
            assert rejected.status in {401, 403}
            absent = unrecorded.request.get(
                foreign_origin + images_path,
                headers={"Authorization": "Bearer " + foreign_token},
            )
            assert absent.status == 404
            del foreign_token
            result["checks"][
                "other_deployment_token_and_native_request_reference_denied"
            ] = True
            images = api(login, images_path)
            assert images["service_request"]["id"] == fixture["service_request_id"]
            assert images["service_request"]["patient"]["id"] == fixture["patient_id"]
            assert len(images["studies"]) == 1, (
                "Fresh source must have exactly one actual acquired study"
            )
            study = images["studies"][0]
            assert (
                study["id"] == relay["study_id"]
                and study["study_uid"] == relay["study_uid"]
            )
            assert study["instance_count"] == relay["automatically_uploaded_originals"]
            assert study["availability"] == "available" and study["instance_count"] > 0
            result["study_id"] = study["id"]
            result["study_uid"] = study["study_uid"]
            result["checks"]["durably_received_native_request_study_available"] = True
            procedure = api(login, procedure_path)
            if previous:
                assert procedure["status"] == "completed"
                assert linked_procedure(images, study["id"]) == fixture["procedure_id"]
                reports = api(
                    login,
                    report_root + "?service_request=" + fixture["service_request_id"],
                )["results"]
                assert len(reports) == 1 and reports[0]["status"] == "preliminary"
                resumed_report = api(login, report_root + reports[0]["id"] + "/")
                result["start_state"] = {
                    "procedure_status": procedure["status"],
                    "report_id": resumed_report["id"],
                    "report_status": resumed_report["status"],
                }
            else:
                assert (
                    procedure["status"]
                    == fixture["procedure_initial_status"]
                    == "unknown"
                )
                result["checks"]["upload_did_not_complete_native_procedure"] = True
            associate = f"/api/care_imaging/native/service-requests/{fixture['service_request_id']}/studies/{study['id']}/procedure/"
            for field in ("wrong_encounter_procedure_id", "wrong_patient_procedure_id"):
                api(
                    login,
                    associate,
                    method="POST",
                    body={"procedure_id": fixture[field]},
                    expected=(400, 403, 404),
                )
            result["checks"]["wrong_patient_and_encounter_procedure_links_denied"] = (
                True
            )
            assert linked_procedure(api(login, images_path), study["id"]) == (
                fixture["procedure_id"] if previous else None
            )
            state = unrecorded.storage_state()
        finally:
            unrecorded.close()

        context = browser.new_context(
            viewport={"width": 1440, "height": 1000},
            record_video_size={"width": 1440, "height": 1000},
            record_video_dir=str(args.output / "video/raw-video"),
            storage_state=state,
            service_workers="block",
            timezone_id="Asia/Kolkata",
        )
        context.set_default_timeout(60000)
        del state
        context.route("**/*", guard)
        page = context.new_page()
        recorder.attach(page)
        page.on("pageerror", lambda error: errors.append(str(error)))

        def observe(response):
            path = urlsplit(response.url).path
            if "/api/care_imaging/viewer/" in path and "/frames/" in path:
                frame_responses.append(response.status)
            if (
                path.endswith("/viewer-sessions/")
                and response.request.method == "POST"
                and response.status == 201
            ):
                grants.append(response.json())

        page.on("response", observe)
        try:
            anonymous = browser.new_context()
            try:
                response = anonymous.request.get(origin + images_path)
                assert response.status in {401, 403}
            finally:
                anonymous.close()
            result["checks"]["anonymous_native_images_denied"] = True
            page.goto(origin + worklist, wait_until="domcontentloaded")
            expect(page.get_by_test_id("native-view-images")).to_have_count(
                1, timeout=60000
            )
            expect(page.get_by_test_id("native-view-images")).to_be_visible(
                timeout=60000
            )
            if resumed_report:
                expect(
                    page.get_by_label("Conclusion", exact=True).first
                ).to_be_editable()
            else:
                expect(
                    page.get_by_role("button", name="Create Report", exact=True)
                ).to_be_visible()
            assert page.get_by_test_id("imaging-root").count() == 0
            if not previous:
                documented = api(
                    page, procedure_path, method="PUT", body={"status": "completed"}
                )
                assert (
                    documented["status"] == "completed"
                    and documented["is_primary_source"] is False
                )
                result["checks"][
                    "core_procedure_documented_by_authorized_clinician"
                ] = True
                result["checks"][
                    "native_service_request_and_first_report_ui_reused"
                ] = True
            else:
                result["checks"]["existing_native_preliminary_report_editor_reused"] = (
                    True
                )
            recorder.scene(page, "Open the imaging service request in CARE", 3)
            page.screenshot(
                path=str(args.output / "01-native-service-request.png"), full_page=True
            )
            page.get_by_test_id("native-view-images").click()
            dialog = page.get_by_role("dialog", name="View images", exact=True)
            expect(dialog).to_be_visible()
            if not previous:
                refresh_procedures = dialog.get_by_role(
                    "button", name="Refresh procedures", exact=True
                )
                expect(refresh_procedures).to_be_enabled(timeout=60000)
                observed_response(
                    page,
                    images_path,
                    lambda: refresh_procedures.click(),
                    method="GET",
                    expected=(200,),
                )
                trigger = dialog.get_by_role(
                    "combobox", name="Recorded procedure", exact=True
                )
                expect(trigger).to_be_enabled()
                trigger.click()
                page.get_by_role(
                    "option", name=re.compile(r"Computed tomography.*completed", re.I)
                ).click()
                observed_response(
                    page,
                    associate,
                    lambda: dialog.get_by_role(
                        "button", name="Link procedure", exact=True
                    ).click(),
                )
            assert (
                linked_procedure(api(page, images_path), study["id"])
                == fixture["procedure_id"]
            )
            result["checks"][
                "native_procedure_link_confirmed_from_actual_core_record"
            ] = True
            recorder.scene(
                page, "Review the performed CARE procedure and its images", 3
            )
            frame_element = page.get_by_test_id("viewer-frame")
            expect(frame_element).to_be_visible(timeout=60000)
            frame_element.scroll_into_view_if_needed()
            frame = frame_element.element_handle().content_frame()
            assert frame is not None
            rendered_canvas(frame)
            assert grants and all(
                "token" not in grant["launch_path"].lower() for grant in grants
            )
            assert all(
                study["study_uid"] not in grant["launch_path"] for grant in grants
            )
            result["checks"]["real_ohif_rendered_synthetic_dicom"] = True
            result["checks"]["viewer_launch_has_no_dicom_uid_or_access_token"] = True
            recorder.scene(
                page, "Review the acquired CT images in the scoped OHIF viewer", 5
            )
            page.screenshot(
                path=str(args.output / "02-native-ohif.png"), full_page=True
            )
            dialog.get_by_role("button", name="Close", exact=True).focus()
            page.keyboard.press("Enter")
            expect(dialog).not_to_be_visible(timeout=15000)
            last_grant = grants[-1]
            api(
                page,
                f"/api/care_imaging/viewer/{last_grant['id']}/config.js",
                expected=(401, 403, 404),
            )
            result["checks"]["closing_viewer_revoked_its_grant"] = True
            created = resumed_report or observed_response(
                page,
                report_root,
                lambda: page.get_by_role(
                    "button", name="Create Report", exact=True
                ).click(),
            )
            assert created["status"] == "preliminary"
            assert created["category"]["code"] == "RAD"
            assert created["code"]["code"] == fixture["diagnostic_report_code"]["code"]
            report_id = created["id"]
            report_path = report_root + report_id + "/"
            conclusion = "Synthetic CT phantom reviewed for software verification. No clinical interpretation."
            editor = page.get_by_label("Conclusion", exact=True).first
            expect(editor).to_be_editable(timeout=60000)
            editor.fill(conclusion)
            recorder.scene(page, "Write the report in CARE's existing report editor", 4)
            page.get_by_test_id("native-view-images").click()
            expect(dialog).to_be_visible()
            frame_element = page.get_by_test_id("viewer-frame")
            expect(frame_element).to_be_visible(timeout=60000)
            frame_element.scroll_into_view_if_needed()
            frame = frame_element.element_handle().content_frame()
            assert frame is not None
            rendered_canvas(frame)
            recorder.scene(
                page, "Consult the images while the report draft stays in CARE", 4
            )
            dialog.get_by_role("button", name="Close", exact=True).focus()
            page.keyboard.press("Enter")
            expect(dialog).not_to_be_visible(timeout=15000)
            expect(page.get_by_test_id("native-view-images")).to_be_focused()
            expect(editor).to_contain_text(conclusion)
            result["checks"]["unsaved_core_report_draft_preserved_across_viewer"] = True
            result["checks"]["viewer_close_restored_keyboard_focus"] = True
            saved = observed_response(
                page,
                "/api/v1/batch_requests/",
                lambda: page.get_by_role(
                    "button", name="Save Results", exact=True
                ).click(),
                expected=(200,),
            )
            assert all(200 <= row["status_code"] < 300 for row in saved["results"])
            wait_report(page, report_path, conclusion=conclusion, status="preliminary")
            result["checks"][
                "core_report_radiology_category_and_real_code_verified"
            ] = True
            result["checks"]["core_report_draft_saved_without_custom_editor"] = True
            recorder.scene(page, "Save and review the report in CARE", 3)
            page.screenshot(
                path=str(args.output / "03-native-report-draft.png"), full_page=True
            )
            approve = page.get_by_role("button", name="Approve Results", exact=True)
            expect(approve).to_be_enabled(timeout=30000)
            approve.click()
            confirmation = page.get_by_role("alertdialog", name="Confirm", exact=True)
            observed_response(
                page,
                report_path,
                lambda: confirmation.get_by_role(
                    "button", name=re.compile(r"^Approve(?:\s|$)")
                ).click(),
                method="PUT",
                expected=(200,),
            )
            final = wait_report(
                page, report_path, conclusion=conclusion, status="final"
            )
            assert final["category"]["code"] == "RAD"
            assert final["service_request"]["id"] == fixture["service_request_id"]
            assert not final["observations"], (
                "No fake laboratory observations are needed"
            )
            result["report_id"] = report_id
            result["checks"]["native_report_review_and_finalization_completed"] = True
            result["checks"]["no_fake_laboratory_observations"] = True
            expect(page.get_by_test_id("native-view-images")).to_have_count(1)
            expect(page.get_by_test_id("native-view-images")).to_be_visible()
            result["checks"][
                "single_native_image_action_remains_after_final_report"
            ] = True
            recorder.scene(page, "Approve the final native CARE radiology report", 4)
            page.screenshot(
                path=str(args.output / "04-native-report-final.png"), full_page=True
            )
            api(
                page,
                report_path,
                method="PUT",
                body={
                    "status": "final",
                    "category": final["category"],
                    "code": final["code"],
                    "conclusion": "Unexpected attempt to overwrite the final report",
                },
                expected=(400, 403, 409),
            )
            assert api(page, report_path)["conclusion"] == final["conclusion"]
            result["checks"]["final_native_report_content_immutable"] = True
            page.get_by_role(
                "button", name=re.compile(r"^Mark as Complete(?:\s|$)")
            ).click()
            completion = page.get_by_role(
                "dialog", name="Add Completion Note", exact=True
            )
            completion.get_by_label("Completion Note", exact=True).fill(
                "Generated CT images received and native report finalized; software verification only."
            )
            request_path = f"/api/v1/facility/{fixture['facility_id']}/service_request/{fixture['service_request_id']}/"
            completed = observed_response(
                page,
                request_path,
                lambda: completion.get_by_role(
                    "button", name="Save & Complete", exact=True
                ).click(),
                method="PATCH",
                expected=(200,),
            )
            assert completed["status"] == "completed"
            worklist_rows = api(
                page,
                f"/api/care_imaging/native/service-requests/?facility={fixture['facility_id']}&location={fixture['location_id']}",
            )
            assert fixture["service_request_id"] not in [
                row["id"] for row in worklist_rows["results"]
            ]
            expect(page.get_by_test_id("native-view-images")).to_have_count(1)
            expect(page.get_by_test_id("native-view-images")).to_be_visible()
            result["checks"][
                "native_clinical_completion_removes_request_from_worklist"
            ] = True
            result["checks"]["completed_native_request_keeps_image_access"] = True
            recorder.scene(
                page, "Complete the service request using CARE's existing flow", 3
            )
            page.screenshot(
                path=str(args.output / "05-native-request-completed.png"),
                full_page=True,
            )
            assert frame_responses and all(status == 200 for status in frame_responses)
            assert not external, "Browser requested an external origin"
            assert not errors, "Browser raised an uncaught error"
            result["checks"]["actual_authorized_frame_retrieval"] = True
            result["checks"]["no_external_browser_requests"] = True
            result["checks"]["no_uncaught_browser_errors"] = True
            passed = True
        finally:
            if not passed:
                page.screenshot(path=str(args.output / "failed.png"), full_page=True)
            context.close()
            recorder.finish(passed=passed)
            browser.close()
            result.update(
                passed=passed,
                frame_response_count=len(frame_responses),
                uncaught_browser_errors=errors,
                external_browser_origins=external,
                credentials_in_evidence=False,
                video="video/walkthrough.webm"
                if passed
                else "video/walkthrough-failed.webm",
            )
            (args.output / "result.json").write_text(
                json.dumps(result, indent=2) + "\n"
            )
    print(json.dumps(result, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", default="http://127.0.0.1:3000")
    parser.add_argument(
        "--seed", type=Path, default=ROOT / "artifacts/integration/seed-a.json"
    )
    parser.add_argument("--foreign-origin", default="http://127.0.0.1:3002")
    parser.add_argument(
        "--foreign-seed", type=Path, default=ROOT / "artifacts/integration/seed-b.json"
    )
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument(
        "--resume-from",
        type=Path,
        help="Preserved earlier result for this same native request; never resets clinical state",
    )
    parser.add_argument(
        "--relay", type=Path, default=ROOT / "artifacts/native/relay-a.json"
    )
    parser.add_argument(
        "--output", type=Path, default=ROOT / "artifacts/native/workflow"
    )
    run(parser.parse_args())
    return 0


if __name__ == "__main__":
    sys.exit(main())
