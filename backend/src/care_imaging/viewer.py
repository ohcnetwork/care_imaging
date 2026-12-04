"""Every DICOMweb operation validates a study-scoped, revocable viewer grant."""

import hashlib
import json
import re
import secrets
import requests
from urllib.parse import unquote, urlsplit

from django.core.cache import cache
from django.http import HttpResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import (
    APIException,
    NotAcceptable,
    PermissionDenied,
    ValidationError,
)
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.negotiation import BaseContentNegotiation
from drf_spectacular.utils import extend_schema
from drf_spectacular.types import OpenApiTypes

from .archive import ArchiveError, Orthanc
from .domain import audit
from .models import ViewerSession
from .tenancy import archive_config, scoped, setting, tenant_id
from .views import study_allowed

UID = r"[0-9]+(?:\.[0-9]+)*"
PATH = re.compile(
    rf"^studies/(?P<study>{UID})(?:/(?P<study_metadata>metadata)|/series(?:/(?P<series>{UID})(?:/(?P<series_metadata>metadata)|/instances(?:/(?P<sop>{UID})(?:/(?P<sop_metadata>metadata)|/frames/(?P<frames>[1-9][0-9]*(?:,[1-9][0-9]*)*)|/(?P<rendered>rendered|thumbnail)|/bulk/(?P<bulk>[0-9A-Fa-f]{{8}}(?:/[0-9]+/[0-9A-Fa-f]{{8}})*))?)?)?)?)?$"
)
MAX_METADATA = 32 * 1024 * 1024


def validated_session(request, session_id):
    session = get_object_or_404(
        scoped(ViewerSession).select_related(
            "user", "study__patient", "study__facility"
        ),
        external_id=session_id,
    )
    token = request.COOKIES.get("care_imaging_viewer_" + session.external_id.hex, "")
    digest = hashlib.sha256(token.encode()).hexdigest()
    if (
        not token
        or not secrets.compare_digest(session.token_hash, digest)
        or session.revoked_at
        or session.expires_at <= timezone.now()
        or not session.user.is_active
        or not session.auth_fingerprint
        or not secrets.compare_digest(
            session.auth_fingerprint,
            hashlib.sha256(session.user.password.encode()).hexdigest(),
        )
    ):
        raise PermissionDenied("Viewer session is invalid or expired")
    config = archive_config()
    if (
        session.archive_id != config.archive_id
        or session.study.archive_id != config.archive_id
    ):
        raise PermissionDenied("Viewer archive binding is invalid")
    if request.user.is_authenticated and request.user.pk != session.user_id:
        raise PermissionDenied("Viewer session belongs to another user")
    if session.study.availability != "available" or not study_allowed(
        session.user, session.study
    ):
        raise PermissionDenied("Study access is no longer available")
    for header in (
        "X-Care-Imaging-Tenant",
        "X-Archive-URL",
        "X-Imaging-Upstream",
        "X-Accel-Redirect",
    ):
        if request.headers.get(header):
            raise PermissionDenied("Client routing selectors are forbidden")
    return session


def safe_query(request, session, *, root=False):
    params = request.query_params
    if any(len(params.getlist(key)) != 1 for key in params):
        raise PermissionDenied("Duplicate DICOMweb parameters are forbidden")
    allowed = (
        {
            "limit",
            "offset",
            "fuzzymatching",
            "includefield",
            "StudyInstanceUID",
            "PatientID",
            "00100020",
        }
        if root
        else {"limit", "offset", "includefield"}
    )
    if set(params) - allowed:
        raise PermissionDenied("DICOMweb query is not permitted")
    for field in ("limit", "offset"):
        if field in params:
            try:
                value = int(params[field])
            except ValueError as error:
                raise ValidationError("Invalid DICOMweb pagination") from error
            if (
                value < 0
                or (field == "limit" and value > 200)
                or (root and field == "offset" and value != 0)
            ):
                raise PermissionDenied(
                    "DICOMweb pagination is outside the allowed scope"
                )
    if "fuzzymatching" in params and params["fuzzymatching"] != "false":
        raise PermissionDenied("Fuzzy matching is not permitted")
    if "includefield" in params and not re.fullmatch(
        r"[A-Fa-f0-9,]{1,256}", params["includefield"]
    ):
        raise PermissionDenied("DICOMweb fields are not permitted")
    if root:
        identifiers = [
            key
            for key in ("StudyInstanceUID", "PatientID", "00100020")
            if key in params
        ]
        if len(identifiers) != 1:
            raise PermissionDenied("An exact session-bound study query is required")
        key = identifiers[0]
        expected = (
            session.study.study_uid
            if key == "StudyInstanceUID"
            else session.study.provenance.get("source_patient_id", "")
        )
        if not expected or params[key] != expected:
            raise PermissionDenied("DICOMweb query does not match this viewer session")
        return {"StudyInstanceUID": session.study.study_uid}
    return dict(params.items())


