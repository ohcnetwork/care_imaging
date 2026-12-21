"""Fixed deployment identity: no request input participates in archive routing."""

import os
from dataclasses import dataclass
from urllib.parse import urlsplit

from django.conf import settings
from rest_framework.exceptions import APIException


class ConfigurationUnavailable(APIException):
    status_code = 503
    default_detail = "Imaging deployment configuration is unavailable"
    default_code = "imaging_configuration_unavailable"


def setting(name, default=""):
    return getattr(settings, name, os.environ.get(name, default))


def assistant_configured():
    """A gateway token or installed processor alone never enables imaging AI."""
    return any(
        setting(key, None) is not None
        for key in (
            "CARE_IMAGING_AI_POLICY",
            "CARE_IMAGING_AI_POLICY_FILE",
        )
    )


def legacy_orders_enabled():
    value = setting("CARE_IMAGING_LEGACY_WORKFLOW_ENABLED", False)
    return str(value).lower() in {"true", "1"}


def tenant_id():
    value = str(setting("CARE_IMAGING_TENANT_ID"))
    if not value or len(value) > 80:
        raise ConfigurationUnavailable()
    return value


@dataclass(frozen=True)
class ArchiveConfig:
    tenant_id: str
    archive_id: str
    base_url: str
    username: str
    password: str


def archive_config():
    tenant = tenant_id()
    archive = str(setting("CARE_IMAGING_ARCHIVE_ID"))
    url = str(setting("CARE_IMAGING_ARCHIVE_URL")).rstrip("/")
    username = str(setting("CARE_IMAGING_ARCHIVE_USERNAME"))
    password = str(setting("CARE_IMAGING_ARCHIVE_PASSWORD"))
    allowlist = setting("CARE_IMAGING_ARCHIVE_ALLOWLIST", "")
    if isinstance(allowlist, str):
        allowlist = [item.rstrip("/") for item in allowlist.split(",") if item]
    parsed = urlsplit(url)
    if (
        not archive
        or not url
        or not username
        or not password
        or url not in allowlist
        or parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    ):
        raise ConfigurationUnavailable()
    return ArchiveConfig(tenant, archive, url, username, password)


def scoped(model):
    return model.objects.filter(tenant_id=tenant_id())
