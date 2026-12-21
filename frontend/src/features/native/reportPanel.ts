import type { ReactNode } from "react";

// CARE FE's ServiceRequestActions boundary. CARE owns all clinical draft state.
export interface ReportImageInsertion {
  reportId: string;
  id: string;
  caption: string;
  heading?: string;
}

/** The plugin owns study access, model routing and source image attachment. */
export interface ReportSuggestion {
  /** Optional plain text for a new impression. Existing conclusions take priority. */
  impression?: string;
  /** A source slice in an ordered series. Only the target carries the finding. */
  keyImage?: {
    number: number;
    offsetMm: number;
    spacingMm: number;
    total: number;
  };
  findings: string[];
  fileId: string;
}

export interface ReportAssistant {
  id: string;
  provider: string;
  model: string;
  total: number;
  reviewed: number;
  volume?: boolean;
  requested: boolean;
  acknowledge: () => void;
  analyze?: (
    reportId: string,
    signal: AbortSignal,
  ) => Promise<ReportSuggestion[]>;
  draft?: (notes: string, signal: AbortSignal) => Promise<string>;
}

export interface ReportPanelControls {
  assistant?: ReportAssistant;
  reportId?: string;
  selectReport: (id: string) => void;
  sourceIds?: string[];
  openSource?: (id: string) => void;
  incoming?: ReportImageInsertion;
  acknowledge?: () => void;
}

export type RenderReport = (controls: ReportPanelControls) => ReactNode;

export interface OrderActionProps {
  serviceRequestId: string;
  facilityId: string;
  patientId: string;
  readOnly: boolean;
  supportsReportAssistant?: boolean;
  renderReport?: RenderReport;
}
