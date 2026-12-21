import { request } from "../../api/client";
import type { components } from "../../api/generated";
import type { ReportAssistant, ReportSuggestion } from "../native/reportPanel";

export type Capabilities = components["schemas"]["ImagingCapabilities"];
export type ModelChoice = components["schemas"]["ImagingModelCapabilities"];

export function modelKey({ provider, model, ct_task }: ModelChoice) {
  return JSON.stringify([provider, model, ct_task]);
}

// Scope the choice to the viewer grant. Never switch a selected destination
// implicitly, even when a capability refresh removes or reorders models.
export function resolveModel(catalog: Capabilities, selected?: string) {
  const { modality, total, alternatives, ...primary } = catalog;
  if (
    !Number.isSafeInteger(total) ||
    total <= 0 ||
    (alternatives !== undefined && !Array.isArray(alternatives))
  )
    return;
  const choices: ModelChoice[] = [primary, ...(alternatives ?? [])];
  for (const choice of choices) {
    if (
      typeof choice?.provider !== "string" ||
      !choice.provider.trim() ||
      typeof choice.model !== "string" ||
      !choice.model.trim() ||
      (choice.volume !== undefined && typeof choice.volume !== "boolean") ||
      typeof choice.findings !== "boolean" ||
      typeof choice.can_draft !== "boolean" ||
      typeof choice.can_review !== "boolean" ||
      (!choice.findings && !choice.can_draft) ||
      !Number.isSafeInteger(choice.max_images) ||
      choice.max_images < 0 ||
      ((choice.findings || choice.can_review) && !choice.max_images)
    )
      return;
    if (choice.volume) {
      if (
        modality !== "CT" ||
        choice.max_images !== total ||
        choice.can_draft ||
        choice.can_review ||
        !choice.ct_task ||
        !["detection", "segmentation", "nodule_report"].includes(choice.ct_task)
      )
        return;
    } else if (choice.ct_task !== undefined) return;
  }
  const active =
    selected === undefined
      ? primary
      : choices.find((choice) => modelKey(choice) === selected);
  if (!active) return;
  // Only study metadata is shared. The primary may itself be a CT processor.
  return { choices, data: { ...active, modality, total } };
}

type Frame = components["schemas"]["ImagingFindingsFrame"];

export interface StudyProgress {
  scope: string;
  frames: Frame[];
  files: Record<string, string>;
}

// Prefer a localized example for a repeated description. Preserve separate
// sites, even when the model used the exact same wording for both.
export function representativeFrames(frames: Frame[]) {
  const selected = new Set<Frame["findings"][number]>();
  const sites = new Map<string, number[][]>();
  for (const localized of [true, false]) {
    for (const frame of frames) {
      for (const finding of frame.findings) {
        const { box, text } = finding;
        if (Boolean(box.length) !== localized) continue;
        const key =
          frame.series_uid + ":" + text.toLowerCase().replace(/[.\s]+$/, "");
        const boxes = sites.get(key) ?? [];
        if (boxes.length && !localized) continue;
        if (localized) {
          const y = (box[0] + box[2]) / 2;
          const x = (box[1] + box[3]) / 2;
          if (
            boxes.some(
              ([top, left, bottom, right]) =>
                top <= y && y <= bottom && left <= x && x <= right,
            )
          )
            continue;
        }
        boxes.push(box);
        sites.set(key, boxes);
        selected.add(finding);
      }
    }
  }
  return frames.flatMap((frame) => {
    const findings = frame.findings.filter((item) => selected.has(item));
    return findings.length ? [{ ...frame, findings }] : [];
  });
}

