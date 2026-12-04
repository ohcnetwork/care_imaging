"""Bounded real CARE/OHIF browser benchmark; generated data only, no mocks."""
import argparse
import asyncio
import json
import math
import os
import platform
import shutil
import statistics
import subprocess
import time
import hashlib
from datetime import UTC, datetime
from email import policy
from email.parser import BytesParser
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright
from pydicom import dcmread

ROOT = Path(__file__).resolve().parents[2]
ARTIFACT = ROOT / "artifacts/performance"
PROBE = """(() => {
  window.__carePerf={firstImageMs:null,mprCompleteMs:null,planes:[]};
  const read = (element, requiredLevels) => {
    const canvas=element?.querySelector('canvas');
    if(!canvas || canvas.width<100 || canvas.height<100)return false;
    const context=canvas.getContext('2d');if(!context)return false;
    const pixels=context.getImageData(0,0,canvas.width,canvas.height).data,levels=new Set();let count=0;
    for(let i=0;i<pixels.length;i+=68)if(pixels[i]===pixels[i+1]&&pixels[i+1]===pixels[i+2]&&pixels[i+3]>0){levels.add(pixels[i]);if(pixels[i]>30)count++;}
    return levels.size>requiredLevels && count>100;
  };
  document.addEventListener('CORNERSTONE_IMAGE_RENDERED', event => {
    const element=event.target;const id=element?.dataset?.testid;
    if(id==='dicom-viewport' && window.__carePerf.firstImageMs===null && read(element,30))window.__carePerf.firstImageMs=performance.now();
    if(['mpr-axial','mpr-coronal','mpr-sagittal'].includes(id)&&read(element,8)){
      if(!window.__carePerf.planes.includes(id))window.__carePerf.planes.push(id);
      if(window.__carePerf.planes.length===3&&window.__carePerf.mprCompleteMs===null)window.__carePerf.mprCompleteMs=performance.now();
    }
  },true);
})();"""


def read_number(path):
    try:
        value = Path(path).read_text().strip()
        return int(value) if value != "max" else None
    except (OSError, ValueError):
        return None


