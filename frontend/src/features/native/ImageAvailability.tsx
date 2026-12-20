import { nativeImageSummary, type NativeStudy } from "../../api/native";
import { DateTime } from "../../components/Common";
import { Badge } from "../../components/ui/badge";
import { useImaging } from "../../context";

const guidance = {
  error: {
    label: "Image status unavailable",
    hint: "Open View images to retry the request.",
    variant: "warning",
  },
  empty: {
    label: "No images linked yet",
    hint: "After the scan, open View images and select Refresh.",
    variant: "secondary",
  },
  receiving: {
    label: "Receiving images",
    hint: "Refresh after the transfer finishes.",
    variant: "info",
  },
  review: {
    label: "Match needs review",
    hint: "Ask the imaging team to verify the patient and order.",
    variant: "warning",
  },
  unavailable: {
    label: "Images unavailable",
    hint: "Check with the imaging team if you expected images.",
    variant: "warning",
  },
  unconfirmed: {
    label: "Images available",
    hint: "Check that all expected images are present before reporting.",
    variant: "info",
  },
  available: {
    label: "Images available",
    hint: "",
    variant: "success",
  },
} as const;

export function StudyLabel({
  study,
  compact,
  showStatus,
}: {
  study: NativeStudy;
  compact?: boolean;
  showStatus?: boolean;
}) {
  const { t } = useImaging();
  return (
    <>
      {!compact && <>{study.description || t("Imaging study")} · </>}
      {study.modality || t("Modality not recorded")} ·{" "}
      {study.instance_count === 1
        ? t("1 image")
        : t("{{total}} images", { total: study.instance_count })}
      {study.acquisition_date && (
        <>
          {" · "}
          <DateTime value={study.acquisition_date} />
        </>
      )}
      {showStatus && (
        <>
          {" · "}
          {t(guidance[nativeImageSummary([study]).state].label)}
        </>
      )}
    </>
  );
}

export function ImageAvailability({
  studies,
  id,
}: {
  studies?: NativeStudy[];
  id?: string;
}) {
  const { t } = useImaging();
  const { state, available } = nativeImageSummary(studies);
  const { variant, label, hint } = guidance[state];
  const single = studies?.length === 1 && available === 1 ? studies[0] : null;
  return (
    <div id={id} role="status" className="min-w-0 space-y-1">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Badge variant={variant} dot>
          {t(
            state === "unavailable" && available
              ? "Some images unavailable"
              : label,
          )}
        </Badge>
        {single && (
          <span className="text-soft-foreground">
            <StudyLabel study={single} compact />
          </span>
        )}
        {studies && studies.length > 1 && (
          <span className="text-soft-foreground">
            {t("{{available}} of {{total}} studies available", {
              available,
              total: studies.length,
            })}
          </span>
        )}
      </div>
      {hint && <p className="text-sm text-soft-foreground">{t(hint)}</p>}
    </div>
  );
}
