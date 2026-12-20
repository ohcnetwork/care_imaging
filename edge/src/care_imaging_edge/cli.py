"""Local service entry point: fixed configuration, bounded work and PHI-free status."""

import argparse
import json
import os
import sqlite3
import time
from contextlib import closing

import httpx

from .agent import Agent, CapacityError, Config, PolicyError

RECOVERABLE = (
    httpx.HTTPError,
    sqlite3.Error,
    OSError,
    ValueError,
    KeyError,
    PolicyError,
    CapacityError,
)


def run_cycle(agent, mpps_store=None):
    """A failed poll or status update must not stop an existing upload queue."""
    results, errors = {}, []
    operations = [
        ("discovery", agent.discover),
        ("worklist", agent.sync_worklist),
        ("upload", agent.transfer_one),
    ]
    if mpps_store is not None:
        operations.append(("mpps", lambda: agent.forward_mpps(mpps_store)))
    operations.append(("status", agent.status))
    for stage, operation in operations:
        try:
            results[stage] = operation()
        except RECOVERABLE as error:
            errors.append({"stage": stage, "error_type": type(error).__name__})
    return {
        "event": "cycle_partial" if errors else "cycle_complete",
        "worklist_count": results.get("worklist"),
        "instance_transferred": bool(results.get("upload")),
        "queue_count": results.get("status", {}).get("queue_count"),
        "errors": errors,
    }


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument(
        "command", choices=["once", "run", "status", "retry-blocked", "reconcile"]
    )
    args = parser.parse_args()
    config = Config.read(args.config)
    if args.command == "status":
        database = config.state_dir / "agent.sqlite"
        rows = []
        if database.exists():
            with closing(
                sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)
            ) as reader:
                rows = reader.execute(
                    "SELECT state,COUNT(*) FROM jobs GROUP BY state"
                ).fetchall()
        print(
            json.dumps(
                {
                    "event": "local_status",
                    "initialized": database.exists(),
                    "jobs": dict(rows),
                }
            )
        )
        return
    agent = Agent(config)
    store = None
    server = None
    mwl_server = None
    if config.mwl_port:
        from .mwl import start_mwl

        mwl_server = start_mwl(
            state_dir=config.state_dir,
            station_aet=config.station_aet,
            host=config.mwl_host,
            port=config.mwl_port,
            ae_title=config.mwl_aet,
            allowed_calling_aets=config.mwl_allowed_aets,
            allowed_cidrs=config.mwl_allowed_cidrs,
            upstream_host=config.upstream_dicom_host,
            upstream_port=config.upstream_dicom_port,
        )
    if config.mpps_port:
        from .mpps import MppsStore, start_mpps

        store = MppsStore(config.state_dir / "mpps.sqlite", agent.state.resolve_step)
        server = start_mpps(
            store,
            host=config.mpps_host,
            port=config.mpps_port,
            ae_title=config.mpps_aet,
            allowed_calling_aets=config.mpps_allowed_aets,
            allowed_cidrs=config.mpps_allowed_cidrs,
        )
    try:
        if args.command == "reconcile":
            count = agent.reconcile_instances()
            print(
                json.dumps({"event": "inventory_reconciled", "instance_count": count})
            )
            return
        if args.command == "retry-blocked":
            agent.state.db.execute(
                "UPDATE jobs SET state='queued',attempts=0,next_retry=0 WHERE state='blocked'"
            )
            agent.state.db.commit()
            print(json.dumps({"event": "operator_retry_queued"}))
            return
        while True:
            result = {"instance_transferred": False}
            try:
                refreshed = Config.read(args.config)
                if refreshed.identity != config.identity:
                    raise PolicyError(
                        "Device identity changed; use a separately provisioned state directory"
                    )
                agent.care.headers["Authorization"] = (
                    "ImagingDevice " + refreshed.care_token
                )
                result = run_cycle(agent, store)
                print(json.dumps(result), flush=True)
                if args.command == "once" and result["errors"]:
                    raise SystemExit(1)
            except RECOVERABLE as error:
                # Never print payloads, patient names, signed URLs or credentials.
                print(
                    json.dumps(
                        {"event": "cycle_failed", "error_type": type(error).__name__}
                    ),
                    flush=True,
                )
                if args.command == "once":
                    raise SystemExit(1) from None
            if args.command == "once":
                break
            time.sleep(
                1 if result["instance_transferred"] else config.poll_interval_seconds
            )
    finally:
        if server:
            server.shutdown()
        if mwl_server:
            mwl_server.shutdown()
        agent.close()


if __name__ == "__main__":
    main()
