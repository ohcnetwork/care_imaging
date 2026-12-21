import json
from pathlib import Path
from tempfile import TemporaryDirectory

from django.test import SimpleTestCase, override_settings

from care_imaging.ai.policy import policy_for
from care_imaging.tenancy import ConfigurationUnavailable


TENANT = "deployment-tenant"
NOTES = {"provider": "Example", "model": "Formatter", "tasks": ["draft"]}
LOCAL = {"provider": "Example", "model": "Detector", "ct_task": "detection"}
POLICY = {"tenant_id": TENANT, "modalities": {"CT": [LOCAL, NOTES]}}


@override_settings(
    CARE_IMAGING_TENANT_ID=TENANT,
    CARE_IMAGING_AI_POLICY=None,
    CARE_IMAGING_AI_POLICY_FILE=None,
)
class AIPolicyTests(SimpleTestCase):
    def test_disabled_by_default_and_ordered_inline_config(self):
        self.assertEqual(policy_for("CT"), [])
        for policy in (POLICY, json.dumps(POLICY)):
            with self.settings(CARE_IMAGING_AI_POLICY=policy):
                self.assertEqual(policy_for("CT"), [LOCAL, NOTES])
                self.assertEqual(policy_for("DX"), [])

    def test_reloads_private_file_and_rejects_ambiguous_sources(self):
        with TemporaryDirectory() as d:
            target = Path(d) / "policy.json"
            with self.settings(CARE_IMAGING_AI_POLICY_FILE=target):
                with self.assertRaises(ConfigurationUnavailable):
                    policy_for("CT")
                target.write_text(json.dumps(POLICY))
                target.chmod(0o644)
                with self.assertRaises(ConfigurationUnavailable):
                    policy_for("CT")
                target.chmod(0o600)
                self.assertEqual(policy_for("CT"), [LOCAL, NOTES])
                with self.settings(CARE_IMAGING_AI_POLICY=POLICY):
                    with self.assertRaises(ConfigurationUnavailable):
                        policy_for("CT")
                link = Path(d) / "link"
                link.symlink_to(target)
                with self.settings(CARE_IMAGING_AI_POLICY_FILE=link):
                    with self.assertRaises(ConfigurationUnavailable):
                        policy_for("CT")
                target.write_text(json.dumps({**POLICY, "modalities": {}}))
                self.assertEqual(policy_for("CT"), [])
                target.write_bytes(b" " * 65537)
                with self.assertRaises(ConfigurationUnavailable):
                    policy_for("CT")

    def test_rejects_invalid_or_ambiguous_rules_for_any_modality(self):
        for invalid in (
            '{"tenant_id":"deployment-tenant","modalities":{},"modalities":{}}',
            "",
            "[]",
            "null",
            {**POLICY, "url": "https://example.invalid/"},
            {**POLICY, "modalities": {"CT": [LOCAL, LOCAL]}},
            {**POLICY, "modalities": {"MR": [LOCAL]}},
            {**POLICY, "modalities": {"SM": [NOTES]}},
            {**POLICY, "modalities": {"CT": [{**LOCAL, "ct_task": "other"}]}},
            {**POLICY, "modalities": {"MR": [{**NOTES, "provider": " "}]}},
            {**POLICY, "modalities": {"CT": [{**LOCAL, "tasks": ["draft"]}]}},
            {
                **POLICY,
                "modalities": {"CT": [{**NOTES, "model": str(i)} for i in range(14)]},
            },
        ):
            with (
                self.subTest(policy=invalid),
                self.settings(CARE_IMAGING_AI_POLICY=invalid),
            ):
                with self.assertRaises(ConfigurationUnavailable):
                    policy_for("CT")

    def test_rejects_unknown_or_unusable_task_sets(self):
        for tasks in (
            [],
            ["draft", "draft"],
            ["sign"],
            ["review"],
            ["findings", {}],
            "draft",
        ):
            with self.settings(
                CARE_IMAGING_AI_POLICY={
                    "tenant_id": TENANT,
                    "modalities": {"MR": [{**NOTES, "tasks": tasks}]},
                }
            ):
                with self.assertRaises(ConfigurationUnavailable):
                    policy_for("MR")
