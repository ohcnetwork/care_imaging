from celery import shared_task
from django.db import OperationalError

from .outbox import process_pending


@shared_task(
    name="care_imaging.process_outbox",
    autoretry_for=(OperationalError,),
    retry_backoff=True,
    max_retries=5,
)
def process_outbox(expected_tenant, expected_archive):
    """Explicit scope rejects wrong-tenant retries before reading any job row."""
    return process_pending(expected_tenant, expected_archive)
