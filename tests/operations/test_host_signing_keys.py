import importlib.util
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "signing_keys", ROOT / "scripts/host_signing_keys.py"
)
keys = importlib.util.module_from_spec(spec)
spec.loader.exec_module(keys)


class SigningKeyTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def test_distinct_persistent_private_tenant_keys(self):
        a = keys.provision("synthetic-a", self.root)
        b = keys.provision("synthetic-b", self.root)
        value = keys.read_key("synthetic-a", self.root)
        self.assertNotEqual(value, keys.read_key("synthetic-b", self.root))
        self.assertEqual(len(value), 86)
        self.assertEqual(keys.provision("synthetic-a", self.root), a)
        self.assertEqual(keys.read_key("synthetic-a", self.root), value)
        self.assertEqual(stat.S_IMODE(a.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(b.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(a.parent.stat().st_mode), 0o700)

    def test_concurrent_provision_never_overwrites_existing_key(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(
                pool.map(lambda _: keys.provision("synthetic-a", self.root), range(16))
            )
        self.assertEqual(len(keys.read_key("synthetic-a", self.root)), 86)

    def test_unknown_tenant_rejected(self):
        with self.assertRaises(RuntimeError):
            keys.provision("../synthetic-a", self.root)

    def test_key_symlink_rejected(self):
        path = keys.provision("synthetic-a", self.root)
        path.unlink()
        path.symlink_to(self.root / "elsewhere")
        with self.assertRaises((RuntimeError, OSError)):
            keys.provision("synthetic-a", self.root)

    def test_parent_symlink_rejected(self):
        target = self.root / "outside"
        target.mkdir()
        (self.root / "artifacts").symlink_to(target, target_is_directory=True)
        with self.assertRaises(RuntimeError):
            keys.provision("synthetic-a", self.root)

    def test_insecure_file_permissions_rejected(self):
        path = keys.provision("synthetic-a", self.root)
        path.chmod(0o644)
        with self.assertRaises(RuntimeError):
            keys.read_key("synthetic-a", self.root)

    def test_insecure_directory_permissions_rejected(self):
        path = keys.provision("synthetic-a", self.root)
        path.parent.chmod(0o755)
        with self.assertRaises(RuntimeError):
            keys.read_key("synthetic-a", self.root)

    def test_inherited_key_must_match_configured_tenant(self):
        keys.provision("synthetic-a", self.root)
        keys.provision("synthetic-b", self.root)
        with patch.dict(
            os.environ, {"DJANGO_SECRET_KEY": keys.read_key("synthetic-a", self.root)}
        ):
            keys.validate_environment("synthetic-a", self.root)
            with self.assertRaises(RuntimeError):
                keys.validate_environment("synthetic-b", self.root)
