import type { OrderActionProps } from "./features/native/reportPanel";
import { lazy } from "react";
import { ImagingProvider } from "./context";
import { ServiceRequestImages } from "./features/native/ServiceRequestImages";
import "./styles.css";

function NativeImageAction(props: OrderActionProps) {
  return (
    <ImagingProvider compact>
      <ServiceRequestImages
        key={`${props.facilityId}/${props.patientId}/${props.serviceRequestId}`}
        {...props}
      />
    </ImagingProvider>
  );
}

/** CARE owns navigation, worklists, procedures and report authoring. */
const manifest = {
  plugin: "care_imaging_fe",
  components: {
    ServiceRequestActions: lazy(() =>
      Promise.resolve({ default: NativeImageAction }),
    ),
  },
};

export default manifest;
