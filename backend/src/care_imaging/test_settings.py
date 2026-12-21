"""Isolated plugin test databases; never points at a clinical deployment database."""

import os
from copy import deepcopy
from config.settings.test import *  # noqa: F403
from config.settings.test import DATABASES as CORE_DATABASES

DATABASES = deepcopy(CORE_DATABASES)
DATABASES["default"]["TEST"] = {
    "NAME": os.environ.get("CARE_IMAGING_TEST_DB", "test_care_imaging_plugin")
}  # noqa: F405

# Include the optional endpoint in the contract and isolated test URLconf.
CARE_IMAGING_AI_POLICY = {"tenant_id": "test-only", "modalities": {}}
