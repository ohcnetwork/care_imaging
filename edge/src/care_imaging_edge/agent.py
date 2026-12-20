"""Bounded single-worker Linux relay; every central custody ack verifies original hash."""

import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import time
import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pydicom

from . import __version__


class CapacityError(RuntimeError):
    pass


class PolicyError(RuntimeError):
    pass


@dataclass(frozen=True)
class Config:
    tenant_id: str
    facility_id: str
    station_aet: str
    archive_id: str
    care_url: str
    care_token: str
    orthanc_url: str
    orthanc_username: str
    orthanc_password: str
    state_dir: Path
    queue_limit: int = 1000
    max_instance_bytes: int = 64 * 1024 * 1024
    min_free_bytes: int = 256 * 1024 * 1024
    ca_file: str = ""
    poll_interval_seconds: int = 5
    publish_mwl: bool = False
    mpps_host: str = "127.0.0.1"
    mpps_port: int = 0
    mpps_aet: str = "CARE_MPPS"
    mpps_allowed_aets: tuple[str, ...] = ()
    mpps_allowed_cidrs: tuple[str, ...] = ()
    mwl_host: str = "127.0.0.1"
    mwl_port: int = 0
    mwl_aet: str = "CARE_WORKLIST"
    mwl_allowed_aets: tuple[str, ...] = ()
    mwl_allowed_cidrs: tuple[str, ...] = ()
    upstream_dicom_host: str = "127.0.0.1"
    upstream_dicom_port: int = 4243

    @classmethod
    def read(cls, path):
        path = Path(path)
        if path.stat().st_mode & 0o077:
            raise PolicyError("Edge configuration must be mode 0600")
        value = json.loads(path.read_text())
        allow_local = value.pop("allow_loopback_http", False)
        for name in ("care_url", "orthanc_url"):
            parsed = urlsplit(value[name])
            if (
                parsed.username
                or parsed.password
                or parsed.query
                or parsed.fragment
                or parsed.path not in {"", "/"}
            ):
                raise PolicyError(
                    "Use an administrator-configured base endpoint without credentials or selectors"
                )
            if parsed.scheme != "https" and (
                parsed.scheme != "http"
                or parsed.hostname not in {"127.0.0.1", "localhost"}
                or not allow_local
            ):
                raise PolicyError(
                    "HTTPS is required outside explicit loopback synthetic tests"
                )
            value[name] = value[name].rstrip("/")
        value["state_dir"] = Path(value["state_dir"]).resolve()
        for name in (
            "mpps_allowed_aets",
            "mpps_allowed_cidrs",
            "mwl_allowed_aets",
            "mwl_allowed_cidrs",
        ):
            if name in value:
                value[name] = tuple(value[name])
        config = cls(**value)
        if (
            not re.fullmatch(r"[A-Z0-9_ -]{1,16}", config.station_aet)
            or not 1 <= config.queue_limit <= 10000
            or not 1 <= config.poll_interval_seconds <= 300
            or not isinstance(config.publish_mwl, bool)
        ):
            raise PolicyError("Invalid station or bounded queue policy")
        if config.mpps_port and (
            not config.mpps_allowed_aets or not config.mpps_allowed_cidrs
        ):
            raise PolicyError(
                "MPPS requires explicit calling AE and network allowlists"
            )
        if config.mwl_port and (
            not config.mwl_allowed_aets or not config.mwl_allowed_cidrs
        ):
            raise PolicyError(
                "MWL relay requires explicit calling AE and network allowlists"
            )
        return config

    @property
    def publishes_worklists(self):
        return self.publish_mwl or bool(self.mwl_port)

    @property
    def identity(self):
        value = [
            self.tenant_id,
            self.facility_id,
            self.station_aet,
            self.archive_id,
            self.care_url,
            self.orthanc_url,
        ]
        return hashlib.sha256(json.dumps(value).encode()).hexdigest()


