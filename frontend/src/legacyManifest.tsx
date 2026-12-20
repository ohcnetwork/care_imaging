import { lazy, type ReactNode } from "react";
import { ScanLine } from "lucide-react";
import { ImagingApp, ImagingLanding, type ImagingPage } from "./App";
import { ImagingProvider } from "./context";
import { useImagingQuery, useImaging } from "./context";
import type { Order, Page } from "./api/types";
import { PathLink } from "./components/Common";
import "./styles.css";
import { PatientStudies } from "./features/studies/PatientStudies";

const wrap = (node: ReactNode) => <ImagingProvider>{node}</ImagingProvider>;
const route = (page: ImagingPage) => (params: Record<string, string>) =>
  wrap(
    <ImagingApp
      facilityId={params.facilityId}
      studyId={params.studyId}
      orderId={params.orderId}
      patientId={params.patientId}
      page={page}
    />,
  );

function OrderAction({
  facilityId,
  serviceRequestId,
}: {
  facilityId: string;
  serviceRequestId: string;
  patientId?: string;
  readOnly?: boolean;
}) {
  return wrap(
    <OrderActionLink
      facilityId={facilityId}
      serviceRequestId={serviceRequestId}
    />,
  );
}
function OrderActionLink({
  facilityId,
  serviceRequestId,
}: {
  facilityId: string;
  serviceRequestId: string;
}) {
  const { t } = useImaging();
  const orders = useImagingQuery<Page<Order>>(
    `orders/?facility=${encodeURIComponent(facilityId)}&service_request=${encodeURIComponent(serviceRequestId)}&limit=1`,
  );
  const order = orders.data?.results.find(
    (o) => o.service_request_id === serviceRequestId,
  );
  return order ? (
    <div className="ci-root ci-order-action">
      <ScanLine size={19} />
      <div>
        <strong>{t("Imaging fulfillment")}</strong>
        <span>{order.accession}</span>
      </div>
      <PathLink
        className="ci-text-link"
        to={`/facility/${facilityId}/imaging/orders/${order.id}/report`}
      >
        {t("Open images and report")}
      </PathLink>
      <PathLink className="ci-text-link" to={`/facility/${facilityId}/imaging`}>
        {t("Technician worklist")}
      </PathLink>
    </div>
  ) : null;
}

function PatientHistoryAction({
  patient,
  facilityId,
}: {
  patient: { id: string };
  facilityId?: string;
}) {
  return facilityId
    ? wrap(
        <PatientHistoryLink patientId={patient.id} facilityId={facilityId} />,
      )
    : null;
}
function PatientHistoryLink({
  patientId,
  facilityId,
}: {
  patientId: string;
  facilityId: string;
}) {
  const { t } = useImaging();
  return (
    <PathLink
      className="ci-text-link"
      to={`/facility/${facilityId}/imaging/patients/${patientId}`}
    >
      <ScanLine size={16} />
      {t("Imaging history")}
    </PathLink>
  );
}

const manifest = {
  plugin: "care_imaging_fe",
  routes: {
    "/imaging": () => wrap(<ImagingLanding />),
    "/facility/:facilityId/imaging": route("technician"),
    "/facility/:facilityId/imaging/radiologist": route("radiologist"),
    "/facility/:facilityId/imaging/studies": route("studies"),
    "/facility/:facilityId/imaging/studies/:studyId": route("study"),
    "/facility/:facilityId/imaging/patients/:patientId": route("patient"),
    "/facility/:facilityId/imaging/orders/:orderId/report": route("report"),
    "/facility/:facilityId/imaging/reconciliation": route("reconciliation"),
    "/facility/:facilityId/imaging/admin": route("admin"),
  },
  navItems: [
    {
      id: "care_imaging_fe.workspace",
      name: "Imaging",
      url: "imaging",
      icon: <ScanLine />,
    },
  ],
  components: {
    PatientHomeActions: lazy(() =>
      Promise.resolve({ default: PatientHistoryAction }),
    ),
    ServiceRequestActions: lazy(() =>
      Promise.resolve({ default: OrderAction }),
    ),
  },
  encounterWidgets: {
    studies: {
      component: PatientStudies,
      supportsPatientHistory: true,
      title: "care_imaging_fe:Patient imaging history",
      description:
        "care_imaging_fe:Authorized acquired studies across the patient record",
      configSchema: {
        type: "object",
        properties: {},
        additionalProperties: false,
      },
    },
  },
};
export default manifest;
