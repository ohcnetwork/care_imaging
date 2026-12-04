import { Link } from "@tanstack/react-router";
import {
  AlertCircle,
  ArrowUpRight,
  LoaderCircle,
  ScanLine,
} from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "./ui/button";
import { Badge } from "./ui/badge";
import { useImaging } from "../context";
import { formatClinicalDate } from "../lib/dates";

export function PathLink({
  to,
  children,
  ...rest
}: {
  to: string;
  children: ReactNode;
  className?: string;
  "data-testid"?: string;
}) {
  return (
    <Link to={to} {...rest}>
      {children}
    </Link>
  );
}

export function Status({ value }: { value: string }) {
  const { t } = useImaging();
  const variant = [
    "available",
    "verified",
    "final",
    "resolved",
    "healthy",
  ].includes(value)
    ? "success"
    : ["failed", "quarantined", "cancelled", "unavailable"].includes(value)
      ? "destructive"
      : ["qc", "acquired", "preliminary", "reporting"].includes(value)
        ? "info"
        : "secondary";
  return (
    <Badge variant={variant} className="ci-status">
      {t(value.replaceAll("_", " "))}
    </Badge>
  );
}

export function ErrorState({
  error,
  retry,
}: {
  error: unknown;
  retry?: () => void;
}) {
  const { t } = useImaging();
  return (
    <div role="alert" className="ci-error">
      <AlertCircle size={20} />
      <div>
        <strong>{t("Unable to complete request")}</strong>
        <p>{error instanceof Error ? error.message : t("Please try again.")}</p>
        {retry && (
          <Button variant="outline" size="sm" onClick={retry}>
            {t("Try again")}
          </Button>
        )}
      </div>
    </div>
  );
}
export function Loading() {
  const { t } = useImaging();
  return (
    <div className="ci-empty" role="status">
      <LoaderCircle className="ci-spin" />
      {t("Loading imaging workspace…")}
    </div>
  );
}
export function Empty({
  title,
  description,
}: {
  title: string;
  description: string;
}) {
  const { t } = useImaging();
  return (
    <div className="ci-empty">
      <ScanLine size={30} />
      <strong>{t(title)}</strong>
      <p>{t(description)}</p>
    </div>
  );
}
export function DateTime({ value }: { value?: string | null }) {
  const { t } = useImaging();
  const formatted = value ? formatClinicalDate(value) : null;
  return formatted ? (
    <time dateTime={value ?? undefined}>{formatted}</time>
  ) : (
    <span className="ci-muted">{t("Not recorded")}</span>
  );
}
export function Heading({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: ReactNode;
}) {
  const { t } = useImaging();
  return (
    <div className="ci-section-heading">
      <div>
        <h2>{t(title)}</h2>
        <p>{t(description)}</p>
      </div>
      {action}
    </div>
  );
}
export function CoreOrderLink({
  facilityId,
  requestId,
}: {
  facilityId: string;
  requestId: string;
}) {
  const { t } = useImaging();
  return (
    <PathLink
      className="ci-text-link"
      to={`/facility/${facilityId}/service_requests/${requestId}`}
    >
      {t("Open clinical order")}
      <ArrowUpRight size={14} />
    </PathLink>
  );
}