def process_usage(pid):
    """Read only numeric process counters, never command lines or environment."""
    try:
        text = Path(f"/proc/{pid}/stat").read_text()
        fields = text[text.rfind(")") + 2:].split()
        return {"cpu_seconds": (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK"),
                "rss_bytes": int(fields[21]) * os.sysconf("SC_PAGE_SIZE")}
    except (OSError, ValueError, IndexError):
        return None


def hardware():
    memory = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith(("MemTotal:", "MemAvailable:")):
            key, value, _ = line.split()
            memory[key.rstrip(":")] = int(value) * 1024
    cpu_model = next((line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                      if line.startswith("model name")), None)
    return {"platform": platform.platform(), "machine": platform.machine(), "cpu_model": cpu_model,
            "python": platform.python_version(), "logical_cpus_visible": os.cpu_count(),
            "affinity_cpus": len(os.sched_getaffinity(0)),
            "cgroup_cpu_max": Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
            "cgroup_memory_max_bytes": read_number("/sys/fs/cgroup/memory.max"),
            "cgroup_memory_current_bytes_at_start": read_number("/sys/fs/cgroup/memory.current"),
            "host_load_average_at_start": os.getloadavg(),
            **memory}


def memory_usage():
    current = read_number("/sys/fs/cgroup/memory.current")
    values = {}
    try:
        for line in Path("/sys/fs/cgroup/memory.stat").read_text().splitlines():
            key, number = line.split()
            values[key] = int(number)
    except (OSError, ValueError):
        pass
    available = next((int(line.split()[1]) * 1024 for line in Path("/proc/meminfo").read_text().splitlines()
                      if line.startswith("MemAvailable:")), None)
    inactive = values.get("inactive_file", 0)
    return {"current": current, "inactive_file": inactive,
            "estimated_working_set": max(0, current - inactive) if current is not None else None,
            "host_mem_available": available}


def software_versions():
    host = Path("/workspace/integration/care")
    environment = host / ".venv"
    pid = read_number(ROOT / "artifacts/runtime/host-synthetic-a.pid")
    try:
        # Only the tracked runtime's executable pathname is used; other command
        # arguments are never included in evidence. Its environment, which
        # contains secrets, is never read.
        executable = Path(Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0", 1)[0].decode())
        if executable.parent.name == "bin" and executable.parent.parent.is_relative_to(host):
            environment = executable.parent.parent
    except (OSError, UnicodeDecodeError):
        pass
    versions = {}
    for metadata in environment.glob("lib/python*/site-packages/*.dist-info/METADATA"):
        folder = metadata.parent.name.lower()
        if folder.startswith(("django-", "djangorestframework-", "pydicom-", "requests-", "python_magic-", "python-magic-")):
            name = version = None
            for line in metadata.read_text(errors="replace").splitlines():
                if line.startswith("Name: "):
                    name = line[6:]
                elif line.startswith("Version: "):
                    version = line[9:]
                if name and version:
                    versions[name] = version
                    break
    return {"host_installed_dependencies": versions, "host_python_environment": str(environment),
            "host_source_commit": subprocess.check_output(["git", "-C", str(host), "rev-parse", "HEAD"], text=True).strip(),
            "host_tracked_worktree_dirty": bool(subprocess.check_output(["git", "-C", str(host), "diff", "--name-only"], text=True).strip()),
            "harness_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}


class ResourceSampler:
    def __init__(self, cdp, host_pid, host_pidfile, memory_fraction=0.90, browser_rss_guard_gib=6):
        self.cdp, self.host_pid, self.host_pidfile = cdp, host_pid, host_pidfile
        self.samples, self.initial, self.last_cpu = [], {}, {}
        self.memory_fraction = memory_fraction
        self.browser_rss_guard_gib = browser_rss_guard_gib
        self.memory_limit = read_number("/sys/fs/cgroup/memory.max")
        self.violation = None
        self.running = False

    async def sample(self):
        if read_number(self.host_pidfile) != self.host_pid:
            self.violation = "CARE API PID changed during the phase"
        processes = (await self.cdp.send("SystemInfo.getProcessInfo"))["processInfo"]
        chrome_rss, chrome_cpu = 0, 0.0
        for process in processes:
            pid = int(process["id"])
            usage = process_usage(pid)
            if usage:
                chrome_rss += usage["rss_bytes"]
                key = f"chrome:{pid}"
                self.last_cpu[key] = usage["cpu_seconds"]
                chrome_cpu += usage["cpu_seconds"]
        api = process_usage(self.host_pid)
        if not api:
            self.violation = "CARE API process disappeared during the phase"
            api = {"cpu_seconds": 0, "rss_bytes": 0}
        self.last_cpu["api"] = api["cpu_seconds"]
        memory = memory_usage()
        if self.memory_limit and memory["estimated_working_set"] and memory["estimated_working_set"] > self.memory_fraction * self.memory_limit:
            self.violation = "Estimated cgroup working set exceeded the benchmark's 90% memory guard"
        if memory["host_mem_available"] is not None and memory["host_mem_available"] < 512 * 1024 * 1024:
            self.violation = "Host MemAvailable fell below 512 MiB"
        if chrome_rss > self.browser_rss_guard_gib * 1024 * 1024 * 1024:
            self.violation = f"Summed Chromium process RSS exceeded the {self.browser_rss_guard_gib} GiB test guard"
        self.samples.append({"monotonic": time.perf_counter(), "browser_sum_rss_bytes": chrome_rss,
                             "api_rss_bytes": api["rss_bytes"], "memory": memory})

    async def start(self):
        await self.sample()
        self.initial = dict(self.last_cpu)
        self.running = True
        self.task = asyncio.create_task(self.loop())

    async def loop(self):
        while self.running:
            await asyncio.sleep(0.5)
            if self.running:
                await self.sample()

    async def stop(self):
        self.running = False
        await self.task
        await self.sample()
        elapsed = self.samples[-1]["monotonic"] - self.samples[0]["monotonic"]
        browser_cpu = sum(value - self.initial.get(key, 0) for key, value in self.last_cpu.items() if key.startswith("chrome:"))
        api_cpu = self.last_cpu["api"] - self.initial["api"]
        return {"wall_seconds": round(elapsed, 3),
                "browser_cpu_seconds_sampled": round(browser_cpu, 3),
                "browser_average_cpu_percent_one_core_100": round(browser_cpu / elapsed * 100, 1),
                "browser_peak_sum_rss_bytes": max(row["browser_sum_rss_bytes"] for row in self.samples),
                "api_cpu_seconds": round(api_cpu, 3),
                "api_average_cpu_percent_one_core_100": round(api_cpu / elapsed * 100, 1),
                "api_peak_rss_bytes": max(row["api_rss_bytes"] for row in self.samples),
                "peak_shared_cgroup_memory_bytes": max(row["memory"]["current"] or 0 for row in self.samples),
                "peak_cgroup_estimated_working_set_bytes": max(row["memory"]["estimated_working_set"] or 0 for row in self.samples),
                "minimum_host_mem_available_bytes": min(row["memory"]["host_mem_available"] for row in self.samples if row["memory"]["host_mem_available"] is not None),
                "peak_cgroup_inactive_file_bytes": max(row["memory"]["inactive_file"] for row in self.samples),
                "sample_interval_seconds": 0.5, "samples": len(self.samples), "guard_violation": self.violation}


def category(url):
    path = urlsplit(url).path
    if "/frames/" in path:
        return "frames"
    if path.endswith("/metadata"):
        return "metadata"
    if path.endswith("/dicomweb/studies"):
        return "qido"
    if path.endswith(("/config.js", "/app-config.js")):
        return "authorized_config"
    if path.endswith((".js", ".wasm", ".css")):
        return "application_assets"
    return "other"


async def authorize(context, base, seed):
    login = await context.request.post(base + "/api/v1/auth/login/", data={"username": seed["username"], "password": seed["password"]})
    if not login.ok:
        raise RuntimeError(f"CARE authentication failed: HTTP {login.status}")
    token = (await login.json())["access"]
    response = await context.request.post(base + f"/api/care_imaging/studies/{seed['study_id']}/viewer-sessions/",
                                          headers={"Authorization": f"Bearer {token}"}, data={"purpose": "synthetic performance baseline"})
    if response.status != 201:
        raise RuntimeError(f"Viewer session failed: HTTP {response.status}")
    data = await response.json()
    if "?" in data["launch_path"]:
        raise RuntimeError("The benchmark requires an authorized config bootstrap without a UID/token query")
    cookies = await context.cookies()
    if not any(cookie["name"].startswith("care_imaging_viewer_") and cookie["httpOnly"] for cookie in cookies):
        raise RuntimeError("CARE did not establish its HttpOnly viewer cookie")
    return base + data["launch_path"]


async def view(page, url, barrier, index, expected):
    responses, errors, external, finishes = [], [], [], []
    origin = urlsplit(url).netloc
    started = None
    page_listeners = {
        "pageerror": lambda error: errors.append({"type": "page", "message": str(error)[:400]}),
        "console": lambda message: errors.append({"type": "console", "message": message.text[:400]}) if message.type == "error" else None,
    }
    context_listeners = {
        "request": lambda request: external.append(urlsplit(request.url).netloc)
            if urlsplit(request.url).scheme in {"http", "https"} and urlsplit(request.url).netloc != origin else None,
        "response": lambda response: responses.append(response),
        "requestfinished": lambda request: finishes.append(time.perf_counter() - started)
            if started is not None and "/frames/" in urlsplit(request.url).path else None,
    }
    for event, listener in page_listeners.items():
        page.on(event, listener)
    for event, listener in context_listeners.items():
        page.context.on(event, listener)
    await page.add_init_script(PROBE)
    await barrier.wait()
    started = time.perf_counter()
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_function("() => window.__carePerf?.firstImageMs !== null && window.__carePerf?.firstImageMs !== undefined", timeout=60000)
        await page.get_by_role("button", name="MPR", exact=True).click()
        await page.wait_for_function("() => window.__carePerf?.mprCompleteMs !== null && window.__carePerf?.mprCompleteMs !== undefined", timeout=60000)
        await page.wait_for_function("() => !!document.querySelector('[data-testid=mpr-layout]')?.dataset.volumeGeometry", timeout=5000)
        geometry = json.loads(await page.get_by_test_id("mpr-layout").get_attribute("data-volume-geometry"))
        if geometry["dimensions"] != expected["dimensions"] or geometry["spacing"] != expected["spacing_mm"]:
            raise RuntimeError("The benchmark did not load the generated phantom volume")
        probes = json.loads(await page.get_by_test_id("mpr-layout").get_attribute("data-volume-probes"))
        if [point["value"] for point in probes] != [-1000, 0, expected["instances"] // 2, expected["instances"] - 1]:
            raise RuntimeError("The real reconstructed volume did not match the known generated voxel values")
        if await page.get_by_role("alert").count() or "Something went wrong" in await page.locator("body").inner_text():
            raise RuntimeError("Viewer displayed an error state")
        timing = await page.evaluate("window.__carePerf")
        return {"viewer": index, "first_image_seconds": round(timing["firstImageMs"] / 1000, 4),
                "complete_mpr_render_seconds": round(timing["mprCompleteMs"] / 1000, 4),
                "last_frame_requestfinished_seconds": round(max(finishes), 4) if finishes else None,
                "observed_wall_seconds": round(time.perf_counter() - started, 4),
                "volume_geometry_and_known_voxels_verified": True,
                "errors": errors, "external_origins": sorted(set(external)), "_responses": responses}
    finally:
        for event, listener in page_listeners.items():
            page.remove_listener(event, listener)
        for event, listener in context_listeners.items():
            page.context.remove_listener(event, listener)


async def traffic(row, expected):
    totals = {}
    verified = set()
    for response in row.pop("_responses"):
        key = category(response.url)
        bucket = totals.setdefault(key, {"responses": 0, "decoded_body_bytes": 0, "http_errors": [], "_durations": []})
        bucket["responses"] += 1
        if response.status >= 400:
            bucket["http_errors"].append(response.status)
        try:
            body = await response.body()
            bucket["decoded_body_bytes"] += len(body)
            timing = response.request.timing
            if timing.get("responseEnd", -1) >= 0 and timing.get("requestStart", -1) >= 0:
                bucket["_durations"].append((timing["responseEnd"] - timing["requestStart"]) / 1000)
            if key == "frames" and response.status == 200:
                message = BytesParser(policy=policy.default).parsebytes(
                    f"Content-Type: {response.headers['content-type']}\r\nMIME-Version: 1.0\r\n\r\n".encode() + body)
                parts = list(message.iter_parts())
                sop = urlsplit(response.url).path.split("/instances/")[1].split("/")[0]
                if len(parts) != 1 or hashlib.sha256(parts[0].get_payload(decode=True)).hexdigest() != expected["frame_hashes"].get(sop):
                    row["errors"].append({"type": "integrity", "message": "Frame payload differed from the generated original"})
                else:
                    verified.add(sop)
        except Exception:
            bucket["body_size_unavailable"] = bucket.get("body_size_unavailable", 0) + 1
    row["traffic"] = totals
    for bucket in totals.values():
        bucket["request_start_to_response_end_seconds"] = stats(bucket.pop("_durations"))
    row["verified_original_pixel_frame_hashes"] = len(verified)
    if totals.get("frames", {}).get("responses") != expected["instances"] or len(verified) != expected["instances"]:
        row["errors"].append({"type": "incomplete", "message": f"Expected {expected['instances']} real, verified frame responses"})
    if any(bucket["http_errors"] for bucket in totals.values()):
        row["errors"].append({"type": "http", "message": "One or more HTTP responses failed"})
    return row


def stats(values):
    ordered = sorted(value for value in values if value is not None)
    if not ordered:
        return None
    return {"samples": len(ordered), "p50": round(statistics.median(ordered), 4),
            "p95_nearest_rank": round(ordered[math.ceil(0.95 * len(ordered)) - 1], 4),
            "min": ordered[0], "max": ordered[-1]}


async def phase(browser, cdp, contexts, base, seed, concurrency, cache, round_index, pidfile, expected, browser_rss_guard_gib):
    pages = [await context.new_page() for context in contexts]
    urls = await asyncio.gather(*(authorize(context, base, seed) for context in contexts))
    barrier = asyncio.Event()
    sampler = ResourceSampler(cdp, read_number(pidfile), pidfile, browser_rss_guard_gib=browser_rss_guard_gib)
    await sampler.start()
    tasks = [asyncio.create_task(view(page, url, barrier, i, expected)) for i, (page, url) in enumerate(zip(pages, urls))]
    barrier.set()
    failure = None
    rows = []
    try:
        gather = asyncio.gather(*tasks)
        deadline = time.monotonic() + 150
        while not gather.done():
            await asyncio.sleep(0.25)
            if sampler.violation or time.monotonic() > deadline:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                raise RuntimeError(sampler.violation or "Benchmark phase exceeded 150 seconds")
        rows = await gather
    except Exception as error:
        failure = {"type": type(error).__name__, "message": str(error)[:800]}
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.gather(gather, return_exceptions=True)
    finally:
        resources = await sampler.stop()
    rows = await asyncio.gather(*(traffic(row, expected) for row in rows))
    await asyncio.gather(*(page.close() for page in pages))
    return {"concurrency": concurrency, "cache": cache, "round": round_index,
            "resources": resources, "viewers": rows,
            "failure": failure,
            "successful": not any(row["errors"] or row["external_origins"] for row in rows)
                          and resources["guard_violation"] is None and failure is None}


async def run(args):
    if urlsplit(args.base).hostname not in {"localhost", "127.0.0.1"}:
        raise RuntimeError("This bounded benchmark only accepts the local synthetic CARE origin")
    seed = json.loads(args.seed.read_text())
    if not seed.get("synthetic_only"):
        raise RuntimeError("The seed must identify the isolated synthetic integration profile")
    manifest = json.loads(args.manifest.read_text())
    if seed["study_uid"] != manifest["study_uid"] or not manifest["provenance"].startswith("Generated mathematical phantom"):
        raise RuntimeError("Only explicitly generated mathematical phantom data is permitted")
    expected = {"instances": len(manifest["instances"]),
                "dimensions": manifest.get("dimensions", [128, 128, 16]),
                "spacing_mm": manifest.get("spacing_mm", [1, 1, 2]),
                "frame_hashes": {item["sop_uid"]: hashlib.sha256(dcmread(args.manifest.parent / item["path"]).PixelData).hexdigest()
                                 for item in manifest["instances"]}}
    pidfile = ROOT / "artifacts/runtime/host-synthetic-a.pid"
    if not process_usage(read_number(pidfile)):
        raise RuntimeError("The tracked synthetic CARE A runtime is not running")
    ARTIFACT.mkdir(parents=True, exist_ok=True)
    if Path(args.output_name).name != args.output_name:
        raise RuntimeError("Choose an evidence filename inside artifacts/performance")
    output_path = ARTIFACT / args.output_name
    if output_path.exists():
        raise RuntimeError("Evidence already exists; choose a new --output-name to preserve the original run")
    output = {"timestamp_started": datetime.now(UTC).isoformat(), "hardware": hardware(),
              "software": {"ohif": "3.13.18", "ohif_commit": "164d3f6e5594978f4bea029b29dfc6f5f5677e22",
                           "cornerstone": "5.6.8", "serving": "Native Nginx -> isolated CARE Django development server authorization -> private Orthanc via internal streaming",
                           "graph_evidence": "artifacts/enterprise/ohif-no-ai-graph.json", **software_versions()},
              "dataset": {"provenance": manifest["provenance"], "instances": expected["instances"],
                          "dicom_file_bytes": sum(item["size"] for item in manifest["instances"]),
                          "pixel_payload_bytes": math.prod(expected["dimensions"]) * 2,
                          "volume_dimensions": expected["dimensions"], "spacing_mm": expected["spacing_mm"]},
              "method": {"origin": args.base, "network": "loopback; no WAN shaping",
                         "renderer": "Chromium headless SwiftShader software WebGL",
                         "cold": "fresh incognito browser contexts; archive/OS caches already warm",
                         "warm": "same browser contexts, new pages and fresh viewer sessions; reuse only any asset cache permitted by ingress policy; image responses remain no-store",
                         "contexts_per_browser": "1 or 10; one Chromium browser process tree per round",
                         "service_workers": "Blocked in benchmark contexts; host service-worker cache policy is verified separately",
                         "authorization": "Real CARE login and fresh study grant for each viewer and phase; setup excluded from render timing",
                         "timing": "performance.now at nonuniform stack image and all three MPR render events; resource-body size reads after timed phase",
                         "cpu": "sampled /proc user+system CPU; one full CPU core is 100%; launch/auth excluded",
                         "rss": "sum of Chromium process RSS; shared mappings may be counted more than once; API is tracked Django PID",
                         "traffic": "decoded response body bytes, not HTTP wire/compressed bytes",
                         "memory_guards": f"{args.browser_rss_guard_gib} GiB summed Chromium RSS, 90% estimated cgroup working set, 512 MiB minimum host MemAvailable",
                         "browser_rss_guard_gib": args.browser_rss_guard_gib,
                         "rounds": args.rounds, "no_mock_routes": True}, "phases": []}
    output_path.write_text(json.dumps(output, indent=2) + "\n")
    async with async_playwright() as playwright:
        for concurrency in args.concurrency:
            for round_index in range(1, args.rounds + 1):
                browser = await playwright.chromium.launch(executable_path=shutil.which("chromium"), headless=True,
                    args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
                cdp = await browser.new_browser_cdp_session()
                output["browser_version"] = browser.version
                contexts = [await browser.new_context(viewport={"width": 1440, "height": 1000}, service_workers="block") for _ in range(concurrency)]
                try:
                    for cache in ["cold_context", "warm_context"]:
                        result = await phase(browser, cdp, contexts, args.base, seed, concurrency, cache, round_index, pidfile, expected, args.browser_rss_guard_gib)
                        output["phases"].append(result)
                        output_path.write_text(json.dumps(output, indent=2) + "\n")
                        print(json.dumps({"concurrency": concurrency, "cache": cache, "round": round_index,
                                          "successful": result["successful"], "wall_seconds": result["resources"]["wall_seconds"]}), flush=True)
                        if not result["successful"]:
                            raise RuntimeError("A viewer phase failed; inspect the partial evidence")
                finally:
                    await browser.close()
    output["summary"] = []
    for concurrency in args.concurrency:
        for cache in ["cold_context", "warm_context"]:
            phases = [phase for phase in output["phases"] if phase["concurrency"] == concurrency and phase["cache"] == cache]
            viewers = [row for phase in phases for row in phase["viewers"]]
            output["summary"].append({"concurrency": concurrency, "cache": cache,
                "first_image_seconds": stats([row["first_image_seconds"] for row in viewers]),
                "complete_mpr_render_seconds": stats([row["complete_mpr_render_seconds"] for row in viewers]),
                "last_frame_requestfinished_seconds": stats([row["last_frame_requestfinished_seconds"] for row in viewers]),
                "peak_browser_sum_rss_bytes": max(phase["resources"]["browser_peak_sum_rss_bytes"] for phase in phases),
                "peak_api_rss_bytes": max(phase["resources"]["api_peak_rss_bytes"] for phase in phases)})
    output["timestamp_completed"] = datetime.now(UTC).isoformat()
    output["limitations"] = ["Generated mathematical phantom, not a representative clinical workload",
        "No diagnostic accuracy, clinical calibration, SLA, cost, capacity, WAN, or durability claim",
        "No 300 MB or 1 GB cases; no concurrent ingest or tenant-B traffic during this benchmark",
        "No archive/OS cold-cache reset; shared-host background work may affect results",
        "Low sample count; nearest-rank p95 is descriptive only",
        "CPU sampling can miss the last fraction of short-lived child process CPU",
        "Browser instrumentation includes canvas pixel readbacks and 0.5-second process sampling"]
    output_path.write_text(json.dumps(output, indent=2) + "\n")
    print(json.dumps(output["summary"], indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:3000")
    parser.add_argument("--seed", type=Path, default=ROOT / "artifacts/integration/seed-a.json")
    parser.add_argument("--manifest", type=Path, default=ROOT / "artifacts/synthetic/manifest.json")
    parser.add_argument("--rounds", type=int, choices=[1, 2, 3], default=2)
    parser.add_argument("--concurrency", type=int, nargs="+", choices=[1, 10], default=[1, 10])
    parser.add_argument("--browser-rss-guard-gib", type=int, choices=[6, 8], default=6)
    parser.add_argument("--output-name", default="viewer-baseline.json")
    asyncio.run(run(parser.parse_args()))
