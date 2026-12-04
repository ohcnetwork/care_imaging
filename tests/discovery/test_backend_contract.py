"""Executable observations of pinned host source; NOT installed-host API tests.

Run: CARE_SOURCE=/path/to/care python -m unittest discover -s tests/discovery -v
The final-report gap executes the real selected host methods with infrastructure
doubles. It does not claim Django/DB/auth integration coverage.
"""

import ast
from contextlib import nullcontext
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import Mock


CARE_SHA = "cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0"
CARE_SOURCE = Path(os.environ.get(
    "CARE_SOURCE", str(Path(__file__).resolve().parents[3] / "host-references/care")
))


def source(path):
    return (CARE_SOURCE / path).read_text()


def host_class(path, name):
    return next(
        node for node in ast.parse(source(path)).body
        if isinstance(node, ast.ClassDef) and node.name == name
    )


def selected_method(path, class_name, method, namespace):
    """Compile an unchanged method body, without importing host infrastructure."""
    node = next(
        node for node in host_class(path, class_name).body
        if isinstance(node, ast.FunctionDef) and node.name == method
    )
    module = ast.Module(body=[node], type_ignores=[])
    exec(compile(module, str(CARE_SOURCE / path), "exec"), namespace)
    return namespace[method]


class BackendSourceContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (CARE_SOURCE / "config/urls.py").exists():
            raise RuntimeError("Set CARE_SOURCE to the pinned CARE checkout")
        dirty = subprocess.check_output(
            ["git", "-C", str(CARE_SOURCE), "status", "--porcelain"], text=True
        ).strip()
        if dirty:
            raise RuntimeError("CARE reference must be clean; do not reset existing edits")

    def test_inspected_commit_is_exact(self):
        actual = subprocess.check_output(
            ["git", "-C", str(CARE_SOURCE), "rev-parse", "HEAD"], text=True
        ).strip()
        self.assertEqual(actual, CARE_SHA)

    def test_plugin_mount_is_api_app_name(self):
        self.assertIn(
            'path(f"api/{plug}/", include(f"{plug}.urls"))', source("config/urls.py")
        )
        self.assertIn("+ PLUGIN_APPS", source("config/settings/base.py"))
        self.assertIn('os.getenv("ADDITIONAL_PLUGS")', source("plugs/manager.py"))

    def test_default_database_and_request_transactions_are_observed(self):
        settings = source("config/settings/base.py")
        self.assertIn('DATABASES = {"default": env.db("DATABASE_URL"', settings)
        self.assertIn('DATABASES["default"]["ATOMIC_REQUESTS"] = True', settings)
        # This proves no router declaration in this file, not tenant safety.
        self.assertNotIn("DATABASE_ROUTERS", settings)

    def test_plugin_permission_and_authorization_registration_exist(self):
        self.assertIn(
            "def register_permission_handler(cls, handler):",
            source("care/security/permissions/base.py"),
        )
        self.assertIn(
            "def register_override_controller(cls, controller):",
            source("care/security/authorization/base.py"),
        )

    def test_report_only_exposes_four_statuses(self):
        node = host_class(
            "care/emr/resources/diagnostic_report/spec.py", "DiagnosticReportStatusChoices"
        )
        statuses = {
            ast.literal_eval(statement.value)
            for statement in node.body if isinstance(statement, ast.Assign)
        }
        self.assertEqual(statuses, {"registered", "partial", "preliminary", "final"})

    def test_imaging_classification_and_order_intent_exist(self):
        self.assertIn('imaging = "imaging"', source("care/emr/resources/activity_definition/spec.py"))
        self.assertIn('order = "order"', source("care/emr/resources/service_request/spec.py"))
        self.assertIn('stat = "stat"', source("care/emr/resources/service_request/spec.py"))

    def test_gap_final_report_authorization_and_save_accept_changed_content(self):
        # These are actual upstream method bodies. Infrastructure/authorization
        # succeeds so the test probes content protection rather than permissions.
        authorization = SimpleNamespace(call=Mock(return_value=True))
        authorize = selected_method(
            "care/emr/api/viewsets/diagnostic_report.py", "DiagnosticReportViewSet",
            "authorize_update", {"AuthorizationController": authorization},
        )
        save = selected_method(
            "care/emr/api/viewsets/base.py", "EMRUpdateMixin", "perform_update",
            {"transaction": SimpleNamespace(atomic=nullcontext)},
        )
        view = SimpleNamespace(request=SimpleNamespace(user=object()))
        report = SimpleNamespace(
            status="final", conclusion="Changed final conclusion",
            service_request=object(), save=Mock(),
        )
        authorize(view, SimpleNamespace(conclusion=report.conclusion), report)
        save(view, report)
        authorization.call.assert_called_once_with(
            "can_write_diagnostic_report", view.request.user, report.service_request
        )
        report.save.assert_called_once_with()
        # Passing means the gap remains demonstrated; it is NOT an acceptance pass.

    def test_gap_no_report_update_override_or_resource_extension(self):
        report = host_class("care/emr/api/viewsets/diagnostic_report.py", "DiagnosticReportViewSet")
        methods = {n.name for n in report.body if isinstance(n, ast.FunctionDef)}
        self.assertNotIn("perform_update", methods)
        self.assertNotIn("validate_data", methods)
        resources = host_class("care/emr/extensions/base.py", "ExtensionResource")
        values = {ast.literal_eval(n.value) for n in resources.body if isinstance(n, ast.Assign)}
        self.assertNotIn("diagnostic_report", values)
        self.assertNotIn("service_request", values)


if __name__ == "__main__":
    unittest.main()
