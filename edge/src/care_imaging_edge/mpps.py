"""Small standard pynetdicom MPPS SCP; completion is never archive availability."""

import ipaddress
import sqlite3
from contextlib import contextmanager
from threading import RLock

from pydicom.uid import UID
from pynetdicom import AE, evt
from pynetdicom.sop_class import ModalityPerformedProcedureStep


class MppsStore:
    def __init__(self, path, resolve_step, max_records=10000):
        self.path = str(path)
        self.resolve_step = resolve_step
        self.max_records = max_records
        self.lock = RLock()
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS mpps (uid TEXT PRIMARY KEY, step_id TEXT NOT NULL, status TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS mpps_outbox (uid TEXT NOT NULL, status TEXT NOT NULL, step_id TEXT NOT NULL, acknowledged INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0, next_retry REAL NOT NULL DEFAULT 0, PRIMARY KEY(uid,status));
            """)

        with self.connect() as db:
            columns = {row[1] for row in db.execute("PRAGMA table_info(mpps_outbox)")}
            if "attempts" not in columns:
                db.execute(
                    "ALTER TABLE mpps_outbox ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0"
                )
            if "next_retry" not in columns:
                db.execute(
                    "ALTER TABLE mpps_outbox ADD COLUMN next_retry REAL NOT NULL DEFAULT 0"
                )

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.execute("PRAGMA synchronous=FULL")
        try:
            with db:
                yield db
        finally:
            db.close()

    def create(self, uid, attributes):
        if (
            len(uid) > 64
            or not UID(uid).is_valid
            or str(attributes.get("PerformedProcedureStepStatus", "")) != "IN PROGRESS"
        ):
            return 0x0106, None
        sequence = attributes.get("ScheduledStepAttributesSequence", [])
        short_id = (
            str(sequence[0].get("ScheduledProcedureStepID", "")) if sequence else ""
        )
        step_id = self.resolve_step(short_id)
        if not step_id:
            return 0x0106, None
        with self.lock, self.connect() as db:
            existing = db.execute(
                "SELECT step_id,status FROM mpps WHERE uid=?", (uid,)
            ).fetchone()
            if existing:
                return (
                    0x0000 if existing == (step_id, "IN PROGRESS") else 0x0111
                ), None
            if (
                db.execute("SELECT COUNT(*) FROM mpps").fetchone()[0]
                >= self.max_records
            ):
                return 0x0110, None
            db.execute("INSERT INTO mpps VALUES(?,?,?)", (uid, step_id, "IN PROGRESS"))
            db.execute(
                "INSERT INTO mpps_outbox(uid,status,step_id) VALUES(?,?,?)",
                (uid, "IN PROGRESS", step_id),
            )
        return 0x0000, None

    def update(self, uid, attributes):
        status = str(attributes.get("PerformedProcedureStepStatus", ""))
        if status not in {"COMPLETED", "DISCONTINUED"}:
            return 0x0106, None
        with self.lock, self.connect() as db:
            existing = db.execute(
                "SELECT step_id,status FROM mpps WHERE uid=?", (uid,)
            ).fetchone()
            if not existing:
                return 0x0112, None
            step_id, previous = existing
            if previous == status:
                return 0x0000, None
            if previous != "IN PROGRESS":
                return 0x0106, None
            db.execute("UPDATE mpps SET status=? WHERE uid=?", (status, uid))
            db.execute(
                "INSERT INTO mpps_outbox(uid,status,step_id) VALUES(?,?,?)",
                (uid, status, step_id),
            )
        return 0x0000, None


def start_mpps(store, *, host, port, ae_title, allowed_calling_aets, allowed_cidrs):
    networks = [ipaddress.ip_network(value) for value in allowed_cidrs]
    ae = AE(ae_title=ae_title)
    ae.require_called_aet = True
    ae.require_calling_aet = list(allowed_calling_aets)
    ae.maximum_associations = 4
    ae.dimse_timeout = 10
    ae.acse_timeout = 10
    ae.network_timeout = 10
    ae.add_supported_context(ModalityPerformedProcedureStep)

    def allowed(event):
        try:
            peer = ipaddress.ip_address(event.assoc.requestor.address)
            return any(peer in network for network in networks)
        except ValueError:
            return False

    def create(event):
        if not allowed(event):
            return 0x0124, None
        return store.create(
            str(event.request.AffectedSOPInstanceUID), event.attribute_list
        )

    def update(event):
        if not allowed(event):
            return 0x0124, None
        return store.update(
            str(event.request.RequestedSOPInstanceUID), event.modification_list
        )

    return ae.start_server(
        (host, port),
        block=False,
        evt_handlers=[(evt.EVT_N_CREATE, create), (evt.EVT_N_SET, update)],
    )
