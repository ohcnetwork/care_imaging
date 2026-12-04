from django.core.management.base import BaseCommand
from care_imaging.outbox import process_pending
from care_imaging.tenancy import archive_config


class Command(BaseCommand):
    help = "Process durable imaging events only for the configured tenant/archive"

    def handle(self, *args, **options):
        config = archive_config()
        count = process_pending(config.tenant_id, config.archive_id)
        self.stdout.write(f"Processed {count} imaging events")
