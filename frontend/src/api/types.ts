import type { components } from "./generated";

export interface Page<T> {
  count: number;
  results: T[];
}
export interface Identity {
  id: string;
  name: string;
}
export interface Patient extends Identity {
  gender?: string;
  date_of_birth?: string;
}
export type Config = components["schemas"]["ConfigResult"];
export interface Study {
  id: string;
  patient: Patient;
  facility: Identity;
  accession?: string;
  study_uid: string;
  description?: string;
  modality: string;
  availability: string;
  instance_count: number;
  series_count?: number;
  created_at?: string;
  acquired_at?: string;
  orders?: { id: string; accession: string }[];
  acquisition_date?: string;
  held?: boolean;
  order_ids?: string[];
  report?: Report | null;
  archive_id?: string;
}
export interface Order {
  id: string;
  service_request_id: string;
  patient: Patient;
  facility: Identity;
  encounter_id: string | null;
  accession: string;
  procedure: string;
  modality: string;
  protocol_configured?: boolean;
  permissions?: Partial<Record<OrderPermission, boolean>>;
  status: string;
  priority: string;
  scheduled_at: string | null;
  scheduled_end: string | null;
  station: string;
  assigned_to: Identity | null;
  studies: Pick<
    Study,
    "id" | "availability" | "modality" | "study_uid" | "instance_count"
  >[];
  report: Report | null;
  allowed_transitions: string[];
  revision: number;
  notes: string;
  created_at: string;
  updated_at: string;
}
export type OrderPermission =
  | "can_manage_imaging_workflow"
  | "can_write_diagnostic_report"
  | "can_import_imaging";
export interface Report {
  id: string;
  status: string;
  conclusion?: string | null;
  note?: string | null;
  category?: Record<string, string>;
  code?: Record<string, string> | null;
  revision?: number;
  supersedes?: string | null;
  amendment_reason?: string;
  amendment_kind?: string;
  finalized_at?: string;
  finalized_by?: ActorEvidence | null;
  created_by?: ActorEvidence | null;
  modified_date?: string;
  observations?: unknown[];
}
/** Core UserSpec fields, distinct from imaging's compact assignee summary. */
export interface ActorEvidence {
  id: string;
  name?: string;
  first_name?: string;
  last_name?: string;
  prefix?: string | null;
  username?: string;
}
export type Ingestion = components["schemas"]["IngestionResult"];
export type ViewerSession = components["schemas"]["ViewerSessionResult"];
export interface ReconciliationCase {
  id: string;
  reason: string;
  state: string;
  kind: string;
  study?: Study | null;
  identifiers?: Record<string, unknown>;
  created_at: string;
  study_uid?: string;
  modality?: string;
  description?: string;
  source?: string;
  ingestion_id?: string;
  instance_count?: number;
}
export type Health = components["schemas"]["ArchiveHealth"];
export type Device = components["schemas"]["DeviceSummary"];
