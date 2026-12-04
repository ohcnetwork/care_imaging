"""Facility/device-bound edge credentials and accountable acquisition events."""

from django.db import models

from .models import TenantModel


class EdgeCredential(TenantModel):
    device = models.ForeignKey("emr.Device", on_delete=models.PROTECT)
    facility = models.ForeignKey("facility.Facility", on_delete=models.PROTECT)
    station_aet = models.CharField(max_length=16)
    timezone_name = models.CharField(max_length=64, default="UTC")
    token_hash = models.CharField(max_length=64)
    allowed_cidrs = models.JSONField(default=list)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    status = models.JSONField(default=dict)


class EdgeIngestion(TenantModel):
    credential = models.ForeignKey(EdgeCredential, on_delete=models.PROTECT)
    ingest = models.OneToOneField(
        "care_imaging.IngestSession", on_delete=models.PROTECT
    )


class EdgeMppsEvent(TenantModel):
    credential = models.ForeignKey(EdgeCredential, on_delete=models.PROTECT)
    step = models.ForeignKey("care_imaging.ProcedureStep", on_delete=models.PROTECT)
    mpps_uid = models.CharField(max_length=64)
    status = models.CharField(max_length=16)

    class Meta:
        constraints = (
            models.UniqueConstraint(
                fields=["tenant_id", "credential", "mpps_uid", "status"],
                name="ci_edge_mpps_event_unique",
            ),
        )
