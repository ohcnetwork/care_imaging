import {
  FilePenLine,
  Sparkles,
  ScanSearch,
  Shapes,
  WholeWord,
} from "lucide-react";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "../../components/ui/select";
import { useImaging } from "../../context";
import { Button } from "../../components/ui/button";
import type { ReportAssistant } from "../native/reportPanel";
import { modelKey, type ModelChoice } from "./reportAssistant";

export { connectAssistant, resolveModel, modelKey } from "./reportAssistant";

interface Assistant {
  choices: ModelChoice[];
  selected: string;
  locked: boolean;
  choose: (key: string) => void;
  start: () => void;
  connection: ReportAssistant;
}

export function Controls({
  assistant,
  writing,
  showReport,
}: {
  assistant: Assistant;
  writing: boolean;
  showReport: () => void;
}) {
  const { t } = useImaging();
  return (
    <>
      <CareAITasks assistant={assistant} />
      {assistant.connection.analyze && !writing && (
        <Button
          size="sm"
          variant="ghost"
          className="ci-writing-toggle"
          disabled={assistant.locked}
          title={t(
            assistant.connection.volume
              ? "Process {{total}} CT slices locally with {{provider}} for a preliminary draft. Verify all suggestions."
              : "Send {{total}} image previews to {{provider}} for a preliminary draft. Verify all suggestions.",
            {
              total: assistant.connection.total,
              provider: assistant.connection.provider,
            },
          )}
          onClick={() => {
            assistant.start();
            showReport();
          }}
        >
          <Sparkles aria-hidden="true" />
          {t("Draft with CareAI")}
        </Button>
      )}
    </>
  );
}

function CareAITasks({ assistant }: { assistant: Assistant }) {
  const { t } = useImaging();
  const { choices, connection, selected, choose, locked } = assistant;
  const groups = [
    {
      title: t("Local CT · {{count}} slices", { count: connection.total }),
      items: choices.filter((item) => item.volume),
    },
    {
      title: t("Report tools"),
      items: choices.filter((item) => !item.volume),
    },
  ];

  function task(item: ModelChoice) {
    if (item.ct_task === "nodule_report")
      return { Icon: ScanSearch, title: t("Detect, measure and draft") };
    if (item.ct_task === "segmentation")
      return { Icon: Shapes, title: t("Outline and estimate volume") };
    if (item.ct_task === "detection")
      return { Icon: ScanSearch, title: t("Find and mark candidates") };
    if (item.findings)
      return { Icon: FilePenLine, title: t("Draft from image previews") };
    return { Icon: WholeWord, title: t("Format report text") };
  }

  const current = choices.find((item) => modelKey(item) === selected);
  if (!current || choices.length < 2) return null;
  const { Icon, title } = task(current);
  return (
    <Select value={selected} onValueChange={choose} disabled={locked}>
      <SelectTrigger
        size="sm"
        className="ci-model-trigger"
        aria-label={t("CareAI model")}
        title={[title, current.provider, current.model].join(" · ")}
      >
        <Icon aria-hidden="true" />
        <SelectValue>
          {current.ct_task === "nodule_report"
            ? t("Lung nodule report · Local")
            : current.provider +
              " · " +
              (current.ct_task === "segmentation"
                ? t("Outline")
                : current.ct_task === "detection"
                  ? t("Detect")
                  : current.model)}
        </SelectValue>
      </SelectTrigger>
      <SelectContent
        align="start"
        sideOffset={8}
        className="ci-model-list ci-viewer-options"
      >
        {groups.map(
          ({ title, items }) =>
            items.length > 0 && (
              <SelectGroup key={title}>
                <SelectLabel>{title}</SelectLabel>
                {items.map((item) => {
                  const { Icon, title } = task(item);
                  return (
                    <SelectItem
                      key={modelKey(item)}
                      value={modelKey(item)}
                      textValue={[title, item.provider, item.model].join(" · ")}
                    >
                      <span className="ci-model-option">
                        <Icon aria-hidden="true" />
                        <strong>{title}</strong>
                        <span>
                          {item.provider} · {item.model}
                        </span>
                      </span>
                    </SelectItem>
                  );
                })}
              </SelectGroup>
            ),
        )}
      </SelectContent>
    </Select>
  );
}
