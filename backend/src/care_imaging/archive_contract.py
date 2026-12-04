"""The implemented network contract, without speculative archive backends."""

from pathlib import Path
from typing import BinaryIO, Protocol, TypedDict

from requests import Response


class ArchiveHealth(TypedDict):
    version: str
    capabilities: list[str]
    archive_id: str


class ArchiveReceipt(TypedDict):
    id: str
    archive_instance_id: str
    archive_study_id: str | None
    status: str
    checksum: str
    verified: bool
    study_uid: str
    series_uid: str
    sop_uid: str


class ArchiveStudySummary(TypedDict):
    series_count: int
    instance_count: int
    modalities: list[str]


class ImagingArchive(Protocol):
    """Callers authorize resources; an adapter resolves one fixed archive.

    Callers close streams on completion, cancellation or failure. A verified
    receipt means current index/readback evidence, not independent disaster
    recovery or commitment. Purge and cross-tenant exchange are not capabilities.
    """

    capabilities: frozenset[str]

    def health(self) -> ArchiveHealth: ...

    def store(
        self,
        path: str | Path,
        fileobj: BinaryIO | None = None,
        *,
        checksum: str | None = None,
    ) -> ArchiveReceipt: ...

    def find_instance(
        self, study_uid: str, series_uid: str, sop_uid: str
    ) -> str | None: ...

    def retrieve_instance(self, archive_id: str) -> Response: ...

    def study_summary(self, study_uid: str) -> ArchiveStudySummary: ...

    def metadata(self, study_uid: str) -> list[dict]: ...

    def membership(
        self,
        study_uid: str,
        series_uid: str | None = None,
        sop_uid: str | None = None,
    ) -> bool: ...

    def request_dicomweb(
        self,
        path: str,
        query: dict[str, str] | str | None = None,
        accept: str | None = None,
        range_header: str | None = None,
    ) -> Response: ...
