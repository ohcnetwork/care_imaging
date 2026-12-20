import type { ReactNode } from "react";

// CARE FE's ServiceRequestActions boundary. CARE owns all clinical draft state.
export interface ReportImageInsertion {
  reportId: string;
  id: string;
  caption: string;
  heading?: string;
}

export interface ReportPanelControls {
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
  renderReport?: RenderReport;
}
