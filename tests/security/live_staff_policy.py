#!/usr/bin/env python3
"""Actual synthetic CARE Staff workflow/clinical-write separation over HTTP.

Requires an opt-in generated Staff fixture plus the completed ordered UI subject.
Creates one new clinical order through the physician's real catalogue API, then
records arrival as Staff. Existing orders/report content are never modified.
"""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit
import urllib.error
import urllib.request


ROOT = Path(__file__).resolve().parents[2]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def run(args):
    parsed = urlsplit(args.origin)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"localhost", "127.0.0.1"}
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    ):
        raise RuntimeError("Only a task-local loopback synthetic origin is accepted")
    seed = json.loads(args.seed.read_text())
    staff = json.loads(args.staff_seed.read_text())
    subject = json.loads(args.completed_subject.read_text())
    for fixture in (seed, staff):
        if fixture.get("synthetic_only") is not True or not fixture.get(
            "tenant_id", ""
        ).startswith("synthetic-"):
            raise RuntimeError("An explicitly synthetic deployment seed is required")
    if (
        seed["tenant_id"] != staff["tenant_id"]
        or seed["facility_id"] != staff["facility_id"]
    ):
        raise RuntimeError(
            "Staff must be assigned inside the same synthetic tenant/facility"
        )
    if subject["facility_id"] != seed["facility_id"]:
        raise RuntimeError("Completed subject must belong to this synthetic facility")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    origin = args.origin.rstrip("/")

    def request(path, *, token=None, method="GET", payload=None, expected=(200,)):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request(
            origin + path,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers=headers,
            method=method,
        )
        try:
            response = opener.open(req, timeout=30)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            body = response.read(2 * 1024 * 1024 + 1)
            if len(body) > 2 * 1024 * 1024:
                raise RuntimeError("Synthetic response exceeds the test bound")
            assert response.status in expected, (
                f"Unexpected HTTP {response.status} at {path}"
            )
            return json.loads(body) if body else None

    def login(fixture):
        return request(
            "/api/v1/auth/login/",
            method="POST",
            payload={key: fixture[key] for key in ("username", "password")},
        )["access"]

    physician_token, staff_token = login(seed), login(staff)
    config = request("/api/care_imaging/config/", token=staff_token)
    assert config["tenant"]["id"] == staff["tenant_id"]
    assert config["permissions"]["can_manage_imaging_workflow"] is True
    core_root = f"/api/v1/facility/{seed['facility_id']}/service_request/"
    source = request(
        core_root + seed["service_request_id"] + "/", token=physician_token
    )
    clinical = request(
        core_root + "apply_activity_definition/",
        token=physician_token,
        method="POST",
        payload={
            "activity_definition": source["activity_definition"]["slug"],
            "encounter": source["encounter"]["id"],
            "service_request": {
                "status": "active",
                "intent": "order",
                "priority": "stat",
                "requester": seed["user_id"],
                "note": "Generated Staff policy boundary test; no diagnosis",
            },
        },
        expected=(200, 201),
    )
    # The inspected host returns a ServiceRequest object for one activity.
    clinical_id = clinical["id"]
    rows = request(
        f"/api/care_imaging/orders/?facility={seed['facility_id']}&service_request={clinical_id}",
        token=staff_token,
    )["results"]
    rows = [row for row in rows if row["service_request_id"] == clinical_id]
    assert len(rows) == 1
    order = rows[0]
    arrived = request(
        f"/api/care_imaging/orders/{order['id']}/transition/",
        token=staff_token,
        method="POST",
        payload={
            "status": "arrived",
            "reason": "Staff recorded generated patient arrival",
            "revision": order["revision"],
        },
    )
    assert arrived["status"] == "arrived"
    request(
        core_root + clinical_id + "/",
        token=staff_token,
        method="PUT",
        payload={"status": "revoked"},
        expected=(403,),
    )
    unchanged = request(core_root + clinical_id + "/", token=physician_token)
    assert unchanged["status"] == "active"
    request(
        f"/api/v1/patient/{seed['patient_id']}/diagnostic_report/",
        token=staff_token,
        method="POST",
        payload={
            "service_request": seed["service_request_id"],
            "status": "final",
            "conclusion": "Staff must not create clinical interpretation",
            "category": {
                "system": "http://terminology.hl7.org/CodeSystem/v2-0074",
                "code": "RAD",
                "display": "Radiology",
            },
        },
        expected=(403,),
    )
    completed_path = f"/api/care_imaging/orders/{subject['imaging_order_id']}/"
    completed = request(completed_path, token=physician_token)
    assert completed["status"] == "reporting" and completed["qc_approved_at"]
    reports = request(
        f"/api/v1/patient/{subject['patient_id']}/diagnostic_report/?service_request={subject['service_request_id']}",
        token=physician_token,
    )["results"]
    assert any(report["status"] == "final" for report in reports)
    request(
        completed_path + "transition/",
        token=staff_token,
        method="POST",
        payload={
            "status": "verified",
            "reason": "Staff cannot verify a clinical interpretation",
            "revision": completed["revision"],
        },
        expected=(403,),
    )
    assert request(completed_path, token=physician_token)["status"] == "reporting"
    result = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "Actual synthetic non-superuser Staff HTTP workflow and clinical-write boundary",
        "checks": {
            "staff_default_workflow_permission": True,
            "staff_recorded_arrival": True,
            "core_order_update_denied": True,
            "core_report_creation_denied": True,
            "eligible_final_report_verification_denied": True,
        },
        "passed": True,
        "credentials_in_evidence": False,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", default="http://127.0.0.1:3000")
    parser.add_argument(
        "--seed", type=Path, default=ROOT / "artifacts/integration/seed-a.json"
    )
    parser.add_argument(
        "--staff-seed", type=Path, default=ROOT / "artifacts/integration/staff-a.json"
    )
    parser.add_argument(
        "--completed-subject",
        type=Path,
        default=ROOT / "artifacts/integrated-e2e-recovery/subject.json",
    )
    parser.add_argument(
        "--output", type=Path, default=ROOT / "artifacts/security-staff-live.json"
    )
    run(parser.parse_args())
    return 0


if __name__ == "__main__":
    sys.exit(main())
