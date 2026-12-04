"""Local service entry point: fixed configuration, bounded work and PHI-free status."""

import argparse
import json
import os
import sqlite3
import time

import httpx

from .agent import Agent, CapacityError, Config, PolicyError
from .mpps import MppsStore, start_mpps
from .mwl import start_mwl


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument(
        "command", choices=["once", "run", "status", "retry-blocked", "reconcile"]
    )
    args = parser.parse_args()
    config = Config.read(args.config)
    agent = Agent(config)
    store = MppsStore(config.state_dir / "mpps.sqlite", agent.state.resolve_step)
    server = None
    mwl_server = None
    if config.mwl_port:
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
        if args.command == "status":
            rows = agent.state.db.execute(
                "SELECT state,COUNT(*) FROM jobs GROUP BY state"
            ).fetchall()
            print(json.dumps({"event": "local_status", "jobs": dict(rows)}))
            return
        while True:
            try:
                refreshed = Config.read(args.config)
                if refreshed.identity != config.identity:
                    raise PolicyError(
                        "Device identity changed; use a separately provisioned state directory"
                    )
                agent.care.headers["Authorization"] = (
                    "ImagingDevice " + refreshed.care_token
                )
                agent.expire_worklists()
                agent.discover()
                count = agent.sync_worklist()
                transferred = agent.transfer_one()
                relayed = agent.forward_mpps(store)
                metrics = agent.status()
                print(
                    json.dumps(
                        {
                            "event": "cycle_complete",
                            "worklist_count": count,
                            "instance_transferred": transferred,
                            "mpps_relayed": relayed,
                            "queue_count": metrics["queue_count"],
                        }
                    ),
                    flush=True,
                )
            except (
                httpx.HTTPError,
                sqlite3.Error,
                OSError,
                ValueError,
                KeyError,
                PolicyError,
                CapacityError,
            ) as error:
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
            time.sleep(5)
    finally:
        if server:
            server.shutdown()
        if mwl_server:
            mwl_server.shutdown()
        agent.close()


if __name__ == "__main__":
    main()
