#!/usr/bin/env python3
"""Verify an already completed synthetic native CARE workflow without resetting it.

Clinical records are read-only. A final-content overwrite is deliberately denied;
the only successful writes are authentication, a scoped viewer grant and its
revocation. Pair this browser/API result with ``native_fixture.audit`` for the
private report-source receipt snapshot.
"""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from native_workflow import api, linked_procedure, load_fixture, rendered_canvas


ROOT = Path(__file__).resolve().parents[2]


def run(args):
    expect.set_options(timeout=60000)
    url = urlsplit(args.origin)
    if (
        url.scheme != "http"
        or url.hostname not in {"localhost", "127.0.0.1"}
        or url.path not in {"", "/"}
        or url.username
        or url.password
        or url.query
        or url.fragment
    ):
        raise RuntimeError("Use only a task-local loopback synthetic CARE origin")
    seed, fixture = load_fixture(args.seed), load_fixture(args.fixture)
    assert seed["tenant_id"] == fixture["tenant_id"]
    relay = json.loads(args.relay.read_text())
    assert relay["synthetic_only"] is True and relay["status"] == "passed"
    assert relay["service_request_id"] == fixture["service_request_id"]
    origin = args.origin.rstrip("/")
    images_path = f"/api/care_imaging/native/service-requests/{fixture['service_request_id']}/images/"
    core_request = f"/api/v1/facility/{fixture['facility_id']}/service_request/{fixture['service_request_id']}/"
    report_root = f"/api/v1/patient/{fixture['patient_id']}/diagnostic_report/"
    frames = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=os.environ.get("CHROMIUM_EXECUTABLE")
            or shutil.which("chromium"),
            headless=True,
            args=[
                "--no-sandbox",
                "--use-gl=angle",
                "--use-angle=swiftshader",
                "--enable-unsafe-swiftshader",
            ],
        )
        context = browser.new_context(
            viewport={"width": 1440, "height": 1000}, service_workers="block"
        )
        page = context.new_page()
        page.on(
            "response",
            lambda response: frames.append(
                {"path": urlsplit(response.url).path, "status": response.status}
            )
            if "/api/care_imaging/viewer/" in response.url
            and "/frames/" in response.url
            else None,
        )
        try:
            page.goto(origin + "/login")
            page.locator("#username").fill(seed["username"])
            page.locator("#password").fill(seed["password"])
            page.get_by_role("button", name="Sign in", exact=True).click()
            page.wait_for_url(origin + "/")
            assert api(page, core_request)["status"] == "completed"
            reports = api(
                page, report_root + "?service_request=" + fixture["service_request_id"]
            )["results"]
            assert len(reports) == 1 and reports[0]["status"] == "final"
            report_path = report_root + reports[0]["id"] + "/"
            report = api(page, report_path)
            assert (
                report["category"]["code"] == "RAD"
                and report["code"]["code"] == fixture["diagnostic_report_code"]["code"]
            )
            api(
                page,
                report_path,
                method="PUT",
                body={
                    "status": "final",
                    "category": report["category"],
                    "code": report["code"],
                    "conclusion": "Blocked final-content overwrite verification",
                },
                expected=(400, 403, 409),
            )
            assert api(page, report_path)["conclusion"] == report["conclusion"]
            images = api(page, images_path)
            assert (
                len(images["studies"]) == 1
                and images["studies"][0]["id"] == relay["study_id"]
            )
            assert (
                images["studies"][0]["instance_count"]
                == relay["automatically_uploaded_originals"]
            )
            assert (
                linked_procedure(images, relay["study_id"]) == fixture["procedure_id"]
            )
            worklist = api(
                page,
                f"/api/care_imaging/native/service-requests/?facility={fixture['facility_id']}&location={fixture['location_id']}",
            )
            assert fixture["service_request_id"] not in {
                row["id"] for row in worklist["results"]
            }
            page.goto(
                origin
                + f"/facility/{fixture['facility_id']}/service_requests/{fixture['service_request_id']}"
            )
            action = page.get_by_test_id("native-view-images")
            expect(action).to_have_count(1)
            expect(action).to_be_visible()
            action.click()
            frame_element = page.get_by_test_id("viewer-frame")
            expect(frame_element).to_be_visible(timeout=60000)
            frame = frame_element.element_handle().content_frame()
            assert frame is not None
            rendered_canvas(frame)
            assert frames and all(
                row["status"] == 200
                and f"/studies/{relay['study_uid']}/" in row["path"]
                for row in frames
            )
            args.output.mkdir(parents=True, exist_ok=True, mode=0o700)
            page.screenshot(
                path=str(args.output / "completed-request-images.png"), full_page=True
            )
            page.get_by_role("dialog", name="View images", exact=True).get_by_role(
                "button", name="Close", exact=True
            ).focus()
            page.keyboard.press("Enter")
            expect(
                page.get_by_role("dialog", name="View images", exact=True)
            ).not_to_be_visible()
            expect(action).to_be_focused()
            page.screenshot(
                path=str(args.output / "completed-request-report.png"), full_page=True
            )
            result = {
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "synthetic_only": True,
                "scope": "Read-only clinical verification of the retained completed native CARE workflow",
                "service_request_id": fixture["service_request_id"],
                "report_id": report["id"],
                "study_id": relay["study_id"],
                "passed": True,
                "checks": {
                    "core_request_completed": True,
                    "native_report_final_and_immutable": True,
                    "report_radiology_category_and_real_code": True,
                    "native_procedure_association_retained": True,
                    "completed_request_absent_from_worklist": True,
                    "one_native_image_action_after_completion": True,
                    "real_ohif_still_renders_authorized_frames": True,
                    "keyboard_close_and_focus_restoration": True,
                },
                "frame_response_count": len(frames),
                "clinical_state_reset": False,
                "credentials_in_evidence": False,
            }
            (args.output / "result.json").write_text(
                json.dumps(result, indent=2) + "\n"
            )
            print(json.dumps(result, indent=2))
        finally:
            context.close()
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", default="http://127.0.0.1:3000")
    parser.add_argument(
        "--seed", type=Path, default=ROOT / "artifacts/integration/seed-a.json"
    )
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--relay", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    run(parser.parse_args())
