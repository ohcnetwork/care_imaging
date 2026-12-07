"""Static characterization of pinned host source; no runtime compatibility claim.

The assertions documenting missing slots pass when the documented gap still exists.
They do not implement the desired slot. No host dependency installation is required.
"""

import json
import os
from pathlib import Path
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[2]
HOST = Path(os.environ.get("CARE_FE_SOURCE", str(ROOT.parent / "host-references/care_fe")))
DISCOVERY_SHA = "ce84840af1d125808d0f202285c530648d00da0b"
RELEASE_SHA = "0095bdde06670b3fd1cde1870199dcdfc0abf887"


def source(path, revision=DISCOVERY_SHA):
    return subprocess.check_output(
        ["git", "-C", str(HOST), "show", f"{revision}:{path}"], text=True
    )


class FrontendHostContractTests(unittest.TestCase):
    def test_discovery_head_is_pinned(self):
        revision = subprocess.check_output(
            ["git", "-C", str(HOST), "rev-parse", "HEAD"],
            text=True,
        ).strip()
        self.assertEqual(revision, DISCOVERY_SHA)

    def test_federation_manifest_uses_backend_slug_and_esm(self):
        engine = source("src/PluginEngine.tsx")
        self.assertIn('getFederationRemote(config.slug, "./manifest")', engine)
        self.assertIn('format: "esm"', engine)
        self.assertIn("slug: config.slug", engine)

    def test_current_manifest_supports_existing_generic_slots(self):
        manifest = source("src/pluginTypes.ts")
        for contract in (
            "routes?: AppRoutes", "ServiceRequestAction:",
            "encounterTabs?:", "encounterWidgets?:", "encounterFileTabs?:",
            "devices?:", "PatientHomeActions:",
        ):
            self.assertIn(contract, manifest)

    def test_native_report_flow_has_image_action_before_first_report(self):
        """The existing creation form already supports a thin image action."""
        order_page = source(
            "src/pages/Facility/services/serviceRequests/ServiceRequestShow.tsx"
        )
        report_item = source(
            "src/pages/Facility/services/serviceRequests/components/DiagnosticReportItem.tsx"
        )
        create_form = source(
            "src/pages/Facility/services/serviceRequests/components/CreateDiagnosticReportForm.tsx"
        )
        self.assertNotIn("PLUGIN_Component", order_page)
        for action_host in (create_form, report_item):
            self.assertIn('__name="ServiceRequestAction"', action_host)
            self.assertIn("serviceRequestId={serviceRequestId}", action_host)

    def test_base_report_creation_hardcodes_lab_category(self):
        """Imaging needs a separately reviewed generic category correction."""
        form = source(
            "src/pages/Facility/services/serviceRequests/components/DiagnosticReportForm.tsx"
        )
        self.assertIn('code: "LAB"', form)
        self.assertIn('display: "Laboratory"', form)

    def test_native_procedure_has_no_service_request_relationship(self):
        procedure = source("src/types/emr/procedure/procedure.ts")
        api = source("src/types/emr/procedure/procedureApi.ts")
        self.assertNotIn("service_request", procedure)
        self.assertNotIn("based_on", procedure)
        statuses = procedure.split("export const PROCEDURE_STATUS = [", 1)[1].split("]", 1)[0]
        self.assertIn('"completed"', statuses)
        self.assertNotIn('"in_progress"', statuses)
        self.assertIn("/procedure/upsert/", api)

    def test_static_current_routes_preserve_core_precedence_and_staff_guard(self):
        routes = source("src/lib/router/pluginRoutes.tsx")
        self.assertIn('PLUGIN_PARENT_ROUTE_ID = "/_app"', routes)
        self.assertIn("if (corePaths.has(fullPath))", routes)
        self.assertIn("if (seen.has(fullPath)) continue", routes)
        self.assertIn("beforeLoad: requireStaff", source("src/routes/_app.tsx"))

    def test_physical_image_persistence_is_not_host_query_default(self):
        cache = source("src/Utils/request/queryClient.ts")
        worker = source("src/service-worker.ts")
        self.assertIn("meta?.persist === true", cache)
        self.assertNotIn("registerRoute", worker)
        self.assertNotIn("CacheFirst", worker)

    def test_released_manifest_lacks_order_and_report_slots(self):
        """Released-host gap; a develop-only slot must not be claimed for v3.0.32."""
        manifest = source("src/pluginTypes.ts", RELEASE_SHA)
        self.assertNotIn("ServiceRequestAction", manifest)
        self.assertNotIn("DiagnosticReportOverride", manifest)
        self.assertNotIn("encounterWidgets", manifest)
        self.assertIn("encounterTabs?:", manifest)
        page = source(
            "src/pages/Facility/services/serviceRequests/ServiceRequestShow.tsx",
            RELEASE_SHA,
        )
        self.assertNotIn("PLUGIN_Component", page)

    def test_released_and_discovery_router_abis_differ(self):
        current = json.loads(source("package-lock.json"))["packages"]
        released = json.loads(source("package-lock.json", RELEASE_SHA))["packages"]
        self.assertEqual(current["node_modules/@tanstack/react-router"]["version"], "1.170.46")
        self.assertEqual(released["node_modules/raviger"]["version"], "5.2.0")
        self.assertNotIn("node_modules/@tanstack/react-router", released)


if __name__ == "__main__":
    unittest.main()
