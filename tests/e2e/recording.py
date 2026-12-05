"""Opt-in recording of real synthetic UI actions, authenticated off camera."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time
from urllib.parse import urlsplit

from playwright.sync_api import expect


class WalkthroughRecording:
    def __init__(self, output):
        self.output = Path(output)
        self.output.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.markers = []
        self.login_route_seen = False
        self.video = None
        self.mpr = None

    def authenticated_context(self, browser, base, seed, worklist, guard):
        """The only password input occurs in a context with no video recording."""
        unrecorded = browser.new_context(
            viewport={"width": 1440, "height": 1000},
            service_workers="block",
            timezone_id="Asia/Kolkata",
        )
        unrecorded.route("**/*", guard)
        try:
            page = unrecorded.new_page()
            page.goto(base + "/login")
            page.locator("#username").fill(seed["username"])
            page.locator("#password").fill(seed["password"])
            with page.expect_response(
                lambda response: urlsplit(response.url).path == "/api/v1/auth/login/"
                and response.request.method == "POST"
            ) as pending:
                page.get_by_role("button", name="Sign in", exact=True).click()
            assert pending.value.status == 200
            page.wait_for_url(base + "/")
            page.goto(base + worklist)
            expect(page.get_by_test_id("imaging-root")).to_be_visible(timeout=60000)
            # Browser-produced cookies/localStorage stay in process memory.
            state = unrecorded.storage_state()
        finally:
            unrecorded.close()
        context = browser.new_context(
            viewport={"width": 1440, "height": 1000},
            record_video_size={"width": 1440, "height": 1000},
            record_video_dir=str(self.output / "raw-video"),
            storage_state=state,
            service_workers="block",
            timezone_id="Asia/Kolkata",
        )
        del state
        return context

    def attach(self, page):
        self.started = time.monotonic()
        self.video = page.video

        def navigation(frame):
            if frame == page.main_frame and urlsplit(frame.url).path.startswith(
                "/login"
            ):
                self.login_route_seen = True

        page.on("framenavigated", navigation)

    def scene(self, page, title, seconds=2.5):
        assert not self.login_route_seen, "Recording navigated to a sign-in screen"
        assert not page.locator("input[type=password]").count()
        self.markers.append(
            {"seconds": round(time.monotonic() - self.started, 3), "title": title}
        )
        page.wait_for_timeout(seconds * 1000)

    def show_mpr(self, page, frame):
        """Use visible viewer controls; inspect actual Cornerstone geometry."""
        self.scene(page, "Review the acquired CT stack")
        frame.get_by_role("button", name="Next image", exact=True).click()
        expect(frame.get_by_text("Image 2 of", exact=False)).to_be_visible()
        self.scene(page, "Navigate through CT slices")
        frame.get_by_role("button", name="MPR", exact=True).click()
        frame.wait_for_function(
            "() => !!document.querySelector('[data-testid=mpr-layout]')?.dataset.volumeGeometry",
            timeout=65000,
        )
        mpr = frame.get_by_test_id("mpr-layout")
        geometry = json.loads(mpr.get_attribute("data-volume-geometry"))
        assert geometry["dimensions"] == [128, 128, 16]
        assert geometry["spacing"] == [1, 1, 2]
        frame.wait_for_function(
            """() => ['axial','coronal','sagittal'].every(plane => {
          const canvas=document.querySelector(`[data-testid=mpr-${plane}] canvas`);
          if(!canvas || canvas.width<100 || canvas.height<100)return false;
          const context=canvas.getContext('2d');if(!context)return false;
          const pixels=context.getImageData(0,0,canvas.width,canvas.height).data,levels=new Set();let count=0;
          for(let i=0;i<pixels.length;i+=68)if(pixels[i]===pixels[i+1]&&pixels[i+1]===pixels[i+2]&&pixels[i+3]>0){levels.add(pixels[i]);if(pixels[i]>30)count++;}
          return levels.size>8 && count>100;
        })""",
            timeout=30000,
        )
        self.scene(page, "Compare axial, coronal and sagittal MPR planes", 4)
        before = frame.get_by_test_id("mpr-axial").screenshot()
        frame.get_by_role("button", name="Next axial plane", exact=True).click()
        self.scene(page, "Navigate the reconstructed axial plane")
        assert before != frame.get_by_test_id("mpr-axial").screenshot()
        self.mpr = {
            "geometry": geometry,
            "three_planes_rendered": True,
            "axial_navigation_changed_pixels": True,
        }
        page.screenshot(path=str(self.output / "care-video-mpr.png"), full_page=True)

    def finish(self, *, passed):
        """Call after context close flushes the WebM, while browser remains open."""
        if not self.video:
            return
        target = self.output / (
            "walkthrough.webm"
            if passed and not self.login_route_seen
            else "walkthrough-failed.webm"
        )
        self.video.save_as(str(target))
        duration = round(time.monotonic() - self.started, 3)
        metadata = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "synthetic_only": True,
            "passed": passed,
            "authenticated_before_recording": True,
            "storage_state_written_to_disk": False,
            "login_route_seen_in_recorded_context": self.login_route_seen,
            "recording_size": {"width": 1440, "height": 1000},
            "timezone": "Asia/Kolkata",
            "elapsed_seconds": duration,
            "video_file": target.name,
            "video_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            "markers": self.markers,
            "mpr": self.mpr,
        }
        (self.output / "video-recording.json").write_text(
            json.dumps(metadata, indent=2) + "\n"
        )

        def timestamp(seconds):
            ms = int(seconds * 1000)
            return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"

        captions = ["WEBVTT", ""]
        for index, marker in enumerate(self.markers):
            end = (
                self.markers[index + 1]["seconds"]
                if index + 1 < len(self.markers)
                else duration
            )
            captions += [
                f"{timestamp(marker['seconds'])} --> {timestamp(end)}",
                marker["title"],
                "",
            ]
        (self.output / "walkthrough.vtt").write_text("\n".join(captions))