def checked_path(path, session):
    if (
        not path
        or len(path) > 1024
        or unquote(path) != path
        or any(c in path for c in ("\\", "?", "#", "%", "..", "//"))
    ):
        raise PermissionDenied("Invalid DICOMweb path")
    match = PATH.fullmatch(path)
    if not match or match["study"] != session.study.study_uid:
        raise PermissionDenied("DICOMweb path is outside this study")
    if any(
        len(value) > 64
        or any(len(part) > 1 and part.startswith("0") for part in value.split("."))
        for value in (match["study"], match["series"], match["sop"])
        if value
    ):
        raise PermissionDenied("Invalid DICOM identifier")
    if match["frames"] and len(match["frames"].split(",")) > 32:
        raise ValidationError("Too many frames in one request")
    return match


def archive_membership(adapter, study_uid, series_uid=None, sop_uid=None):
    try:
        return adapter.membership(study_uid, series_uid, sop_uid)
    except ArchiveError as error:
        failure = APIException("Authorized imaging hierarchy lookup is unavailable")
        failure.status_code = getattr(error, "status_code", 503)
        raise failure from error


def rewrite_uri(uri, session, adapter, *, bulk=False):
    if not isinstance(uri, str) or len(uri) > 2048:
        raise PermissionDenied("Unsupported archive reference")
    parsed = urlsplit(uri)
    upstream = urlsplit(adapter.config.base_url)
    if (
        parsed.query
        or parsed.fragment
        or parsed.username
        or parsed.password
        or (
            parsed.netloc
            and (parsed.scheme, parsed.netloc) != (upstream.scheme, upstream.netloc)
        )
    ):
        raise PermissionDenied("External archive reference rejected")
    if parsed.scheme and not parsed.netloc:
        raise PermissionDenied("Unsupported archive reference scheme")
    route = parsed.path
    if not route.startswith("/dicom-web/"):
        raise PermissionDenied("Unsupported archive reference route")
    route = route[len("/dicom-web/") :]
    match = checked_path(route, session)
    if bulk and (not match["sop"] or not match["bulk"]):
        raise PermissionDenied("Bulk data reference is not instance-bound")
    if not archive_membership(
        adapter, session.study.study_uid, match["series"], match["sop"]
    ):
        raise PermissionDenied("Archive reference is outside the authorized hierarchy")
    return f"/api/care_imaging/viewer/{session.external_id}/dicomweb/{route}"


def rewrite_metadata(value, session, adapter, tag=None):
    """Rewrite known links; omit unsupported UR values before they reach browsers."""
    if isinstance(value, list):
        return [rewrite_metadata(item, session, adapter, tag) for item in value]
    if not isinstance(value, dict):
        return value
    if value.get("vr") == "UR":
        return {"vr": "UR"}
    result = {}
    for key, item in value.items():
        if key == "BulkDataURI":
            result[key] = rewrite_uri(item, session, adapter, bulk=True)
        elif key in {"00081190", "RetrieveURL", "WadoURL", "RetrieveURI"}:
            # Ordinary viewing grants do not grant original study exports.
            continue
        else:
            result[key] = rewrite_metadata(item, session, adapter, key)
    return result


def allowed_media(accept, offered):
    if len(accept) > 512 or "\r" in accept or "\n" in accept:
        raise ValidationError("Invalid content negotiation")
    for entry in accept.split(","):
        parts = [part.strip() for part in entry.split(";")]
        media = parts[0].lower()
        quality = 1.0
        for param in parts[1:]:
            if param.lower().startswith("q="):
                try:
                    quality = float(param[2:])
                except ValueError as error:
                    raise ValidationError("Invalid Accept quality") from error
        if not 0 < quality <= 1:
            continue
        if media in offered or media in {"*/*", "application/*"}:
            return True
    return False


