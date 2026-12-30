import { useI18n } from "../i18n";

/** "Open question", "Multiple choice" or "Answer by drawing" next to a question. */
export function FormatBadge({ format }: { format: string }) {
  const { t } = useI18n();
  const label = format === "CHOICE" ? t("choice.badge") : format === "DRAWING" ? t("drawing.answerBy") : t("choice.openBadge");
  return <span className="pill">{label}</span>;
}
