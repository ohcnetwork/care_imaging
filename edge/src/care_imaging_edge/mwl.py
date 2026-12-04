"""Lease-bound standard C-FIND relay to the private upstream Orthanc worklist SCP."""

import ipaddress
import sqlite3
import time
from contextlib import closing
from copy import deepcopy
from pathlib import Path

from pydicom.dataset import Dataset
from pynetdicom import AE, evt
from pynetdicom.sop_class import ModalityWorklistInformationFind


def boot_identity():
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def start_mwl(
    *,
    state_dir,
    station_aet,
    host,
    port,
    ae_title,
    allowed_calling_aets,
    allowed_cidrs,
    upstream_host,
    upstream_port,
    upstream_aet="CARE_AGENT",
):
    database = Path(state_dir) / "agent.sqlite"
    networks = [ipaddress.ip_network(value) for value in allowed_cidrs]
    ae = AE(ae_title=ae_title)
    ae.require_called_aet = True
    ae.require_calling_aet = list(allowed_calling_aets)
    ae.maximum_associations = 4
    ae.dimse_timeout = 10
    ae.acse_timeout = 10
    ae.network_timeout = 10
    ae.add_supported_context(ModalityWorklistInformationFind)

    def valid_lease():
        with closing(
            sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=5)
        ) as db:
            values = dict(
                db.execute(
                    "SELECT key,value FROM metadata WHERE key IN ('worklist_lease','worklist_deadline','worklist_boot')"
                )
            )
        return (
            float(values.get("worklist_lease", 0)) > time.time()
            and float(values.get("worklist_deadline", 0)) > time.monotonic()
            and values.get("worklist_boot") == boot_identity()
        )

    def authorized(study_uid, short_id):
        with closing(
            sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=5)
        ) as db:
            row = db.execute(
                "SELECT 1 FROM worklist WHERE study_uid=? AND short_id=? AND expires_at>?",
                (study_uid, short_id, time.time()),
            ).fetchone()
        return bool(row)

    def find(event):
        try:
            peer = ipaddress.ip_address(event.assoc.requestor.address)
            if not any(peer in network for network in networks):
                yield 0xA700, None
                return
            if not valid_lease():
                yield 0xA700, None
                return
            query = deepcopy(event.identifier)
            steps = query.get("ScheduledProcedureStepSequence", [])
            if len(steps) > 1:
                yield 0xA900, None
                return
            if not steps:
                steps = [Dataset()]
            requested = str(steps[0].get("ScheduledStationAETitle", ""))
            if requested not in {"", station_aet}:
                yield 0xA900, None
                return
            steps[0].ScheduledStationAETitle = station_aet
            if "ScheduledProcedureStepID" not in steps[0]:
                steps[0].ScheduledProcedureStepID = ""
            query.ScheduledProcedureStepSequence = steps
            if "StudyInstanceUID" not in query:
                query.StudyInstanceUID = ""
            upstream = AE(ae_title=upstream_aet)
            upstream.dimse_timeout = 10
            upstream.acse_timeout = 10
            upstream.network_timeout = 10
            upstream.add_requested_context(ModalityWorklistInformationFind)
            assoc = upstream.associate(
                upstream_host, upstream_port, ae_title="CARE_EDGE"
            )
            if not assoc.is_established:
                yield 0xA700, None
                return
            try:
                for status, row in assoc.send_c_find(
                    query, ModalityWorklistInformationFind
                ):
                    if not valid_lease():
                        yield 0xA700, None
                        return
                    if status is None or not hasattr(status, "Status"):
                        yield 0xA700, None
                        return
                    if status.Status in (0xFF00, 0xFF01):
                        step = row.get("ScheduledProcedureStepSequence", [])
                        if (
                            step
                            and str(step[0].get("ScheduledStationAETitle", ""))
                            == station_aet
                            and authorized(
                                str(row.get("StudyInstanceUID", "")),
                                str(step[0].get("ScheduledProcedureStepID", "")),
                            )
                        ):
                            yield status.Status, row
                    elif status.Status != 0:
                        yield status.Status, None
                        return
            finally:
                assoc.release()
            yield 0x0000, None
        except (OSError, sqlite3.Error, ValueError, KeyError):
            yield 0xA700, None

    return ae.start_server(
        (host, port), block=False, evt_handlers=[(evt.EVT_C_FIND, find)]
    )
