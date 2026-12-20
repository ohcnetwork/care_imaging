import { SubsectionTitle } from "../../components/ui/typography";
import { Label } from "../../components/ui/label";
import { Card } from "../../components/ui/card";
import { SelectField } from "../../components/SelectField";
import { useScopedImagingMutation as useMutation } from "../../context";
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ArrowRight } from "lucide-react";
import { useImaging, useImagingQuery } from "../../context";
import { imagingPath, request, segment } from "../../api/client";
import type { Order, Page, ReconciliationCase } from "../../api/types";
import { Button } from "../../components/ui/button";
import { Textarea } from "../../components/ui/textarea";
import { PatientPicker } from "./PatientPicker";
import {
  DateTime,
  Empty,
  ErrorState,
  Heading,
  Loading,
  PathLink,
  Status,
} from "../../components/Legacy";

export function Reconciliation({ facilityId }: { facilityId: string }) {
  const { t } = useImaging();
  const cases = useImagingQuery<Page<ReconciliationCase>>(
    `reconciliation/?facility=${segment(facilityId)}&limit=100`,
  );
  const orders = useImagingQuery<Page<Order>>(
    `orders/?facility=${segment(facilityId)}&limit=100`,
  );
  return (
    <>
      <Heading
        title="Reconciliation queue"
        description="Review unmatched or conflicting identifiers before images enter the clinical workflow."
      />
      <div className="ci-callout">
        <AlertTriangle size={18} />
        <p>
          {t(
            "Do not match by Study UID or accession alone. Verify the patient identity, issuer, facility, and source evidence.",
          )}
        </p>
      </div>
      {cases.isLoading ? (
        <Loading />
      ) : cases.error ? (
        <ErrorState error={cases.error} retry={() => void cases.refetch()} />
      ) : !cases.data?.results.length ? (
        <Card className="ci-panel">
          <Empty
            title="No reconciliation cases"
            description="Unmatched imports and identifier conflicts will appear here for authorized review."
          />
        </Card>
      ) : (
        <div className="ci-case-list">
          {cases.data.results.map((item) => (
            <CaseCard
              key={item.id}
              item={item}
              orders={orders.data?.results ?? []}
              facilityId={facilityId}
            />
          ))}
        </div>
      )}
    </>
  );
}

function CaseCard({
  item,
  orders,
  facilityId,
}: {
  item: ReconciliationCase;
  orders: Order[];
  facilityId: string;
}) {
  const { t, key } = useImaging();
  const cache = useQueryClient();
  const [orderId, setOrderId] = useState("");
  const [mode, setMode] = useState<"order" | "patient">("order");
  const [patientId, setPatientId] = useState("");
  const [reason, setReason] = useState("");
  const [studyId, setStudyId] = useState("");
  const resolve = useMutation({
    mutationFn: () =>
      request<{ study?: { id: string }; study_id?: string }>(
        imagingPath(`reconciliation/${segment(item.id)}/resolve/`),
        {
          method: "POST",
          body: {
            ...(mode === "order"
              ? { order_id: orderId }
              : { patient_id: patientId }),
            reason,
          },
        },
      ),
    onSuccess: (data) => {
      setStudyId(data.study?.id ?? data.study_id ?? "");
      void cache.invalidateQueries({ queryKey: key });
    },
  });
  return (
    <Card
      className="ci-panel ci-panel-pad"
      data-testid={`reconciliation-case-${item.id}`}
    >
      <div className="ci-section-heading">
        <div>
          <SubsectionTitle>{t("Identifier review")}</SubsectionTitle>
          <p>{item.reason}</p>
        </div>
        <Status value={item.state} />
      </div>
      <dl className="ci-record">
        <dt>{t("Received")}</dt>
        <dd>
          <DateTime value={item.created_at} />
        </dd>
        <dt>{t("Study UID")}</dt>
        <dd className="ci-mono">{item.study?.study_uid || "—"}</dd>
        <dt>{t("Modality")}</dt>
        <dd>{item.study?.modality || "—"}</dd>
      </dl>
      {item.state !== "resolved" && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            resolve.mutate();
          }}
          className="ci-form-grid"
        >
          <Label className="ci-form-label">
            {t("Reconciliation target")}
            <SelectField
              className="w-full"
              data-testid="reconciliation-target"
              value={mode}
              onValueChange={(value) => {
                setMode(value as "order" | "patient");
                setOrderId("");
                setPatientId("");
              }}
              aria-label={t("Reconciliation target")}
            >
              <option value="order">{t("Authorized clinical order")}</option>
              <option value="patient">
                {t("External study — patient only")}
              </option>
            </SelectField>
          </Label>
          <div className="ci-muted">
            {t(
              mode === "order"
                ? "Link the study to an existing clinical order after identity review."
                : "Match an unordered external study to a verified patient. This does not create an order or a clinical report.",
            )}
          </div>
          {mode === "order" ? (
            <Label className="ci-form-label">
              {t("Verified clinical order")}
              <SelectField
                data-testid="reconciliation-order"
                className="w-full"
                required
                value={orderId}
                onValueChange={(value) => setOrderId(value)}
                aria-label={t("Verified clinical order")}
              >
                <option value="">{t("Select a verified match")}</option>
                {orders.map((o) => (
                  <option value={o.id} key={o.id}>
                    {o.accession} · {o.patient.name}
                  </option>
                ))}
              </SelectField>
            </Label>
          ) : (
            <PatientPicker facilityId={facilityId} onSelected={setPatientId} />
          )}
          <Label className="ci-form-label">
            {t("Patient identity review reason")}
            <Textarea
              data-testid="reconciliation-reason"
              required
              minLength={5}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </Label>
          <div>
            <Button
              data-testid="reconciliation-resolve"
              type="submit"
              disabled={
                resolve.isPending ||
                !(mode === "order" ? orderId : patientId) ||
                !reason.trim()
              }
            >
              {t("Confirm reviewed match")}
            </Button>
          </div>
        </form>
      )}
      {resolve.error && <ErrorState error={resolve.error} />}{" "}
      {resolve.isSuccess && (
        <p role="status" className="ci-success">
          {t("Reconciliation saved")}
          {studyId && (
            <PathLink
              className="ci-text-link"
              to={`/facility/${facilityId}/imaging/studies/${studyId}`}
            >
              {t("Review study")}
              <ArrowRight size={13} />
            </PathLink>
          )}
        </p>
      )}
    </Card>
  );
}
