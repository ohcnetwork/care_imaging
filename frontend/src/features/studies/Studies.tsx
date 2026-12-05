import { buttonVariants } from "../../components/ui/button";
import { cn } from "../../lib/utils";
import { SubsectionTitle } from "../../components/ui/typography";
import { Label } from "../../components/ui/label";
import { Card } from "../../components/ui/card";
import { useScopedImagingMutation as useMutation } from "../../context";
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  ArrowRight,
  ExternalLink,
  FileImage,
  ShieldCheck,
} from "lucide-react";
import { useImaging, useImagingQuery } from "../../context";
import {
  imagingPath,
  request,
  safeViewerPath,
  segment,
} from "../../api/client";
import type { Page, Study, ViewerSession } from "../../api/types";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import {
  DateTime,
  Empty,
  ErrorState,
  Heading,
  Loading,
  PathLink,
  Status,
} from "../../components/Common";

export function Studies({ facilityId }: { facilityId: string }) {
  const { t } = useImaging();
  const [search, setSearch] = useState("");
  const [term, setTerm] = useState("");
  const [offset, setOffset] = useState(0);
  const params = new URLSearchParams({
    facility: facilityId,
    limit: "20",
    offset: String(offset),
  });
  if (term) params.set("search_text", term);
  const studies = useImagingQuery<Page<Study>>(`studies/?${params}`);
  return (
    <>
      <Heading
        title="Study library"
        description="Acquired imaging studies and archive availability, linked to the authorized clinical record."
      />
      <Card className="ci-panel">
        <form
          className="ci-toolbar"
          onSubmit={(e) => {
            e.preventDefault();
            setTerm(search);
            setOffset(0);
          }}
        >
          <Input
            aria-label={t("Search studies")}
            placeholder={t("Search patient, accession, study…")}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <Button type="submit" variant="outline" size="sm">
            {t("Search")}
          </Button>
        </form>
        {studies.isLoading ? (
          <Loading />
        ) : studies.error ? (
          <ErrorState
            error={studies.error}
            retry={() => void studies.refetch()}
          />
        ) : !studies.data?.results.length ? (
          <Empty
            title="No acquired studies"
            description="An order does not create a study. Studies appear after images reach the archive."
          />
        ) : (
          <div className="ci-study-list">
            {studies.data.results.map((study) => (
              <article className="ci-study-card" key={study.id}>
                <div className="ci-modality">{study.modality || "OT"}</div>
                <div className="ci-study-identity">
                  <SubsectionTitle>{study.patient.name}</SubsectionTitle>
                  <p>{study.description || t("Imaging study")}</p>
                  <div className="ci-muted ci-mono">
                    {study.accession || study.study_uid}
                  </div>
                </div>
                <div className="ci-study-summary">
                  <Status value={study.availability} />
                  <p>
                    {study.instance_count} {t("instances")} ·{" "}
                    {study.series_count ?? "—"} {t("series")}
                  </p>
                  <DateTime
                    value={
                      study.acquired_at ||
                      study.acquisition_date ||
                      study.created_at
                    }
                  />
                </div>
                <PathLink
                  className={cn(
                    buttonVariants({ variant: "outline", size: "sm" }),
                    "ci-open-study",
                  )}
                  data-testid={`study-link-${study.id}`}
                  to={`/facility/${facilityId}/imaging/studies/${study.id}`}
                >
                  {t("Open study")}
                  <ArrowRight size={17} />
                </PathLink>
              </article>
            ))}
          </div>
        )}
        {studies.data && studies.data.count > 20 && (
          <div className="ci-pagination">
            <span>
              {t("Matching studies")}: {studies.data.count}
            </span>
            <div>
              <Button
                size="sm"
                variant="outline"
                disabled={!offset}
                onClick={() => setOffset(offset - 20)}
              >
                {t("Previous")}
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={offset + 20 >= studies.data.count}
                onClick={() => setOffset(offset + 20)}
              >
                {t("Next")}
              </Button>
            </div>
          </div>
        )}
      </Card>
      <p className="ci-fineprint">
        <ShieldCheck size={14} />
        {t(
          "Study UIDs identify images. Access is checked against your CARE permissions for every request.",
        )}
      </p>
    </>
  );
}

