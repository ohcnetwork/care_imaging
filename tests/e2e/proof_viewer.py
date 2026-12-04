#!/usr/bin/env python3
"""Assert actual upstream OHIF frame retrieval + nonuniform grayscale canvas render."""

import hashlib
import json
import os
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:3000"


def main():
    manifest = json.loads((ROOT / "artifacts/synthetic/manifest.json").read_text())
    deadline = time.monotonic() + 60
    while True:
        try:
            with urllib.request.urlopen(BASE + "/app-config.js", timeout=5) as response:
                assert response.status == 200
            break
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(1)
    for path in [
        "/dicom-web/studies",
        "/system",
        "/plugins",
        "/instances",
        "/dicom-web/studies/2.25.999/metadata",
        "/dicom-web/studies?00100020=another-patient",
        "/dicom-web/studies?StudyInstanceUID="
        + manifest["study_uid"]
        + "&StudyInstanceUID=2.25.999",
        "/dicom-web/studies?StudyInstanceUID=2.25.999",
        "/dicom-web/studies?StudyInstanceUID="
        + manifest["study_uid"]
        + "&00100020=CARE-IMAGING-SYNTHETIC-001",
        "/dicom-web/studies?00100020=CARE-IMAGING-SYNTHETIC-001&StudyInstanceUID=2.25.999",
        "/dicom-web/studies?StudyInstanceUID=" + manifest["study_uid"] + "&unknown=1",
    ]:
        try:
            urllib.request.urlopen(BASE + path, timeout=5)
        except urllib.error.HTTPError as exc:
            assert exc.code == 403, (path, exc.code)
        else:
            raise AssertionError(f"Synthetic fixed-study proxy allowed {path}")
    with sync_playwright() as playwright:
        executable = os.environ.get("CHROMIUM_EXECUTABLE") or shutil.which("chromium")
        if not executable:
            raise SystemExit(
                "Set CHROMIUM_EXECUTABLE to a tested Chromium executable (system chromium not found)"
            )
        browser = playwright.chromium.launch(
            executable_path=executable,
            headless=True,
            args=[
                "--no-sandbox",
                "--use-gl=angle",
                "--use-angle=swiftshader",
                "--enable-unsafe-swiftshader",
            ],
        )
        context = browser.new_context(
            viewport={"width": 1440, "height": 1000},
            device_scale_factor=1,
            service_workers="block",
        )
        external = []

        def guard(route):
            host = urllib.parse.urlsplit(route.request.url).hostname
            if host and host not in {"127.0.0.1", "localhost"}:
                external.append(
                    {"host": host, "resource_type": route.request.resource_type}
                )
                route.abort()
            else:
                route.continue_()

        context.route("**/*", guard)
        page = context.new_page()
        (
            errors,
            frame_responses,
            bad_responses,
            console_errors,
            blocked_fonts,
            request_failures,
        ) = [], [], [], [], [], []

        def failed(request):
            host = urllib.parse.urlsplit(request.url).hostname
            if (
                host == "fonts.googleapis.com"
                and request.resource_type == "stylesheet"
                and request.failure == "csp"
            ):
                blocked_fonts.append(
                    {
                        "host": host,
                        "resource_type": request.resource_type,
                        "reason": "csp",
                    }
                )
            elif request.failure != "net::ERR_ABORTED":
                request_failures.append(
                    {
                        "path": urllib.parse.urlsplit(request.url).path,
                        "reason": request.failure,
                    }
                )

        page.on("requestfailed", failed)
        page.on(
            "response",
            lambda response: (
                bad_responses.append(
                    {
                        "status": response.status,
                        "path": urllib.parse.urlsplit(response.url).path,
                    }
                )
                if response.status >= 400
                else None
            ),
        )
        page.on(
            "console",
            lambda message: (
                console_errors.append(message.text) if message.type == "error" else None
            ),
        )
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on(
            "response",
            lambda response: (
                frame_responses.append(
                    {
                        "status": response.status,
                        "path": urllib.parse.urlsplit(response.url).path,
                    }
                )
                if "/frames/" in response.url
                else None
            ),
        )
        page.add_init_script(
            """window.__proofRenderEvents = 0; document.addEventListener('CORNERSTONE_IMAGE_RENDERED', () => window.__proofRenderEvents++, true);"""
        )
        started = time.monotonic()
        page.goto(
            BASE + "/viewer?StudyInstanceUIDs=" + manifest["study_uid"],
            wait_until="domcontentloaded",
            timeout=60000,
        )
        page.wait_for_function(
            """() => Array.from(document.querySelectorAll('canvas')).some(c => {
          if (c.width < 200 || c.height < 200) return false;
          try {
            const ctx = c.getContext('2d'); if (!ctx) return false;
            const d = ctx.getImageData(0,0,c.width,c.height).data;
            let min=255,max=0,nonblack=0,gray=0; const levels=new Set();
            for (let i=0;i<d.length;i+=4*17) {
              if(d[i]===d[i+1] && d[i+1]===d[i+2] && d[i+3]>0) {
                gray++; min=Math.min(min,d[i]); max=Math.max(max,d[i]); levels.add(d[i]);
                if(d[i]>30) nonblack++;
              }
            }
            return min<10 && max>240 && levels.size>30 && nonblack>500;
          } catch(e) { return false; }
        })""",
            timeout=90000,
        )
        elapsed = time.monotonic() - started
        page.wait_for_timeout(1000)
        body_text = page.locator("body").inner_text()
        assert (
            "Something went wrong" not in body_text
            and "Sorry, something went wrong" not in body_text
        ), body_text
        metrics = page.evaluate("""() => ({events:window.__proofRenderEvents, canvases:Array.from(document.querySelectorAll('canvas')).filter(c=>c.width>=200&&c.height>=200).map(c=> {
          const ctx=c.getContext('2d'); if(!ctx) return {width:c.width,height:c.height,context:'webgl'};
          const data=ctx.getImageData(0,0,c.width,c.height).data, levels=new Set(); let nonblack=0,min=255,max=0;
          for(let i=0;i<data.length;i+=68){if(data[i]===data[i+1]&&data[i+1]===data[i+2]&&data[i+3]>0){levels.add(data[i]);min=Math.min(min,data[i]);max=Math.max(max,data[i]);if(data[i]>30)nonblack++;}}
          return {width:c.width,height:c.height,grayscale_levels:levels.size,min,max,nonblack_samples:nonblack};
        })})""")
        page.screenshot(path=str(ROOT / "artifacts/ohif-synthetic.png"), full_page=True)
        (ROOT / "artifacts/viewer-page.txt").write_text(
            page.locator("body").inner_text()
        )
        assert frame_responses and all(
            row["status"] == 200 for row in frame_responses
        ), frame_responses
        assert not external, f"Unexpected external network requests: {external}"
        assert not errors, f"Uncaught browser errors: {errors}"
        assert not bad_responses, f"HTTP failures: {bad_responses}"
        assert not request_failures, f"Network failures: {request_failures}"
        unknown_console = [
            message
            for message in console_errors
            if not (
                "fonts.googleapis.com" in message
                and "Content Security Policy" in message
            )
        ]
        assert not unknown_console, f"Unexpected console errors: {unknown_console}"
        report = {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "scope": "Synthetic upstream render feasibility only; no clinical or latency SLO claim",
            "browser": browser.version,
            "headless": True,
            "render_backend": "Chromium SwiftShader software WebGL",
            "elapsed_navigation_to_canvas_seconds": round(elapsed, 3),
            "successful_frame_responses": len(frame_responses),
            "external_network_requests_intercepted": external,
            "blocked_optional_google_font_attempts": blocked_fonts,
            "expected_font_csp_console_errors": len(console_errors),
            "http_errors": bad_responses,
            "uncaught_errors": errors,
            "caught_error_toast": False,
            "canvas": metrics,
            "screenshot_sha256": hashlib.sha256(
                (ROOT / "artifacts/ohif-synthetic.png").read_bytes()
            ).hexdigest(),
        }
        (ROOT / "artifacts/viewer-proof.json").write_text(
            json.dumps(report, indent=2) + "\n"
        )
        print(json.dumps(report, indent=2))
        browser.close()


if __name__ == "__main__":
    main()
