from django.core.management.base import BaseCommand

from care.emr.models.service_request import ServiceRequest
from care_imaging.domain import authorized_clinical_order, ensure_order
from care_imaging.tenancy import tenant_id


class Command(BaseCommand):
    help = "Idempotently repair imaging fulfillments for active clinical orders in the configured deployment"

    def handle(self, *args, **options):
        tenant_id()
        count = 0
        for sr in (
            ServiceRequest.objects.filter(
                status="active", intent="order", do_not_perform=False
            )
            .select_related("activity_definition", "facility")
            .iterator(chunk_size=100)
        ):
            if authorized_clinical_order(sr):
                ensure_order(sr, sr.updated_by or sr.created_by)
                count += 1
        from care_imaging.outbox import synchronize_clinical_status
        from care_imaging.models import ImagingOrder
        from care_imaging.tenancy import scoped

        for order in (
            scoped(ImagingOrder)
            .select_related("service_request")
            .iterator(chunk_size=100)
        ):
            synchronize_clinical_status(order, order.service_request.updated_by)
        self.stdout.write(f"Reconciled {count} authorized imaging orders")