export function Viewer({
  studyId,
  compact = false,
}: {
  studyId: string;
  compact?: boolean;
}) {
  const { t } = useImaging();
  const [session, setSession] = useState<ViewerSession | null>(null);
  const [loaded, setLoaded] = useState(false);
  const launch = useMutation({
    mutationFn: () =>
      request<ViewerSession>(
        imagingPath(`studies/${segment(studyId)}/viewer-sessions/`),
        { method: "POST", body: {} },
      ),
    onSuccess: async (data) => {
      safeViewerPath(data.launch_path, window.location.origin);
      if (session && session.id !== data.id)
        await request(
          imagingPath(`viewer-sessions/${segment(session.id)}/revoke/`),
          { method: "POST", body: {} },
        );
      setSession(data);
      setLoaded(false);
    },
  });
  const end = useMutation({
    mutationFn: () =>
      session
        ? request(
            imagingPath(`viewer-sessions/${segment(session.id)}/revoke/`),
            { method: "POST", body: {} },
          )
        : Promise.resolve(null),
    onSuccess: () => {
      setSession(null);
      setLoaded(false);
    },
  });
  const path = session
    ? safeViewerPath(session.launch_path, window.location.origin)
    : null;
  return (
    <section
      className={compact ? "ci-viewer ci-viewer-compact" : "ci-viewer"}
      aria-label={t("Image viewer")}
    >
      {path ? (
        <>
          <div className="ci-viewer-toolbar">
            <span>
              <ShieldCheck size={14} />
              {t("Study viewer")}
            </span>
            <div>
              <Button
                size="xs"
                variant="outline"
                onClick={() => launch.mutate()}
                disabled={launch.isPending}
              >
                {t("Renew session")}
              </Button>
              <Button
                size="xs"
                variant="outline"
                disabled={end.isPending || launch.isPending}
                onClick={() => end.mutate()}
              >
                {t("End session")}
              </Button>
              <a
                href={path}
                target="_blank"
                rel="noopener noreferrer"
                className="ci-viewer-external"
              >
                {t("Open in new tab")}
                <ExternalLink size={13} />
              </a>
            </div>
          </div>
          <iframe
            key={session?.id}
            data-testid="viewer-frame"
            title={t("OHIF diagnostic imaging viewer")}
            src={path}
            onLoad={() => setLoaded(true)}
            allow="fullscreen"
            referrerPolicy="same-origin"
          />
          {!loaded && <p role="status">{t("Loading workstation…")}</p>}
          <p className="ci-viewer-expiry">
            {t("Session expires")}: <DateTime value={session?.expires_at} />
          </p>
        </>
      ) : (
        <div className="ci-viewer-launch">
          <FileImage size={43} />
          <SubsectionTitle>
            {t("Images stay within your care context")}
          </SubsectionTitle>
          <p>
            {t(
              "Launch OHIF after CARE authorizes this study. Archive credentials are never sent to the browser.",
            )}
          </p>
          <Button
            onClick={() => launch.mutate()}
            disabled={launch.isPending}
            data-testid="launch-viewer"
          >
            {launch.isPending ? t("Authorizing…") : t("Launch image viewer")}
          </Button>
        </div>
      )}
      {launch.error && <ErrorState error={launch.error} />}
      {end.error && <ErrorState error={end.error} />}
    </section>
  );
}

export function StudyDetail({
  facilityId,
  studyId,
}: {
  facilityId: string;
  studyId: string;
}) {
  const { t, key } = useImaging();
  const cache = useQueryClient();
  const study = useImagingQuery<Study>(`studies/${segment(studyId)}/`);
  const [reason, setReason] = useState("");
  const [message, setMessage] = useState("");
  const action = useMutation({
    mutationFn: ({ path, body }: { path: string; body: unknown }) =>
      request(imagingPath(`studies/${segment(studyId)}/${path}/`), {
        method: "POST",
        body,
      }),
    onSuccess: () => {
      void cache.invalidateQueries({ queryKey: key });
      setMessage(t("Study updated"));
    },
  });
  if (study.isLoading) return <Loading />;
  if (study.error)
    return (
      <ErrorState error={study.error} retry={() => void study.refetch()} />
    );
  if (!study.data) return null;
  const data = study.data;
  return (
    <>
      <PathLink
        className="ci-back"
        to={`/facility/${facilityId}/imaging/studies`}
      >
        <ArrowLeft size={15} />
        {t("Study library")}
      </PathLink>
      <div className="ci-study-heading">
        <div className="ci-modality">{data.modality || "OT"}</div>
        <div>
          <h2>{data.patient.name}</h2>
          <p>{data.description || t("Imaging study")}</p>
        </div>
        <Status value={data.availability} />
      </div>
      <div className="ci-detail-facts">
        <div>
          <span>{t("Linked orders")}</span>
          <strong>{data.order_ids?.length ?? data.orders?.length ?? 0}</strong>
        </div>
        <div>
          <span>{t("Instances")}</span>
          <strong>{data.instance_count}</strong>
        </div>
        <div>
          <span>{t("Series")}</span>
          <strong>{data.series_count ?? "—"}</strong>
        </div>
        <div>
          <span>{t("Acquired")}</span>
          <strong>
            <DateTime
              value={
                data.acquired_at || data.acquisition_date || data.created_at
              }
            />
          </strong>
        </div>
      </div>
      {data.availability === "available" ? (
        <Viewer studyId={studyId} />
      ) : (
        <div className="ci-callout">
          <SubsectionTitle>
            {t("Images are not yet available for clinical viewing")}
          </SubsectionTitle>
          <p>
            {t(
              "Receipt, acquisition completeness, matching, and QC are separate checks. Review the import before making the study available.",
            )}
          </p>
        </div>
      )}
      <Card className="ci-panel ci-panel-pad">
        <Heading
          title="Study record"
          description="Archive identifiers and managed clinical links."
        />
        <dl className="ci-record">
          <dt>{t("Study Instance UID")}</dt>
          <dd className="ci-mono">{data.study_uid}</dd>
          <dt>{t("Facility")}</dt>
          <dd>{data.facility.name}</dd>
          <dt>{t("Clinical orders")}</dt>
          <dd>
            {data.orders?.length
              ? data.orders.map((order) => (
                  <PathLink
                    key={order.id}
                    to={`/facility/${facilityId}/imaging/orders/${order.id}/report`}
                    className="ci-text-link"
                  >
                    {order.accession}
                    <ArrowRight size={13} />
                  </PathLink>
                ))
              : data.order_ids?.length
                ? data.order_ids.map((id) => (
                    <PathLink
                      key={id}
                      to={`/facility/${facilityId}/imaging/orders/${id}/report`}
                      className="ci-text-link"
                    >
                      {t("Open report workspace")}
                      <ArrowRight size={13} />
                    </PathLink>
                  ))
                : t(
                    "No linked clinical order. This external study has no core report workflow.",
                  )}
          </dd>
        </dl>
        {data.availability === "receiving" && (
          <form
            className="ci-inline-form"
            onSubmit={(e) => {
              e.preventDefault();
              action.mutate({ path: "finalize", body: { reason } });
            }}
          >
            <Label className="ci-form-label">
              {t("Completeness review reason")}
              <Input
                required
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            </Label>
            <Button size="sm" type="submit" disabled={action.isPending}>
              {t("Confirm acquisition complete")}
            </Button>
          </form>
        )}
        {action.error && <ErrorState error={action.error} />}
        <p role="status" className="ci-success">
          {message}
        </p>
      </Card>
      <RetentionPanel study={data} />
    </>
  );
}

