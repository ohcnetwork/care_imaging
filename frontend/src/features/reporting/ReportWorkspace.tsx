import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "../../components/ui/dialog";
import {
  AlertDialog,
  AlertDialogContent,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogDescription,
  AlertDialogFooter,
} from "../../components/ui/alert-dialog";
import { SubsectionTitle } from "../../components/ui/typography";
import { Label } from "../../components/ui/label";
import { Card } from "../../components/ui/card";
import { SelectField } from "../../components/SelectField";
import { useScopedImagingMutation as useMutation } from "../../context";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useBlocker } from "@tanstack/react-router";
import { ArrowLeft, FileCheck2, Save, ShieldCheck } from "lucide-react";
import { useImaging, useImagingQuery } from "../../context";
import { imagingPath, reportRoot, request, segment } from "../../api/client";
import type { Order, Page, Report } from "../../api/types";
import { hasOrderPermission } from "../../api/permissions";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Textarea } from "../../components/ui/textarea";
import {
  CoreOrderLink,
  DateTime,
  Empty,
  ErrorState,
  Loading,
  PathLink,
  Status,
} from "../../components/Common";
import { Viewer } from "../studies/Studies";

export function ReportWorkspace({
  facilityId,
  orderId,
}: {
  facilityId: string;
  orderId: string;
}) {
  const order = useImagingQuery<Order>(`orders/${segment(orderId)}/`);
  if (order.isLoading) return <Loading />;
  if (order.error)
    return (
      <ErrorState error={order.error} retry={() => void order.refetch()} />
    );
  if (!order.data) return null;
  return (
    <ReportEditor key={orderId} facilityId={facilityId} order={order.data} />
  );
}

