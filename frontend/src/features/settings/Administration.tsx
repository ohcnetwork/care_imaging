import { useImaging, useImagingQuery } from "../../context";
import { segment } from "../../api/client";
import type { Device, Health, Page } from "../../api/types";
import {
  Empty,
  ErrorState,
  Heading,
  Loading,
  Status,
} from "../../components/Common";
import { HardDrive, Network, ShieldCheck } from "lucide-react";

export function Administration({ facilityId }: { facilityId: string }) {
  const { t, config } = useImaging();
  const health = useImagingQuery<Health>("admin/archive-health/");
  const devices = useImagingQuery<Page<Device>>(
    `devices/?facility=${segment(facilityId)}&limit=100`,
  );
  return (
    <>
      <Heading
        title="Imaging operations"
        description="Tenant archive health, trusted routing identity, and registered equipment."
      />
      <div className="ci-admin-grid">
        <section className="ci-panel ci-panel-pad">
          <h3>
            <HardDrive size={19} />
            {t("Archive status")}
          </h3>
          {health.isLoading ? (
            <Loading />
          ) : health.error ? (
            <ErrorState error={health.error} />
          ) : (
            <dl className="ci-record">
              <dt>{t("Health")}</dt>
              <dd>
                <Status value={health.data?.status ?? "unknown"} />
              </dd>
              <dt>{t("Tenant")}</dt>
              <dd>{config?.tenant.name}</dd>
              <dt>{t("Archive identity")}</dt>
              <dd className="ci-mono">{config?.archive.id}</dd>
              <dt>{t("Archive version")}</dt>
              <dd>{health.data?.version ?? "—"}</dd>
            </dl>
          )}
          <p className="ci-fineprint">
            <ShieldCheck size={14} />
            {t(
              "Archive endpoints, credentials, and administration routes stay private.",
            )}
          </p>
        </section>
        <section className="ci-panel ci-panel-pad">
          <h3>
            <Network size={19} />
            {t("Facility connectivity")}
          </h3>
          <p className="ci-muted">
            {t(
              "Manual DICOM import is available. Automated modality worklists, C-STORE, MPPS, and edge transfer are not enabled in this deployment.",
            )}
          </p>
          <div className="ci-callout">
            {t("No device protocol conformance is claimed by this workspace.")}
          </div>
        </section>
      </div>
      <section className="ci-panel ci-panel-pad">
        <Heading
          title="Device registry"
          description="Equipment records visible through your CARE facility permissions."
        />
        {devices.isLoading ? (
          <Loading />
        ) : devices.error ? (
          <ErrorState error={devices.error} />
        ) : !devices.data?.results.length ? (
          <Empty
            title="No imaging devices registered"
            description="Register clinical equipment through the existing CARE device workflow. A registry entry does not enable a DICOM network connection."
          />
        ) : (
          <div className="ci-device-list">
            {devices.data.results.map((d) => (
              <div key={d.id}>
                <strong>{d.name || t("Unnamed device")}</strong>
                <span>{d.modality || "—"}</span>
                <span className="ci-mono">{t(d.availability_status)}</span>
                {d.status && <Status value={d.status} />}
              </div>
            ))}
          </div>
        )}
      </section>
    </>
  );
}