function RetentionPanel({ study }: { study: Study }) {
  const { t, key, config } = useImaging();
  const cache = useQueryClient();
  const permitted = !!config?.permissions?.can_administer_imaging;
  const holds = useImagingQuery<
    Page<{ id: string; reason: string; active: boolean; created_at: string }>
  >(`studies/${segment(study.id)}/holds/`, permitted);
  const [reason, setReason] = useState("");
  const [message, setMessage] = useState("");
  const action = useMutation({
    mutationFn: (path: string) =>
      request(imagingPath(`studies/${segment(study.id)}/${path}/`), {
        method: "POST",
        body: { reason },
      }),
    onSuccess: () => {
      setReason("");
      setMessage(t("Retention action recorded"));
      void cache.invalidateQueries({ queryKey: key });
    },
  });
  if (!permitted) return null;
  return (
    <Card className="ci-panel ci-panel-pad">
      <Heading
        title="Retention and visibility"
        description="Non-destructive study visibility and audited legal holds. No purge action is enabled."
      />
      <p className="ci-muted">
        {t(
          study.held
            ? "An active hold protects this study."
            : "No active legal hold is recorded.",
        )}
      </p>
      <Label className="ci-form-label">
        {t("Retention action reason")}
        <Input
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          required
          maxLength={1000}
        />
      </Label>
      <div className="ci-row-actions" style={{ marginTop: 14 }}>
        {study.availability === "available" && (
          <Button
            variant="outline"
            size="sm"
            disabled={!reason.trim() || action.isPending}
            onClick={() => action.mutate("archive")}
          >
            {t("Hide from clinical worklists")}
          </Button>
        )}
        {study.availability === "archived-hidden" && (
          <Button
            variant="outline"
            size="sm"
            disabled={!reason.trim() || action.isPending}
            onClick={() => action.mutate("restore")}
          >
            {t("Restore clinical visibility")}
          </Button>
        )}
        <Button
          variant="outline"
          size="sm"
          disabled={!reason.trim() || action.isPending}
          onClick={() => action.mutate("holds")}
        >
          {t("Add legal hold")}
        </Button>
      </div>
      {holds.data?.results.map((hold) => (
        <div className="ci-hold" key={hold.id}>
          <div>
            <strong>{t(hold.active ? "Active hold" : "Released hold")}</strong>
            <p>{hold.reason}</p>
            <DateTime value={hold.created_at} />
          </div>
          {hold.active && (
            <Button
              variant="outline"
              size="sm"
              disabled={!reason.trim() || action.isPending}
              onClick={() => action.mutate(`holds/${segment(hold.id)}/release`)}
            >
              {t("Release hold")}
            </Button>
          )}
        </div>
      ))}
      {holds.error && <ErrorState error={holds.error} />}{" "}
      {action.error && <ErrorState error={action.error} />}
      <p className="ci-success" role="status">
        {message}
      </p>
    </Card>
  );
}
