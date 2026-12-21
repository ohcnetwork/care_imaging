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
  assistant_modalities?: string[];
  procedures: NativeProcedure[];
  associations: { study_id: string; procedure_id: string | null }[];
  permissions: { can_associate_procedure: boolean };
}

/** Never open a study in a different CARE order or patient context. */
export function matchesOrder(
  order: NativeRequestImages["service_request"],
  context: { serviceRequestId: string; patientId: string; facilityId: string },
) {
  return (
    !!order.id &&
    order.id === context.serviceRequestId &&
    !!order.patient?.id &&
    order.patient.id === context.patientId &&
    !!order.facility?.id &&
    order.facility.id === context.facilityId
  );
}

/** Only available acquisitions can start a clinical viewer session. */
export function canViewNativeStudy(study: NativeStudy): boolean {
  return study.availability === "available" && study.instance_count > 0;
}

/** Missing or inactive deployment policy keeps the viewer entirely standalone. */
export function allowsAssistant(
  data: Pick<NativeRequestImages, "assistant_modalities">,
  study: NativeStudy,
) {
  return (
    canViewNativeStudy(study) &&
    Array.isArray(data.assistant_modalities) &&
    data.assistant_modalities.includes(study.modality)
  );
}

/** Summarize only this order's authorized studies. Receipt does not establish completeness. */
export function nativeImageSummary(studies: NativeStudy[] | undefined) {
  if (!studies) return { state: "error", available: 0 } as const;
  if (!studies.length) return { state: "empty", available: 0 } as const;

  const available = studies.filter(canViewNativeStudy).length;
  if (studies.some((study) => study.availability === "quarantined"))
    return { state: "review", available } as const;
  if (studies.some((study) => study.availability === "receiving"))
    return { state: "receiving", available } as const;
  if (available < studies.length)
    return { state: "unavailable", available } as const;
  if (studies.some((study) => study.acquisition_completeness !== "confirmed"))
    return { state: "unconfirmed", available } as const;
  return { state: "available", available } as const;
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
