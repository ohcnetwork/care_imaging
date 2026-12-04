"""Read-only audit of task-owned synthetic CARE receipts before a lab endpoint switch."""

import hashlib
import json
from pathlib import Path

import requests
from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from care_imaging.archive import Orthanc
from care_imaging.models import (
    ImagingStudy,
    OrderStudyLink,
    ReportStudyLink,
    SOPReceipt,
)
from care_imaging.tenancy import (
    ArchiveConfig,
    archive_config,
    scoped,
    setting,
    tenant_id,
)


class Command(BaseCommand):
    help = (
        "Read-only receipt and linked-study audit for a verified synthetic storage copy"
    )

    def add_arguments(self, parser):
        parser.add_argument("--target-secrets", required=True)
        parser.add_argument("--copy-manifest", required=True)
        parser.add_argument("--output", required=True)

    @transaction.atomic
    def handle(self, *args, **options):
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")

        def clinical_snapshot():
            models = list(apps.get_app_config("emr").get_models())
            models.extend(
                [
                    apps.get_model("users.User"),
                    apps.get_model("facility.Facility"),
                    ImagingStudy,
                    OrderStudyLink,
                    ReportStudyLink,
                ]
            )
            snapshot = {}
            for model in models:
                if "external_id" not in {field.name for field in model._meta.fields}:
                    continue
                digest = hashlib.sha256()
                count = 0
                for value in (
                    model._base_manager.order_by("external_id")
                    .values_list("external_id", flat=True)
                    .iterator()
                ):
                    digest.update(str(value).encode())
                    count += 1
                snapshot[model._meta.label] = {
                    "count": count,
                    "uuid_digest": digest.hexdigest(),
                }
            return snapshot

        before_clinical = clinical_snapshot()
        before_states = list(
            scoped(ImagingStudy)
            .order_by("external_id")
            .values_list("external_id", "availability", "patient_id", "facility_id")
        )
        tenant = tenant_id()
        if str(
            setting("CARE_IMAGING_ALLOW_SYNTHETIC_SEED", "")
        ).lower() != "true" or tenant not in {"synthetic-a", "synthetic-b"}:
            raise CommandError(
                "Only the explicitly enabled task synthetic deployment can use this audit"
            )
        suffix = tenant.rsplit("-", 1)[1]
        values = json.loads(Path(options["target_secrets"]).read_text())
        if values.get("provider") != "seaweedfs":
            raise CommandError("Unexpected synthetic target provider")
        target = values["archives"][suffix]
        if target["url"] != (
            "http://127.0.0.1:8048" if suffix == "a" else "http://127.0.0.1:8049"
        ):
            raise CommandError("Unexpected synthetic target endpoint")
        copied = json.loads(Path(options["copy_manifest"]).read_text())["tenants"][
            suffix
        ]
        records = {row["archive_instance_id"]: row for row in copied}
        current = archive_config()
        archive = Orthanc(
            ArchiveConfig(
                tenant,
                current.archive_id,
                target["url"],
                target["username"],
                target["password"],
            )
        )
        checked = 0
        session = requests.Session()
        session.trust_env = False
        session.auth = (target["username"], target["password"])
        try:
            for receipt in (
                scoped(SOPReceipt).filter(archive_id=current.archive_id).iterator()
            ):
                record = records.get(receipt.archive_instance_id)
                if record is None or (
                    record["sha256"],
                    record["byte_count"],
                    record["sop_uid"],
                ) != (receipt.checksum, receipt.byte_count, receipt.sop_uid):
                    raise CommandError(
                        "A CARE receipt is not preserved by the synthetic copy"
                    )
                if (
                    archive.find_instance(
                        receipt.study_uid, receipt.series_uid, receipt.sop_uid
                    )
                    != receipt.archive_instance_id
                ):
                    raise CommandError(
                        "A CARE receipt's study/series/SOP membership is not preserved"
                    )
                digest = hashlib.sha256()
                size = 0
                with session.get(
                    target["url"]
                    + "/instances/"
                    + receipt.archive_instance_id
                    + "/file",
                    stream=True,
                    allow_redirects=False,
                    timeout=30,
                ) as response:
                    if response.status_code != 200:
                        raise CommandError(
                            "A referenced target instance is not retrievable"
                        )
                    for chunk in response.iter_content(64 * 1024):
                        size += len(chunk)
                        if size > 64 * 1024 * 1024:
                            raise CommandError("Target instance exceeds audit limit")
                        digest.update(chunk)
                if (digest.hexdigest(), size) != (receipt.checksum, receipt.byte_count):
                    raise CommandError(
                        "A CARE original-byte receipt does not match target storage"
                    )
                checked += 1
            studies = 0
            available_linked = 0
            for study in (
                scoped(ImagingStudy).filter(archive_id=current.archive_id).iterator()
            ):
                summary = archive.study_summary(study.study_uid)
                if summary["instance_count"] < 1:
                    raise CommandError("A CARE study is absent from target storage")
                if (
                    study.availability == "available"
                    and scoped(OrderStudyLink).filter(study=study).exists()
                ):
                    if (summary["instance_count"], summary["series_count"]) != (
                        study.instance_count,
                        study.series_count,
                    ):
                        raise CommandError(
                            "An available linked study has inconsistent target counts"
                        )
                    if (
                        scoped(SOPReceipt)
                        .filter(
                            archive_id=current.archive_id, study_uid=study.study_uid
                        )
                        .count()
                        != summary["instance_count"]
                    ):
                        raise CommandError(
                            "An available linked study has an incomplete receipt set"
                        )
                    available_linked += 1
                studies += 1
            after_clinical = clinical_snapshot()
            after_states = list(
                scoped(ImagingStudy)
                .order_by("external_id")
                .values_list("external_id", "availability", "patient_id", "facility_id")
            )
            if before_clinical != after_clinical or before_states != after_states:
                raise CommandError(
                    "Clinical identities or study states changed during read-only audit"
                )
            result = {
                "status": "passed",
                "target_url": target["url"],
                "care_db_counts": {
                    name: value["count"] for name, value in before_clinical.items()
                },
                "clinical_uuid_sets_unchanged": True,
                "quarantined_and_unmatched_states_unchanged": True,
                "available_linked_study_counts_consistent": available_linked,
                "receipt_study_series_sop_membership_verified": checked,
                "database_transaction_read_only": True,
                "tenant_id": tenant,
                "logical_archive_id": current.archive_id,
                "care_receipt_hashes_verified": checked,
                "care_studies_retrievable": studies,
                "order_study_links_preserved": scoped(OrderStudyLink).count(),
                "report_study_links_preserved": scoped(ReportStudyLink).count(),
                "mutations_performed": False,
                "source_preserved": True,
            }
            output = Path(options["output"])
            output.write_text(json.dumps(result, indent=2) + "\n")
            output.chmod(0o600)
            self.stdout.write(json.dumps(result))
        finally:
            session.close()
