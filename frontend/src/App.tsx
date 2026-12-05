import {
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
} from "./components/ui/card";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "./components/ui/tabs";
import { CareUIPageTitle, Muted } from "./components/ui/typography";
import { Badge } from "./components/ui/badge";
import { Link, useLocation } from "@tanstack/react-router";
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
  const activeTab =
    page === "report"
      ? `${base}/radiologist`
      : page === "study" || page === "patient"
        ? `${base}/studies`
        : (tabs.find(
            ({ path }) => path !== base && location.pathname.startsWith(path),
          )?.path ?? base);
  return (
    <main className="ci-root" data-testid="imaging-root">
      <header className="ci-header">
        <div>
          <CareUIPageTitle>{t("Imaging")}</CareUIPageTitle>
          <Muted className="mt-1">
            {config?.facilities.find((f) => f.id === facilityId)?.name ??
              t("Facility imaging")}
          </Muted>
        </div>
        <Badge variant="secondary">
          {config?.tenant.name ?? t("Resolving tenant…")}
        </Badge>
      </header>
      <Tabs value={activeTab} activationMode="manual">
        <nav
          className="min-w-0 max-w-full overflow-x-auto"
          aria-label={t("Imaging navigation")}
        >
          <TabsList variant="line" className="px-4 md:px-6">
            {tabs.map(({ path, label, icon: Icon }) => (
              <TabsTrigger value={path} key={path} asChild>
                <Link to={path}>
                  <Icon />
                  {t(label)}
                </Link>
              </TabsTrigger>
            ))}
          </TabsList>
        </nav>
        <TabsContent value={activeTab} className="ci-content">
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
        </TabsContent>
      </Tabs>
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
              className="block no-underline"
            >
              <Card size="sm">
                <CardHeader>
                  <ScanLine className="size-5" />
                  <CardTitle>{f.name}</CardTitle>
                  <CardDescription>
                    {t("Open imaging workspace")}
                  </CardDescription>
                </CardHeader>
              </Card>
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
