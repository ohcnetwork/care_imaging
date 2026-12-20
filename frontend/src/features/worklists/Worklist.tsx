import { FieldSet } from "../../components/ui/field";
import {
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
} from "../../components/ui/input-group";
import { FilterSelect } from "../../components/ui/filter-select";
import {
  Frame,
  FrameHeader,
  FramePanel,
  FrameFooter,
} from "../../components/ui/frame";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "../../components/ui/dialog";
import { SubsectionTitle, DenseTitle } from "../../components/ui/typography";
import { Label } from "../../components/ui/label";
import { Card, CardContent } from "../../components/ui/card";
import { SelectField } from "../../components/SelectField";
import { useScopedImagingMutation as useMutation } from "../../context";
import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRight,
  CalendarDays,
  CircleCheck,
  Clock3,
  FileText,
  RefreshCw,
  Search,
  Upload,
} from "lucide-react";
import { useImaging, useImagingQuery } from "../../context";
import { imagingPath, request, segment } from "../../api/client";
import type { Ingestion, Order, Page } from "../../api/types";
import {
  hasConfiguredProtocol,
  hasOrderPermission,
} from "../../api/permissions";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Badge } from "../../components/ui/badge";
import { Textarea } from "../../components/ui/textarea";
import {
  Table,
  TableHeader,
  TableBody,
  TableRow,
  TableHead,
  TableCell,
} from "../../components/ui/table";
import {
  CoreOrderLink,
  DateTime,
  Empty,
  ErrorState,
  Heading,
  Loading,
  PathLink,
  Status,
} from "../../components/Legacy";

const PAGE_SIZE = 20;

