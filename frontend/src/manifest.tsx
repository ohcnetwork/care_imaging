import { lazy } from "react";
import { ImagingProvider } from "./context";
import { ServiceRequestImages } from "./features/native/ServiceRequestImages";
import "./styles.css";

function NativeImageAction({ serviceRequestId }: { serviceRequestId: string }) {
  return (
    <ImagingProvider compact>
      <ServiceRequestImages
        key={serviceRequestId}
        serviceRequestId={serviceRequestId}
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
