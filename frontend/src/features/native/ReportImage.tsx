import { useCallback, useEffect, useState, type RefObject } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, ExternalLink, ImagePlus } from "lucide-react";
import { imagingPath, reportRoot, request, segment } from "../../api/client";
import type { components } from "../../api/generated";
import {
  eligibleReports,
  isCurrentCapture,
  type OrderReport,
  type ImageCapture,
} from "../../api/keyImage";
import type { ReportImageInsertion } from "./reportPanel";
import type { NativeRequestImages } from "../../api/native";
import type { ViewerSession, Page } from "../../api/types";
import { useImaging, useScopedImagingMutation } from "../../context";
import { Button } from "../../components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "../../components/ui/dialog";
import { Input } from "../../components/ui/input";
import { Label } from "../../components/ui/label";
import { formatClinicalDate } from "../../lib/dates";

type Workspace = {
  activeReportId?: string;
  showReport?: () => void;
  insert?: (figure: ReportImageInsertion) => void;
};
type Order = NativeRequestImages["service_request"];

export function ReportImage({
  frame,
  session,
  studyId,
  order,
  activeReportId,
  showReport,
  insert,
}: Workspace & {
  frame: RefObject<HTMLIFrameElement | null>;
  session: ViewerSession;
  studyId: string;
  order: Order;
}) {
  const { t } = useImaging();
  const [capture, setCapture] = useState<ImageCapture | null>(null);
  const [saved, setSaved] = useState(false);
  const deadline = Date.parse(session.expires_at);
  useEffect(() => {
    const receive = (event: MessageEvent) => {
      if (
        Date.now() < deadline &&
        isCurrentCapture(
          event,
          location.origin,
          frame.current?.contentWindow,
          session.id,
          studyId,
        )
      ) {
        setSaved(false);
        setCapture((current) => current ?? event.data);
      }
    };
    window.addEventListener("message", receive);
    const expiry = setTimeout(
      () => setCapture(null),
      Math.max(0, deadline - Date.now()),
    );
    return () => {
      window.removeEventListener("message", receive);
      clearTimeout(expiry);
    };
  }, [frame, session.id, studyId, deadline]);

  useEffect(() => {
    if (!saved) return;
    const timer = setTimeout(() => setSaved(false), 3500);
    return () => clearTimeout(timer);
  }, [saved]);

  if (!capture)
    return saved ? (
      <div role="status" className="ci-image-saved">
        <CheckCircle2 size={17} />
        {t("Image saved to preliminary report")}
      </div>
    ) : null;
  return (
    <ImagePreview
      capture={capture}
      activeReportId={activeReportId}
      showReport={showReport}
      insert={insert}
      order={order}
      close={(success) => {
        setSaved(success);
        setCapture(null);
        frame.current?.focus();
      }}
    />
  );
}