// Receipt order is not necessarily the viewer's anatomical order. Context
// slices are real, unmarked sources and must not manufacture extra findings.
export function reportFrames(frames: Frame[], volume = false) {
  const keys = frames.filter((frame) => frame.key_image);
  if (!keys.length) return representativeFrames(frames);
  const target = keys.find((f) => f.key_image?.role === "target");
  if (
    !volume ||
    !target ||
    keys.length > 4 ||
    new Set(keys.map((f) => f.key_image!.number)).size !== keys.length ||
    frames.some(
      (f) =>
        f.series_uid !== target.series_uid ||
        (f === target) !== Boolean(f.findings.length),
    )
  )
    throw new Error("Invalid key image group");
  for (const frame of keys) {
    const key = frame.key_image!;
    if (
      key.role !== (frame === target ? "target" : "context") ||
      !Number.isSafeInteger(key.number) ||
      key.number < 1 ||
      key.number > frames.length ||
      !Number.isFinite(key.spacing_mm) ||
      key.spacing_mm <= 0 ||
      key.spacing_mm > 100 ||
      key.spacing_mm !== target.key_image!.spacing_mm
    )
      throw new Error("Invalid key image metadata");
  }
  return keys.sort((a, b) => a.key_image!.number - b.key_image!.number);
}

interface Options {
  base: string;
  sessionId: string;
  data: Capabilities;
  current?: StudyProgress;
  publish: (
    report: string,
    frames: Frame[],
    files: Record<string, string>,
  ) => void;
  refresh: (report: string) => Promise<void>;
}

// A single outline belongs to the target image only. X,Y vertices use the
// same normalized grid as the Y,X,Y,X bounds. Reject malformed responses
// before uploading the first of the linked figures.
function validContour(points: number[][] | undefined, box: number[]) {
  if (
    !Array.isArray(points) ||
    points.length < 3 ||
    points.length > 256 ||
    box.length !== 4
  )
    return false;
  const [top, left, bottom, right] = box;
  let area = 0;
  const seen = new Set<number>();
  for (const point of points) {
    if (!Array.isArray(point) || point.length !== 2) return false;
    const [x, y] = point;
    if (
      !Number.isInteger(x) ||
      !Number.isInteger(y) ||
      x < left ||
      x > right ||
      y < top ||
      y > bottom
    )
      return false;
    seen.add(x * 1001 + y);
  }
  for (let i = 0; i < points.length; i++) {
    const [x, y] = points[i];
    const [u, v] = points[(i + 1) % points.length];
    area += x * v - y * u;
  }
  return area !== 0 && seen.size === points.length;
}

