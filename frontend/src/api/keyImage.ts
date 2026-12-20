import type { Report } from "./types";

export type ImageCapture = {
  type: "care-imaging:key-image";
  sessionId: string;
  studyId: string;
  image: File;
  modality?: "CT" | "DX" | "CR" | "MR";
  presentation?: {
    marks: { kind: string; value?: number; unit?: string; text?: string }[];
  };
  seriesUID: string;
  sopUID: string;
  seriesNumber: number;
  imageNumber: number;
};

const uid = (value: unknown) =>
  typeof value === "string" &&
  value.length <= 64 &&
  /^\d+(?:\.\d+)*$/.test(value);

// A same-origin message from a different tab or a previous grant is not a capture.
export function isCurrentCapture(
  event: MessageEvent,
  origin: string,
  source: Window | null | undefined,
  sessionId: string,
  studyId: string,
): event is MessageEvent<ImageCapture> {
  const data = event.data;
  return (
    !!source &&
    event.source === source &&
    event.origin === origin &&
    data?.type === "care-imaging:key-image" &&
    data.sessionId === sessionId &&
    data.studyId === studyId &&
    (data.presentation === undefined ||
      (["CT", "DX", "MR", "CR"].includes(data.modality) &&
        Array.isArray(data.presentation?.marks) &&
        data.presentation.marks.length <= 32 &&
        data.presentation.marks.every(
          (mark: unknown) => !!mark && typeof mark === "object",
        ))) &&
    uid(data.seriesUID) &&
    uid(data.sopUID) &&
    Number.isSafeInteger(data.imageNumber) &&
    data.imageNumber > 0 &&
    Number.isSafeInteger(data.seriesNumber) &&
    data.image instanceof File &&
    data.image.type === "image/png" &&
    data.image.size > 0
  );
}

export type OrderReport = Report & { service_request?: { id: string } };
export function eligibleReports(reports: OrderReport[], orderId: string) {
  return reports.filter(
    (report) =>
      report.status === "preliminary" && report.service_request?.id === orderId,
  );
}
