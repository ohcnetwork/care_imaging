#!/usr/bin/env python3
"""Verify that restored service credentials cannot access either source tenant."""

import json

import boto3
from botocore.exceptions import ClientError
import psycopg

from common import LAB, SECRETS, private_json


def verify():
    config = json.loads((LAB / "lab-secrets.json").read_text())
    result = {}
    for kind, port, targets in [
        ("clinical", 55432, ["care_imaging", "care_imaging_b"]),
        ("index", 5545, ["imaging_a", "imaging_b"]),
    ]:
        user = config[kind]
        with psycopg.connect(
            host="127.0.0.1",
            port=port,
            dbname=user["database"],
            user=user["username"],
            password=user["password"],
            connect_timeout=5,
        ):
            pass
        for database in targets:
            try:
                with psycopg.connect(
                    host="127.0.0.1",
                    port=port,
                    dbname=database,
                    user=user["username"],
                    password=user["password"],
                    connect_timeout=5,
                ):
                    raise RuntimeError(
                        "Restored role can connect to a source tenant database"
                    )
            except psycopg.OperationalError as error:
                # libpq startup failures may omit a structured SQLSTATE; the
                # server's explicit CONNECT denial still distinguishes this
                # from a wrong password, unreachable host or missing DB.
                if (
                    error.sqlstate != "42501"
                    and "permission denied for database" not in str(error)
                ):
                    raise RuntimeError(
                        "Database denial was not the expected permission rejection"
                    ) from None
            result[kind + ":" + database] = "permission_denied"
    user = config["s3"]
    client = boto3.client(
        "s3",
        endpoint_url="http://127.0.0.1:9102",
        region_name="us-east-1",
        aws_access_key_id=user["access_key"],
        aws_secret_access_key=user["secret_key"],
    )
    client.head_bucket(Bucket=user["bucket"])
    for tenant in ["a", "b"]:
        bucket = SECRETS["minio"]["tenants"][tenant]["bucket"]
        try:
            client.head_bucket(Bucket=bucket)
            raise RuntimeError("Restored S3 identity can access a source tenant bucket")
        except ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] != 403:
                raise RuntimeError(
                    "Bucket denial was not the expected permission rejection"
                ) from None
        result["s3:" + bucket] = "permission_denied"
    private_json(
        LAB / "restore-isolation.json",
        {"success": True, "source_access_denials": result},
    )
    print(json.dumps({"success": True, "source_access_denials": len(result)}))


if __name__ == "__main__":
    verify()
