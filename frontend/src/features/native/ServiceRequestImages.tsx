import { useEffect, useId, useRef, useState } from "react";
import {
  CircleAlert,
  CircleStop,
  Clock3,
  ExternalLink,
  FileText,
  Link2,
  LoaderCircle,
  RefreshCw,
  ScanLine,
  X,
} from "lucide-react";
import {
  useImaging,
  useImagingQuery,
  useScopedImagingMutation,
} from "../../context";
import {
  ImagingAPIError,
  imagingPath,
  request,
  revokeViewerSession,
  safeViewerPath,
  segment,
} from "../../api/client";
import {
  allowsAssistant,
  canViewNativeStudy,
  matchesOrder,
  nativeProcedurePath,
  sameEncounterProcedures,
  type NativeRequestImages,
  type NativeStudy,
} from "../../api/native";
import type { ViewerSession } from "../../api/types";
import { ImageAvailability, StudyLabel } from "./ImageAvailability";
import type { StudyProgress } from "../ai/reportAssistant";
import { useReportAssistant } from "./useReportAssistant";
import { ReadingPane } from "./ReadingPane";
import type {
  OrderActionProps,
  RenderReport,
  ReportPanelControls,
} from "./reportPanel";
import { ReportImage } from "./ReportImage";
import { Button, buttonVariants } from "../../components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "../../components/ui/dialog";
import { Label } from "../../components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "../../components/ui/select";
import { Empty, ErrorState } from "../../components/Common";
import { formatClinicalDate } from "../../lib/dates";

/** The native report form remains mounted while a scoped study is viewed. */
export function ServiceRequestImages(props: OrderActionProps) {
  const { serviceRequestId, readOnly, renderReport } = props;
  const { t } = useImaging();
  const [open, setOpen] = useState(false);
  const availabilityId = useId();
  const images = useImagingQuery<NativeRequestImages>(
    `native/service-requests/${segment(serviceRequestId)}/images/`,
  );
  if (
    images.isPending ||
    (images.error instanceof ImagingAPIError && images.error.status === 404)
  )
    return null;
  if (images.data && !matchesOrder(images.data.service_request, props))
    return (
      <p role="alert">
        {t("Images do not match this order. Refresh the page.")}
      </p>
    );
  return (
    <div className="ci-native-action">
      <ImageAvailability
        id={availabilityId}
        studies={images.error ? undefined : images.data?.studies}
      />
      <Button
        size="sm"
        variant="outline"
        aria-describedby={availabilityId}
        aria-haspopup="dialog"
        onClick={() => setOpen(true)}
        data-testid="native-view-images"
      >
        <ScanLine aria-hidden="true" />
        {t("View images")}
      </Button>
      <NativeImagesDialog
        open={open}
        onClose={() => setOpen(false)}
        serviceRequestId={serviceRequestId}
        readOnly={readOnly}
        supportsReportAssistant={props.supportsReportAssistant}
        images={images}
        renderReport={renderReport}
      />
    </div>
  );
}