export function connectAssistant({
  base,
  sessionId,
  data,
  current,
  publish,
  refresh,
}: Options): Omit<ReportAssistant, "requested" | "acknowledge"> {
  const { provider, model, total, max_images } = data;
  const report = data.volume && data.ct_task === "nodule_report";
  const segmentation =
    data.volume && (report || data.ct_task === "segmentation");
  const initial = current?.frames ?? [];
  async function submit(
    task:
      { task: "findings"; offset: number } | { task: "draft"; notes: string },
    signal: AbortSignal,
  ) {
    if (!provider || !model) throw new Error("Missing model assignment");
    const body: components["schemas"]["ImagingAIRequest"] = {
      session_id: sessionId,
      provider,
      model,
      consent: true,
      ...task,
      // Bind consent to the advertised local task even when the catalog
      // changes after selection. A retired CT pair must never route previews.
      ...(data.volume && data.ct_task && task.task === "findings"
        ? { ct_task: data.ct_task }
        : {}),
    };
    const result = await request<components["schemas"]["ImagingAIResult"]>(
      base + "imaging-ai/",
      { method: "POST", body, signal },
    );
    signal.throwIfAborted();
    if (result.provider !== body.provider || result.model !== body.model)
      throw new Error("The configured model changed");
    return result;
  }

  async function analyze(reportId: string, signal: AbortSignal) {
    let frames = initial;
    let files = current?.files ?? {};
    const seen = new Set(frames.map((f) => f.sop_uid));
    let selected: Frame[] | undefined;
    while (frames.length < total) {
      const offset = frames.length;
      const result = await submit({ task: "findings", offset }, signal);
      if (
        !("frames" in result) ||
        result.total !== total ||
        !result.frames.length ||
        result.frames.length !== Math.min(max_images, total - offset)
      )
        throw new Error("Incomplete study");
      for (const [i, frame] of result.frames.entries()) {
        if (
          frame.index !== offset + i + 1 ||
          !frame.series_uid ||
          !frame.sop_uid ||
          seen.has(frame.sop_uid) ||
          !("findings" in frame) ||
          !Array.isArray(frame.findings)
        )
          throw new Error("Image reference mismatch");
        seen.add(frame.sop_uid);
        for (const { text, box, contour, impression } of frame.findings) {
          if (
            (report
              ? typeof impression !== "string" ||
                !impression.trim() ||
                impression.length > 300 ||
                /[\r\n]/.test(impression)
              : impression !== undefined) ||
            !text?.trim() ||
            text.length > 300 ||
            /[\r\n]/.test(text) ||
            !Array.isArray(box) ||
            (segmentation
              ? frame.key_image?.role !== "target" ||
                frame.findings.length !== 1 ||
                !validContour(contour, box)
              : contour !== undefined) ||
            (box.length &&
              (box.length !== 4 ||
                !box.every((v) => Number.isInteger(v) && v >= 0 && v <= 1000) ||
                box[0] >= box[2] ||
                box[1] >= box[3]))
          )
            throw new Error("Invalid finding");
        }
      }
      frames = frames.concat(result.frames as Frame[]);
      // Do not cache a bad key-image selection. A retry must be able to
      // request a fresh result instead of reusing invalid source metadata.
      if (frames.length === total) selected = reportFrames(frames, data.volume);
      publish(reportId, frames, files);
    }

    // No report writes until every source has been accounted for. Retry only
    // missing figures when an upload fails or the viewer grant is renewed.
    const suggestions: ReportSuggestion[] = [];
    selected ??= reportFrames(frames, data.volume);
    const center = selected.find(
      (f) => f.key_image?.role === "target",
    )?.key_image;
    try {
      for (const frame of selected) {
        signal.throwIfAborted();
        let fileId = files[frame.sop_uid];
        if (!fileId) {
          const body = new FormData();
          body.set("report_id", reportId);
          body.set("session_id", sessionId);
          body.set("series_uid", frame.series_uid);
          body.set("sop_uid", frame.sop_uid);
          body.set(
            "name",
            "CareAI · " +
              data.modality +
              " · " +
              (frame.key_image?.number ?? suggestions.length + 1),
          );
          body.set(
            "suggested_regions",
            JSON.stringify(
              frame.findings.map((f) => f.box).filter((box) => box.length),
            ),
          );
          const contour = frame.findings[0]?.contour;
          if (segmentation && contour) {
            body.set("suggested_contour", JSON.stringify(contour));
          }
          const saved = await request<
            components["schemas"]["NativeKeyImageResult"]
          >(base + "key-images/", { method: "POST", body, signal });
          signal.throwIfAborted();
          if (saved.report_id !== reportId || !saved.id)
            throw new Error("Unexpected attachment");
          fileId = saved.id;
          files = { ...files, [frame.sop_uid]: fileId };
          publish(reportId, frames, files);
        }
        const suggestion: ReportSuggestion = {
          fileId,
          findings: frame.findings.map((f) => f.text),
          ...(report && frame.findings[0]?.impression
            ? { impression: frame.findings[0].impression }
            : {}),
        };
        if (frame.key_image && center) {
          const { number, spacing_mm } = frame.key_image;
          suggestion.keyImage = {
            number,
            total,
            spacingMm: spacing_mm,
            offsetMm: (number - center.number) * spacing_mm,
          };
        }
        suggestions.push(suggestion);
      }
    } finally {
      if (Object.keys(files).length) await refresh(reportId);
    }
    signal.throwIfAborted();
    return suggestions;
  }

  async function draft(notes: string, signal: AbortSignal) {
    const result = await submit({ task: "draft", notes }, signal);
    if (!("draft" in result) || !result.draft?.trim())
      throw new Error("Missing draft");
    return result.draft;
  }

  return {
    id: JSON.stringify([
      sessionId,
      modelKey(data),
      data.findings,
      data.can_draft,
      total,
    ]),
    volume: data.volume,
    provider,
    model,
    total,
    reviewed: initial.length,
    analyze: data.findings && max_images > 0 ? analyze : undefined,
    draft: !data.volume && data.can_draft ? draft : undefined,
  };
}
