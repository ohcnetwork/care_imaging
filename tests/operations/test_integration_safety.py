import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "integration_cli", ROOT / "scripts/integration.py"
)
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


class IntegrationSafetyTests(unittest.TestCase):
    def test_archive_credentials_are_not_inherited_by_build_processes(self):
        with patch.dict(
            os.environ,
            {
                "CARE_IMAGING_ARCHIVE_PASSWORD": "private-test-value",
                "CARE_IMAGING_ARCHIVE_USERNAME": "private-user",
            },
            clear=True,
        ):
            env = cli.base_environment()
            self.assertNotIn("CARE_IMAGING_ARCHIVE_PASSWORD", env)
            self.assertNotIn("CARE_IMAGING_ARCHIVE_USERNAME", env)

    def test_inherited_signing_key_is_rejected_before_actions(self):
        with patch.dict(
            os.environ, {"DJANGO_SECRET_KEY": "untrusted-local-fixture"}, clear=True
        ):
            with self.assertRaisesRegex(RuntimeError, "Inherited signing key"):
                cli.guard_environment()

    def test_remote_database_is_rejected_before_actions(self):
        with patch.dict(
            os.environ,
            {"DATABASE_URL": "postgres://user:private@example.invalid:5432/live"},
            clear=True,
        ):
            with self.assertRaisesRegex(RuntimeError, "unknown DATABASE_URL"):
                cli.guard_environment()

    def test_unknown_local_database_role_is_rejected(self):
        with patch.dict(
            os.environ,
            {"DATABASE_URL": "postgres://postgres:private@127.0.0.1:55432/production"},
            clear=True,
        ):
            with self.assertRaisesRegex(RuntimeError, "unknown DATABASE_URL"):
                cli.guard_environment()

    def test_known_synthetic_database_scope_is_accepted(self):
        with patch.dict(os.environ, {"DATABASE_URL": cli.DATABASES["a"]}, clear=True):
            cli.guard_environment()

    def test_nonlocal_worker_cache_is_rejected(self):
        with patch.dict(
            os.environ,
            {"CELERY_BROKER_URL": "redis://production.example.invalid:6379/0"},
            clear=True,
        ):
            with self.assertRaisesRegex(RuntimeError, "unknown CELERY_BROKER_URL"):
                cli.guard_environment()

    def test_read_only_reference_cannot_be_used_as_runtime(self):
        with patch.dict(
            os.environ,
            {"CARE_HOST_DIR": str(ROOT.parent / "host-references/care")},
            clear=True,
        ):
            with self.assertRaisesRegex(RuntimeError, "isolated integration/care"):
                cli.guard_environment()

    def test_missing_maintained_proof_never_falls_back_to_minio(self):
        with tempfile.TemporaryDirectory() as directory:
            temporary = Path(directory)
            (temporary / "artifacts/enterprise").mkdir(parents=True)
            (temporary / "artifacts/enterprise/secrets.json").write_text("{}")
            with patch.object(cli, "ROOT", temporary):
                with self.assertRaisesRegex(RuntimeError, "default setup is blocked"):
                    cli.provider()
                self.assertEqual(
                    cli.provider(historical=True)["provider"], "historical-minio-lab"
                )


if __name__ == "__main__":
    unittest.main()
