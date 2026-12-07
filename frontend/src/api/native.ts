import type { Identity, Study } from "./types";

/** Native CARE resources returned by the authorized imaging association API. */
export interface NativeProcedure {
  id: string;
  status: string;
  code: { system: string; code: string; display?: string };
  encounter: string;
  occurrence?: {
    occurrence_datetime?: string | null;
    occurrence_period?: { start?: string | null; end?: string | null } | null;
    occurrence_string?: string | null;
  };
}

export interface NativeStudy extends Study {
  acquisition_completeness?: "unconfirmed" | "confirmed";
}

export interface NativeRequestImages {
  service_request: {
    id: string;
    title: string;
    status: string;
    patient: Identity;
    facility: Identity;
    encounter_id: string | null;
  };
  studies: NativeStudy[];
  procedures: NativeProcedure[];
  associations: { study_id: string; procedure_id: string | null }[];
  permissions: { can_associate_procedure: boolean };
}

/** Only available acquisitions can start a clinical viewer session. */
export function canViewNativeStudy(study: NativeStudy): boolean {
  return study.availability === "available" && study.instance_count > 0;
}

/** Match server-authorized encounter context; never manufacture an encounter. */
export function sameEncounterProcedures(
  data: NativeRequestImages,
): NativeProcedure[] {
  const encounter = data.service_request.encounter_id;
  return encounter
    ? data.procedures.filter(
        (procedure) =>
          procedure.encounter === encounter &&
          procedure.status !== "entered_in_error",
      )
    : [];
}

export function nativeProcedurePath(data: NativeRequestImages): string | null {
  const { facility, patient, encounter_id: encounter } = data.service_request;
  if (!encounter) return null;
  return `/facility/${encodeURIComponent(facility.id)}/patient/${encodeURIComponent(patient.id)}/encounter/${encodeURIComponent(encounter)}/questionnaire/procedure?return_page=updates`;
}
