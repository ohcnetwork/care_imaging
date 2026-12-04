"""PROPOSED failing CARE regression tests; not executed in the M0 source probes.

Copy into an isolated pinned CARE worktree as
care/emr/tests/test_diagnostic_report_final_content.py, then run:
make test path="care.emr.tests.test_diagnostic_report_final_content"
No core file is changed by storing this proposal in care_imaging.
"""

from django.urls import reverse
from model_bakery import baker

from care.emr.models.diagnostic_report import DiagnosticReport
from care.utils.tests.base import CareAPITestBase


class FinalDiagnosticReportContentTest(CareAPITestBase):
    def setUp(self):
        super().setUp()
        self.user = self.create_super_user()
        self.patient = self.create_patient()
        self.facility = self.create_facility(user=self.user)
        organization = self.create_facility_organization(facility=self.facility)
        self.encounter = self.create_encounter(
            patient=self.patient, facility=self.facility, organization=organization
        )
        self.order = self.create_service_request(
            patient=self.patient, facility=self.facility, encounter=self.encounter,
            title="Synthetic imaging order", status="active", intent="order",
            priority="routine", category="imaging",
        )
        self.report = baker.make(
            DiagnosticReport, patient=self.patient, facility=self.facility,
            encounter=self.encounter, service_request=self.order, status="final",
            conclusion="Original signed synthetic conclusion",
            category={"system": "http://terminology.hl7.org/CodeSystem/v2-0074", "code": "RAD"},
        )
        self.client.force_authenticate(user=self.user)
        self.url = reverse(
            "diagnostic_report-detail",
            kwargs={"patient_external_id": self.patient.external_id,
                    "external_id": self.report.external_id},
        )

    def test_final_conclusion_is_immutable_even_for_superuser(self):
        response = self.client.patch(
            self.url,
            {"category": self.report.category, "conclusion": "Changed conclusion"},
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.report.refresh_from_db()
        self.assertEqual(self.report.conclusion, "Original signed synthetic conclusion")

    def test_final_cannot_be_demoted_to_editable_preliminary(self):
        response = self.client.patch(
            self.url,
            {"category": self.report.category, "status": "preliminary"},
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, "final")
