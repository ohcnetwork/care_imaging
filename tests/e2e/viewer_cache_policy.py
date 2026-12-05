#!/usr/bin/env python3
"""Observe CARE CacheStorage with service workers allowed after real image viewing.

This is a task-local generated-data check, not a claim that CARE has no service
worker. It uses the deployed host's normal registration behavior and creates only
its own short-lived viewer grant.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from integrated_workflow import care_api, rendered_canvas, successful_response


ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", default="http://127.0.0.1:3000")
    parser.add_argument(
        "--seed", type=Path, default=ROOT / "artifacts/integration/seed-a.json"
    )
    parser.add_argument(
        "--output", type=Path, default=ROOT / "artifacts/security-viewer-cache.json"
    )
    args = parser.parse_args()
    parsed = urlsplit(args.origin)
    if (
        parsed.hostname not in {"127.0.0.1", "localhost"}
        or parsed.scheme != "http"
        or parsed.path not in {"", "/"}
    ):
        raise RuntimeError("Only loopback synthetic CARE is accepted")
    seed = json.loads(args.seed.read_text())
    if seed.get("synthetic_only") is not True or not seed.get(
        "tenant_id", ""
    ).startswith("synthetic-"):
        raise RuntimeError("Explicit generated-data deployment seed required")
    errors, external, console_errors = [], [], []
    session = None
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=shutil.which("chromium"),
            headless=True,
            args=[
                "--no-sandbox",
                "--use-gl=angle",
                "--use-angle=swiftshader",
                "--enable-unsafe-swiftshader",
            ],
        )
        context = browser.new_context(
            service_workers="allow", viewport={"width": 1440, "height": 1000}
        )

        def observe(request):
            url = urlsplit(request.url)
            if url.scheme in {"http", "https"} and url.hostname not in {
                "127.0.0.1",
                "localhost",
            }:
                external.append(url.hostname)

        def guard(route):
            url = urlsplit(route.request.url)
            if url.scheme in {"http", "https"} and url.hostname not in {
                "127.0.0.1",
                "localhost",
            }:
                route.abort()
            else:
                route.continue_()

        context.on("request", observe)
        context.route("**/*", guard)
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on(
            "console",
            lambda message: console_errors.append(message.text)
            if message.type == "error"
            else None,
        )
        try:
            page.goto(args.origin.rstrip("/") + "/login")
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
            page.goto(
                args.origin.rstrip("/")
                + f"/facility/{seed['facility_id']}/imaging/studies/{seed['study_id']}"
            )
            session = successful_response(
                page,
                f"/studies/{seed['study_id']}/viewer-sessions/",
                lambda: page.get_by_test_id("launch-viewer").click(),
            )
            viewer = page.get_by_test_id("viewer-frame")
            expect(viewer).to_be_visible()
            rendered_canvas(viewer.element_handle().content_frame())
            evidence = page.evaluate("""async () => {
              const registrations = navigator.serviceWorker ? await navigator.serviceWorker.getRegistrations() : [];
              const names = await caches.keys(); let entries=0, imagingEntries=0, dicomEntries=0;
              for (const name of names) {
                const cache=await caches.open(name);
                for (const request of await cache.keys()) {
                  entries++;
                  const path=new URL(request.url).pathname;
                  if(path.startsWith('/api/care_imaging/') || path.startsWith('/imaging-viewer/')) imagingEntries++;
                  const response=await cache.match(request);
                  const type=response?.headers.get('content-type') || '';
                  if(type.includes('application/dicom') || type.includes('multipart/related')) dicomEntries++;
                }
              }
              return {service_worker_registrations:registrations.length,
                active_service_workers:registrations.filter(r=>r.active).length,
                cache_names_observed:names.length,cache_entries_observed:entries,
                imaging_runtime_cache_entries:imagingEntries,dicom_cache_entries:dicomEntries};
            }""")
            assert (
                evidence["imaging_runtime_cache_entries"] == 0
                and evidence["dicom_cache_entries"] == 0
            )
            assert not errors and not external and not console_errors
            args.output.parent.mkdir(parents=True, exist_ok=True)
            screenshot = args.output.with_suffix(".png")
            page.screenshot(path=str(screenshot), full_page=True)
            evidence.update(
                {
                    "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                    "scope": "Task-local CARE normal service-worker behavior with generated CT viewing; CacheStorage observation only",
                    "ui_phase": "official-care-ui-registry",
                    "service_workers_allowed": True,
                    "real_viewer_rendered": True,
                    "external_hosts_attempted": sorted(set(external)),
                    "uncaught_browser_errors": errors,
                    "browser_console_errors": console_errors,
                    "passed": True,
                    "credentials_in_evidence": False,
                    "screenshot_sha256": hashlib.sha256(
                        screenshot.read_bytes()
                    ).hexdigest(),
                }
            )
            args.output.write_text(json.dumps(evidence, indent=2) + "\n")
            print(json.dumps(evidence, indent=2))
        finally:
            if session:
                care_api(
                    page,
                    f"/api/care_imaging/viewer-sessions/{session['id']}/revoke/",
                    method="POST",
                    body={},
                )
            browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
