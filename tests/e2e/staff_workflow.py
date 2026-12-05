#!/usr/bin/env python3
"""Observe CARE UI operational controls as an actual synthetic Staff user."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from integrated_workflow import (
    care_api,
    read_seed,
    select_care_option,
    successful_response,
)


ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", default="http://127.0.0.1:3000")
    parser.add_argument(
        "--seed", type=Path, default=ROOT / "artifacts/integration/seed-a.json"
    )
    parser.add_argument(
        "--staff-seed", type=Path, default=ROOT / "artifacts/integration/staff-a.json"
    )
    parser.add_argument("--completed-subject", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    origin = urlsplit(args.origin)
    if (
        origin.scheme != "http"
        or origin.hostname not in {"localhost", "127.0.0.1"}
        or origin.path not in {"", "/"}
    ):
        raise SystemExit("Only the task-local loopback synthetic origin is accepted")
    seed = read_seed(args.seed)
    staff = json.loads(args.staff_seed.read_text())
    subject = json.loads(args.completed_subject.read_text())
    if (
        staff.get("synthetic_only") is not True
        or staff.get("tenant_id") != seed["tenant_id"]
        or staff.get("facility_id") != seed["facility_id"]
        or subject["facility_id"] != seed["facility_id"]
    ):
        raise SystemExit(
            "Synthetic Staff and subjects must belong to the same deployment/facility"
        )
    args.output.mkdir(mode=0o700, parents=True, exist_ok=True)
    errors, external, console_errors = [], [], []
    base = args.origin.rstrip("/")
    worklist = f"/facility/{seed['facility_id']}/imaging"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=shutil.which("chromium"),
            headless=True,
            args=["--no-sandbox"],
        )
        context = browser.new_context(
            viewport={"width": 1600, "height": 1100}, service_workers="block"
        )

        def guard(route):
            url = urlsplit(route.request.url)
            if url.scheme in {"http", "https"} and url.hostname not in {
                "localhost",
                "127.0.0.1",
            }:
                external.append(url.hostname)
                route.abort()
            else:
                route.continue_()

        context.route("**/*", guard)
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on(
            "console",
            lambda message: console_errors.append(message.text)
            if message.type == "error"
            else None,
        )

        def login(fixture):
            page.goto(base + "/login")
            page.locator("#username").fill(fixture["username"])
            page.locator("#password").fill(fixture["password"])
            successful_response(
                page,
                "/api/v1/auth/login/",
                lambda: page.get_by_role("button", name="Sign in", exact=True).click(),
                expected=(200,),
            )

        try:
            # Setup only: create a fresh authorized clinical source as physician.
            # Every Staff operational action below uses visible CARE controls.
            login(seed)
            core_root = f"/api/v1/facility/{seed['facility_id']}/service_request/"
            source = care_api(page, core_root + seed["service_request_id"] + "/")
            clinical = care_api(
                page,
                core_root + "apply_activity_definition/",
                method="POST",
                body={
                    "activity_definition": source["activity_definition"]["slug"],
                    "encounter": source["encounter"]["id"],
                    "service_request": {
                        "status": "active",
                        "intent": "order",
                        "priority": "stat",
                        "requester": seed["user_id"],
                        "note": "Generated CARE UI Staff verification subject",
                    },
                },
            )
            orders = care_api(
                page, "/api/care_imaging/orders/?service_request=" + clinical["id"]
            )
            assert orders["count"] == 1
            order = orders["results"][0]
            context.close()
            context = browser.new_context(
                viewport={"width": 1600, "height": 1100}, service_workers="block"
            )
            context.route("**/*", guard)
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on(
                "console",
                lambda message: console_errors.append(message.text)
                if message.type == "error"
                else None,
            )
            login(staff)
            config = care_api(page, "/api/care_imaging/config/")
            assert config["tenant"]["id"] == seed["tenant_id"]
            assert config["permissions"]["can_manage_imaging_workflow"]
            page.goto(base + worklist)
            row = page.get_by_test_id("order-row-" + order["id"])
            expect(row).to_be_visible(timeout=60000)
            row.get_by_role("button", name="Manage", exact=True).click()
            manage = page.get_by_role("dialog", name="Manage imaging order", exact=True)
            select_care_option(
                page, manage.get_by_label("Next status"), label="arrived"
            )
            manage.get_by_label("Transition reason", exact=True).fill(
                "Synthetic technician confirmed arrival through CARE controls"
            )
            arrived = successful_response(
                page,
                f"/orders/{order['id']}/transition/",
                lambda: manage.get_by_role(
                    "button", name="Update status", exact=True
                ).click(),
            )
            assert arrived["status"] == "arrived"
            assert not arrived["permissions"]["can_write_diagnostic_report"]
            page.screenshot(
                path=str(args.output / "care-staff-arrival.png"), full_page=True
            )
            # This subject already has available/QC-reviewed images and a final
            # clinical report. A Staff user still has no verification action.
            page.goto(base + worklist)
            page.get_by_test_id("order-row-" + subject["imaging_order_id"]).get_by_role(
                "button", name="Manage", exact=True
            ).click()
            manage = page.get_by_role("dialog", name="Manage imaging order", exact=True)
            manage.get_by_label("Next status").click()
            expect(
                page.get_by_role("option", name="verified", exact=True)
            ).to_have_count(0)
            expect(
                page.get_by_role("option", name="communicated", exact=True)
            ).to_have_count(0)
            page.keyboard.press("Escape")
            page.goto(base + worklist + f"/orders/{subject['imaging_order_id']}/report")
            expect(page.get_by_label("Conclusion", exact=True)).to_have_attribute(
                "readonly", ""
            )
            for title in ("Save draft", "Finalize report", "Amend report"):
                control = page.get_by_role("button", name=title, exact=True)
                if control.count():
                    expect(control).to_be_disabled()
            page.locator("#app-loading").wait_for(state="hidden")
            page.screenshot(
                path=str(args.output / "care-staff-report-readonly.png"), full_page=True
            )
            assert not errors and not external and not console_errors
            result = {
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "scope": "Synthetic actual Staff CARE UI operational permission controls; server enforcement covered by separate API suite",
                "ui_phase": "official-care-ui-registry",
                "staff_arrival_through_dialog": True,
                "clinical_report_controls_disabled": True,
                "verified_and_communicated_not_offered": True,
                "new_service_request_id": clinical["id"],
                "new_imaging_order_id": order["id"],
                "uncaught_browser_errors": errors,
                "browser_console_errors": console_errors,
                "external_hosts_attempted": external,
                "credentials_in_evidence": False,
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
