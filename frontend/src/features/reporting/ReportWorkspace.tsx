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
            <h3>{t("Linked images")}</h3>
            {available.length > 1 && (
              <select
                aria-label={t("Study for interpretation")}
                className="ci-select"
                value={studyId}
                disabled={!!pendingLink || save.isPending || amend.isPending}
                onChange={(e) => setStudyId(e.target.value)}
              >
                {available.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.modality} · {s.instance_count} {t("instances")}
                  </option>
                ))}
              </select>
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
        <section
          className="ci-panel ci-report-editor"
          aria-label={t("Report workspace")}
        >
          <div className="ci-report-subhead">
            <h3>
              <FileCheck2 size={18} />
              {t("Clinical report")}
            </h3>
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
            <label>
              {t("Report version")}
              <select
                className="ci-select"
                aria-label={t("Report version")}
                value={activeId}
                disabled={!!pendingLink || save.isPending || amend.isPending}
                onChange={(e) => {
                  if (
                    !dirty ||
                    window.confirm(t("Discard unsaved report changes?"))
                  ) {
                    setDirty(false);
                    setActiveId(e.target.value);
                  }
                }}
              >
                {versions.map((r) => (
                  <option value={r.id} key={r.id}>
                    {t("Revision")} {r.revision ?? 1} · {t(r.status)}
                  </option>
                ))}
              </select>
            </label>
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
              <label>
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
              </label>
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
                    onClick={() => {
                      if (
                        window.confirm(
                          t(
                            "Finalize this report? Final content will be locked; later changes require an amendment.",
                          ),
                        )
                      )
                        save.mutate(true);
                    }}
                  >
                    <FileCheck2 size={16} />
                    {t("Finalize report")}
                  </Button>
                </div>
              )}
            </form>
          )}
          {amendOpen && (
            <form
              className="ci-amend-form"
              onSubmit={(e) => {
                e.preventDefault();
                amend.mutate();
              }}
            >
              <label>
                {t("Amendment reason")}
                <Input
                  aria-label={t("Amendment reason")}
                  required
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  maxLength={1000}
                />
              </label>
              <div className="ci-row-actions">
                <Button
                  type="submit"
                  size="sm"
                  disabled={
                    !canWriteReport || amend.isPending || !reason.trim()
                  }
                >
                  {t("Create amendment")}
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => setAmendOpen(false)}
                >
                  {t("Cancel")}
                </Button>
              </div>
            </form>
          )}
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
        </section>
      </div>
    </>
  );
}
