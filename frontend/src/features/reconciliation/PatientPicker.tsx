import { Label } from "../../components/ui/label";
import { SelectField } from "../../components/SelectField";
import { useScopedImagingMutation as useMutation } from "../../context";
import { useMemo, useState, useEffect, useRef } from "react";
import { useQuery } from "@tanstack/react-query";
import { useImaging } from "../../context";
import { request, segment } from "../../api/client";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { DateTime, ErrorState } from "../../components/Common";

interface IdentifierConfig {
  id: string;
  status: string;
  config: { display: string; system: string };
}
interface PatientIdentity {
  id: string;
  name: string;
  gender: string;
  phone_number: string;
  partial_id?: string;
  date_of_birth?: string | null;
  year_of_birth?: number | null;
  instance_identifiers?: { config: IdentifierConfig; value: string }[];
  facility_identifiers?: { config: IdentifierConfig; value: string }[];
}
interface SearchResult {
  partial: boolean;
  results: PatientIdentity[];
}

/** Mirrors the pinned host's identifier search and birth-year verification. */
export function PatientPicker({
  facilityId,
  onSelected,
}: {
  facilityId: string;
  onSelected: (id: string) => void;
}) {
  const { t, key } = useImaging();
  const [configId, setConfigId] = useState("");
  const [value, setValue] = useState("");
  const [pending, setPending] = useState<PatientIdentity | null>(null);
  const [year, setYear] = useState("");
  const [selected, setSelected] = useState<PatientIdentity | null>(null);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const facility = useQuery({
    queryKey: [...key, "reconciliation-patient-configs", facilityId],
    queryFn: ({ signal }) =>
      request<{
        patient_instance_identifier_configs: IdentifierConfig[];
        patient_facility_identifier_configs: IdentifierConfig[];
      }>(`/api/v1/facility/${segment(facilityId)}/`, { signal }),
    meta: { persist: false },
  });
  const configs = useMemo(
    () =>
      [
        ...(facility.data?.patient_instance_identifier_configs ?? []),
        ...(facility.data?.patient_facility_identifier_configs ?? []),
      ].filter((c) => c.status === "active"),
    [facility.data],
  );
  const effectiveConfig = configId || configs[0]?.id || "";
  const search = useMutation({
    mutationFn: () =>
      request<SearchResult>("/api/v1/patient/search/", {
        method: "POST",
        body: {
          config: effectiveConfig,
          value,
          facility: facilityId,
          page_size: 20,
        },
      }),
  });
  const verify = useMutation({
    mutationFn: async ({
      patient,
      partial,
    }: {
      patient: PatientIdentity;
      partial: boolean;
    }) => {
      const identity = partial
        ? await request<PatientIdentity>("/api/v1/patient/search_retrieve/", {
            method: "POST",
            body: {
              phone_number: patient.phone_number ?? "",
              year_of_birth: Number(year),
              partial_id: patient.partial_id ?? patient.id.slice(0, 5),
              facility: facilityId,
            },
          })
        : patient;
      // Search discovery is not authorization to reconcile clinical images.
      return request<PatientIdentity>(
        `/api/v1/patient/${segment(identity.id)}/?facility=${segment(facilityId)}`,
      );
    },
    onSuccess: (patient) => {
      if (!mounted.current) return;
      setSelected(patient);
      setPending(null);
      onSelected(patient.id);
    },
  });
  function reset() {
    setSelected(null);
    setPending(null);
    setYear("");
    onSelected("");
    search.reset();
    verify.reset();
  }
  return (
    <div className="ci-patient-picker">
      <Label className="ci-form-label">
        {t("Patient identifier type")}
        <SelectField
          className="w-full"
          data-testid="reconciliation-patient-identifier-type"
          value={effectiveConfig}
          disabled={
            facility.isLoading ||
            !configs.length ||
            verify.isPending ||
            search.isPending
          }
          onValueChange={(value) => {
            setConfigId(value);
            reset();
          }}
          aria-label={t("Patient identifier type")}
        >
          {configs.map((c) => (
            <option key={c.id} value={c.id}>
              {c.config.display}
            </option>
          ))}
        </SelectField>
      </Label>
      <Label className="ci-form-label">
        {t("Patient identifier")}
        <Input
          data-testid="reconciliation-patient-identifier"
          value={value}
          disabled={verify.isPending || search.isPending}
          onChange={(e) => {
            setValue(e.target.value);
            reset();
          }}
          placeholder={t("Enter the identifier shown on the patient record")}
        />
      </Label>
      <Button
        type="button"
        size="sm"
        variant="outline"
        disabled={
          !value.trim() ||
          !effectiveConfig ||
          search.isPending ||
          verify.isPending
        }
        onClick={() => {
          reset();
          search.mutate();
        }}
      >
        {search.isPending ? t("Searching…") : t("Search CARE patients")}
      </Button>
      {facility.error && <ErrorState error={facility.error} />}{" "}
      {search.error && <ErrorState error={search.error} />}{" "}
      {verify.error && <ErrorState error={verify.error} />}
      {facility.isSuccess && !configs.length && (
        <p className="ci-muted">
          {t(
            "No active patient identifier configuration is available for this facility.",
          )}
        </p>
      )}
      {search.isSuccess && !search.data.results.length && (
        <p className="ci-muted" role="status">
          {t("No matching CARE patients found.")}
        </p>
      )}
      {!selected &&
        search.data?.results.map((patient) => (
          <div
            className="ci-patient-match"
            key={patient.partial_id ?? patient.id}
          >
            <div>
              <strong>{patient.name}</strong>
              <span>{t(patient.gender)}</span>
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={verify.isPending}
              onClick={() => {
                if (search.data.partial) {
                  setYear("");
                  setPending(patient);
                } else verify.mutate({ patient, partial: false });
              }}
            >
              {t(search.data.partial ? "Verify patient" : "Select patient")}
            </Button>
          </div>
        ))}
      {pending && (
        <div className="ci-callout">
          <Label className="ci-form-label">
            {t("Year of birth for {{name}}", { name: pending.name })}
            <Input
              data-testid="reconciliation-patient-birth-year"
              inputMode="numeric"
              maxLength={4}
              value={year}
              onChange={(e) => {
                if (/^\d{0,4}$/.test(e.target.value)) setYear(e.target.value);
              }}
            />
          </Label>
          <Button
            type="button"
            size="sm"
            disabled={!/^\d{4}$/.test(year) || verify.isPending}
            onClick={() => verify.mutate({ patient: pending, partial: true })}
          >
            {t("Verify identity")}
          </Button>
        </div>
      )}
      {selected && (
        <div
          className="ci-callout"
          data-testid="reconciliation-selected-patient"
        >
          <div>
            <strong>{selected.name}</strong>
            <p>
              {t(selected.gender)} ·{" "}
              {selected.date_of_birth ? (
                <DateTime value={selected.date_of_birth} />
              ) : (
                (selected.year_of_birth ?? t("Birth date not recorded"))
              )}
            </p>
            {[
              ...(selected.instance_identifiers ?? []),
              ...(selected.facility_identifiers ?? []),
            ].map((identifier, index) => (
              <p key={`${identifier.config.id}-${index}`}>
                <span>{identifier.config.config.display}: </span>
                <span className="ci-mono">{identifier.value}</span>
              </p>
            ))}
          </div>
          <Button type="button" size="sm" variant="ghost" onClick={reset}>
            {t("Change patient")}
          </Button>
        </div>
      )}
      <p className="ci-fineprint">
        {t(
          "Search results alone do not confirm identity. Compare the displayed patient details and issuer against the import source before resolving.",
        )}
      </p>
    </div>
  );
}
