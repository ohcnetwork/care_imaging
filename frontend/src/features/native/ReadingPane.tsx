import { useEffect, useState, type RefObject, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { imagingPath, request, segment } from "../../api/client";
import { useImaging } from "../../context";
import type { ViewerSession } from "../../api/types";
import type { ReportPanelControls, RenderReport } from "./reportPanel";

type View = {
  id: string;
  studyId: string;
  seriesUID: string;
  sopUID: string;
  presentation: unknown;
};

export function ReadingPane({
  children,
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
  const [restoring, setRestoring] = useState<View | null>(null);
  const path = imagingPath(
    "native/service-requests/" +
      segment(orderId) +
      "/reports/" +
      segment(reportId ?? "") +
      "/",
  );
  const views = useQuery({
    queryKey: [...key, "report-views", orderId, reportId],
    queryFn: ({ signal }) =>
      request<{ views: View[] }>(path + "views/", { signal }),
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
          ? t("Saved view restored")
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
    const host = frame.current?.contentWindow;
    if (!view || !session || !host || restoring) return;
    setRestoring(view);
    host.postMessage(
      {
        type: "care-imaging:restore-key-image",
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
              ? t("Opening saved slice…")
              : t("Saved slices unavailable"))}
        </div>
      )}
    </div>
  );
}