export function Worklist({
  facilityId,
  radiologist = false,
}: {
  facilityId: string;
  radiologist?: boolean;
}) {
  const { t, key, config } = useImaging();
  const cache = useQueryClient();
  const [search, setSearch] = useState("");
  const [searchTerm, setSearchTerm] = useState("");
  const [status, setStatus] = useState(radiologist ? "reporting" : "");
  const [modality, setModality] = useState("");
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<Order | null>(null);
  const params = new URLSearchParams({
    facility: facilityId,
    limit: String(PAGE_SIZE),
    offset: String(offset),
  });
  if (searchTerm) params.set("search_text", searchTerm);
  if (status) params.set("status", status);
  if (modality) params.set("modality", modality);
  const orders = useImagingQuery<Page<Order>>(`orders/?${params}`);
  const workflowStatuses = [
    "requested",
    "scheduled",
    "arrived",
    "acquiring",
    "acquired",
    "qc",
    "reporting",
    "verified",
    "communicated",
    "on_hold",
    "cancelled",
    "failed",
  ];
  const statusLabels = workflowStatuses.map((value) =>
    t(value.replaceAll("_", " ")),
  );
  const base = `/facility/${facilityId}/imaging`;
  const resetFilters = (fn: () => void) => {
    setOffset(0);
    fn();
  };
  return (
    <>
      <Heading
        title={radiologist ? "Radiologist worklist" : "Technician worklist"}
        description={
          radiologist
            ? "Prioritize interpretation, compare linked images, and continue the clinical report."
            : "Coordinate acquisition, review imports, and move each order through quality control."
        }
        action={
          <Button
            variant="outline"
            size="sm"
            onClick={() => void cache.invalidateQueries({ queryKey: key })}
          >
            <RefreshCw size={14} />
            {t("Refresh")}
          </Button>
        }
      />
      <div className="ci-metrics">
        <Metric
          icon={<CalendarDays />}
          label="Matching orders"
          value={orders.data?.count}
        />
        <Metric
          icon={<Clock3 />}
          label="STAT on this page"
          value={
            orders.data?.results.filter((o) => o.priority === "stat").length
          }
        />
        <Metric
          icon={<CircleCheck />}
          label="Available on this page"
          value={
            orders.data?.results.filter((o) =>
              o.studies.some((s) => s.availability === "available"),
            ).length
          }
        />
        <Metric
          icon={<FileText />}
          label="Final reports on this page"
          value={
            orders.data?.results.filter((o) => o.report?.status === "final")
              .length
          }
        />
      </div>
      <div
        className={
          radiologist || !config?.permissions?.can_import_imaging
            ? ""
            : "ci-worklist-layout"
        }
      >
        <Frame stacked dense className="min-w-0">
          <FrameHeader>
            <form
              className="ci-toolbar"
              onSubmit={(e) => {
                e.preventDefault();
                resetFilters(() => setSearchTerm(search));
              }}
            >
              <InputGroup className="min-w-48 flex-1">
                <InputGroupAddon>
                  <Search />
                </InputGroupAddon>
                <InputGroupInput
                  aria-label={t("Search imaging orders")}
                  placeholder={t("Search patient, accession, procedure…")}
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              </InputGroup>
              <Button type="submit" variant="outline" size="sm">
                {t("Search")}
              </Button>
              <FilterSelect
                value={status ? t(status.replaceAll("_", " ")) : ""}
                label={t("Order status")}
                placeholder={t("All statuses")}
                options={statusLabels}
                onValueChange={(value) =>
                  resetFilters(() =>
                    setStatus(
                      workflowStatuses[statusLabels.indexOf(value ?? "")] ?? "",
                    ),
                  )
                }
                onClear={() => resetFilters(() => setStatus(""))}
              />
              <FilterSelect
                value={modality}
                label={t("Modality")}
                placeholder={t("All modalities")}
                options={
                  Array.isArray(config?.capabilities.supported_modalities)
                    ? config.capabilities.supported_modalities
                    : []
                }
                onValueChange={(value) =>
                  resetFilters(() => setModality(value ?? ""))
                }
                onClear={() => resetFilters(() => setModality(""))}
              />
            </form>
          </FrameHeader>
          {orders.isLoading ? (
            <Loading />
          ) : orders.error ? (
            <ErrorState
              error={orders.error}
              retry={() => void orders.refetch()}
            />
          ) : !orders.data?.results.length ? (
            <Empty
              title="No orders in this worklist"
              description="Orders appear here after an authorized imaging service request is placed in CARE."
            />
          ) : (
            <>
              <FramePanel className="overflow-hidden p-0">
                <Table>
                  <TableHeader>
                    <TableRow>
                      {[
                        "Patient / accession",
                        "Procedure",
                        "Priority",
                        "Schedule / station",
                        "Workflow",
                        "Images",
                        "Actions",
                      ].map((s) => (
                        <TableHead
                          key={s}
                          className={
                            s === "Actions"
                              ? "sticky right-0 z-20 min-w-28 border-l border-border bg-background"
                              : undefined
                          }
                        >
                          {t(s)}
                        </TableHead>
                      ))}
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {orders.data.results.map((order) => (
                      <TableRow
                        key={order.id}
                        className="ci-work-row"
                        data-testid={`order-row-${order.id}`}
                      >
                        <TableCell>
                          <Button
                            variant="link"
                            className="h-auto justify-start p-0 font-semibold"
                            onClick={() =>
                              setSelected(
                                selected?.id === order.id ? null : order,
                              )
                            }
                          >
                            {order.patient.name}
                          </Button>
                          <div className="ci-mono ci-muted">
                            {order.accession}
                          </div>
                        </TableCell>
                        <TableCell>
                          <strong className="ci-procedure">
                            {order.procedure}
                          </strong>
                          <div className="ci-muted">
                            {order.modality || t("Modality not configured")} ·{" "}
                            {order.facility.name}
                            {!hasConfiguredProtocol(order) && (
                              <div className="ci-fineprint">
                                {t(
                                  "Configure an imaging protocol before scheduling or importing images.",
                                )}
                              </div>
                            )}
                          </div>
                        </TableCell>
                        <TableCell>
                          <Badge
                            variant={
                              order.priority === "stat"
                                ? "destructive"
                                : order.priority === "urgent"
                                  ? "warning"
                                  : "secondary"
                            }
                          >
                            {order.priority === "stat"
                              ? "STAT"
                              : t(order.priority)}
                          </Badge>
                        </TableCell>
                        <TableCell>
                          <DateTime value={order.scheduled_at} />
                          <div className="ci-muted">
                            {order.station || t("Station unassigned")}
                          </div>
                        </TableCell>
                        <TableCell>
                          <Status value={order.status} />
                          {order.assigned_to && (
                            <div className="ci-muted">
                              {order.assigned_to.name}
                            </div>
                          )}
                        </TableCell>
                        <TableCell>
                          {order.studies.length ? (
                            order.studies.map((study) => (
                              <div key={study.id}>
                                <PathLink
                                  to={`${base}/studies/${study.id}`}
                                  data-testid={`study-link-${study.id}`}
                                  className="ci-text-link"
                                >
                                  {study.instance_count} {t("instances")}
                                  <ArrowRight size={13} />
                                </PathLink>
                                <Status value={study.availability} />
                              </div>
                            ))
                          ) : (
                            <span className="ci-muted">
                              {t("Awaiting images")}
                            </span>
                          )}
                        </TableCell>
                        <TableCell className="sticky right-0 z-10 min-w-28 border-l border-border bg-background">
                          <div className="ci-row-actions">
                            <Button
                              variant="outline"
                              size="xs"
                              onClick={() =>
                                setSelected(
                                  selected?.id === order.id ? null : order,
                                )
                              }
                            >
                              {t(
                                hasOrderPermission(
                                  order,
                                  config?.permissions,
                                  "can_manage_imaging_workflow",
                                )
                                  ? "Manage"
                                  : "Review",
                              )}
                            </Button>
                            <PathLink
                              to={`${base}/orders/${order.id}/report`}
                              className="ci-text-link"
                            >
                              {t("Report")}
                              <ArrowRight size={13} />
                            </PathLink>
                          </div>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </FramePanel>
              <FrameFooter className="ci-pagination">
                <span>
                  {offset + 1}–{Math.min(offset + PAGE_SIZE, orders.data.count)}{" "}
                  {t("of")} {orders.data.count}
                </span>
                <div>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={offset === 0}
                    onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                  >
                    {t("Previous")}
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={offset + PAGE_SIZE >= orders.data.count}
                    onClick={() => setOffset(offset + PAGE_SIZE)}
                  >
                    {t("Next")}
                  </Button>
                </div>
              </FrameFooter>
            </>
          )}
          <Dialog
            open={!!selected}
            onOpenChange={(open) => {
              if (!open) setSelected(null);
            }}
          >
            <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-4xl">
              <DialogHeader>
                <DialogTitle>{t("Manage imaging order")}</DialogTitle>
                <DialogDescription>
                  {selected
                    ? `${selected.patient.name} · ${selected.accession}`
                    : ""}
                </DialogDescription>
              </DialogHeader>
              <div className="min-w-0">
                {selected && (
                  <OrderActions
                    key={`${selected.id}-${selected.revision}`}
                    order={selected}
                    onClose={() => setSelected(null)}
                    onUpdated={(updated) =>
                      setSelected((current) =>
                        current?.id === updated.id ? updated : current,
                      )
                    }
                  />
                )}
              </div>
            </DialogContent>
          </Dialog>
        </Frame>
        {!radiologist && config?.permissions?.can_import_imaging && (
          <ImportPanel
            facilityId={facilityId}
            orders={orders.data?.results ?? []}
          />
        )}
      </div>
    </>
  );
}

function Metric({
  icon,
  label,
  value,
}: {
  icon: React.ReactNode;
  label: string;
  value?: number;
}) {
  const { t } = useImaging();
  return (
    <Card size="sm" className="ci-metric">
      <CardContent className="flex items-center gap-3 pt-4">
        <span className="ci-metric-icon">{icon}</span>
        <div>
          <p className="text-sm text-muted-foreground">{t(label)}</p>
          <p className="mt-1 text-2xl font-semibold tabular-nums">
            {value ?? "—"}
          </p>
        </div>
      </CardContent>
    </Card>
  );
}

function OrderActions({
  order,
  onClose,
  onUpdated,
}: {
  order: Order;
  onClose: () => void;
  onUpdated: (order: Order) => void;
}) {
  const { t, key, config } = useImaging();
  const canManage = hasOrderPermission(
    order,
    config?.permissions,
    "can_manage_imaging_workflow",
  );
  const canSchedule = canManage && hasConfiguredProtocol(order);
  const cache = useQueryClient();
  const [reason, setReason] = useState("");
  const [status, setStatus] = useState(order.allowed_transitions[0] ?? "");
  const [date, setDate] = useState(
    order.scheduled_at
      ? new Date(
          new Date(order.scheduled_at).getTime() -
            new Date(order.scheduled_at).getTimezoneOffset() * 60000,
        )
          .toISOString()
          .slice(0, 16)
      : "",
  );
  const [station, setStation] = useState(order.station ?? "");
  const [message, setMessage] = useState("");
  const [assignee, setAssignee] = useState(order.assigned_to?.id ?? "");
  const [assignmentReason, setAssignmentReason] = useState("");
  const users = useQuery({
    queryKey: [...key, "facility-users", order.facility.id],
    queryFn: ({ signal }) =>
      request<
        Page<{
          id: string;
          first_name: string;
          last_name: string;
          username: string;
        }>
      >(`/api/v1/facility/${segment(order.facility.id)}/users/?limit=100`, {
        signal,
      }),
    enabled: canManage,
    meta: { persist: false },
  });
  const action = useMutation({
    mutationFn: ({ path, body }: { path: string; body: unknown }) =>
      request<Order>(imagingPath(`orders/${segment(order.id)}/${path}/`), {
        method: "POST",
        body,
      }),
    onSuccess: (updated) => {
      void cache.invalidateQueries({ queryKey: key });
      setMessage(t("Order updated"));
      onUpdated(updated);
    },
  });
  const refresh = useMutation({
    mutationFn: () =>
      request<Order>(imagingPath(`orders/${segment(order.id)}/`)),
    onSuccess: onUpdated,
  });
  const submit = (path: string, body: Record<string, unknown>) =>
    action.mutate({ path, body: { ...body, revision: order.revision } });
  return (
    <section className="ci-order-detail" aria-label={t("Manage imaging order")}>
      <div className="ci-section-heading">
        <div>
          <SubsectionTitle>
            {order.patient.name} · {order.accession}
          </SubsectionTitle>
          <CoreOrderLink
            facilityId={order.facility.id}
            requestId={order.service_request_id}
          />
        </div>
        <Button
          variant="outline"
          size="sm"
          onClick={() => refresh.mutate()}
          disabled={refresh.isPending}
        >
          {t("Refresh order context")}
        </Button>
        <Button variant="ghost" size="sm" onClick={onClose}>
          {t("Close")}
        </Button>
      </div>
      {!canManage && (
        <p className="ci-callout">
          {t(
            "You can review this order. Workflow changes require additional permission.",
          )}
        </p>
      )}
      {!hasConfiguredProtocol(order) && (
        <p className="ci-callout">
          {t(
            "Configure an imaging protocol before scheduling or importing images.",
          )}
        </p>
      )}
      <FieldSet className="ci-form-grid ci-fieldset" disabled={!canManage}>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            submit("schedule", {
              scheduled_at: new Date(date).toISOString(),
              station,
            });
          }}
        >
          <FieldSet className="ci-fieldset" disabled={!canSchedule}>
            <DenseTitle>{t("Schedule acquisition")}</DenseTitle>
            <Label className="ci-form-label">
              {t("Scheduled time (local)")}
              <Input
                type="datetime-local"
                required
                value={date}
                onChange={(e) => setDate(e.target.value)}
              />
            </Label>
            <Label className="ci-form-label">
              {t("Station")}
              <Input
                required
                maxLength={16}
                value={station}
                onChange={(e) => setStation(e.target.value)}
              />
            </Label>
            <Button size="sm" type="submit" disabled={action.isPending}>
              {t("Save schedule")}
            </Button>
          </FieldSet>
        </form>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            submit("transition", { status, reason });
          }}
        >
          <DenseTitle>{t("Update fulfillment")}</DenseTitle>
          <Label className="ci-form-label">
            {t("Next status")}
            <SelectField
              className="w-full"
              value={status}
              onValueChange={(value) => setStatus(value)}
              disabled={!order.allowed_transitions.length}
              aria-label={t("Next status")}
            >
              {order.allowed_transitions.map((s) => (
                <option value={s} key={s}>
                  {t(s.replaceAll("_", " "))}
                </option>
              ))}
            </SelectField>
          </Label>
          <Label className="ci-form-label">
            {t("Transition reason")}
            <Textarea
              required
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              maxLength={1000}
            />
          </Label>
          <div className="ci-row-actions">
            <Button
              type="submit"
              size="sm"
              disabled={!status || action.isPending}
            >
              {t("Update status")}
            </Button>
            {order.status === "qc" &&
              order.studies.some((s) => s.availability === "available") && (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={!reason.trim() || action.isPending}
                  onClick={() => submit("qc", { approved: true, reason })}
                >
                  {t("Approve QC")}
                </Button>
              )}
          </div>
        </form>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            submit("assign", {
              user_id: assignee || null,
              reason: assignmentReason,
            });
          }}
        >
          <DenseTitle>{t("Assign interpretation")}</DenseTitle>
          <Label className="ci-form-label">
            {t("Assignee")}
            <SelectField
              className="w-full"
              value={assignee}
              onValueChange={(value) => setAssignee(value)}
              disabled={users.isLoading || !!users.error}
              aria-label={t("Assignee")}
            >
              <option value="">{t("Unassigned")}</option>
              {users.data?.results.map((user) => (
                <option key={user.id} value={user.id}>
                  {[user.first_name, user.last_name]
                    .filter(Boolean)
                    .join(" ") || user.username}
                </option>
              ))}
            </SelectField>
          </Label>
          <Label className="ci-form-label">
            {t("Assignment reason")}
            <Textarea
              required
              maxLength={1000}
              value={assignmentReason}
              onChange={(e) => setAssignmentReason(e.target.value)}
            />
          </Label>
          <Button
            size="sm"
            type="submit"
            disabled={
              action.isPending || !!users.error || !assignmentReason.trim()
            }
          >
            {t("Save assignment")}
          </Button>
          {users.error && <ErrorState error={users.error} />}
          <p className="ci-fineprint">
            {t("The assignee must have CARE access to this clinical order.")}
          </p>
        </form>
      </FieldSet>
      {action.error && <ErrorState error={action.error} />}
      {refresh.error && <ErrorState error={refresh.error} />}
      <p role="status" className="ci-success">
        {message}
      </p>
    </section>
  );
}

