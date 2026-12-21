import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { imagingPath, request, segment } from "../../api/client";
import { useImaging } from "../../context";
import type { Capabilities, StudyProgress } from "../ai/reportAssistant";

export function useReportAssistant(
  orderId: string,
  studyId: string | undefined,
  modality: string | undefined,
  sessionId: string | undefined,
  reportId: string | undefined,
  progress: StudyProgress | undefined,
  update: (progress: StudyProgress) => void,
) {
  const { key } = useImaging();
  const client = useQueryClient();
  const [requested, setRequested] = useState<string>();
  const [selection, setSelection] = useState<{
    session: string;
    key: string;
  }>();
  const [running, setRunning] = useState(0);
  const base = imagingPath("native/service-requests/" + segment(orderId) + "/");
  // The ordinary viewer must keep working without this optional code or its API.
  const [tools, setTools] = useState<typeof import("../ai")>();
  useEffect(() => {
    if (!sessionId || tools) return;
    void import("../ai").then(setTools).catch(() => undefined);
  }, [sessionId, tools]);
  const { data: catalog, isError } = useQuery({
    queryKey: [...key, "imaging-ai", orderId, sessionId],
    enabled: !!sessionId && !!tools,
    queryFn: ({ signal }) =>
      request<Capabilities>(
        base + "imaging-ai/?session_id=" + segment(sessionId!),
        { signal },
      ),
    retry: false,
    staleTime: Infinity,
    gcTime: 0,
    meta: { persist: false },
  });
  if (
    !tools ||
    isError ||
    !studyId ||
    !sessionId ||
    !catalog ||
    catalog.modality !== modality
  )
    return;

  const { resolveModel, connectAssistant, modelKey, Controls } = tools;
  const resolved = resolveModel(
    catalog,
    selection?.session === sessionId ? selection.key : undefined,
  );
  if (!resolved) return;
  const { choices, data } = resolved;
  const scope = (report: string) =>
    JSON.stringify([
      ...key,
      orderId,
      studyId,
      report,
      modelKey(data),
      data.total,
    ]);
  const current =
    reportId && progress?.scope === scope(reportId) ? progress : undefined;
  const connection = connectAssistant({
    base,
    sessionId,
    data,
    current,
    publish: (report, frames, files) =>
      update({ scope: scope(report), frames, files }),
    refresh: async (report) => {
      await Promise.all([
        client.invalidateQueries({
          queryKey: ["files", "diagnostic_report", report],
        }),
        client.invalidateQueries({
          queryKey: [...key, "report-views", orderId, report],
        }),
      ]);
    },
  });
  const { analyze, draft } = connection;
  async function track<T>(run: () => Promise<T>) {
    setRunning((count) => count + 1);
    try {
      return await run();
    } finally {
      setRunning((count) => count - 1);
    }
  }
  return {
    Controls,
    choices,
    selected: modelKey(data),
    locked: running > 0 || requested === connection.id,
    choose(value: string) {
      if (
        !running &&
        requested !== connection.id &&
        choices.some((choice) => modelKey(choice) === value)
      ) {
        setSelection({ session: sessionId, key: value });
      }
    },
    start: () => setRequested(connection.id),
    connection: {
      ...connection,
      analyze:
        analyze &&
        ((...args: Parameters<typeof analyze>) =>
          track(() => analyze(...args))),
      draft:
        draft &&
        ((...args: Parameters<typeof draft>) => track(() => draft(...args))),
      requested: requested === connection.id,
      acknowledge: () => setRequested(undefined),
    },
  };
}
