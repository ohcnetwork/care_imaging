import { useEffect, useId, useRef, useState } from "react";
import { ExternalLink, RefreshCw, ScanLine } from "lucide-react";
import {
  useImaging,
  useImagingQuery,
  useScopedImagingMutation,
} from "../../context";
import {
  ImagingAPIError,
  imagingPath,
  request,
  safeViewerPath,
  segment,
} from "../../api/client";
import {
  canViewNativeStudy,
  nativeProcedurePath,
  sameEncounterProcedures,
  type NativeRequestImages,
  type NativeStudy,
} from "../../api/native";
import type { ViewerSession } from "../../api/types";
import { Button, buttonVariants } from "../../components/ui/button";
import {
  Dialog,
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
import { DateTime, Empty, ErrorState, Status } from "../../components/Common";
import { cn } from "../../lib/utils";

const revoke = (session: ViewerSession) =>
  request(imagingPath(`viewer-sessions/${segment(session.id)}/revoke/`), {
    method: "POST",
    body: {},
  });

/** The native report form remains mounted while a scoped study is viewed. */
export function ServiceRequestImages({
  serviceRequestId,
}: {
  serviceRequestId: string;
}) {
  const { t } = useImaging();
  const [open, setOpen] = useState(false);
  const images = useImagingQuery<NativeRequestImages>(
    `native/service-requests/${segment(serviceRequestId)}/images/`,
  );
  if (
    images.isPending ||
    (images.error instanceof ImagingAPIError && images.error.status === 404)
  )
    return null;
  return (
    <div className="ci-native-action">
      <Button
        size="sm"
        variant="outline"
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
        images={images}
      />
    </div>
  );
}

function NativeImagesDialog({
  open,
  onClose,
  serviceRequestId,
  images,
}: {
  open: boolean;
  onClose: () => void;
  serviceRequestId: string;
  images: ReturnType<typeof useImagingQuery<NativeRequestImages>>;
}) {
  const { t } = useImaging();
  const [selectedId, setSelectedId] = useState("");
  const [session, setSession] = useState<ViewerSession | null>(null);
  const sessionRef = useRef<ViewerSession | null>(null);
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
        await revoke(sessionRef.current);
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
        void revoke(next).catch(() => undefined);
        return;
      }
      setSelectedId(study.id);
      setViewerSession(next);
    },
  });
  const end = useScopedImagingMutation({
    mutationFn: async (close: boolean) => {
      if (sessionRef.current) await revoke(sessionRef.current);
      setViewerSession(null);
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
      data?.studies.length === 1 &&
      canViewNativeStudy(data.studies[0]) &&
      !session &&
      !busy
    ) {
      autoLaunched.current = true;
      launchStudy(data.studies[0]);
    }
  }, [open, data, session, busy, launchStudy]);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      // A host navigation can unmount this slot without a Dialog close event.
      // Revoke the last known grant; server expiry still bounds interrupted requests.
      if (sessionRef.current)
        void revoke(sessionRef.current).catch(() => undefined);
    };
  }, []);
  const path = session
    ? safeViewerPath(session.launch_path, window.location.origin)
    : null;
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) close();
      }}
    >
      <DialogContent className="ci-native-dialog" showCloseButton={!busy}>
        <DialogHeader>
          <DialogTitle>{t("View images")}</DialogTitle>
          <DialogDescription>
            {data
              ? `${data.service_request.patient.name} · ${data.service_request.title}`
              : t("Images linked to this clinical order")}
          </DialogDescription>
        </DialogHeader>
        <div className="ci-native-body">
          {images.isLoading ? (
            <p role="status">{t("Loading images…")}</p>
          ) : images.error ? (
            <ErrorState
              error={images.error}
              retry={() => void images.refetch()}
            />
          ) : data ? (
            <>
              <div className="ci-native-controls">
                <div className="space-y-1.5 min-w-0 flex-1">
                  <Label htmlFor={studyInputId}>{t("Study")}</Label>
                  {data.studies.length ? (
                    <Select
                      value={selected?.id ?? ""}
                      onValueChange={setSelectedId}
                      disabled={!!session || busy}
                    >
                      <SelectTrigger id={studyInputId} aria-label={t("Study")}>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {data.studies.map((study) => (
                          <SelectItem key={study.id} value={study.id}>
                            {study.description || t("Imaging study")} ·{" "}
                            {study.modality || t("Modality not recorded")} ·{" "}
                            {study.instance_count} {t("instances")}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  ) : (
                    <p className="text-sm text-muted-foreground">
                      {t("No images linked yet")}
                    </p>
                  )}
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={images.isFetching || busy || !!session}
                  onClick={() => void images.refetch()}
                >
                  <RefreshCw aria-hidden="true" />
                  {t("Refresh")}
                </Button>
                {!session && selected && (
                  <Button
                    size="sm"
                    disabled={!canViewNativeStudy(selected) || busy}
                    onClick={() => launch.mutate(selected)}
                    data-testid="native-open-study"
                  >
                    {launch.isPending ? t("Opening images…") : t("Open images")}
                  </Button>
                )}
              </div>
              {selected && !session && (
                <p className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
                  <Status value={selected.availability} />
                  {!canViewNativeStudy(selected) &&
                    t(
                      selected.availability === "quarantined"
                        ? "Patient matching needs review before images can be opened."
                        : "Images will be available after they are received and matched.",
                    )}
                </p>
              )}
              {selected?.acquisition_completeness === "unconfirmed" && (
                <p className="text-sm text-muted-foreground">
                  {t("Images received; acquisition completeness unconfirmed")}
                </p>
              )}
              {!data.studies.length && (
                <Empty
                  title="No images linked yet"
                  description="Images sent for this clinical order will appear here after they are received and matched."
                />
              )}
              {path && (
                <section
                  className="ci-native-viewer"
                  aria-label={t("Image viewer")}
                >
                  <div className="ci-native-viewer-toolbar">
                    <span className="text-sm">
                      {t("Session expires")}:{" "}
                      <DateTime value={session?.expires_at} />
                    </span>
                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        size="xs"
                        variant="outline"
                        disabled={busy || !selected}
                        onClick={() => {
                          if (selected) launch.mutate(selected);
                        }}
                      >
                        {t("Renew session")}
                      </Button>
                      <Button
                        size="xs"
                        variant="outline"
                        disabled={busy}
                        onClick={() => end.mutate(false)}
                      >
                        {t("End session")}
                      </Button>
                      <a
                        className={buttonVariants({
                          size: "xs",
                          variant: "outline",
                        })}
                        href={path}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        {t("Open in new tab")}
                        <ExternalLink aria-hidden="true" />
                      </a>
                    </div>
                  </div>
                  <iframe
                    key={session?.id}
                    src={path}
                    title={t("OHIF diagnostic imaging viewer")}
                    data-testid="viewer-frame"
                    referrerPolicy="same-origin"
                    allow="fullscreen"
                    onLoad={() => setFrameLoaded(true)}
                  />
                  {!frameLoaded && (
                    <p role="status" className="p-2 text-sm">
                      {t("Loading workstation…")}
                    </p>
                  )}
                </section>
              )}
              {selected && (
                <ProcedureLink
                  key={selected.id}
                  data={data}
                  study={selected}
                  serviceRequestId={serviceRequestId}
                  refresh={() => void images.refetch()}
                  disabled={busy}
                />
              )}
              {!selected && <ProcedureRecordingLink data={data} />}
            </>
          ) : null}
          {launch.error && <ErrorState error={launch.error} />}
          {end.error && <ErrorState error={end.error} />}
        </div>
      </DialogContent>
    </Dialog>
  );
}

function ProcedureRecordingLink({ data }: { data: NativeRequestImages }) {
  const { t } = useImaging();
  const path = nativeProcedurePath(data);
  if (path && !data.permissions.can_associate_procedure) return null;
  return path ? (
    <a
      className={cn(
        buttonVariants({ variant: "outline", size: "sm" }),
        "w-fit",
      )}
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
}: {
  data: NativeRequestImages;
  study: NativeStudy;
  serviceRequestId: string;
  refresh: () => void;
  disabled: boolean;
}) {
  const { t } = useImaging();
  const [choice, setChoice] = useState("");
  const procedures = sameEncounterProcedures(data);
  const inputId = useId();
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
    <section className="border-t pt-4 space-y-3" aria-label={t("Procedure")}>
      {linked ? (
        <p className="text-sm">
          <strong>{t("Procedure")}: </strong>
          {linked.code.display || linked.code.code} ·{" "}
          {t(linked.status.replaceAll("_", " "))}
        </p>
      ) : (
        <p className="text-sm text-muted-foreground">
          {t(
            data.permissions.can_associate_procedure
              ? "Link this study to a recorded procedure from the same encounter."
              : "No procedure linked",
          )}
        </p>
      )}
      {data.permissions.can_associate_procedure &&
        data.service_request.encounter_id &&
        !linked && (
          <div className="ci-native-controls">
            <div className="space-y-1.5 min-w-0 flex-1">
              <Label htmlFor={inputId}>{t("Recorded procedure")}</Label>
              <Select
                value={choice}
                onValueChange={setChoice}
                disabled={disabled || associate.isPending || !procedures.length}
              >
                <SelectTrigger
                  id={inputId}
                  aria-label={t("Recorded procedure")}
                >
                  <SelectValue placeholder={t("Select a procedure")} />
                </SelectTrigger>
                <SelectContent>
                  {procedures.map((procedure) => (
                    <SelectItem key={procedure.id} value={procedure.id}>
                      {procedure.code.display || procedure.code.code} ·{" "}
                      {t(procedure.status.replaceAll("_", " "))}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <Button
              size="sm"
              variant="outline"
              disabled={
                !procedures.some((procedure) => procedure.id === choice) ||
                disabled ||
                associate.isPending
              }
              onClick={() => associate.mutate()}
            >
              {associate.isPending ? t("Linking…") : t("Link procedure")}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={refresh}
              disabled={disabled || associate.isPending}
            >
              {t("Refresh procedures")}
            </Button>
          </div>
        )}
      <ProcedureRecordingLink data={data} />
      {associate.isSuccess && (
        <p role="status" className="text-sm">
          {t("Procedure linked")}
        </p>
      )}
      {associate.error && <ErrorState error={associate.error} />}
    </section>
  );
}