function ReportEditor({
  facilityId,
  order,
}: {
  facilityId: string;
  order: Order;
}) {
  const { t, key, config } = useImaging();
  const canWriteReport = hasOrderPermission(
    order,
    config?.permissions,
    "can_write_diagnostic_report",
  );
  const cache = useQueryClient();
  const available = useMemo(
    () => order.studies.filter((s) => s.availability === "available"),
    [order.studies],
  );
  const [studyId, setStudyId] = useState(available[0]?.id ?? "");
  useEffect(() => {
    if (!studyId && available.length) setStudyId(available[0].id);
  }, [studyId, available]);
  const [activeId, setActiveId] = useState(order.report?.id ?? "");
  const [conclusion, setConclusion] = useState("");
  const [dirty, setDirty] = useState(false);
  const [reason, setReason] = useState("");
  const [amendOpen, setAmendOpen] = useState(false);
  const [finalizeOpen, setFinalizeOpen] = useState(false);
  const [pendingVersion, setPendingVersion] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const [pendingLink, setPendingLink] = useState<{
    report: Report;
    studyId: string;
  } | null>(null);
  const root = reportRoot(order.patient.id);
  const reports = useQuery({
    queryKey: [
      ...key,
      "core-reports",
      order.patient.id,
      order.service_request_id,
    ],
    queryFn: ({ signal }) =>
      request<Page<Report & { service_request?: { id: string } }>>(
        `${root}?service_request=${segment(order.service_request_id)}&limit=100`,
        { signal },
      ),
    meta: { persist: false },
  });
  const report = useQuery({
    queryKey: [...key, "core-report", order.patient.id, activeId],
    queryFn: ({ signal }) =>
      request<Report>(`${root}${segment(activeId)}/`, { signal }),
    enabled: !!activeId,
    meta: { persist: false },
  });
  const versions = useMemo(
    () =>
      reports.data?.results.filter(
        (r) => r.service_request?.id === order.service_request_id,
      ) ?? [],
    [reports.data, order.service_request_id],
  );
  useEffect(() => {
    if (!activeId && versions.length)
      setActiveId(
        [...versions].sort((a, b) => (b.revision ?? 1) - (a.revision ?? 1))[0]
          .id,
      );
  }, [activeId, versions]);
  useEffect(() => {
    if (report.data && !dirty) setConclusion(report.data.conclusion ?? "");
  }, [report.data, dirty]);
  const shouldBlockFn = useCallback(
    () =>
      !window.confirm(
        t("You have unsaved report changes. Leave this workspace?"),
      ),
    [t],
  );
  useBlocker({ shouldBlockFn, enableBeforeUnload: true, disabled: !dirty });
  const invalidate = () => {
    void cache.invalidateQueries({ queryKey: key });
  };
  async function linkReport(saved: Report, targetStudyId = studyId) {
    if (targetStudyId)
      await request(
        imagingPath(`studies/${segment(targetStudyId)}/report-links/`),
        {
          method: "POST",
          body: { report_id: saved.id },
        },
      );
    return saved;
  }
  function acceptSavedContent(saved: Report) {
    // Retain the real core ID even if the subsequent provenance request fails.
    setActiveId(saved.id);
    setFinalizeOpen(false);
    setDirty(false);
    setConclusion(saved.conclusion ?? "");
    cache.setQueryData(
      [...key, "core-report", order.patient.id, saved.id],
      saved,
    );
    if (studyId) setPendingLink({ report: saved, studyId });
    setMessage(t("Report content saved in CARE. Recording its study link…"));
  }
  const save = useMutation({
    mutationFn: async (final: boolean) => {
      const current = report.data;
      const body = {
        ...(current
          ? { id: current.id }
          : { service_request: order.service_request_id }),
        status: final ? "final" : "preliminary",
        category: current?.category ?? {
          system: "http://terminology.hl7.org/CodeSystem/v2-0074",
          code: "RAD",
          display: "Radiology",
        },
        code: current?.code ?? undefined,
        note: current?.note ?? undefined,
        conclusion,
      };
      // Link a new preliminary report before finalizing so server-side validators see its provenance.
      if (!current && final)
        throw new Error(t("Save a draft before finalizing the report."));
      if (!current) {
        const latest = await request<Page<Report>>(
          `${root}?service_request=${segment(order.service_request_id)}&limit=1`,
        );
        if (latest.count)
          throw new Error(
            t(
              "A clinical report now exists. Reload to review its current version before saving.",
            ),
          );
      }
      const saved = await request<Report>(
        current ? `${root}${segment(current.id)}/` : root,
        { method: current ? "PUT" : "POST", body },
      );
      acceptSavedContent(saved);
      await linkReport(saved);
      setPendingLink(null);
      return saved;
    },
    onSuccess: (saved) => {
      setActiveId(saved.id);
      setDirty(false);
      cache.setQueryData(
        [...key, "core-report", order.patient.id, saved.id],
        saved,
      );
      setMessage(
        t(
          saved.status === "final"
            ? "Report finalized in CARE"
            : "Draft saved in CARE",
        ),
      );
      invalidate();
    },
  });
  const amend = useMutation({
    mutationFn: () =>
      request<Report>(`${root}${segment(activeId)}/amend/`, {
        method: "POST",
        body: { reason, kind: "amended" },
      }),
    onSuccess: async (saved) => {
      acceptSavedContent(saved);
      setAmendOpen(false);
      setReason("");
      await linkReport(saved);
      setPendingLink(null);
      setActiveId(saved.id);
      setConclusion(saved.conclusion ?? "");
      setDirty(false);
      setAmendOpen(false);
      setReason("");
      setMessage(
        t("Amendment draft created. The prior final report is preserved."),
      );
      invalidate();
    },
  });
  const retryLink = useMutation({
    mutationFn: () =>
      pendingLink
        ? linkReport(pendingLink.report, pendingLink.studyId)
        : Promise.reject(new Error(t("No pending study link"))),
    onSuccess: () => {
      setPendingLink(null);
      save.reset();
      amend.reset();
      setMessage(t("Study link recorded in CARE"));
      invalidate();
    },
  });
  const final = report.data?.status === "final";
  return (
    <>
      <PathLink
        className="ci-back"
        to={`/facility/${facilityId}/imaging/radiologist`}
      >
        <ArrowLeft size={15} />
        {t("Radiologist worklist")}
      </PathLink>
      <div className="ci-report-heading">
        <div>
          <h2>{order.patient.name}</h2>
          <p>
            {order.procedure} ·{" "}
            <span className="ci-mono">{order.accession}</span>
          </p>
        </div>
        <CoreOrderLink
          facilityId={facilityId}
          requestId={order.service_request_id}
        />
      </div>
      <div className="ci-report-layout">
        <div className="ci-report-images">
          <div className="ci-report-subhead">
            <SubsectionTitle>{t("Linked images")}</SubsectionTitle>
            {available.length > 1 && (
              <SelectField
                aria-label={t("Study for interpretation")}
                className="w-full"
                value={studyId}
                disabled={!!pendingLink || save.isPending || amend.isPending}
                onValueChange={(value) => setStudyId(value)}
              >
                {available.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.modality} · {s.instance_count} {t("instances")}
                  </option>
                ))}
              </SelectField>
            )}
          </div>
          {studyId ? (
            <Viewer key={studyId} studyId={studyId} compact />
          ) : (
            <Empty
              title="No available study to interpret"
              description="Complete import and reconciliation before opening images. Availability and QC are reviewed separately."
            />
          )}
        </div>
        <Card
          className="ci-panel ci-report-editor"
          role="region"
          aria-label={t("Report workspace")}
        >
          <div className="ci-report-subhead">
            <SubsectionTitle>
              <FileCheck2 size={18} />
              {t("Clinical report")}
            </SubsectionTitle>
            {report.data && <Status value={report.data.status} />}
          </div>
          <p className="ci-muted">
            {t("Review and save the clinical interpretation.")}
          </p>
          {!canWriteReport && (
            <p className="ci-callout">
              {t("You have read-only access to this report.")}
            </p>
          )}
          {versions.length > 0 && (
            <Label className="ci-form-label">
              {t("Report version")}
              <SelectField
                className="w-full"
                aria-label={t("Report version")}
                value={activeId}
                disabled={!!pendingLink || save.isPending || amend.isPending}
                onValueChange={(value) => {
                  if (dirty) setPendingVersion(value);
                  else setActiveId(value);
                }}
              >
                {versions.map((r) => (
                  <option value={r.id} key={r.id}>
                    {t("Revision")} {r.revision ?? 1} · {t(r.status)}
                  </option>
                ))}
              </SelectField>
            </Label>
          )}
          {report.isLoading && activeId ? (
            <Loading />
          ) : report.error ? (
            <ErrorState error={report.error} />
          ) : (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                save.mutate(false);
              }}
            >
              {report.data?.supersedes && (
                <div className="ci-callout">
                  <strong>{t("Amendment draft")}</strong>
                  <p>{report.data.amendment_reason}</p>
                </div>
              )}
              <Label className="ci-form-label">
                {t("Conclusion")}
                <Textarea
                  aria-label={t("Conclusion")}
                  data-testid="report-conclusion"
                  className="ci-report-textarea"
                  placeholder={t("Clinical findings and impression…")}
                  value={conclusion}
                  onChange={(e) => {
                    setConclusion(e.target.value);
                    setDirty(true);
                  }}
                  readOnly={
                    !canWriteReport ||
                    final ||
                    save.isPending ||
                    amend.isPending
                  }
                  required
                />
              </Label>
              <p className="ci-fineprint">
                {t(
                  "Plain text conclusion. Structured observations remain in the existing CARE report workflow.",
                )}
              </p>
              {final ? (
                <div className="ci-final-record">
                  <ShieldCheck size={18} />
                  <div>
                    <strong>{t("Final content is locked")}</strong>
                    <p>
                      {t("Finalized")}:{" "}
                      <DateTime value={report.data?.finalized_at} />
                    </p>
                    <p>
                      {report.data?.finalized_by?.name ||
                        [
                          report.data?.finalized_by?.prefix,
                          report.data?.finalized_by?.first_name,
                          report.data?.finalized_by?.last_name,
                        ]
                          .filter(Boolean)
                          .join(" ") ||
                        report.data?.finalized_by?.username}
                    </p>
                    <Button
                      variant="outline"
                      size="sm"
                      type="button"
                      disabled={
                        !canWriteReport || !!pendingLink || amend.isPending
                      }
                      onClick={() => setAmendOpen(true)}
                    >
                      {t("Amend report")}
                    </Button>
                  </div>
                </div>
              ) : (
                <div className="ci-report-actions">
                  <Button
                    variant="outline"
                    type="submit"
                    disabled={
                      !canWriteReport ||
                      save.isPending ||
                      !!pendingLink ||
                      reports.isLoading ||
                      !!reports.error ||
                      (!!activeId && !report.data) ||
                      !conclusion.trim()
                    }
                  >
                    <Save size={16} />
                    {save.isPending ? t("Saving…") : t("Save draft")}
                  </Button>
                  <Button
                    type="button"
                    disabled={
                      !canWriteReport ||
                      !report.data ||
                      !available.length ||
                      save.isPending ||
                      !!pendingLink ||
                      !conclusion.trim()
                    }
                    onClick={() => setFinalizeOpen(true)}
                  >
                    <FileCheck2 size={16} />
                    {t("Finalize report")}
                  </Button>
                </div>
              )}
            </form>
          )}
          <Dialog
            open={amendOpen}
            onOpenChange={(open) => {
              if (!amend.isPending) setAmendOpen(open);
            }}
          >
            <DialogContent>
              <DialogHeader>
                <DialogTitle>{t("Amend report")}</DialogTitle>
                <DialogDescription>
                  {t(
                    "Final reports are preserved. Changes create a new report version.",
                  )}
                </DialogDescription>
              </DialogHeader>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  amend.mutate();
                }}
              >
                <div className="pb-4">
                  <Label className="ci-form-label">
                    {t("Amendment reason")}
                    <Input
                      aria-label={t("Amendment reason")}
                      required
                      value={reason}
                      onChange={(e) => setReason(e.target.value)}
                      maxLength={1000}
                    />
                  </Label>
                  {amend.error && <ErrorState error={amend.error} />}
                </div>
                <DialogFooter>
                  <Button
                    type="button"
                    variant="outline"
                    disabled={amend.isPending}
                    onClick={() => setAmendOpen(false)}
                  >
                    {t("Cancel")}
                  </Button>
                  <Button
                    type="submit"
                    disabled={
                      !canWriteReport || amend.isPending || !reason.trim()
                    }
                  >
                    {t("Create amendment")}
                  </Button>
                </DialogFooter>
              </form>
            </DialogContent>
          </Dialog>
          <AlertDialog
            open={finalizeOpen}
            onOpenChange={(open) => {
              if (!save.isPending) setFinalizeOpen(open);
            }}
          >
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>{t("Finalize report")}</AlertDialogTitle>
                <AlertDialogDescription>
                  {t(
                    "Finalize this report? Final content will be locked; later changes require an amendment.",
                  )}
                </AlertDialogDescription>
              </AlertDialogHeader>
              {save.error && (
                <div className="px-4 md:px-6">
                  <ErrorState error={save.error} />
                </div>
              )}
              <AlertDialogFooter>
                <Button
                  type="button"
                  variant="outline"
                  disabled={save.isPending}
                  onClick={() => setFinalizeOpen(false)}
                >
                  {t("Cancel")}
                </Button>
                <Button
                  type="button"
                  disabled={!canWriteReport || save.isPending || !!pendingLink}
                  onClick={() => save.mutate(true)}
                >
                  {save.isPending ? t("Saving…") : t("Finalize report")}
                </Button>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
          <AlertDialog
            open={pendingVersion !== null}
            onOpenChange={(open) => {
              if (!open) setPendingVersion(null);
            }}
          >
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>
                  {t("Discard unsaved report changes?")}
                </AlertDialogTitle>
                <AlertDialogDescription>
                  {t(
                    "Your unsaved conclusion will be discarded when you open another report version.",
                  )}
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setPendingVersion(null)}
                >
                  {t("Cancel")}
                </Button>
                <Button
                  type="button"
                  variant="destructive"
                  onClick={() => {
                    if (pendingVersion) {
                      setDirty(false);
                      setActiveId(pendingVersion);
                    }
                    setPendingVersion(null);
                  }}
                >
                  {t("Discard changes")}
                </Button>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
          {(save.error || amend.error || reports.error || retryLink.error) && (
            <ErrorState
              error={
                save.error || amend.error || reports.error || retryLink.error
              }
            />
          )}
          {pendingLink && (
            <div className="ci-callout">
              <div>
                <strong>
                  {t(
                    "Report content is saved; its study link needs attention.",
                  )}
                </strong>
                <p>
                  {t(
                    "Retry the provenance link without creating or finalizing another report.",
                  )}
                </p>
                <Button
                  variant="outline"
                  size="sm"
                  type="button"
                  disabled={
                    !canWriteReport ||
                    save.isPending ||
                    amend.isPending ||
                    retryLink.isPending
                  }
                  onClick={() => retryLink.mutate()}
                >
                  {t("Retry study link")}
                </Button>
              </div>
            </div>
          )}
          <p role="status" className="ci-success">
            {message}
          </p>
          <div className="ci-report-note">
            <ShieldCheck size={15} />
            <p>
              {t(
                "Final reports are preserved. Changes create a new report version.",
              )}
            </p>
          </div>
        </Card>
      </div>
    </>
  );
}
