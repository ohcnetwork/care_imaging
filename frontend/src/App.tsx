import { useLocation } from "@tanstack/react-router";
import {
  Activity,
  ClipboardCheck,
  FileImage,
  FolderClock,
  ScanLine,
  Settings2,
  Stethoscope,
} from "lucide-react";
import { useImaging } from "./context";
import { Empty, Heading, PathLink } from "./components/Common";
import { Worklist } from "./features/worklists/Worklist";
import { Studies, StudyDetail } from "./features/studies/Studies";
import { ReportWorkspace } from "./features/reporting/ReportWorkspace";
import { Reconciliation } from "./features/reconciliation/Reconciliation";
import { Administration } from "./features/settings/Administration";
import { PatientImagingHistory } from "./features/studies/PatientStudies";

export type ImagingPage =
  | "technician"
  | "radiologist"
  | "studies"
  | "study"
  | "patient"
  | "report"
  | "reconciliation"
  | "admin";

export function ImagingApp({
  facilityId,
  page = "technician",
  studyId,
  orderId,
  patientId,
}: {
  facilityId: string;
  page?: ImagingPage;
  studyId?: string;
  orderId?: string;
  patientId?: string;
}) {
  const { t, config } = useImaging();
  const location = useLocation();
  const base = `/facility/${facilityId}/imaging`;
  const tabs = [
    { path: base, label: "Technician", icon: ClipboardCheck },
    { path: `${base}/radiologist`, label: "Radiologist", icon: Stethoscope },
    { path: `${base}/studies`, label: "Studies", icon: FileImage },
    {
      path: `${base}/reconciliation`,
      label: "Reconciliation",
      icon: FolderClock,
    },
    { path: `${base}/admin`, label: "Operations", icon: Settings2 },
  ];
  return (
    <main className="ci-root" data-testid="imaging-root">
      <header className="ci-header">
        <div className="ci-header-identity">
          <span className="ci-brand-icon">
            <ScanLine size={25} />
          </span>
          <div>
            <div className="ci-eyebrow">{t("CARE clinical workspace")}</div>
            <h1>{t("Imaging")}</h1>
          </div>
        </div>
        <div className="ci-context">
          <span className="ci-context-dot" />
          <span>
            {config?.facilities.find((f) => f.id === facilityId)?.name ??
              t("Facility imaging")}
          </span>
          <span className="ci-context-separator" />
          <span>{config?.tenant.name ?? t("Resolving tenant…")}</span>
        </div>
      </header>
      <nav className="ci-tabs" aria-label={t("Imaging navigation")}>
        {tabs.map(({ path, label, icon: Icon }) => {
          const active =
            path === base
              ? location.pathname === base
              : location.pathname.startsWith(path);
          return (
            <PathLink
              key={path}
              to={path}
              className={active ? "ci-tab ci-tab-active" : "ci-tab"}
            >
              <Icon size={17} />
              {t(label)}
            </PathLink>
          );
        })}
      </nav>
      <div className="ci-content">
        {page === "technician" && <Worklist facilityId={facilityId} />}
        {page === "radiologist" && (
          <Worklist facilityId={facilityId} radiologist />
        )}
        {page === "studies" && <Studies facilityId={facilityId} />}
        {page === "study" && studyId && (
          <StudyDetail facilityId={facilityId} studyId={studyId} />
        )}
        {page === "patient" && patientId && (
          <>
            <Heading
              title="Patient imaging history"
              description="Authorized acquired studies across encounters, with clinical reports available through their linked orders."
            />
            <PatientImagingHistory
              patientId={patientId}
              facilityId={facilityId}
            />
          </>
        )}
        {page === "report" && orderId && (
          <ReportWorkspace facilityId={facilityId} orderId={orderId} />
        )}
        {page === "reconciliation" && (
          <Reconciliation facilityId={facilityId} />
        )}
        {page === "admin" && <Administration facilityId={facilityId} />}
      </div>
      <footer className="ci-footer">
        <span>
          <Activity size={13} />
          {t("Clinical identity and access managed by CARE")}
        </span>
        <span>
          {t("Synthetic validation build · Clinical validation pending")}
        </span>
      </footer>
    </main>
  );
}

export function ImagingLanding() {
  const { t, config } = useImaging();
  return (
    <main className="ci-root ci-content">
      <Heading
        title="Imaging"
        description="Choose an authorized facility to open its imaging workspace."
      />
      {config?.facilities.length ? (
        <div className="ci-facility-grid">
          {config.facilities.map((f) => (
            <PathLink
              key={f.id}
              to={`/facility/${f.id}/imaging`}
              className="ci-panel ci-panel-pad"
            >
              <ScanLine />
              <h3>{f.name}</h3>
              <p>{t("Open imaging workspace")}</p>
            </PathLink>
          ))}
        </div>
      ) : (
        <Empty
          title="No imaging facilities available"
          description="Your CARE permissions determine which facilities you can access."
        />
      )}
    </main>
  );
}
