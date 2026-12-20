"""Trusted deployment catalogue mapping; clinical titles are never protocols."""

import json
import os
from pathlib import Path
import stat
import uuid

from rest_framework.exceptions import ValidationError

from .profiles import SOP_CLASSES
from .tenancy import ConfigurationUnavailable, setting, tenant_id


def protocol_map():
    value = setting("CARE_IMAGING_PROTOCOLS", None)
    path = setting("CARE_IMAGING_PROTOCOLS_FILE", "")
    if value is None and path:
        try:
            source = Path(path)
            descriptor = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(descriptor) as stream:
                info = os.fstat(stream.fileno())
                if (
                    not stat.S_ISREG(info.st_mode)
                    or stat.S_IMODE(info.st_mode) != 0o600
                    or info.st_size > 65536
                ):
                    raise ValueError("Invalid protocol file")
                value = json.load(stream)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, TypeError) as error:
            raise ConfigurationUnavailable() from error
    if value is None:
        return {}
    try:
        if isinstance(value, str):
            value = json.loads(value)
        if (
            not isinstance(value, dict)
            or set(value) != {"tenant_id", "protocols"}
            or value["tenant_id"] != tenant_id()
        ):
            raise ValueError("Invalid protocol binding")
        rows = value["protocols"]
        if not isinstance(rows, dict) or len(rows) > 1000:
            raise ValueError("Invalid protocol catalogue")
        result = {}
        for identifier, protocol in rows.items():
            if (
                str(uuid.UUID(identifier)) != identifier
                or not isinstance(protocol, dict)
                or set(protocol) != {"modality"}
                or protocol["modality"] not in SOP_CLASSES
            ):
                raise ValueError("Unsupported protocol")
            result[identifier] = protocol["modality"]
        return result
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        raise ConfigurationUnavailable() from error


def configured_modality(service_request):
    if not service_request.activity_definition_id:
        return ""
    return protocol_map().get(str(service_request.activity_definition.external_id), "")


def require_protocol(service_request):
    modality = configured_modality(service_request)
    if not modality:
        raise ValidationError(
            "This clinical activity has no validated imaging protocol configured"
        )
    return modality


def synchronize_order_configuration(order):
    """Refresh operational caches; authoritative priority remains the core order."""
    modality = configured_modality(order.service_request)
    priority = order.service_request.priority or "routine"
    changes = []
    for field, value in (("modality", modality), ("priority", priority)):
        if getattr(order, field) != value:
            setattr(order, field, value)
            changes.append(field)
    if changes:
        order.save(update_fields=[*changes, "modified_date"])
    order.steps.exclude(modality=modality).update(modality=modality)
    return modality
