#!/usr/bin/env python3
"""Create only the configured synthetic buckets through standard S3 API calls."""

import json
import time
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError, EndpointConnectionError

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "artifacts/seaweed"
config = json.loads((OUT / "secrets.json").read_text())
admin = config["s3"]["admin"]
client = boto3.client(
    "s3",
    endpoint_url="http://127.0.0.1:9103",
    aws_access_key_id=admin["access_key"],
    aws_secret_access_key=admin["secret_key"],
    region_name="us-east-1",
    config=Config(
        signature_version="s3v4",
        s3={"addressing_style": "path"},
        proxies={},
        connect_timeout=3,
        read_timeout=5,
        retries={"max_attempts": 1},
    ),
)
for attempt in range(90):
    try:
        client.list_buckets()
        break
    except (EndpointConnectionError, ClientError):
        if attempt == 89:
            raise SystemExit("Maintained S3 provider did not become ready") from None
        time.sleep(1)
for tenant in ("a", "b"):
    bucket = config["s3"]["tenants"][tenant]["bucket"]
    try:
        client.head_bucket(Bucket=bucket)
    except ClientError as error:
        if error.response["ResponseMetadata"]["HTTPStatusCode"] not in (404,):
            raise
        client.create_bucket(Bucket=bucket)
print(
    "Provisioned two dedicated buckets through the S3 API; archive object keys untouched"
)
