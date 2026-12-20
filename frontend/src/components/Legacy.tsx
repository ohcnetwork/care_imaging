import { Link } from "@tanstack/react-router";
import { ArrowUpRight } from "lucide-react";
import type { ReactNode } from "react";
import { Badge } from "./ui/badge";
import { SectionTitle, Muted } from "./ui/typography";
import { cn } from "../lib/utils";
import { useImaging } from "../context";

export { DateTime, Empty, ErrorState, Loading } from "./Common";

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
