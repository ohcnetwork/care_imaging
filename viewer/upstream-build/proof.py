"""Real CARE login -> study session -> modern custom OHIF render and controls."""
import argparse
import hashlib
import json
import shutil
import time
from datetime import UTC, datetime
from email import policy
from email.parser import BytesParser
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright
from pydicom import dcmread

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:3000")
    parser.add_argument("--seed", type=Path, default=ROOT / "artifacts/integration/seed-a.json")
    parser.add_argument("--mpr", action="store_true")
    parser.add_argument("--skip-expiry", action="store_true",
                        help="Run rendering/controls only; explicitly report expiry as not rerun")
    parser.add_argument("--evidence-prefix", default="care-modern-ohif")
    args = parser.parse_args()
    seed = json.loads(args.seed.read_text())
    fixture = json.loads((ROOT / "artifacts/synthetic/manifest.json").read_text())
    assert seed["study_uid"] == fixture["study_uid"], "This proof accepts only the generated phantom"
    expected_frame_hashes = {
        item["sop_uid"]: hashlib.sha256(dcmread(ROOT / "artifacts/synthetic" / item["path"]).PixelData).hexdigest()
        for item in fixture["instances"]
    }
    target = ROOT / "artifacts/enterprise"
    target.mkdir(parents=True, exist_ok=True)
    prefix = args.evidence_prefix
    (target / f"{prefix}-proof.json").unlink(missing_ok=True)
    with sync_playwright() as playwright:
        api = playwright.request.new_context(base_url=args.base)
        login = api.post("/api/v1/auth/login/", data={
            "username": seed["username"], "password": seed["password"],
        })
        assert login.ok, f"CARE login returned HTTP {login.status}"
        access = login.json()["access"]
        session = api.post(f"/api/care_imaging/studies/{seed['study_id']}/viewer-sessions/",
                           headers={"Authorization": f"Bearer {access}"}, data={})
        assert session.status == 201, f"Study session returned HTTP {session.status}"
        session_data = session.json()
        launch = session_data["launch_path"]
        assert "?" not in launch, "Viewer launch must carry no UID or token in query parameters"
        browser = playwright.chromium.launch(executable_path=shutil.which("chromium"), headless=True,
                                             args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        context = browser.new_context(storage_state=api.storage_state(),
                                      viewport={"width": 1440, "height": 1000}, service_workers="block")
        errors, console, external, failed, frames, http_errors = [], [], [], [], [], []
        frame_objects = []
        allowed_origin = urlsplit(args.base).netloc

        def guard(route):
            url = urlsplit(route.request.url)
            if url.scheme in {"http", "https"} and url.netloc != allowed_origin:
                external.append({"origin": url.netloc, "type": route.request.resource_type})
                route.abort()
            elif "/frames/" in url.path:
                # Chromium's DevTools response.body() can convert multipart bytes
                # to UTF-8. Hash the exact binary response delivered to the loader.
                raw = route.fetch(max_redirects=0)
                frame_objects.append(raw)
                route.fulfill(response=raw)
            else:
                route.continue_()

        context.route("**/*", guard)
        context.on("requestfailed", lambda request: failed.append({"path": urlsplit(request.url).path, "failure": request.failure}))

        def response(result):
            path = urlsplit(result.url).path
            if "/frames/" in path:
                frames.append({"status": result.status, "path": path})
            if result.status >= 400:
                http_errors.append({"status": result.status, "path": path})

        context.on("response", response)
        page = context.new_page()
        if not args.skip_expiry:
            page.clock.install()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("console", lambda message: console.append(message.text) if message.type == "error" else None)
        started = time.monotonic()
        page.goto(args.base + launch, wait_until="domcontentloaded", timeout=60000)
        try:
            page.get_by_test_id("care-ohif-workstation").wait_for(timeout=60000)
            page.wait_for_function("""() => Array.from(document.querySelectorAll('[data-testid="dicom-viewport"] canvas')).some(c => {
              if(c.width < 200 || c.height < 200) return false;
              const ctx=c.getContext('2d'); if(!ctx) return false;
              const d=ctx.getImageData(0,0,c.width,c.height).data; const levels=new Set();
              let bright=0; for(let i=0;i<d.length;i+=68) if(d[i]===d[i+1]&&d[i+1]===d[i+2]&&d[i+3]>0){levels.add(d[i]);if(d[i]>30)bright++;}
              return levels.size>30 && bright>500;
            })""", timeout=60000)
            render_seconds = round(time.monotonic() - started, 3)
            assert page.get_by_role("alert").count() == 0, page.locator("body").inner_text()
            assert "Something went wrong" not in page.locator("body").inner_text()
            page.get_by_role("button", name="Next image", exact=True).click()
            page.get_by_text("Image 2 of", exact=False).wait_for(timeout=15000)
            page.get_by_role("button", name="Zoom", exact=True).click()
            assert page.get_by_role("button", name="Zoom", exact=True).get_attribute("aria-pressed") == "true"
            viewport = page.get_by_test_id("dicom-viewport")
            box = viewport.bounding_box()
            before = viewport.screenshot()
            page.mouse.move(box["x"] + box["width"] * .5, box["y"] + box["height"] * .5)
            page.mouse.down(); page.mouse.move(box["x"] + box["width"] * .5, box["y"] + box["height"] * .65, steps=10); page.mouse.up()
            page.wait_for_timeout(300)
            assert before != viewport.screenshot(), "Zoom drag did not change the rendered viewport"
            page.get_by_role("button", name="Reset view", exact=True).click()
            page.get_by_role("button", name="Measure length", exact=True).click()
            page.mouse.click(box["x"] + box["width"] * .4, box["y"] + box["height"] * .45)
            page.mouse.move(box["x"] + box["width"] * .6, box["y"] + box["height"] * .45, steps=10)
            page.mouse.click(box["x"] + box["width"] * .6, box["y"] + box["height"] * .45)
            length = page.locator(".care-mark").filter(has_text="Length · Image 2")
            length.wait_for(timeout=10000)
            assert "mm" in length.inner_text(), "Calibrated measurement missing"
            page.get_by_role("button", name="Clear measurements", exact=True).click()
            length.wait_for(state="detached", timeout=3000)
            mpr_evidence = None
            if args.mpr:
                page.get_by_role("button", name="MPR", exact=True).click()
                mpr = page.get_by_test_id("mpr-layout")
                page.wait_for_function("() => !!document.querySelector('[data-testid=mpr-layout]')?.dataset.volumeGeometry || !!document.querySelector('[data-testid=mpr-layout] [role=alert]')", timeout=65000)
                assert mpr.get_attribute("data-volume-geometry"), mpr.inner_text()
                geometry = json.loads(mpr.get_attribute("data-volume-geometry"))
                probes = json.loads(mpr.get_attribute("data-volume-probes"))
                assert geometry["dimensions"] == [128, 128, 16], geometry
                assert geometry["spacing"] == [1, 1, 2], geometry
                assert geometry["origin"] == [0, 0, 0], geometry
                assert geometry["direction"] == [1, 0, 0, 0, 1, 0, 0, 0, 1], geometry
                assert [item["value"] for item in probes] == [-1000, 0, 8, 15], probes
                page.wait_for_function("""() => ['axial','coronal','sagittal'].every(plane => {
                  const canvas=document.querySelector(`[data-testid=mpr-${plane}] canvas`);
                  if(!canvas || canvas.width<100 || canvas.height<100)return false;
                  const context=canvas.getContext('2d');if(!context)return false;
                  const pixels=context.getImageData(0,0,canvas.width,canvas.height).data,levels=new Set();let count=0;
                  for(let i=0;i<pixels.length;i+=68)if(pixels[i]===pixels[i+1]&&pixels[i+1]===pixels[i+2]&&pixels[i+3]>0){levels.add(pixels[i]);if(pixels[i]>30)count++;}
                  return levels.size>8 && count>100;
                })""", timeout=30000)
                before_plane = page.get_by_test_id("mpr-axial").screenshot()
                page.get_by_role("button", name="Next axial plane", exact=True).click()
                page.wait_for_timeout(250)
                assert before_plane != page.get_by_test_id("mpr-axial").screenshot(), "MPR plane navigation did not change pixels"
                page.screenshot(path=str(target / f"{prefix}-mpr.png"), full_page=True)
                mpr_evidence = {"geometry": geometry, "voxel_probes": probes,
                                "three_orthogonal_planes_rendered": True, "axial_navigation_changes_pixels": True}
                page.get_by_role("button", name="MPR", exact=True).click()
            page.get_by_role("button", name="Window / level", exact=True).click()
            page.wait_for_timeout(500)
            body = page.locator("body").inner_text()
            assert "Something went wrong" not in body, body
            assert not page.get_by_role("alert").count(), body
            assert frames and all(row["status"] == 200 for row in frames), frames
            verified_frames = set()
            for result in frame_objects:
                header = result.headers["content-type"]
                message = BytesParser(policy=policy.default).parsebytes(
                    f"Content-Type: {header}\r\nMIME-Version: 1.0\r\n\r\n".encode() + result.body())
                parts = list(message.iter_parts())
                assert len(parts) == 1, "Expected a single WADO frame part"
                sop = urlsplit(result.url).path.split("/instances/")[1].split("/")[0]
                digest = hashlib.sha256(parts[0].get_payload(decode=True)).hexdigest()
                assert digest == expected_frame_hashes[sop], "WADO frame bytes differ from generated DICOM pixels"
                verified_frames.add(sop)
            if args.mpr:
                assert len(verified_frames) == 16, "MPR did not retrieve and verify all 16 original frame payloads"
            assert not errors and not console and not http_errors and not external and not failed, {
                "page_errors": errors, "console": console, "http": http_errors, "external": external, "failed": failed}
            screenshot = target / f"{prefix}.png"
            page.screenshot(path=str(screenshot), full_page=True)
            if not args.skip_expiry:
                if args.mpr:
                    page.get_by_role("button", name="MPR", exact=True).click()
                    page.wait_for_function("() => !!document.querySelector('[data-testid=mpr-layout]')?.dataset.volumeGeometry", timeout=60000)
                # Exercise the rendered application's real expiry timer; backend
                # expiry/revocation is verified separately with server-side tests.
                page.clock.fast_forward(301000)
                page.get_by_role("alert").filter(has_text="session has expired").wait_for(timeout=5000)
                assert viewport.count() == 0, "Expired session retained the image viewport"
                assert not page.locator("canvas").count(), "Expired session retained a rendered canvas"
                assert not errors and not console, {"page_errors": errors, "console": console}
            report = {"timestamp": datetime.now(UTC).isoformat(), "ohif": "3.13.18", "cornerstone": "5.6.8",
                      "scope": "Real CARE auth/session/gateway and generated single-frame CT; no diagnostic validation",
                      "navigation_to_render_seconds": render_seconds, "browser": browser.version,
                      "successful_frame_responses": len(frames), "slice_navigation": True,
                      "frame_payloads_matching_generated_dicom_pixel_sha256": len(verified_frames),
                      "zoom_changes_pixels": True, "temporary_length_annotation_create_clear": True,
                      "ui_expiry_blanks_and_purges_canvas_with_browser_clock_advance": None if args.skip_expiry else True,
                      "ui_expiry_status": "not_rerun" if args.skip_expiry else "passed",
                      "mpr_open_at_ui_expiry": None if args.skip_expiry else args.mpr,
                      "mpr": mpr_evidence,
                      "http_errors": http_errors, "page_errors": errors, "console_errors": console,
                      "external_requests": external, "network_failures": failed,
                      "screenshot_sha256": hashlib.sha256(screenshot.read_bytes()).hexdigest()}
            (target / f"{prefix}-proof.json").write_text(json.dumps(report, indent=2) + "\n")
            print(json.dumps(report, indent=2))
        except Exception:
            page.screenshot(path=str(target / f"{prefix}-failure.png"), full_page=True)
            (target / f"{prefix}-failure.txt").write_text(json.dumps({
                "body": page.locator("body").inner_text(), "errors": errors,
                "console": console, "http_errors": http_errors, "external": external, "failed": failed}, indent=2))
            raise
        finally:
            browser.close()
            api.dispose()


if __name__ == "__main__":
    main()
