"""Executed inside the real CARE management shell; no raw clinical SQL."""

import json
import os
from pathlib import Path

from care_imaging.models import (
    ImagingOrder,
    ImagingStudy,
    OrderStudyLink,
    ReportStudyLink,
    SOPReceipt,
)

data = {
    "orders": list(
        ImagingOrder.objects.order_by("external_id").values(
            "external_id",
            "tenant_id",
            "service_request__external_id",
            "facility__external_id",
            "accession",
            "issuer",
            "status",
            "qc_approved_at",
        )
    ),
    "studies": list(
        ImagingStudy.objects.order_by("external_id").values(
            "external_id",
            "tenant_id",
            "archive_id",
            "study_uid",
            "patient__external_id",
            "facility__external_id",
            "availability",
            "instance_count",
            "series_count",
        )
    ),
    "order_links": list(
        OrderStudyLink.objects.order_by("external_id").values(
            "external_id",
            "tenant_id",
            "order__external_id",
            "study__external_id",
            "method",
            "reason",
        )
    ),
    "report_links": list(
        ReportStudyLink.objects.order_by("external_id").values(
            "external_id",
            "tenant_id",
            "report__external_id",
            "study__external_id",
            "report__status",
            "report__revision",
            "report__conclusion",
        )
    ),
    "receipts": list(
        SOPReceipt.objects.order_by("external_id").values(
            "external_id",
            "tenant_id",
            "archive_id",
            "study_uid",
            "sop_uid",
            "checksum",
            "byte_count",
            "archive_instance_id",
        )
    ),
}
path = Path(os.environ["RESTORE_EVIDENCE_OUTPUT"])
path.write_text(json.dumps(data, sort_keys=True, indent=2, default=str) + "\n")
path.chmod(0o600)