class ViewerConfigView(APIView):
    permission_classes = [AllowAny]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    @extend_schema(exclude=True)
    def get(self, request, session_id):
        session = validated_session(request, session_id)
        root = f"/api/care_imaging/viewer/{session.external_id}/dicomweb"
        config = {
            "routerBasename": f"/imaging-viewer/{session.external_id}",
            "showStudyList": False,
            "extensions": [],
            "modes": [],
            "customizationService": {},
            "maxNumberOfWebWorkers": 2,
            "showLoadingIndicator": True,
            "showWarningMessageForCrossOrigin": True,
            "defaultDataSourceName": "careImaging",
            "careImaging": {
                "sessionId": str(session.external_id),
                "studyInstanceUID": session.study.study_uid,
                "studyId": str(session.study.external_id),
                "status": session.study.availability,
                "expiresAt": session.expires_at.isoformat(),
            },
            "dataSources": [
                {
                    "namespace": setting(
                        "CARE_IMAGING_OHIF_SOURCE_NAMESPACE",
                        "@ohif/extension-default.dataSourcesModule.dicomweb",
                    ),
                    "sourceName": "careImaging",
                    "configuration": {
                        "friendlyName": "CARE authorized study",
                        "name": "care",
                        "qidoRoot": root,
                        "wadoRoot": root,
                        "wadoUriRoot": root + "/unsupported-wado",
                        "qidoSupportsIncludeField": True,
                        "supportsReject": False,
                        "supportsStow": False,
                        "imageRendering": "wadors",
                        "thumbnailRendering": "wadors",
                        "enableStudyLazyLoad": True,
                        "supportsFuzzyMatching": False,
                        "supportsWildcard": False,
                        "bulkDataURI": {"enabled": False},
                        "singlepart": "bulkdata,video",
                    },
                }
            ],
        }
        response = HttpResponse(
            "window.config = " + json.dumps(config) + ";\n",
            content_type="application/javascript",
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class DICOMwebNegotiation(BaseContentNegotiation):
    """DICOMweb negotiates inside its view; DRF still renders typed JSON errors."""

    def select_renderer(self, request, renderers, format_suffix=None):
        return renderers[0], "application/json"


class DICOMwebView(APIView):
    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    content_negotiation_class = DICOMwebNegotiation
    permission_classes = [AllowAny]
    http_method_names = ["get", "head"]

    def head(self, request, session_id, path=""):
        return self.get(request, session_id, path, head_only=True)

    @extend_schema(
        tags=["CARE Imaging Viewer"],
        auth=[],
        extensions={"x-session-cookie-required": True},
        description="Requires a server-issued HttpOnly study-session cookie. Every request validates user, tenant, archive, study and instance membership.",
        responses={
            (200, "application/dicom+json"): OpenApiTypes.OBJECT,
            (200, "multipart/related"): OpenApiTypes.BINARY,
            (206, "multipart/related"): OpenApiTypes.BINARY,
        },
    )
    def get(self, request, session_id, path="", head_only=False):
        session = validated_session(request, session_id)
        adapter = Orthanc(archive_config())
        is_root = path == "studies"
        query = safe_query(request, session, root=is_root)
        if is_root:
            path = "studies/" + session.study.study_uid
        match = checked_path(path, session)
        if not is_root and re.fullmatch(
            r"studies/[0-9.]+(?:/series/[0-9.]+(?:/instances/[0-9.]+)?)?", path
        ):
            audit(
                session.user,
                "viewer.export_denied",
                session.study,
                detail={"session_id": str(session.external_id)},
                outcome="denied",
            )
            raise PermissionDenied(
                "This viewing session does not authorize original DICOM export"
            )
        if not adapter.membership(
            session.study.study_uid, match["series"], match["sop"]
        ):
            raise PermissionDenied("Resource does not belong to this study")
        # Recheck after the network membership lookup: an acquisition/policy
        # change may have revoked this grant while the archive was responding.
        session = validated_session(request, session_id)
        range_header = request.headers.get("Range")
        if range_header and not re.fullmatch(
            r"bytes=(?:[0-9]+-[0-9]*|-[1-9][0-9]*)", range_header
        ):
            raise ValidationError("Unsupported byte range")
        json_response = (
            is_root
            or path.endswith("/metadata")
            or path.endswith("/series")
            or path.endswith("/instances")
        )
        binary = not json_response
        if binary and query:
            raise PermissionDenied(
                "Query parameters are not supported for binary retrieval"
            )
        if json_response:
            if not allowed_media(
                request.headers.get("Accept", "*/*"),
                {"application/dicom+json", "application/json"},
            ):
                raise NotAcceptable(
                    "This DICOMweb profile supports DICOM JSON metadata"
                )
            requested_json_type = (
                "application/dicom+json"
                if allowed_media(
                    request.headers.get("Accept", "*/*"), {"application/dicom+json"}
                )
                else "application/json"
            )
            accept = "application/dicom+json"
        else:
            accept = request.headers.get(
                "Accept",
                'multipart/related; type="application/octet-stream"; transfer-syntax=*',
            )
            if not allowed_media(
                accept,
                {
                    "multipart/related",
                    "application/dicom",
                    "application/octet-stream",
                    "image/jpeg",
                    "image/png",
                    "image/*",
                },
            ):
                raise NotAcceptable("Requested DICOMweb representation is unsupported")
        prefix = setting("CARE_IMAGING_ACCEL_PREFIX", "")
        if prefix and binary and not json_response:
            if not re.fullmatch(r"/[A-Za-z0-9_/]+/", prefix):
                raise APIException("Invalid internal streaming configuration")
            response = HttpResponse(status=200)
            response["X-Accel-Redirect"] = prefix + path
            response["X-Accel-Buffering"] = "no"
        else:
            # Root QIDO is implemented through standard upstream /studies?UID=,
            # while all external callers remain bound to the single session UID.
            upstream_path = "studies" if is_root else path
            try:
                upstream = adapter.request_dicomweb(
                    upstream_path, query=query, accept=accept, range_header=range_header
                )
            except ArchiveError as error:
                failure = Response(
                    {
                        "detail": "Authorized image retrieval could not be completed",
                        "code": getattr(error, "code", "archive_error"),
                    },
                    status=getattr(error, "status_code", 503),
                )
                for key, value in getattr(error, "headers", {}).items():
                    if key == "Content-Range":
                        failure[key] = value
                failure["Cache-Control"] = "private, no-store"
                failure["X-Content-Type-Options"] = "nosniff"
                return failure
            if json_response:
                data = bytearray()
                try:
                    for chunk in upstream.iter_content(64 * 1024):
                        if len(data) + len(chunk) > MAX_METADATA:
                            raise ValidationError("Study metadata is too large")
                        data.extend(chunk)
                    value = json.loads(data)
                except (ValueError, requests.RequestException) as error:
                    failure = APIException(
                        "Authorized archive metadata could not be decoded"
                    )
                    failure.status_code = 502
                    raise failure from error
                finally:
                    upstream.close()
                value = rewrite_metadata(value, session, adapter)
                body = b"" if head_only else json.dumps(value).encode()
                response = HttpResponse(
                    body,
                    status=upstream.status_code,
                    content_type=requested_json_type,
                )
            else:
                if head_only:
                    upstream.close()

                def chunks():
                    try:
                        if not head_only:
                            yield from upstream.iter_content(64 * 1024)
                    finally:
                        upstream.close()

                response = StreamingHttpResponse(
                    chunks(),
                    status=upstream.status_code,
                    content_type=upstream.headers.get(
                        "Content-Type", "application/octet-stream"
                    ),
                )
                for header in ("Content-Range", "Accept-Ranges", "Content-Length"):
                    if header in upstream.headers:
                        response[header] = upstream.headers[header]
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        # Bounded per-session aggregation retains user/study/correlation traceability.
        bucket = int(timezone.now().timestamp()) // 60
        key = f"care-imaging:{tenant_id()}:{session.archive_id}:{session.external_id}:access:{bucket}"
        if cache.add(key, True, timeout=90):
            audit(
                session.user,
                "viewer.study_accessed",
                session.study,
                detail={
                    "session_id": str(session.external_id),
                    "window_utc_minute": bucket,
                },
            )
        return response
