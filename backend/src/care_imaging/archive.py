"""Bounded Orthanc network adapter. No clinical authorization lives here.

Each adapter is bound to one trusted deployment configuration. No global client
or credential cache is used. REST handles index/receipt operations; retrieval
uses the supported DICOMweb interface. Callers must close streaming responses.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import BinaryIO
from urllib.parse import urlencode, urlsplit

import requests

from .archive_contract import ArchiveHealth, ArchiveReceipt, ArchiveStudySummary


class ArchiveError(Exception):
    code = "archive_error"


class ArchiveUnavailable(ArchiveError):
    code = "archive_unavailable"


class ArchiveProtocolError(ArchiveError):
    code = "archive_protocol_error"

    def __init__(self, message, *, status_code=502, headers=None):
        super().__init__(message)
        self.status_code = (
            status_code if status_code in {404, 406, 413, 415, 416, 429} else 502
        )
        self.headers = {}
        content_range = (headers or {}).get("Content-Range", "")
        if re.fullmatch(r"bytes (?:\*/[0-9]+|[0-9]+-[0-9]+/[0-9]+)", content_range):
            self.headers["Content-Range"] = content_range


class ArchiveConflict(ArchiveError):
    code = "sop_content_conflict"


Conflict = ArchiveConflict
UID = r"[0-9]+(?:\.[0-9]+)*"
IDENTIFIER = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f]{8}){4}$")
DICOMWEB_PATH = re.compile(
    rf"^studies/{UID}(?:/metadata|/series(?:/{UID}(?:/metadata|/instances"
    rf"(?:/{UID}(?:/metadata|/frames/[1-9][0-9]*(?:,[1-9][0-9]*)*|/rendered|/thumbnail"
    rf"|/bulk/[0-9A-Fa-f]{{8}}(?:/[0-9]+/[0-9A-Fa-f]{{8}})*)?"
    rf")?)?)?)?$"
)
JSON_LIMIT = 32 * 1024 * 1024
INSTANCE_LIMIT = 2 * 1024 * 1024 * 1024
CHUNK_SIZE = 64 * 1024


def _uid(value: str) -> str:
    if not isinstance(value, str) or len(value) > 64 or not re.fullmatch(UID, value):
        raise ArchiveProtocolError("Invalid DICOM identifier")
    if any(len(part) > 1 and part.startswith("0") for part in value.split(".")):
        raise ArchiveProtocolError("Invalid DICOM identifier")
    return value


def _identifier(value: str) -> str:
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ArchiveProtocolError("Invalid archive identifier")
    return value


def _digest(response: requests.Response) -> str:
    checksum = hashlib.sha256()
    size = 0
    try:
        for chunk in response.iter_content(CHUNK_SIZE):
            size += len(chunk)
            if size > INSTANCE_LIMIT:
                raise ArchiveProtocolError("Archive instance exceeds supported limit")
            checksum.update(chunk)
    except requests.RequestException:
        raise ArchiveUnavailable("Archive retrieval failed") from None
    finally:
        response.close()
    return checksum.hexdigest()


class Orthanc:
    """One Orthanc implementation, bound to trusted config and fixed capabilities."""

    capabilities = frozenset({"store", "query", "dicomweb", "verify_receipt"})

    def __init__(self, config):
        self.config = config
        parsed = urlsplit(config.base_url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path not in {"", "/"}
        ):
            raise ArchiveProtocolError("Invalid trusted archive endpoint")
        allowed = getattr(config, "allowed_hosts", None)
        if allowed is not None and parsed.hostname not in allowed:
            raise ArchiveProtocolError("Archive destination is not allowlisted")
        if not config.tenant_id or not config.archive_id:
            raise ArchiveProtocolError("Archive identity is not configured")
        self.base_url = config.base_url.rstrip("/")

    def _request(self, method, path, *, headers=None, data=None, json=None):
        # Private archive traffic must not send credentials to an ambient proxy.
        # A fresh client also avoids accidental credential reuse across tenants.
        with requests.Session() as session:
            session.trust_env = False
            try:
                response = session.request(
                    method,
                    self.base_url + path,
                    auth=(self.config.username, self.config.password),
                    headers=headers,
                    data=data,
                    json=json,
                    stream=True,
                    allow_redirects=False,
                    timeout=(5, 30),
                )
            except requests.RequestException:
                raise ArchiveUnavailable("Archive request failed") from None
        if 300 <= response.status_code < 400:
            response.close()
            raise ArchiveProtocolError("Archive redirects are forbidden")
        if response.status_code >= 500:
            response.close()
            raise ArchiveUnavailable("Archive is temporarily unavailable")
        if response.status_code >= 400:
            status_code = response.status_code
            headers = dict(response.headers)
            response.close()
            raise ArchiveProtocolError(
                "Archive rejected the operation",
                status_code=status_code,
                headers=headers,
            )
        return response

    def _json(self, method, path, *, json=None):
        response = self._request(method, path, json=json)
        content = bytearray()
        try:
            for chunk in response.iter_content(CHUNK_SIZE):
                if len(content) + len(chunk) > JSON_LIMIT:
                    raise ArchiveProtocolError(
                        "Archive metadata exceeds supported limit"
                    )
                content.extend(chunk)
            import json as json_module

            return json_module.loads(content)
        except (ValueError, requests.RequestException):
            raise ArchiveProtocolError("Invalid archive metadata response") from None
        finally:
            response.close()

    def health(self) -> ArchiveHealth:
        system = self._json("GET", "/system")
        return {
            "version": system["Version"],
            "capabilities": sorted(self.capabilities),
            "archive_id": str(self.config.archive_id),
        }

    def _find(self, level, query):
        result = self._json(
            "POST",
            "/tools/find",
            json={"Level": level, "Query": query, "Expand": False},
        )
        if not isinstance(result, list):
            raise ArchiveProtocolError("Invalid archive query response")
        return result

    def find_instance(self, study_uid, series_uid, sop_uid):
        _uid(study_uid)
        _uid(series_uid)
        ids = self._find("Instance", {"SOPInstanceUID": _uid(sop_uid)})
        if not ids:
            return None
        if len(ids) != 1:
            raise ArchiveConflict("Conflicting SOP identity requires reconciliation")
        instance_id = _identifier(ids[0])
        tags = self._json("GET", f"/instances/{instance_id}/simplified-tags")
        if (
            tags.get("StudyInstanceUID") != study_uid
            or tags.get("SeriesInstanceUID") != series_uid
        ):
            raise ArchiveConflict("Conflicting SOP identity requires reconciliation")
        return instance_id

    def retrieve_instance(self, archive_id: str) -> requests.Response:
        return self._request("GET", f"/instances/{_identifier(archive_id)}/file")

    def store(
        self, path: str | Path, fileobj: BinaryIO | None = None, *, checksum=None
    ) -> ArchiveReceipt:
        import pydicom

        with Path(path).open("rb") as header_file:
            try:
                header = pydicom.dcmread(header_file, stop_before_pixels=True)
                study_uid = _uid(str(header.StudyInstanceUID))
                series_uid = _uid(str(header.SeriesInstanceUID))
                sop_uid = _uid(str(header.SOPInstanceUID))
            except (AttributeError, ValueError, pydicom.errors.InvalidDicomError):
                raise ArchiveProtocolError("Invalid DICOM instance") from None
        actual = hashlib.sha256()
        size = 0
        with Path(path).open("rb") as source:
            while chunk := source.read(CHUNK_SIZE):
                size += len(chunk)
                if size > INSTANCE_LIMIT:
                    raise ArchiveProtocolError("DICOM instance exceeds supported limit")
                actual.update(chunk)
        expected = actual.hexdigest()
        if checksum is not None and checksum != expected:
            raise ArchiveConflict("Ingestion checksum changed")
        existing = self.find_instance(study_uid, series_uid, sop_uid)
        if existing:
            if _digest(self.retrieve_instance(existing)) != expected:
                raise ArchiveConflict("SOP instance has different content")
            instance = self._json("GET", f"/instances/{existing}")
            series = self._json(
                "GET", f"/series/{_identifier(instance['ParentSeries'])}"
            )
            result = {
                "ID": existing,
                "ParentStudy": series.get("ParentStudy"),
                "Status": "AlreadyStored",
            }
        else:
            with Path(path).open("rb") as source:
                # Ignore a caller-supplied stream position and upload the exact
                # file just hashed. No full instance/study is buffered in RAM.
                response = self._request(
                    "POST",
                    "/instances",
                    data=source,
                    headers={
                        "Content-Type": "application/dicom",
                        "Content-Length": str(size),
                    },
                )
                try:
                    # The fixed REST store acknowledgement is tiny; never read
                    # an unbounded response even on an unexpected server reply.
                    raw = response.raw.read(64 * 1024 + 1, decode_content=True)
                    if len(raw) > 64 * 1024:
                        raise ArchiveProtocolError(
                            "Archive acknowledgement exceeds limit"
                        )
                    import json as json_module

                    result = json_module.loads(raw)
                except (ValueError, requests.RequestException):
                    raise ArchiveProtocolError(
                        "Invalid archive store acknowledgement"
                    ) from None
                finally:
                    response.close()
            instance_id = _identifier(result.get("ID", ""))
            # Also catches a racing different-byte upload when Orthanc responds
            # AlreadyStored. OverwriteInstances must remain disabled in config.
            if _digest(self.retrieve_instance(instance_id)) != expected:
                raise ArchiveConflict("Stored SOP instance has different content")
        return {
            "id": result["ID"],
            "archive_instance_id": result["ID"],
            "archive_study_id": result.get("ParentStudy"),
            "status": result["Status"],
            "checksum": expected,
            "verified": True,
            "study_uid": study_uid,
            "series_uid": series_uid,
            "sop_uid": sop_uid,
        }

    def metadata(self, study_uid: str) -> list[dict]:
        result = self._json("GET", f"/dicom-web/studies/{_uid(study_uid)}/metadata")
        if not isinstance(result, list):
            raise ArchiveProtocolError("Invalid DICOMweb metadata")
        return result

    def study_summary(self, study_uid: str) -> ArchiveStudySummary:
        metadata = self.metadata(study_uid)

        def value(row, tag):
            return row.get(tag, {}).get("Value", [None])[0]

        return {
            "series_count": len({value(row, "0020000E") for row in metadata}),
            "instance_count": len(metadata),
            "modalities": sorted({value(row, "00080060") for row in metadata} - {None}),
        }

    def membership(
        self, study_uid: str, series_uid: str | None = None, sop_uid: str | None = None
    ) -> bool:
        query = {"StudyInstanceUID": _uid(study_uid)}
        level = "Study"
        if series_uid is not None:
            query["SeriesInstanceUID"] = _uid(series_uid)
            level = "Series"
        if sop_uid is not None:
            if series_uid is None:
                return False
            query["SOPInstanceUID"] = _uid(sop_uid)
            level = "Instance"
        return bool(self._find(level, query))

    def request_dicomweb(
        self, path, query=None, accept=None, range_header=None
    ) -> requests.Response:
        path = path.removeprefix("/dicom-web/").lstrip("/")
        if path == "studies":
            if not isinstance(query, dict) or set(query) != {"StudyInstanceUID"}:
                raise ArchiveProtocolError("Broad study queries are forbidden")
            study_uid = _uid(query["StudyInstanceUID"])
            return self._request(
                "GET",
                "/dicom-web/studies?" + urlencode({"StudyInstanceUID": study_uid}),
                headers={"Accept": accept or "application/dicom+json"},
            )
        if not DICOMWEB_PATH.fullmatch(path):
            raise ArchiveProtocolError("Unsupported DICOMweb route")
        if len(path) > 1024 or any(
            len(part) > 64 for part in path.split("/") if re.fullmatch(UID, part)
        ):
            raise ArchiveProtocolError("Invalid DICOMweb route")
        if query:
            if isinstance(query, str):
                from urllib.parse import parse_qsl

                values = parse_qsl(query, keep_blank_values=True, strict_parsing=True)
            else:
                values = list(query.items())
            if len(values) != len({key for key, _ in values}):
                raise ArchiveProtocolError("Duplicate DICOMweb query parameter")
            if any(
                key not in {"includefield", "limit", "offset", "fuzzymatching"}
                for key, _ in values
            ):
                raise ArchiveProtocolError("Unsupported DICOMweb query parameter")
            path += "?" + urlencode(values)
        headers = {"Accept": accept or "application/dicom+json"}
        if range_header:
            if not re.fullmatch(r"bytes=(?:[0-9]+-[0-9]*|-[1-9][0-9]*)", range_header):
                raise ArchiveProtocolError("Unsupported byte range")
            headers["Range"] = range_header
        return self._request("GET", "/dicom-web/" + path, headers=headers)
