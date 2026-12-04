"""Audited tenant-local grant revocation for planned operator maintenance."""

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from care_imaging.models import AuditEvent, ViewerSession
from care_imaging.tenancy import scoped, tenant_id


class Command(BaseCommand):
    help = "Revoke viewer capabilities in this trusted deployment; clinical records/images remain unchanged"

    def add_arguments(self, parser):
        parser.add_argument("--reason", required=True)

    @transaction.atomic
    def handle(self, *args, **options):
        tenant_id()
        reason = options["reason"].strip()
        if not reason or len(reason) > 500:
            raise CommandError("A maintenance reason of 1–500 characters is required")
        count = (
            scoped(ViewerSession)
            .filter(revoked_at__isnull=True)
            .update(revoked_at=timezone.now())
        )
        AuditEvent.objects.create(
            action="viewer.operator_revoked",
            actor=None,
            outcome="success",
            detail={
                "count": count,
                "reason": reason,
                "source": "trusted_management_command",
            },
        )
        self.stdout.write(f"Revoked {count} viewer grants in the configured deployment")