export function ImportPanel({
  facilityId,
  orders,
}: {
  facilityId: string;
  orders: Order[];
}) {
  const { t, key, config } = useImaging();
  const cache = useQueryClient();
  const [orderId, setOrderId] = useState("");
  const selectedOrder = orders.find((order) => order.id === orderId);
  const canUpload = selectedOrder
    ? hasConfiguredProtocol(selectedOrder) &&
      hasOrderPermission(
        selectedOrder,
        config?.permissions,
        "can_import_imaging",
      )
    : !orderId && !!config?.permissions?.can_import_imaging;
  const [files, setFiles] = useState<File[]>([]);
  const [reason, setReason] = useState("");
  const [receipts, setReceipts] = useState<Ingestion[]>([]);
  const [progress, setProgress] = useState(0);
  const upload = useMutation({
    mutationFn: async () => {
      const result: Ingestion[] = [];
      for (let i = 0; i < files.length; i++) {
        const body = new FormData();
        body.set("file", files[i]);
        if (orderId) body.set("order_id", orderId);
        else body.set("facility_id", facilityId);
        if (reason) body.set("reason", reason);
        const receipt = await request<Ingestion>(imagingPath("ingestions/"), {
          method: "POST",
          body,
        });
        result.push(receipt);
        setReceipts([...result]);
        setProgress(i + 1);
      }
      return result;
    },
    onSuccess: () => void cache.invalidateQueries({ queryKey: key }),
  });
  const finalize = useMutation({
    mutationFn: async () => {
      for (const id of new Set(
        receipts.map((r) => r.study_id).filter((id): id is string => !!id),
      )) {
        await request(imagingPath(`studies/${segment(id)}/finalize/`), {
          method: "POST",
          body: { reason: "Operator confirmed intended upload is complete" },
        });
      }
    },
    onSuccess: () => void cache.invalidateQueries({ queryKey: key }),
  });
  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!canUpload) return;
    setReceipts([]);
    setProgress(0);
    upload.mutate();
  }
  return (
    <Card className="ci-panel ci-import" data-testid="import-form">
      <div className="ci-import-heading">
        <span>
          <Upload size={19} />
        </span>
        <div>
          <SubsectionTitle>{t("Import images")}</SubsectionTitle>
          <p>{t("Manual DICOM upload")}</p>
        </div>
      </div>
      <p className="ci-muted">
        {t(
          "Confirm the patient and accession against the clinical order before linking images.",
        )}
      </p>
      <form onSubmit={handleSubmit}>
        <Label className="ci-form-label">
          {t("Clinical order")}
          <SelectField
            className="w-full"
            data-testid="order-select"
            value={orderId}
            onValueChange={(value) => setOrderId(value)}
            disabled={upload.isPending}
            aria-label={t("Clinical order")}
          >
            <option value="">
              {t("Unmatched import — reconciliation required")}
            </option>
            {orders.map((o) => (
              <option
                key={o.id}
                value={o.id}
                disabled={
                  !hasConfiguredProtocol(o) ||
                  !hasOrderPermission(
                    o,
                    config?.permissions,
                    "can_import_imaging",
                  )
                }
              >
                {o.accession} · {o.patient.name} · {o.procedure}
                {!hasConfiguredProtocol(o)
                  ? ` · ${t("Modality not configured")}`
                  : ""}
              </option>
            ))}
          </SelectField>
        </Label>
        <Label className="ci-upload-zone ci-form-label">
          <Upload size={23} />
          <strong>{t("Choose DICOM files")}</strong>
          <span>{t("DICOM instances only; no ZIP archives")}</span>
          <input
            data-testid="upload-files"
            aria-label={t("DICOM files")}
            type="file"
            multiple
            accept=".dcm,application/dicom"
            disabled={upload.isPending || !canUpload}
            onChange={(e) => {
              setFiles(Array.from(e.target.files ?? []));
              setReceipts([]);
              finalize.reset();
            }}
          />
        </Label>
        {files.length > 0 && (
          <p className="ci-muted">
            {files.length} {t("files selected")} ·{" "}
            {(files.reduce((s, f) => s + f.size, 0) / 1024 / 1024).toFixed(1)}{" "}
            MB
          </p>
        )}
        {!orderId && (
          <Label className="ci-form-label">
            {t("Import reason")}
            <Textarea
              value={reason}
              required
              onChange={(e) => setReason(e.target.value)}
              placeholder={t(
                "Describe the source and why an order could not be matched.",
              )}
            />
          </Label>
        )}
        <Button
          data-testid="upload-submit"
          type="submit"
          disabled={
            !canUpload ||
            !files.length ||
            upload.isPending ||
            files.length > 256
          }
          className="ci-full"
        >
          {upload.isPending
            ? t("Uploading {{done}} of {{total}}…", {
                done: progress,
                total: files.length,
              })
            : t("Upload DICOM")}
        </Button>
        {files.length > 256 && (
          <p role="alert">{t("Select no more than 256 files per batch.")}</p>
        )}
      </form>
      {upload.error && <ErrorState error={upload.error} />}
      {receipts.length > 0 && (
        <div className="ci-receipts" role="status">
          <DenseTitle>{t("Archive receipts")}</DenseTitle>
          {receipts.map((r) => (
            <div key={r.id}>
              <Status value={r.state} />
              {r.study_id && (
                <PathLink
                  className="ci-text-link"
                  to={`/facility/${facilityId}/imaging/studies/${r.study_id}`}
                >
                  {t("View study")}
                  <ArrowRight size={13} />
                </PathLink>
              )}
              {r.case_id && (
                <PathLink to={`/facility/${facilityId}/imaging/reconciliation`}>
                  {t("Review reconciliation")}
                </PathLink>
              )}
            </div>
          ))}
        </div>
      )}
      {upload.isSuccess &&
        receipts.some((r) => r.study_id) &&
        !finalize.isSuccess && (
          <div className="ci-callout">
            <p>
              {t(
                "Archive receipt does not mean the acquisition is complete. Confirm all intended instances have been uploaded.",
              )}
            </p>
            <Button
              variant="outline"
              size="sm"
              onClick={() => finalize.mutate()}
              disabled={finalize.isPending}
            >
              {t("Complete import")}
            </Button>
          </div>
        )}
      {finalize.error && <ErrorState error={finalize.error} />}
      {finalize.isSuccess && (
        <p className="ci-success" role="status">
          {t("Import finalized. Review the study and record QC separately.")}
        </p>
      )}
      <p className="ci-fineprint">
        {t(
          "Unmatched or conflicting identifiers stay quarantined until an authorized review.",
        )}
      </p>
    </Card>
  );
}