function NativeImagesDialog({
  open,
  onClose,
  serviceRequestId,
  readOnly,
  renderReport,
  supportsReportAssistant,
  images,
}: {
  open: boolean;
  onClose: () => void;
  serviceRequestId: string;
  readOnly: boolean;
  renderReport?: RenderReport;
  supportsReportAssistant?: boolean;
  images: ReturnType<typeof useImagingQuery<NativeRequestImages>>;
}) {
  const { t } = useImaging();
  const [writing, setWriting] = useState(false);
  const [progress, setProgress] = useState<StudyProgress>();
  const [reportId, setReportId] = useState<string>();
  const [incoming, setIncoming] = useState<ReportPanelControls["incoming"]>();
  function selectReport(id: string) {
    setReportId(id);
    setIncoming((current) => (current?.reportId === id ? current : undefined));
  }
  const [selectedId, setSelectedId] = useState("");
  const [session, setSession] = useState<ViewerSession | null>(null);
  const sessionRef = useRef<ViewerSession | null>(null);
  const frame = useRef<HTMLIFrameElement>(null);
  const mounted = useRef(true);
  const [frameLoaded, setFrameLoaded] = useState(false);
  const autoLaunched = useRef(false);
  const studyInputId = useId();
  const data = images.data;
  const selected =
    data?.studies.find((study) => study.id === selectedId) ??
    (session ? undefined : data?.studies[0]);
  const setViewerSession = (value: ViewerSession | null) => {
    sessionRef.current = value;
    setSession(value);
    setFrameLoaded(false);
  };
  const launch = useScopedImagingMutation({
    mutationFn: async (study: NativeStudy) => {
      if (!canViewNativeStudy(study))
        throw new Error(t("Images are not yet available."));
      if (sessionRef.current) {
        await revokeViewerSession(sessionRef.current.id);
        setViewerSession(null);
      }
      const next = await request<ViewerSession>(
        imagingPath(`studies/${segment(study.id)}/viewer-sessions/`),
        { method: "POST", body: {} },
      );
      safeViewerPath(next.launch_path, window.location.origin);
      return next;
    },
    onSuccess: (next, study) => {
      if (!mounted.current) {
        void revokeViewerSession(next.id).catch(() => undefined);
        return;
      }
      setSelectedId(study.id);
      setViewerSession(next);
    },
  });
  const end = useScopedImagingMutation({
    mutationFn: async (close: boolean) => {
      if (sessionRef.current) await revokeViewerSession(sessionRef.current.id);
      setViewerSession(null);
      setProgress(undefined);
      setIncoming(undefined);
      return close;
    },
    onSuccess: (close) => {
      if (close) onClose();
    },
  });
  const busy = launch.isPending || end.isPending;
  const close = () => {
    if (!busy) end.mutate(true);
  };
  const launchStudy = launch.mutate;
  useEffect(() => {
    if (!open) {
      autoLaunched.current = false;
      return;
    }
    if (
      !autoLaunched.current &&
      !images.error &&
      data?.studies.length === 1 &&
      canViewNativeStudy(data.studies[0]) &&
      !session &&
      !busy
    ) {
      autoLaunched.current = true;
      launchStudy(data.studies[0]);
    }
  }, [open, data, images.error, session, busy, launchStudy]);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      // A host navigation can unmount this slot without a Dialog close event.
      // Revoke the last known grant; server expiry still bounds interrupted requests.
      if (sessionRef.current)
        void revokeViewerSession(sessionRef.current.id).catch(() => undefined);
    };
  }, []);
  const path = session
    ? safeViewerPath(session.launch_path, window.location.origin)
    : null;
  const viewing = Boolean(session || launch.isPending);
  const canAttach =
    readOnly === false &&
    !!data?.service_request.encounter_id &&
    !!selected &&
    selected.patient?.id === data.service_request.patient.id &&
    selected.facility.id === data.service_request.facility.id;
  const assistant = useReportAssistant(
    serviceRequestId,
    selected?.id,
    selected?.modality,
    canAttach &&
      supportsReportAssistant &&
      renderReport &&
      path &&
      !images.error &&
      allowsAssistant(data, selected)
      ? session?.id
      : undefined,
    reportId,
    progress,
    setProgress,
  );
  const description = data
    ? `${data.service_request.patient.name} · ${data.service_request.title}`
    : t("Images linked to this clinical order");
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) close();
      }}
    >
      <DialogContent
        className={viewing ? "ci-workstation" : "ci-native-dialog"}
        showCloseButton={!viewing && !busy}
      >
        {viewing ? (
          <header className="ci-viewer-header">
            <DialogTitle className="sr-only">{t("View images")}</DialogTitle>
            <DialogDescription className="sr-only">
              {description}
            </DialogDescription>
            <ScanLine className="ci-scan-icon" aria-hidden="true" size={23} />
            {data && (
              <div className="ci-viewer-patient" title={description}>
                <strong>{data.service_request.patient.name}</strong>
                <span>{data.service_request.title}</span>
              </div>
            )}
            {selected && (
              <div className="ci-viewer-study">
                <strong title={selected.description}>
                  {selected.description || t("Imaging study")}
                </strong>
                <span>
                  <StudyLabel study={selected} compact />
                </span>
              </div>
            )}
            <div className="ci-session-controls">
              {assistant && (
                <assistant.Controls
                  assistant={assistant}
                  writing={writing}
                  showReport={() => setWriting(true)}
                />
              )}
              {session && renderReport && (
                <Button
                  size="sm"
                  variant="ghost"
                  className="ci-writing-toggle"
                  aria-pressed={writing}
                  aria-label={t("Report")}
                  onClick={() => setWriting(!writing)}
                >
                  <FileText aria-hidden="true" />
                  {writing ? t("Hide report") : t("Report")}
                </Button>
              )}
              {session && path && (
                <>
                  <SessionTimer
                    key={session.id}
                    expiresAt={session.expires_at}
                  />
                  <Button
                    size="xs"
                    variant="ghost"
                    title={t("Renew session")}
                    aria-label={t("Renew session")}
                    disabled={
                      busy || !selected || !canViewNativeStudy(selected)
                    }
                    onClick={() => {
                      if (selected) launch.mutate(selected);
                    }}
                  >
                    <RefreshCw aria-hidden="true" />
                    <span>{t("Renew session")}</span>
                  </Button>
                  <Button
                    size="xs"
                    variant="ghost"
                    title={t("End session")}
                    aria-label={t("End session")}
                    disabled={busy}
                    onClick={() => end.mutate(false)}
                  >
                    <CircleStop aria-hidden="true" />
                    <span>{t("End session")}</span>
                  </Button>
                  <a
                    className={buttonVariants({
                      size: "icon-sm",
                      variant: "ghost",
                    })}
                    href={path}
                    title={t("Open in new tab")}
                    aria-label={t("Open in new tab")}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    <ExternalLink aria-hidden="true" />
                  </a>
                </>
              )}
              <DialogClose
                render={
                  <Button
                    size="icon-sm"
                    variant="ghost"
                    disabled={busy}
                    title={t("Close")}
                    aria-label={t("Close")}
                  >
                    <X aria-hidden="true" className="size-5" />
                  </Button>
                }
              />
            </div>
          </header>
        ) : (
          <DialogHeader>
            <DialogTitle>{t("View images")}</DialogTitle>
            <DialogDescription>{description}</DialogDescription>
          </DialogHeader>
        )}
        {images.isLoading ? (
          <p role="status">{t("Loading images…")}</p>
        ) : images.error ? (
          <ErrorState
            error={images.error}
            retry={() => void images.refetch()}
          />
        ) : data ? (
          <>
            {viewing ? (
              <ReadingPane
                assistant={assistant?.connection}
                open={writing && !!session}
                hide={() => setWriting(false)}
                frame={frame}
                studyId={selected?.id}
                session={session}
                orderId={serviceRequestId}
                renderReport={renderReport}
                reportId={reportId}
                selectReport={selectReport}
                incoming={incoming}
                acknowledge={() => setIncoming(undefined)}
              >
                <section
                  className="ci-native-viewer"
                  aria-label={t("Image viewer")}
                >
                  {path && selected && canViewNativeStudy(selected) && (
                    <iframe
                      key={session?.id}
                      ref={frame}
                      name={canAttach ? "care-report-images" : undefined}
                      src={path}
                      title={t("OHIF diagnostic imaging viewer")}
                      data-testid="viewer-frame"
                      referrerPolicy="same-origin"
                      allow="fullscreen"
                      onLoad={() => setFrameLoaded(true)}
                    />
                  )}
                  {canAttach &&
                    session &&
                    selected &&
                    canViewNativeStudy(selected) &&
                    !busy && (
                      <ReportImage
                        key={session.id}
                        frame={frame}
                        session={session}
                        studyId={selected.id}
                        order={data.service_request}
                        showReport={
                          renderReport ? () => setWriting(true) : undefined
                        }
                        activeReportId={reportId}
                        insert={
                          renderReport && !incoming
                            ? (figure) => {
                                selectReport(figure.reportId);
                                setIncoming(figure);
                                setWriting(true);
                              }
                            : undefined
                        }
                      />
                    )}
                  {!selected || !canViewNativeStudy(selected) ? (
                    <p role="status">{t("Images unavailable")}</p>
                  ) : (
                    !frameLoaded && (
                      <p role="status">
                        <LoaderCircle
                          className="motion-safe:animate-spin"
                          aria-hidden="true"
                          size={18}
                        />
                        {t("Loading workstation…")}
                      </p>
                    )
                  )}
                </section>
              </ReadingPane>
            ) : (
              <>
                <div className="ci-native-controls">
                  {selected && data.studies.length === 1 ? (
                    <p className="flex-1 text-sm font-medium wrap-anywhere">
                      <StudyLabel study={selected} />
                    </p>
                  ) : data.studies.length ? (
                    <div className="space-y-1.5 min-w-0 flex-1">
                      <Label htmlFor={studyInputId}>{t("Study")}</Label>
                      <Select
                        value={selected?.id ?? ""}
                        onValueChange={setSelectedId}
                        disabled={busy}
                      >
                        <SelectTrigger
                          id={studyInputId}
                          aria-label={t("Study")}
                        >
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          {data.studies.map((study) => (
                            <SelectItem key={study.id} value={study.id}>
                              <StudyLabel study={study} showStatus />
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </div>
                  ) : (
                    <p className="flex-1 text-sm text-muted-foreground">
                      {t("Refresh after the transfer finishes.")}
                    </p>
                  )}
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={images.isFetching || busy}
                    onClick={() => void images.refetch()}
                  >
                    <RefreshCw aria-hidden="true" />
                    {t("Refresh")}
                  </Button>
                  {selected && (
                    <Button
                      size="sm"
                      disabled={!canViewNativeStudy(selected) || busy}
                      onClick={() => launch.mutate(selected)}
                      data-testid="native-open-study"
                    >
                      {t("Open images")}
                    </Button>
                  )}
                </div>
                {selected && !canViewNativeStudy(selected) && (
                  <ImageAvailability studies={[selected]} />
                )}
                {!data.studies.length && (
                  <Empty
                    title="No images linked yet"
                    description="Images sent for this clinical order will appear here after they are received and matched."
                  />
                )}
              </>
            )}
            <footer className="ci-viewer-footer">
              {selected &&
                canViewNativeStudy(selected) &&
                selected.acquisition_completeness !== "confirmed" && (
                  <p
                    className="ci-acquisition-warning"
                    title={t(
                      "Check that all expected images are present before reporting.",
                    )}
                  >
                    <CircleAlert aria-hidden="true" size={15} />
                    {t("Acquisition completeness unconfirmed")}
                  </p>
                )}
              {selected ? (
                <ProcedureLink
                  key={selected.id}
                  data={data}
                  study={selected}
                  serviceRequestId={serviceRequestId}
                  refresh={() => void images.refetch()}
                  disabled={busy || images.isFetching}
                  viewing={viewing}
                />
              ) : (
                !session && <ProcedureRecordingLink data={data} />
              )}
            </footer>
          </>
        ) : null}
        {launch.error && <ErrorState error={launch.error} />}
        {end.error && <ErrorState error={end.error} />}
      </DialogContent>
    </Dialog>
  );
}

function SessionTimer({ expiresAt }: { expiresAt: string }) {
  const { t } = useImaging();
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const seconds = Math.ceil((Date.parse(expiresAt) - now) / 1000);
  const remaining =
    seconds > 0
      ? `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`
      : t("Session expired");
  return (
    <time
      dateTime={expiresAt}
      title={`${t("Session expires")} · ${formatClinicalDate(expiresAt)}`}
      className="ci-session-timer"
      data-expiring={seconds <= 60}
    >
      <Clock3 size={15} aria-hidden="true" />
      {remaining}
    </time>
  );
}

function ProcedureRecordingLink({ data }: { data: NativeRequestImages }) {
  const { t } = useImaging();
  const path = nativeProcedurePath(data);
  if (path && !data.permissions.can_associate_procedure) return null;
  return path ? (
    <a
      className={buttonVariants({ variant: "ghost", size: "xs" })}
      href={path}
      target="_blank"
      rel="noopener noreferrer"
    >
      {t("Record procedure in CARE")}
      <ExternalLink aria-hidden="true" />
    </a>
  ) : (
    <p className="text-sm text-muted-foreground">
      {t("An encounter is required to record a procedure in CARE.")}
    </p>
  );
}

function ProcedureLink({
  data,
  study,
  serviceRequestId,
  refresh,
  disabled,
  viewing,
}: {
  data: NativeRequestImages;
  study: NativeStudy;
  serviceRequestId: string;
  refresh: () => void;
  disabled: boolean;
  viewing: boolean;
}) {
  const { t } = useImaging();
  const [choice, setChoice] = useState("");
  const procedures = sameEncounterProcedures(data);
  const associate = useScopedImagingMutation({
    mutationFn: () =>
      request(
        imagingPath(
          `native/service-requests/${segment(serviceRequestId)}/studies/${segment(study.id)}/procedure/`,
        ),
        {
          method: "POST",
          body: { procedure_id: choice },
        },
      ),
    onSuccess: refresh,
  });
  const linkedId = data.associations.find(
    (association) => association.study_id === study.id,
  )?.procedure_id;
  const linked = procedures.find((procedure) => procedure.id === linkedId);
  // A redacted association cannot establish that no Procedure exists.
  if (!data.permissions.can_associate_procedure && !linked) return null;
  return (
    <section className="ci-procedure-strip" aria-label={t("Procedure")}>
      {linked ? (
        <p className="ci-procedure-linked">
          <Link2 size={16} aria-hidden="true" />
          <span>
            <strong>{linked.code.display || linked.code.code}</strong> ·{" "}
            {t(linked.status.replaceAll("_", " "))}
          </span>
        </p>
      ) : (
        data.service_request.encounter_id && (
          <div className="ci-procedure-actions">
            <Select
              value={
                procedures.some((procedure) => procedure.id === choice)
                  ? choice
                  : ""
              }
              onValueChange={setChoice}
              disabled={disabled || associate.isPending || !procedures.length}
            >
              <SelectTrigger
                size="sm"
                aria-label={t("Recorded procedure")}
                title={t(
                  "Link this study to a recorded procedure from the same encounter.",
                )}
              >
                <SelectValue placeholder={t("Select a procedure")} />
              </SelectTrigger>
              <SelectContent
                className={viewing ? "ci-viewer-options" : undefined}
              >
                {procedures.map((procedure) => (
                  <SelectItem key={procedure.id} value={procedure.id}>
                    {procedure.code.display || procedure.code.code} ·{" "}
                    {t(procedure.status.replaceAll("_", " "))}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Button
              size="icon-xs"
              variant="ghost"
              title={t("Refresh procedures")}
              aria-label={t("Refresh procedures")}
              onClick={refresh}
              disabled={disabled || associate.isPending}
            >
              <RefreshCw aria-hidden="true" />
            </Button>
            <Button
              size="xs"
              variant="outline"
              disabled={
                !procedures.some((procedure) => procedure.id === choice) ||
                disabled ||
                associate.isPending
              }
              onClick={() => associate.mutate()}
            >
              <Link2 aria-hidden="true" />
              {associate.isPending ? t("Linking…") : t("Link procedure")}
            </Button>
          </div>
        )
      )}
      <ProcedureRecordingLink data={data} />
      {associate.isSuccess && (
        <p role="status" className="sr-only">
          {t("Procedure linked")}
        </p>
      )}
      {associate.error && <ErrorState error={associate.error} />}
    </section>
  );
}