class State:
    def __init__(self, config):
        self.config = config
        config.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        config.state_dir.chmod(0o700)
        self.db = sqlite3.connect(config.state_dir / "agent.sqlite", timeout=10)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS jobs (instance_id TEXT PRIMARY KEY,state TEXT NOT NULL DEFAULT 'queued',attempts INTEGER NOT NULL DEFAULT 0,next_retry REAL NOT NULL DEFAULT 0,checksum TEXT NOT NULL DEFAULT '',byte_count INTEGER NOT NULL DEFAULT 0,receipt TEXT NOT NULL DEFAULT '',created_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS worklist (request_id TEXT PRIMARY KEY,local_id TEXT NOT NULL,short_id TEXT NOT NULL,study_uid TEXT NOT NULL,content_hash TEXT NOT NULL,expires_at REAL NOT NULL);
        """)
        self.lock = (config.state_dir / ".agent.lock").open("a+b")
        try:
            fcntl.flock(self.lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.db.close()
            self.lock.close()
            raise PolicyError("Another edge worker already owns this queue") from None
        row = self.db.execute(
            "SELECT value FROM metadata WHERE key='identity'"
        ).fetchone()
        if row and row[0] != config.identity:
            self.db.close()
            self.lock.close()
            raise PolicyError(
                "Existing edge state belongs to another trusted deployment identity"
            )
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(worklist)")}
        if "step_id" in columns:
            self.db.execute("ALTER TABLE worklist RENAME COLUMN step_id TO request_id")
        stale = list(config.state_dir.glob("upload-*.dcm"))
        if stale and row is None:
            self.db.close()
            self.lock.close()
            raise PolicyError("Unowned temporary files exist in this state directory")
        for path in stale:
            if path.is_file() and not path.is_symlink():
                path.unlink()
        self.db.execute(
            "INSERT OR IGNORE INTO metadata VALUES('identity',?)", (config.identity,)
        )
        self.db.execute("UPDATE jobs SET state='queued' WHERE state='uploading'")
        self.db.commit()
        (config.state_dir / "agent.sqlite").chmod(0o600)

    def close(self):
        self.db.close()
        self.lock.close()

    def resolve_step(self, short_id):
        with closing(sqlite3.connect(self.config.state_dir / "agent.sqlite")) as db:
            row = db.execute(
                "SELECT request_id FROM worklist WHERE short_id=?", (short_id,)
            ).fetchone()
        return row[0] if row else None


class Agent:
    def __init__(self, config):
        self.config = config
        self.state = State(config)
        verify = config.ca_file or True
        self.care = httpx.Client(
            base_url=config.care_url,
            headers={"Authorization": "ImagingDevice " + config.care_token},
            verify=verify,
            follow_redirects=False,
            trust_env=False,
            timeout=30,
        )
        self.archive = httpx.Client(
            base_url=config.orthanc_url,
            auth=(config.orthanc_username, config.orthanc_password),
            verify=verify,
            follow_redirects=False,
            trust_env=False,
            timeout=30,
        )

    @staticmethod
    def json(response):
        response.raise_for_status()
        if 300 <= response.status_code < 400 or len(response.content) > 2 * 1024 * 1024:
            raise PolicyError("Unexpected redirect or oversized metadata response")
        return response.json()

    def close(self):
        self.care.close()
        self.archive.close()
        self.state.close()

    def expire_worklists(self, now=None):
        now = now or time.time()
        for request_id, local, short_id, study_uid in self.state.db.execute(
            "SELECT request_id,local_id,short_id,study_uid FROM worklist WHERE expires_at<=?",
            (now,),
        ).fetchall():
            if local or self.config.publishes_worklists:
                self.remove_worklist(local, short_id, study_uid)
            self.state.db.execute(
                "DELETE FROM metadata WHERE key=?", ("request_binding:" + request_id,)
            )
        self.state.db.execute("DELETE FROM worklist WHERE expires_at<=?", (now,))
        self.state.db.commit()

    def remote_worklists(self, short_id, study_uid):
        rows = self.json(self.archive.get("/worklists/", params={"format": "Simplify"}))
        if len(rows) > 1000:
            raise CapacityError("Local worklist reconciliation exceeds capacity")
        matches = []
        for row in rows:
            tags = row.get("Tags", {})
            steps = tags.get("ScheduledProcedureStepSequence", [])
            if (
                tags.get("StudyInstanceUID") == study_uid
                and steps
                and steps[0].get("ScheduledProcedureStepID") == short_id
                and steps[0].get("ScheduledStationAETitle") == self.config.station_aet
            ):
                matches.append(row["ID"])
        return matches

    def remove_worklist(self, local_id, short_id, study_uid):
        identifiers = (
            [local_id] if local_id else self.remote_worklists(short_id, study_uid)
        )
        for identifier in identifiers:
            response = self.archive.delete("/worklists/" + identifier)
            if response.status_code not in (200, 404):
                response.raise_for_status()

    def sync_worklist(self):
        """Cache authorized native CARE requests; DICOM publication is opt-in."""
        self.expire_worklists()
        body = self.json(self.care.get("/api/care_imaging/edge/worklist/"))
        config = self.config
        if not isinstance(body, dict) or (
            body.get("tenant_id"),
            body.get("facility_id"),
            body.get("station_aet"),
        ) != (config.tenant_id, config.facility_id, config.station_aet):
            raise PolicyError(
                "CARE worklist does not match trusted deployment/device scope"
            )
        expiry = datetime.fromisoformat(body["expires_at"]).timestamp()
        issued = datetime.fromisoformat(body["issued_at"]).timestamp()
        now = time.time()
        if not now - 30 <= issued <= now + 30 or not now < expiry <= now + 330:
            raise PolicyError(
                "CARE clock or worklist expiry is outside the accepted window"
            )
        rows = body["results"]
        if not isinstance(rows, list) or len(rows) > 500:
            raise CapacityError("Worklist snapshot exceeds capacity")
        received, studies, validated = set(), set(), []
        for row in rows:
            if not isinstance(row, dict) or not isinstance(
                row.get("service_request_id"), str
            ):
                raise PolicyError("CARE returned an invalid native order reference")
            request_id = str(uuid.UUID(row["service_request_id"]))
            if row["id"] != request_id or request_id in received:
                raise PolicyError("CARE returned an invalid native order reference")
            tags = row["tags"]
            if not isinstance(tags, dict):
                raise PolicyError("CARE returned invalid worklist metadata")
            steps = tags.get("ScheduledProcedureStepSequence")
            if (
                not isinstance(steps, list)
                or len(steps) != 1
                or not isinstance(steps[0], dict)
            ):
                raise PolicyError("CARE returned invalid worklist metadata")
            step = steps[0]
            study_uid = str(tags["StudyInstanceUID"])
            if step.get("ScheduledStationAETitle") != config.station_aet:
                raise PolicyError("CARE returned another station worklist row")
            if not pydicom.uid.UID(study_uid).is_valid or study_uid in studies:
                raise PolicyError("CARE returned an ambiguous study reference")
            received.add(request_id)
            studies.add(study_uid)
            digest = hashlib.sha256(
                json.dumps(tags, sort_keys=True).encode()
            ).hexdigest()
            validated.append((request_id, tags, step, study_uid, digest))
        current = dict(
            self.state.db.execute("SELECT request_id,local_id FROM worklist")
        )
        for request_id, tags, step, study_uid, digest in validated:
            self.state.db.execute(
                "INSERT OR REPLACE INTO metadata VALUES(?,?)",
                (
                    "request_binding:" + request_id,
                    json.dumps(
                        {
                            name: str(tags.get(name, ""))
                            for name in (
                                "PatientID",
                                "IssuerOfPatientID",
                                "AccessionNumber",
                            )
                        }
                    ),
                ),
            )
            previous = self.state.db.execute(
                "SELECT content_hash,local_id FROM worklist WHERE request_id=?",
                (request_id,),
            ).fetchone()
            if not config.publishes_worklists:
                if previous and previous[1]:
                    self.remove_worklist(
                        previous[1], step["ScheduledProcedureStepID"], study_uid
                    )
                self.state.db.execute(
                    "INSERT OR REPLACE INTO worklist VALUES(?,?,?,?,?,?)",
                    (
                        request_id,
                        "",
                        step["ScheduledProcedureStepID"],
                        study_uid,
                        digest,
                        expiry,
                    ),
                )
                continue
            if previous and previous[0] == digest and previous[1]:
                present = self.archive.get("/worklists/" + previous[1])
                if present.status_code == 200:
                    self.state.db.execute(
                        "UPDATE worklist SET expires_at=? WHERE request_id=?",
                        (expiry, request_id),
                    )
                    continue
                if present.status_code != 404:
                    present.raise_for_status()
            if previous:
                self.remove_worklist(
                    previous[1], step["ScheduledProcedureStepID"], study_uid
                )
            # The optional upstream MWL mode retains its crash-safe create intent.
            self.state.db.execute(
                "INSERT OR REPLACE INTO worklist VALUES(?,?,?,?,?,?)",
                (
                    request_id,
                    "",
                    step["ScheduledProcedureStepID"],
                    study_uid,
                    digest,
                    expiry,
                ),
            )
            self.state.db.commit()
            identifiers = self.remote_worklists(
                step["ScheduledProcedureStepID"], study_uid
            )
            if identifiers:
                local_id = identifiers[0]
            else:
                local_id = self.json(
                    self.archive.post("/worklists/create", json={"Tags": tags})
                )["ID"]
            self.state.db.execute(
                "INSERT OR REPLACE INTO worklist VALUES(?,?,?,?,?,?)",
                (
                    request_id,
                    local_id,
                    step["ScheduledProcedureStepID"],
                    study_uid,
                    digest,
                    expiry,
                ),
            )
        for request_id, local in current.items():
            if request_id not in received:
                row = self.state.db.execute(
                    "SELECT short_id,study_uid FROM worklist WHERE request_id=?",
                    (request_id,),
                ).fetchone()
                if local or config.publishes_worklists:
                    self.remove_worklist(local, row[0], row[1])
                self.state.db.execute(
                    "DELETE FROM worklist WHERE request_id=?", (request_id,)
                )
                self.state.db.execute(
                    "DELETE FROM metadata WHERE key=?",
                    ("request_binding:" + request_id,),
                )
        self.state.db.execute(
            "INSERT OR REPLACE INTO metadata VALUES('worklist_kind',?)",
            ("native-service-request-v1",),
        )
        if config.publishes_worklists:
            from .mwl import boot_identity

            for key, value in {
                "worklist_lease": str(expiry),
                "worklist_deadline": str(
                    time.monotonic() + min(300, max(0, expiry - time.time()))
                ),
                "worklist_boot": boot_identity(),
            }.items():
                self.state.db.execute(
                    "INSERT OR REPLACE INTO metadata VALUES(?,?)", (key, value)
                )
        self.state.db.commit()
        return len(rows)

    def request_for_instance(self, tags):
        native = self.state.db.execute(
            "SELECT value FROM metadata WHERE key='worklist_kind'"
        ).fetchone()
        if not native or native[0] != "native-service-request-v1":
            return None
        rows = self.state.db.execute(
            "SELECT request_id,study_uid FROM worklist WHERE expires_at>?",
            (time.time(),),
        ).fetchall()
        issued = [
            request_id for request_id, uid in rows if uid == str(tags.StudyInstanceUID)
        ]
        if len(issued) == 1:
            return issued[0]
        expected = {
            name: str(getattr(tags, name, ""))
            for name in ("PatientID", "IssuerOfPatientID", "AccessionNumber")
        }
        if not all(expected.values()):
            return None
        matches = []
        for request_id, _ in rows:
            saved = self.state.db.execute(
                "SELECT value FROM metadata WHERE key=?",
                ("request_binding:" + request_id,),
            ).fetchone()
            if saved and json.loads(saved[0]) == expected:
                matches.append(request_id)
        if len(matches) > 1:
            raise PolicyError("Acquisition matches multiple native CARE requests")
        return matches[0] if matches else None

    def reconcile_instances(self):
        snapshot = self.json(self.archive.get("/changes", params={"last": ""}))
        identifiers = self.json(self.archive.get("/instances"))
        if len(identifiers) > self.config.queue_limit:
            raise CapacityError(
                "Local archive inventory exceeds bounded queue capacity"
            )
        for value in identifiers:
            if not re.fullmatch(r"[a-f0-9-]{36,50}", value):
                raise PolicyError("Invalid archive object reference")
            count = self.state.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
            existing = self.state.db.execute(
                "SELECT 1 FROM jobs WHERE instance_id=?", (value,)
            ).fetchone()
            if not existing:
                if count >= self.config.queue_limit:
                    raise CapacityError("Bounded edge queue is full")
                self.state.db.execute(
                    "INSERT INTO jobs(instance_id,created_at) VALUES(?,?)",
                    (value, time.time()),
                )
        self.state.db.execute(
            "INSERT OR REPLACE INTO metadata VALUES('cursor',?)",
            (str(snapshot["Last"]),),
        )
        self.state.db.commit()
        return len(identifiers)

    def discover(self):
        row = self.state.db.execute(
            "SELECT value FROM metadata WHERE key='cursor'"
        ).fetchone()
        cursor = int(row[0]) if row else 0
        response = self.json(
            self.archive.get("/changes", params={"since": cursor, "limit": 100})
        )
        changes = response["Changes"]
        if changes and changes[0]["Seq"] > cursor + 1:
            return self.reconcile_instances()
        if response.get("Last", cursor) < cursor:
            raise PolicyError(
                "Archive change history rolled back; reconcile the local inventory"
            )
        for change in changes:
            if change["ChangeType"] == "NewInstance":
                value = change["ID"]
                if not re.fullmatch(r"[a-f0-9-]{36,50}", value):
                    raise PolicyError("Invalid archive object reference")
                existing = self.state.db.execute(
                    "SELECT 1 FROM jobs WHERE instance_id=?", (value,)
                ).fetchone()
                if not existing:
                    count = self.state.db.execute(
                        "SELECT COUNT(*) FROM jobs"
                    ).fetchone()[0]
                    if count >= self.config.queue_limit:
                        raise CapacityError(
                            "Bounded edge queue is full; operator review required"
                        )
                    self.state.db.execute(
                        "INSERT INTO jobs(instance_id,created_at) VALUES(?,?)",
                        (value, time.time()),
                    )
            cursor = change["Seq"]
            self.state.db.execute(
                "INSERT OR REPLACE INTO metadata VALUES('cursor',?)", (str(cursor),)
            )
            self.state.db.commit()
        return cursor

    def transfer_one(self):
        row = self.state.db.execute(
            "SELECT instance_id,attempts FROM jobs WHERE state IN ('queued','retry') AND next_retry<=? ORDER BY created_at LIMIT 1",
            (time.time(),),
        ).fetchone()
        if not row:
            return False
        instance, attempts = row
        if (
            shutil.disk_usage(self.config.state_dir).free
            < self.config.min_free_bytes + self.config.max_instance_bytes
        ):
            raise CapacityError("Edge free-space watermark reached; transfer paused")
        self.state.db.execute(
            "UPDATE jobs SET state='uploading' WHERE instance_id=?", (instance,)
        )
        self.state.db.commit()
        target = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=self.config.state_dir, prefix="upload-", suffix=".dcm", delete=False
            ) as output:
                target = Path(output.name)
                target.chmod(0o600)
                digest, size = hashlib.sha256(), 0
                with self.archive.stream(
                    "GET", "/instances/" + instance + "/file"
                ) as response:
                    response.raise_for_status()
                    for chunk in response.iter_bytes(64 * 1024):
                        size += len(chunk)
                        if size > self.config.max_instance_bytes:
                            raise CapacityError(
                                "Instance exceeds validated upload size"
                            )
                        digest.update(chunk)
                        output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            checksum = digest.hexdigest()
            self.state.db.execute(
                "UPDATE jobs SET checksum=?,byte_count=? WHERE instance_id=?",
                (checksum, size, instance),
            )
            self.state.db.commit()
            tags = pydicom.dcmread(target, stop_before_pixels=True, defer_size=1024)
            request_id = self.request_for_instance(tags)
            payload = {"service_request_id": request_id} if request_id else {}
            key = hashlib.sha256(
                f"{self.config.identity}:{instance}:{checksum}".encode()
            ).hexdigest()
            with target.open("rb") as source:
                response = self.care.post(
                    "/api/care_imaging/edge/ingestions/",
                    data=payload,
                    files={"file": ("instance.dcm", source, "application/dicom")},
                    headers={"Idempotency-Key": key},
                )
            body = self.json(response)
            receipt = body.get("receipt")
            state = "review"
            if body.get("retryable") is True and receipt is None:
                attempts = min(attempts + 1, 10**9)
                delay = min(300, 2 ** min(attempts, 8)) + secrets.randbelow(1000) / 1000
                self.state.db.execute(
                    "UPDATE jobs SET state='retry',attempts=?,next_retry=?,receipt=? WHERE instance_id=?",
                    (attempts, time.time() + delay, json.dumps(body), instance),
                )
                self.state.db.commit()
                return True
            if receipt:
                if (
                    receipt.get("archive_id"),
                    receipt.get("sha256"),
                    receipt.get("byte_count"),
                ) != (self.config.archive_id, checksum, size):
                    raise PolicyError(
                        "Central receipt does not match the trusted archive/original bytes"
                    )
                state = (
                    "central_verified_review"
                    if body.get("state") == "quarantined"
                    else "central_verified"
                )
            self.state.db.execute(
                "UPDATE jobs SET state=?,checksum=?,byte_count=?,receipt=? WHERE instance_id=?",
                (state, checksum, size, json.dumps(body), instance),
            )
            self.state.db.commit()
            return True
        except (
            httpx.HTTPError,
            ValueError,
            KeyError,
            PolicyError,
            CapacityError,
            OSError,
        ) as error:
            attempts = min(attempts + 1, 10**9)
            delay = min(300, 2 ** min(attempts, 8)) + secrets.randbelow(1000) / 1000
            permanent = isinstance(error, (PolicyError, CapacityError)) or (
                isinstance(error, httpx.HTTPStatusError)
                and 400 <= error.response.status_code < 500
                and error.response.status_code != 429
            )
            state = "blocked" if permanent else "retry"
            self.state.db.execute(
                "UPDATE jobs SET state=?,attempts=?,next_retry=? WHERE instance_id=?",
                (state, attempts, time.time() + delay, instance),
            )
            self.state.db.commit()
            raise
        finally:
            if target:
                target.unlink(missing_ok=True)

    def forward_mpps(self, store):
        with store.connect() as db:
            row = db.execute(
                "SELECT rowid,uid,status,step_id,attempts,next_retry FROM mpps_outbox WHERE acknowledged=0 ORDER BY rowid LIMIT 1"
            ).fetchone()
        if not row:
            return False
        rowid, uid, status, step_id, attempts, next_retry = row
        if attempts >= 10 or next_retry > time.time():
            return False
        try:
            result = self.json(
                self.care.post(
                    "/api/care_imaging/edge/mpps/",
                    json={"step_id": step_id, "mpps_uid": uid, "status": status},
                )
            )
            if not result.get("accepted"):
                raise PolicyError("CARE did not accept the MPPS event")
            with store.connect() as db:
                db.execute(
                    "UPDATE mpps_outbox SET acknowledged=1 WHERE rowid=?", (rowid,)
                )
            return True
        except (httpx.HTTPError, ValueError, PolicyError):
            with store.connect() as db:
                db.execute(
                    "UPDATE mpps_outbox SET attempts=attempts+1,next_retry=? WHERE rowid=?",
                    (time.time() + min(300, 2 ** min(attempts + 1, 8)), rowid),
                )
            raise

    def status(self):
        rows = self.state.db.execute(
            "SELECT state,COUNT(*),SUM(byte_count),MIN(created_at) FROM jobs GROUP BY state"
        ).fetchall()
        pending = [
            row
            for row in rows
            if row[0] not in {"central_verified", "central_verified_review"}
        ]
        count = sum(row[1] for row in pending)
        size = sum(row[2] or 0 for row in pending)
        oldest = min((row[3] for row in pending), default=time.time())
        failures = self.state.db.execute(
            "SELECT COALESCE(SUM(attempts),0) FROM jobs"
        ).fetchone()[0]
        metrics = {
            "queue_count": count,
            "queue_bytes": size,
            "disk_free_bytes": shutil.disk_usage(self.config.state_dir).free,
            "oldest_queue_age_seconds": max(0, int(time.time() - oldest)),
            "transfer_failures": failures,
            "software_version": __version__,
        }
        self.json(self.care.post("/api/care_imaging/edge/status/", json=metrics))
        return metrics
