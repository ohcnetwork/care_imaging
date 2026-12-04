/** DICOM DA has no time or timezone; do not invent one in its display. */
export function formatClinicalDate(
  value: string,
  locale?: string,
): string | null {
  const dicomDate = /^\d{8}$/.test(value);
  const isoDate = /^\d{4}-\d{2}-\d{2}$/.test(value);
  const source = dicomDate
    ? `${value.slice(0, 4)}-${value.slice(4, 6)}-${value.slice(6, 8)}T00:00:00Z`
    : isoDate
      ? `${value}T00:00:00Z`
      : value;
  const parsed = new Date(source);
  if (!Number.isFinite(parsed.getTime())) return null;
  if (
    dicomDate &&
    parsed.toISOString().slice(0, 10).replaceAll("-", "") !== value
  )
    return null;
  if (isoDate && parsed.toISOString().slice(0, 10) !== value) return null;
  return new Intl.DateTimeFormat(
    locale,
    dicomDate || isoDate
      ? { dateStyle: "medium", timeZone: "UTC" }
      : { dateStyle: "medium", timeStyle: "short" },
  ).format(parsed);
}
