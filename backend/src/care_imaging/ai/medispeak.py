"""Server-to-server client for the account's generic inference API."""

from urllib.parse import urlsplit

import requests
from rest_framework.exceptions import NotFound

from ..tenancy import ConfigurationUnavailable, setting
from .tasks import (
    MAX_ALTERNATIVES,
    MAX_IMAGES,
    AssistantError,
    inference_request,
    read_object,
    valid_name,
    validated_output,
)

REPLY_LIMIT = 112 * 1024


def _valid_model_capabilities(option):
    return (
        isinstance(option, dict)
        and set(option) == {"provider", "model", "max_images"}
        and valid_name(option["provider"])
        and valid_name(option["model"])
        and type(option["max_images"]) is int
        and 0 <= option["max_images"] <= MAX_IMAGES
    )


def _read(response):
    if response.status_code != 200:
        # Upstream auth applies to the service account, never to the CARE session.
        status = response.status_code
        if status in {401, 403, 404}:
            raise AssistantError(503)
        if status in {400, 402, 409, 413, 415, 422, 429, 503, 504}:
            raise AssistantError(status)
        raise AssistantError()
    if (
        response.headers.get("Content-Type", "").split(";")[0].strip().lower()
        != "application/json"
    ):
        raise AssistantError()
    body = bytearray()
    for chunk in response.iter_content(8192):
        if len(body) + len(chunk) > REPLY_LIMIT:
            raise AssistantError()
        body.extend(chunk)
    result = read_object(body)
    if not isinstance(result, dict):
        raise AssistantError()
    return result


def _origin(url):
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        raise ConfigurationUnavailable() from None
    if (
        not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or port == 0
        or any(c in url for c in "?#\\")
        or any(c.isspace() for c in url)
        or not url.isprintable()
        or not (
            parsed.scheme == "https"
            or (
                parsed.scheme == "http"
                and parsed.hostname
                in {"127.0.0.1", "localhost", "::1", "host.lima.internal"}
            )
        )
    ):
        raise ConfigurationUnavailable()
    return url.rstrip("/")


class Medispeak:
    def __init__(self):
        url = setting("CARE_IMAGING_MEDISPEAK_URL")
        token = setting("CARE_IMAGING_MEDISPEAK_TOKEN")
        if not url or not token:
            raise NotFound()
        if (
            not isinstance(url, str)
            or not isinstance(token, str)
            or not token.isascii()
            or not token.isprintable()
            or " " in token
        ):
            raise ConfigurationUnavailable()
        self.origin = _origin(url)
        self._token = token

    def _request(self, payload=None):
        endpoint = "/capabilities" if payload is None else ""
        read_timeout = 5
        if payload is not None:
            read_timeout = 110 if "images" in payload else 90
        with requests.Session() as client:
            client.trust_env = False
            try:
                with client.request(
                    "GET" if payload is None else "POST",
                    f"{self.origin}/api/v2/inference{endpoint}",
                    headers={
                        "Authorization": f"Bearer {self._token}",
                        "Accept": "application/json",
                        "Accept-Encoding": "identity",
                    },
                    json=payload,
                    stream=True,
                    allow_redirects=False,
                    timeout=(3, read_timeout),
                ) as response:
                    return _read(response)
            except requests.Timeout:
                raise AssistantError(504) from None
            except (requests.RequestException, ValueError, RecursionError):
                raise AssistantError() from None

    def capabilities(self):
        data = self._request()
        alternatives = data.get("alternatives", [])
        if not isinstance(alternatives, list) or len(alternatives) > MAX_ALTERNATIVES:
            raise AssistantError()
        default = {k: v for k, v in data.items() if k != "alternatives"}
        seen = set()
        for option in (default, *alternatives):
            if not _valid_model_capabilities(option):
                raise AssistantError()
            pair = (option["provider"], option["model"])
            if pair in seen:
                raise AssistantError()
            seen.add(pair)
        return data

    def capabilities_for(self, provider, model):
        """Resolve the confirmed pair afresh, without falling back to the default."""
        current = self.capabilities()
        for option in (current, *current.get("alternatives", [])):
            if option["provider"] == provider and option["model"] == model:
                return option
        raise AssistantError(409)

    def submit(self, assignment, **task):
        data = self._request({**assignment, **inference_request(**task)})
        if any(data.get(k) != v for k, v in assignment.items()):
            raise AssistantError(409)
        if set(data) != {"provider", "model", "output"}:
            raise AssistantError()
        return {**assignment, **validated_output(data["output"], **task)}
