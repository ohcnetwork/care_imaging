import { buttonVariants } from "../../components/ui/button";
import { cn } from "../../lib/utils";
import { SubsectionTitle } from "../../components/ui/typography";
import { ArrowRight } from "lucide-react";
import { useState } from "react";
import { useImaging, useImagingQuery, ImagingProvider } from "../../context";
import { segment } from "../../api/client";
import type { Page, Study } from "../../api/types";
import { Button } from "../../components/ui/button";
import {
  DateTime,
  Empty,
  ErrorState,
  Loading,
  PathLink,
  Status,
} from "../../components/Common";

/** Actual host PluginPatientWidgetProps subset; data remains server-authorized. */
export function PatientStudies({
  patientId,
  facilityId,
}: {
  patientId: string;
  facilityId?: string;
  readOnly?: boolean;
  config?: Record<string, unknown>;
  encounterId?: string;
}) {
  return (
    <ImagingProvider>
      <PatientImagingHistory patientId={patientId} facilityId={facilityId} />
    </ImagingProvider>
  );
}

export function PatientImagingHistory({
  patientId,
  facilityId,
}: {
  patientId: string;
  facilityId?: string;
}) {
  const { t } = useImaging();
  const [offset, setOffset] = useState(0);
  const studies = useImagingQuery<Page<Study>>(
    `studies/?patient=${segment(patientId)}${facilityId ? `&facility=${segment(facilityId)}` : ""}&limit=20&offset=${offset}`,
  );
  return (
    <section
      className="ci-root ci-patient-studies"
      aria-label={t("Patient imaging history")}
    >
      {studies.isLoading ? (
        <Loading />
      ) : studies.error ? (
        <ErrorState error={studies.error} />
      ) : !studies.data?.results.length ? (
        <Empty
          title="No accessible imaging studies"
          description="This history includes only acquired studies permitted by your CARE access."
        />
      ) : (
        <div className="ci-study-list">
          {studies.data.results.map((study) => (
            <article className="ci-study-card" key={study.id}>
              <div className="ci-modality">{study.modality}</div>
              <div className="ci-study-identity">
                <SubsectionTitle>
                  {study.description || t("Imaging study")}
                </SubsectionTitle>
                <DateTime value={study.acquisition_date || study.created_at} />
                <p>
                  {study.instance_count} {t("instances")} ·{" "}
                  {study.facility.name}
                </p>
              </div>
              <Status value={study.availability} />
              <PathLink
                to={`/facility/${study.facility.id}/imaging/studies/${study.id}`}
                className={cn(
                  buttonVariants({ variant: "outline", size: "sm" }),
                  "ci-open-study",
                )}
              >
                {t("Open study")}
                <ArrowRight size={16} />
              </PathLink>
            </article>
          ))}
        </div>
      )}
      {studies.data && studies.data.count > 20 && (
        <div className="ci-pagination">
          <span>
            {offset + 1}–{Math.min(offset + 20, studies.data.count)} {t("of")}{" "}
            {studies.data.count}
          </span>
          <div>
            <Button
              variant="outline"
              size="sm"
              disabled={!offset}
              onClick={() => setOffset(Math.max(0, offset - 20))}
            >
              {t("Previous")}
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={offset + 20 >= studies.data.count}
              onClick={() => setOffset(offset + 20)}
            >
              {t("Next")}
            </Button>
          </div>
        </div>
      )}
    </section>
  );
}
