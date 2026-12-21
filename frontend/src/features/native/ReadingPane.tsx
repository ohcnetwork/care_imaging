import { useEffect, useState, type RefObject, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { imagingPath, request, segment } from "../../api/client";
import { useImaging } from "../../context";
import type { ViewerSession } from "../../api/types";
import type { ReportPanelControls, RenderReport } from "./reportPanel";

type ImageSource = {
  seriesUID: string;
  sopUID: string;
  presentation?: unknown;
};

export function ReadingPane({
  children,
  assistant: connection,
  open,
  hide,
  frame,
  session,
  studyId,
  orderId,
  renderReport,
  reportId,
  selectReport,
  incoming,
  acknowledge,
}: {
  children: ReactNode;
  assistant?: ReportPanelControls["assistant"];
  open: boolean;
  hide: () => void;
  frame: RefObject<HTMLIFrameElement | null>;
  session: ViewerSession | null;
  studyId?: string;
  orderId: string;
  renderReport?: RenderReport;
  reportId?: string;
  selectReport: (id: string) => void;
  incoming?: ReportPanelControls["incoming"];
  acknowledge: () => void;
}) {
  const { t, key } = useImaging();
  const [width, setWidth] = useState(462);
  const [drag, setDrag] = useState(false);
  const [message, setMessage] = useState("");
  const [restoring, setRestoring] = useState<ImageSource | null>(null);
  const path = imagingPath(
    "native/service-requests/" +
      segment(orderId) +
      "/reports/" +
      segment(reportId ?? "") +
      "/",
  );
  const client = useQueryClient();
  const viewKey = [...key, "report-views", orderId, reportId];
  const views = useQuery({
    queryKey: viewKey,
    queryFn: ({ signal }) =>
      request<{ views: (ImageSource & { id: string; studyId: string })[] }>(
        path + "views/",
        { signal },
      ),
    enabled: !!reportId && !!session && open,
    meta: { persist: false },
    retry: false,
  });
  useEffect(() => {
    if (!restoring) return;
    const receive = (event: MessageEvent) => {
      const d = event.data;
      if (
        event.origin !== location.origin ||
        event.source !== frame.current?.contentWindow ||
        d?.type !== "care-imaging:restore-result" ||
        d.sessionId !== session?.id ||
        d.studyId !== studyId ||
        d.sopUID !== restoring.sopUID ||
        d.seriesUID !== restoring.seriesUID
      )
        return;
      setMessage(
        d.ok
          ? restoring.presentation
            ? t("Saved view restored")
            : t("Source image opened")
          : t("Could not restore this view. Pause playback and try again."),
      );
      setRestoring(null);
    };
    window.addEventListener("message", receive);
    const timer = setTimeout(() => {
      setRestoring(null);
      setMessage(t("The viewer did not respond. Check the current session."));
    }, 9000);
    return () => {
      window.removeEventListener("message", receive);
      clearTimeout(timer);
    };
  }, [frame, session?.id, studyId, restoring, t]);
  useEffect(() => {
    if (!message) return;
    const timer = setTimeout(() => setMessage(""), 4600);
    return () => clearTimeout(timer);
  }, [message]);

  const sources =
    views.data?.views.filter(
      (v) => v.studyId === studyId && !!v.presentation,
    ) ?? [];
  function restore(id: string) {
    const view = sources.find((v) => v.id === id);
    if (view) openImage(view);
  }
  function openImage(view: ImageSource) {
    const host = frame.current?.contentWindow;
    if (!session || !host || restoring) return;
    setRestoring(view);
    host.postMessage(
      {
        type: view.presentation
          ? "care-imaging:restore-key-image"
          : "care-imaging:open-image",
        sessionId: session.id,
        studyId,
        seriesUID: view.seriesUID,
        sopUID: view.sopUID,
        presentation: view.presentation,
      },
      location.origin,
    );
    if (matchMedia("(max-width: 840px)").matches) hide();
  }
  // A volume result can arrive minutes later. Use the refreshed, scoped
  // report view rather than a captured list or a guessed frame index.
  const analyze = connection?.analyze;
  const reportAssistant =
    connection?.volume && analyze
      ? {
          ...connection,
          async analyze(report: string, signal: AbortSignal) {
            const suggestions = await analyze(report, signal);
            signal.throwIfAborted();
            const id = suggestions.find((s) => s.findings.length)?.fileId;
            if (
              id &&
              report === reportId &&
              !matchMedia("(max-width: 840px)").matches
            ) {
              const fresh = client.getQueryData<typeof views.data>(viewKey);
              const saved = fresh?.views.find(
                (v) => v.id === id && v.studyId === studyId && v.presentation,
              );
              if (saved) openImage(saved);
            }
            return suggestions;
          },
        }
      : connection;
  const max = () =>
    Math.max(350, Math.min(850, Math.floor(window.innerWidth * 0.55)));
  function resize(value: number) {
    setWidth(Math.max(350, Math.min(max(), value)));
  }
  return (
    <div className="ci-reading" data-split={open} data-drag={drag}>
      {children}
      {(open || !!reportId) && renderReport && (
        <>
          <div
            hidden={!open}
            role="separator"
            aria-label={t("Report width")}
            aria-orientation="vertical"
            tabIndex={0}
            aria-valuemin={350}
            aria-valuemax={max()}
            aria-valuenow={Math.min(width, max())}
            className="ci-reading-divider"
            onPointerDown={(e) => {
              e.currentTarget.setPointerCapture(e.pointerId);
              setDrag(true);
            }}
            onPointerMove={(e) => {
              if (e.currentTarget.hasPointerCapture(e.pointerId))
                resize(window.innerWidth - e.clientX);
            }}
            onLostPointerCapture={() => setDrag(false)}
            onDoubleClick={() => resize(462)}
            onKeyDown={(e) => {
              if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
                e.preventDefault();
                resize(width + (e.key === "ArrowLeft" ? 24 : -24));
              }
            }}
          />
          <aside
            hidden={!open}
            className="ci-reading-paper"
            aria-label={t("Report workspace")}
            style={{ width }}
          >
            {renderReport({
              assistant: reportAssistant,
              reportId,
              selectReport,
              sourceIds: sources.map((v) => v.id),
              openSource: restore,
              incoming,
              acknowledge,
            })}
          </aside>
        </>
      )}
      {(message || restoring || (open && views.error)) && (
        <div className="ci-reading-toast" role="status">
          {message ||
            (restoring
              ? restoring.presentation
                ? t("Opening saved slice…")
                : t("Opening source image…")
              : t("Saved slices unavailable"))}
        </div>
      )}
    </div>
  );
}