function ImagePreview({
  capture,
  order,
  close,
  activeReportId,
  showReport,
  insert,
}: Workspace & {
  capture: ImageCapture;
  order: Order;
  close: (success: boolean) => void;
}) {
  const { key, t } = useImaging();
  const client = useQueryClient();
  const [loaded, setLoaded] = useState(false);
  const [failed, setFailed] = useState(false);
  const [destination, setDestination] = useState(activeReportId ?? "");
  const [include, setInclude] = useState(false);
  const [place, setPlace] = useState(!!activeReportId && !!insert);
  const readings = (capture.presentation?.marks ?? [])
    .filter(
      (mark) =>
        typeof mark.value === "number" &&
        ["mm", "mm2", "HU", "deg"].includes(mark.unit ?? "") &&
        !(
          (capture.modality === "DX" || capture.modality === "CR") &&
          (mark.unit === "mm" || mark.unit === "mm2")
        ),
    )
    .map(
      (mark) =>
        Number(mark.value!.toFixed(2)) +
        " " +
        (mark.unit === "mm2" ? "mm²" : mark.unit === "deg" ? "°" : mark.unit),
    )
    .join(" · ");
  const [name, setName] = useState(
    t("{{modality}} · Series {{series}} · Image {{image}}", {
      modality: capture.modality ?? "CT",
      series: capture.seriesNumber,
      image: capture.imageNumber,
    }),
  );
  // The dialog portal mounts after its parent, so bind the blob to the actual image lifetime.
  const preview = useCallback(
    (img: HTMLImageElement | null) => {
      if (!img) return;
      const url = URL.createObjectURL(capture.image);
      img.src = url;
      return () => URL.revokeObjectURL(url);
    },
    [capture.image],
  );

  const reports = useQuery({
    queryKey: [...key, "core-reports", order.patient.id, order.id],
    queryFn: ({ signal }) =>
      request<Page<OrderReport>>(
        reportRoot(order.patient.id) +
          "?service_request=" +
          segment(order.id) +
          "&limit=100",
        { signal },
      ),
    meta: { persist: false },
    retry: false,
    refetchOnMount: "always",
  });
  const drafts = eligibleReports(reports.data?.results ?? [], order.id);
  const selected = destination || (drafts.length === 1 ? drafts[0].id : "");
  const report = drafts.find((item) => item.id === selected);
  const upload = useScopedImagingMutation({
    gcTime: 0,
    retry: false,
    mutationFn: async () => {
      if (!report || !name.trim())
        throw new Error(
          t("Select a preliminary report and enter an image name."),
        );
      const body = new FormData();
      body.set("report_id", report.id);
      body.set("session_id", capture.sessionId);
      body.set("series_uid", capture.seriesUID);
      body.set("sop_uid", capture.sopUID);
      body.set("name", name.trim());
      if (capture.presentation) {
        body.set("presentation", JSON.stringify(capture.presentation));
        body.set("include_measurements", include ? "true" : "false");
      }
      body.set("image", capture.image, "key-image.png");
      const result = await request<
        components["schemas"]["NativeKeyImageResult"]
      >(
        imagingPath(
          "native/service-requests/" + segment(order.id) + "/key-images/",
        ),
        { method: "POST", body },
      );
      if (!result?.id || result.report_id !== report.id)
        throw new Error(t("Check the report before trying again."));
      return result;
    },
    onSuccess: async ({ report_id, id }) => {
      // Only refresh attachments. Replacing the report can clear unsaved conclusion text.
      await client.invalidateQueries({
        queryKey: ["files", "diagnostic_report", report_id],
      });
      await client.invalidateQueries({
        queryKey: [...key, "report-views", order.id, report_id],
      });
      if (place && insert)
        insert({
          reportId: report_id,
          id,
          heading: t("Findings"),
          caption: name.trim() + (include && readings ? " · " + readings : ""),
        });
      close(true);
    },
  });
  const oversized = capture.image.size > 5 * 1024 * 1024;
  const pending = upload.isPending;
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !pending) close(false);
      }}
    >
      <DialogContent
        className="ci-viewer-options ci-report-image"
        showCloseButton={!pending}
      >
        <header>
          <DialogTitle>{t("Add image to report")}</DialogTitle>
          <DialogDescription>
            {order.patient.name} · {order.title}
          </DialogDescription>
        </header>
        <img
          ref={preview}
          alt={t("Current image with visible marks")}
          onLoad={(e) => {
            setLoaded(true);
            setFailed(
              Math.max(
                e.currentTarget.naturalWidth,
                e.currentTarget.naturalHeight,
              ) > 4096,
            );
          }}
          onError={() => setFailed(true)}
        />
        {oversized || failed ? (
          <p role="alert">
            {t(
              "Cannot save this preview. Reduce the viewer size and capture again.",
            )}
          </p>
        ) : reports.isPending ? (
          <p>{t("Checking reports…")}</p>
        ) : reports.error ? (
          <p role="alert">{t("Could not load reports. Please refresh.")}</p>
        ) : !drafts.length ? (
          <div className="ci-no-draft">
            {showReport ? (
              <>
                <p>
                  {t(
                    "Create a preliminary report, then add this image again. Your marks stay on the scan.",
                  )}
                </p>
                <Button
                  onClick={() => {
                    close(false);
                    showReport();
                  }}
                >
                  {t("Open report panel")}
                </Button>
              </>
            ) : (
              <>
                <p>
                  {t(
                    "This order has no preliminary report. Create one in CARE, then return here and refresh.",
                  )}
                </p>
                <a
                  href={location.pathname}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  {t("Open order in new tab")} <ExternalLink size={14} />
                </a>
              </>
            )}
          </div>
        ) : (
          <>
            <div className="ci-image-target">
              <Label htmlFor="ci-image-report">{t("Preliminary report")}</Label>
              {drafts.length === 1 && report ? (
                <strong>{report.code?.display || order.title}</strong>
              ) : (
                <select
                  id="ci-image-report"
                  value={selected}
                  disabled={pending}
                  onChange={(e) => setDestination(e.target.value)}
                >
                  <option value="">{t("Select report")}</option>
                  {drafts.map((draft) => (
                    <option key={draft.id} value={draft.id}>
                      {draft.code?.display || order.title} ·{" "}
                      {draft.modified_date &&
                        formatClinicalDate(draft.modified_date)}{" "}
                      · {draft.id.slice(0, 8)}
                    </option>
                  ))}
                </select>
              )}
            </div>
            <div>
              <Label htmlFor="ci-image-name">{t("Image name")}</Label>
              <Input
                id="ci-image-name"
                value={name}
                maxLength={160}
                disabled={pending}
                onChange={(e) => setName(e.target.value)}
              />
            </div>
            {readings && (
              <label className="ci-image-check">
                <input
                  type="checkbox"
                  checked={include}
                  onChange={(e) => setInclude(e.target.checked)}
                  disabled={pending}
                />
                <span>
                  {t("Include measurements in report")}
                  <strong>{readings}</strong>
                </span>
              </label>
            )}
            {insert && (
              <label className="ci-image-check">
                <input
                  type="checkbox"
                  checked={place}
                  onChange={(e) => setPlace(e.target.checked)}
                  disabled={pending}
                />
                {t("Insert under Findings or at the end of the report")}
              </label>
            )}
          </>
        )}
        {upload.error && <p role="alert">{upload.error.message}</p>}
        <div className="ci-image-actions">
          <Button
            variant="ghost"
            disabled={pending}
            onClick={() => close(false)}
          >
            {t("Cancel")}
          </Button>
          {!oversized &&
          !failed &&
          !reports.isPending &&
          (!drafts.length || reports.error) ? (
            <Button
              disabled={reports.isFetching}
              onClick={() => {
                void reports.refetch();
                void client.invalidateQueries({
                  queryKey: ["serviceRequest", order.facility.id, order.id],
                });
              }}
            >
              {t("Refresh")}
            </Button>
          ) : (
            <Button
              className="ci-image-confirm"
              disabled={
                !loaded ||
                failed ||
                oversized ||
                !report ||
                !name.trim() ||
                pending ||
                reports.isFetching ||
                !!reports.error
              }
              onClick={() => upload.mutate()}
            >
              <ImagePlus size={16} />
              {t(
                pending ? "Saving…" : place ? "Save and insert" : "Save image",
              )}
            </Button>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
