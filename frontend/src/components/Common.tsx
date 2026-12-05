import { Link } from "@tanstack/react-router";
import { AlertCircle, ArrowUpRight, ScanLine } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "./ui/button";
import { Badge } from "./ui/badge";
import { Alert, AlertTitle, AlertDescription } from "./ui/alert";
import {
  Empty as EmptyRoot,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
  EmptyDescription,
} from "./ui/empty";
import { Spinner } from "./ui/spinner";
import { SectionTitle, Muted } from "./ui/typography";
import { cn } from "../lib/utils";
import { useImaging } from "../context";
import { formatClinicalDate } from "../lib/dates";

export function PathLink({
  to,
  children,
  className,
  ...rest
}: {
  to: string;
  children: ReactNode;
  className?: string;
  "data-testid"?: string;
}) {
  return (
    <Link
      to={to}
      className={cn(
        "font-medium text-primary hover:underline underline-offset-4",
        className,
      )}
      {...rest}
    >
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
    "connected",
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
    <Alert variant="destructive" className="my-3">
      <AlertCircle size={20} />
      <AlertTitle>{t("Unable to complete request")}</AlertTitle>
      <AlertDescription>
        <p>{error instanceof Error ? error.message : t("Please try again.")}</p>
        {retry && (
          <Button variant="outline" size="sm" onClick={retry}>
            {t("Try again")}
          </Button>
        )}
      </AlertDescription>
    </Alert>
  );
}
export function Loading() {
  const { t } = useImaging();
  return (
    <div
      className="flex items-center justify-center gap-2 p-8 text-sm text-muted-foreground"
      role="status"
    >
      <Spinner />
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
    <EmptyRoot>
      <EmptyHeader>
        <EmptyMedia variant="icon">
          <ScanLine />
        </EmptyMedia>
        <EmptyTitle>{t(title)}</EmptyTitle>
        <EmptyDescription>{t(description)}</EmptyDescription>
      </EmptyHeader>
    </EmptyRoot>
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
        <SectionTitle>{t(title)}</SectionTitle>
        <Muted className="mt-1 max-w-3xl">{t(description)}</Muted>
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
