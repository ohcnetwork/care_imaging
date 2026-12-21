"""Deployment-owned choices for the existing imaging assistant endpoint."""

import os
import stat

from rest_framework.exceptions import NotFound

from ..profiles import SOP_CLASSES
from ..tenancy import ConfigurationUnavailable, setting, tenant_id
from .ct_processor import CT_TASKS, CTProcessor
from .medispeak import Medispeak
from .tasks import (
    MAX_ALTERNATIVES,
    AssistantError,
    read_object,
    valid_name,
)


def _read_file(path):
    # Don't follow a symlink or block opening a pipe while serving an API request.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError
        raw = stream.read(65537)
        if len(raw) > 65536:
            raise ValueError
        return read_object(raw)


def _validate(rows, modality):
    if not isinstance(rows, list) or len(rows) > 1 + MAX_ALTERNATIVES:
        raise ValueError
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError
        pair = row.get("provider"), row.get("model")
        if not all(map(valid_name, pair)) or pair in seen:
            raise ValueError
        seen.add(pair)
        if set(row) == {"provider", "model", "ct_task"}:
            if modality != "CT" or row["ct_task"] not in CT_TASKS:
                raise ValueError
        elif set(row) == {"provider", "model", "tasks"}:
            tasks = row["tasks"]
            if (
                not isinstance(tasks, list)
                or len(set(tasks)) != len(tasks)
                or not set(tasks) <= {"draft", "findings", "review"}
                or not set(tasks).intersection({"draft", "findings"})
            ):
                raise ValueError
        else:
            raise ValueError


def workflows():
    """Only an explicit, tenant-bound deployment policy can enable workflows."""
    policy = setting("CARE_IMAGING_AI_POLICY", None)
    path = setting("CARE_IMAGING_AI_POLICY_FILE", None)
    if policy is None and path is None:
        return {}
    try:
        if path is not None:
            if policy is not None or not isinstance(path, (str, os.PathLike)):
                raise ValueError
            policy = _read_file(path)
        elif isinstance(policy, str):
            body = policy.encode()
            if len(body) > 65536:
                raise ValueError
            policy = read_object(body)
        if (
            not isinstance(policy, dict)
            or set(policy) != {"tenant_id", "modalities"}
            or policy["tenant_id"] != tenant_id()
            or not isinstance(policy["modalities"], dict)
        ):
            raise ValueError
        for code, rows in policy["modalities"].items():
            if code not in SOP_CLASSES:
                raise ValueError
            _validate(rows, code)
        return policy["modalities"]
    except (OSError, ValueError, TypeError, RecursionError):
        raise ConfigurationUnavailable() from None


def policy_for(modality):
    return workflows().get(modality, [])


def confirmed_rule(rows, data):
    """Narrow to one explicitly approved operation before contacting any service."""
    for row in rows:
        if (row["provider"], row["model"]) != (data["provider"], data["model"]):
            continue
        if row.get("ct_task") != data.get("ct_task"):
            break
        if data["task"] not in row.get("tasks", ("findings",)):
            break
        return row
    raise AssistantError(409)


def remote_option(rule, model):
    """Present approved tasks that the current model can execute."""
    tasks = rule["tasks"]
    vision = model["max_images"] > 0
    findings = "findings" in tasks and vision
    if not findings and "draft" not in tasks:
        return None
    return {
        "provider": model["provider"],
        "model": model["model"],
        "max_images": model["max_images"],
        "findings": findings,
        "can_draft": "draft" in tasks,
        "can_review": "review" in tasks and vision,
    }


def available_options(rows, processors, study, receipts, total):
    """Intersect the ordered policy with real assignments. Never invent a model."""
    if not rows:
        return []
    local = {(p.assignment["provider"], p.assignment["model"]): p for p in processors}
    options = {}
    if any("ct_task" in row for row in rows) and CTProcessor.supported(
        study, receipts, total
    ):
        for row in rows:
            pair = row["provider"], row["model"]
            processor = local.get(pair)
            if "ct_task" in row and processor and processor.ct_task == row["ct_task"]:
                options[pair] = processor.option(total)

    # An unavailable gateway must not take an independent local workflow offline.
    # A registered local name stays reserved even when the gateway reuses it.
    allowed = {(r["provider"], r["model"]): r for r in rows if "tasks" in r}
    if allowed:
        try:
            catalog = Medispeak().capabilities()
        except (NotFound, AssistantError):
            if not options:
                raise
        else:
            for model in (catalog, *catalog.get("alternatives", [])):
                pair = model["provider"], model["model"]
                if pair in allowed and pair not in local:
                    if option := remote_option(allowed[pair], model):
                        options[pair] = option

    order = ((row["provider"], row["model"]) for row in rows)
    return [options[pair] for pair in order if pair in options]
