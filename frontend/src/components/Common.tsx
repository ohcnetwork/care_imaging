import { AlertCircle, ScanLine } from "lucide-react";
import { Button } from "./ui/button";
import { Alert, AlertTitle, AlertDescription } from "./ui/alert";
import {
  Empty as EmptyRoot,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
  EmptyDescription,
} from "./ui/empty";
import { Spinner } from "./ui/spinner";
import { useImaging } from "../context";
import { formatClinicalDate } from "../lib/dates";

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
    <span className="text-sm text-muted-foreground">{t("Not recorded")}</span>
  );
}
