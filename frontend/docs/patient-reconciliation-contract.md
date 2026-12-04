# Patient-only reconciliation contract

Source inspected: CARE FE `ce84840af1d125808d0f202285c530648d00da0b`, CARE
`cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0`. This is an additive imaging flow;
existing order reconciliation remains the default.

The host contracts are:

- `care_fe/src/types/facility/facilityApi.ts` and
  `src/types/facility/facility.ts`: GET `/api/v1/facility/{facilityId}/` returns
  `patient_instance_identifier_configs` and `patient_facility_identifier_configs`.
- `care_fe/src/types/emr/patient/patientApi.ts`: POST `/api/v1/patient/search/`
  accepts `{config, value, facility, page_size}`; results include `partial`.
- `src/components/Patient/PatientIdentifierFilter.tsx` uses this same configured
  identifier search. No new patient-name lookup, issuer interpretation or opaque
  UUID entry is invented.
- `src/components/Patient/patient-identifier-filter/PatientBirthYearCheck.tsx`
  calls POST `/api/v1/patient/search_retrieve/` with `phone_number`,
  `year_of_birth`, `partial_id`; `getPartialId()` in patient.ts defines the fallback
  as the first five characters of the partial record ID.
- The picker then GETs `/api/v1/patient/{id}/?facility={facilityId}` to request the
  full record under actual core access checks. Search discovery alone cannot
  select the clinical target. Core patient viewset and PatientAccess remain the
  authority; the imaging resolution endpoint independently checks clinical access
  and facility reconciliation permission.

The operator chooses **External study — patient only**, searches by a configured
patient identifier, verifies partial results when required, reviews demographics
and identifiers, and supplies a reason. The imaging request contains exactly
`{patient_id, reason}`. The order mode sends exactly `{order_id, reason}`.
The backend must reject both/neither target and must not create a ServiceRequest.

The external study remains receiving until explicit acquisition review, then
uses the ordinary authorized viewer and patient history. The UI states that no
core order/report workflow exists for that external study. It does not fabricate
a clinical order or report. No query, result, identity evidence or draft is
persisted in local storage by this picker.

Source validation: TypeScript, ESLint and the existing boundary/date unit checks
pass. The build was deployed to the isolated profile after the ordered browser baseline
passed and a new test window opened. Actual patient-only API/browser tests are
recorded separately in tests/e2e/unordered_import.py; source checks alone do not
establish that result.
