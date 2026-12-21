"""Optional in-process CT volume inference from a deployment-owned callable."""

from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import dataclass
from math import isfinite

from django.conf import settings
from rest_framework.exceptions import ValidationError

from ..archive import ArchiveError
from .contours import valid_contour
from .previews import MAX_INSTANCE, _verified_source, checked_header
from ..tenancy import ConfigurationUnavailable
from .tasks import (
    MAX_ALTERNATIVES,
    AssistantError,
    valid_finding_text,
    valid_findings,
    valid_name,
)

MAX_SLICES = 512
MAX_SPACING_MM = 100
MAX_KEY_IMAGES = 4
KEY_IMAGE_ROLES = ("target", "context")
CT_TASKS = ("detection", "segmentation", "nodule_report")


def _valid_segmentation(findings, *, require_impression):
    if not isinstance(findings, list) or len(findings) != 1:
        return False
    finding = findings[0]
    expected = {"text", "box", "contour"}
    if require_impression:
        expected.add("impression")
    return (
        isinstance(finding, dict)
        and set(finding) == expected
        and valid_finding_text(finding["text"])
        and (not require_impression or valid_finding_text(finding["impression"]))
        and valid_contour(finding["contour"], finding["box"])
    )


def _validate_key_images(results, segmentation):
    """Check the local processor's optional series-wide figure selection."""
    selected = [item for item in results if "key_image" in item]
    if not selected:
        if segmentation and any(item["findings"] for item in results):
            raise AssistantError()
        return
    if len(selected) > MAX_KEY_IMAGES or any(
        item["findings"] and "key_image" not in item for item in results
    ):
        raise AssistantError()
    numbers = set()
    spacings = set()
    targets = 0
    for item in selected:
        key = item["key_image"]
        if not isinstance(key, dict) or set(key) != {"number", "spacing_mm", "role"}:
            raise AssistantError()
        number, spacing, role = key["number"], key["spacing_mm"], key["role"]
        if (
            type(number) is not int
            or not 1 <= number <= len(results)
            or number in numbers
            or type(spacing) not in (int, float)
            or not 0 < spacing <= MAX_SPACING_MM
            or not isfinite(spacing)
            or role not in KEY_IMAGE_ROLES
            or (role == "target") != bool(item["findings"])
        ):
            raise AssistantError()
        numbers.add(number)
        spacings.add(spacing)
        targets += role == "target"
    if targets != 1 or len(spacings) != 1:
        raise AssistantError()


@dataclass(frozen=True)
class CTProcessor:
    process: Callable
    assignment: dict
    ct_task: str

    @classmethod
    def configured(cls):
        """Only trusted Python objects in Django settings may read original DICOM."""
        single = getattr(settings, "CARE_IMAGING_CT_PROCESSOR", None)
        processors = getattr(settings, "CARE_IMAGING_CT_PROCESSORS", ())
        if (
            not isinstance(processors, Sequence)
            or isinstance(processors, (str, bytes, bytearray))
            or len(processors) + (single is not None) > MAX_ALTERNATIVES
        ):
            raise ConfigurationUnavailable()
        configured = []
        for processor in ((single,) if single is not None else ()) + tuple(processors):
            pair = {k: getattr(processor, k, None) for k in ("provider", "model")}
            task = getattr(processor, "ct_task", None)
            if (
                not callable(processor)
                or not all(map(valid_name, pair.values()))
                or task not in CT_TASKS
                or any(other.assignment == pair for other in configured)
            ):
                raise ConfigurationUnavailable()
            configured.append(cls(processor, pair, task))
        return configured

    @staticmethod
    def supported(study, receipts, total):
        return (
            study.modality == "CT"
            and 2 <= total <= MAX_SLICES
            and receipts.order_by().values("series_uid").distinct().count() == 1
            and not receipts.exclude(byte_count__range=(1, MAX_INSTANCE)).exists()
        )

    def option(self, total):
        return {
            **self.assignment,
            "max_images": total,
            "findings": True,
            "volume": True,
            "ct_task": self.ct_task,
            "can_draft": False,
            "can_review": False,
        }

    def findings(self, archive, batch):
        supplied = set()

        def sources():
            for row in batch:
                with _verified_source(archive, row) as source:
                    checked_header(source, row, "CT")
                    source.seek(0)
                    supplied.add(row.sop_uid)
                    yield row.sop_uid, source

        # Closing the generator also releases the last buffer on an early return.
        try:
            with closing(sources()) as stream:
                results = self.process(stream)
        except ArchiveError:
            raise
        except ValidationError:
            raise ValidationError("This CT series cannot be safely processed") from None
        except Exception:
            # Model exceptions can contain DICOM metadata or private paths.
            raise AssistantError() from None
        if (
            len(supplied) != len(batch)
            or not isinstance(results, list)
            or len(results) != len(batch)
        ):
            raise AssistantError()
        by_uid = {}
        segmentation = self.ct_task in ("segmentation", "nodule_report")
        for item in results:
            if (
                not isinstance(item, dict)
                or set(item)
                not in (
                    {"sop_uid", "findings"},
                    {"sop_uid", "findings", "key_image"},
                )
                or not isinstance(item["sop_uid"], str)
                or item["sop_uid"] not in supplied
            ):
                raise AssistantError()
            findings = item["findings"]
            if segmentation and findings:
                if not _valid_segmentation(
                    findings, require_impression=self.ct_task == "nodule_report"
                ):
                    raise AssistantError()
            elif not valid_findings(findings):
                raise AssistantError()
            supplied.remove(item["sop_uid"])
            by_uid[item["sop_uid"]] = item
        _validate_key_images(results, segmentation)
        return [
            {
                **by_uid[row.sop_uid],
                "index": index,
                "series_uid": row.series_uid,
                "sop_uid": row.sop_uid,
            }
            for index, row in enumerate(batch, 1)
        ]
