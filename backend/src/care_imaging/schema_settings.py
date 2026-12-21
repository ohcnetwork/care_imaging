"""Contract generation uses CARE production's JWT-only authentication contract.

The local host also enables development Basic/session authentication. Those are
not the shipping contract. This module does not configure a deployed runtime.
"""

from config.settings.local import *  # noqa: F403
from config.settings.local import REST_FRAMEWORK as CORE_REST_FRAMEWORK

REST_FRAMEWORK = {
    **CORE_REST_FRAMEWORK,
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "config.authentication.CustomJWTAuthentication",
    ),
}  # noqa: F405

# Include the optional endpoint in the contract and isolated test URLconf.
CARE_IMAGING_AI_POLICY = {"tenant_id": "test-only", "modalities": {}}
