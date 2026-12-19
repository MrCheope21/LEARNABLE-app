import { useId } from "react";
import { Link } from "react-router-dom";
import type { Schemas } from "../../api/client";
import { useReadOnlyCourse } from "../../components/CourseAccess";
import { PRIORITIES } from "../../components/PriorityBadge";
import { Tooltip } from "../../components/Tooltip";
import { useLabels } from "../../components/useLabels";
import { useI18n } from "../../i18n";
import { studyLink } from "../study/studyLink";

/** What can be done to the selected questions, all together. */
export function BulkBar({
  courseId,
  ids,
  moving,
  busy,
  deleting,
  onAction,
  onMove,
  onDelete,
  onClear,
}: {
  courseId: string;
  ids: string[];
  moving: boolean;
  busy: boolean;
  deleting: boolean;
  onAction: (change: Pick<Schemas["BulkItemAction"], "action" | "priority">) => void;
  onMove: () => void;
  onDelete: () => void;
  onClear: () => void;
}) {
  const { t } = useI18n();
  const { priorityLabel } = useLabels();
  const readOnly = useReadOnlyCourse();
  const priorityId = useId();
  return (
    <div className="bulk-bar" role="toolbar" aria-label={t("q.selectedAria")}>
      <strong>{t("q.selectedCount", { n: ids.length })}</strong>
      {!readOnly && (
        <button type="button" className="primary" aria-expanded={moving} onClick={onMove}>
          {t("q.moveTo")}
        </button>
      )}
      <button type="button" disabled={busy} onClick={() => onAction({ action: "pause" })}>
        {t("menu.pause")}
      </button>
      <button type="button" disabled={busy} onClick={() => onAction({ action: "resume" })}>
        {t("menu.resume")}
      </button>
      <label className="sr-only" htmlFor={priorityId}>
        {t("q.setPriority")}
      </label>
      <select
        id={priorityId}
        value=""
        disabled={busy}
        onChange={(e) => e.target.value && onAction({ action: "set_priority", priority: Number(e.target.value) })}
      >
        <option value="">{t("q.setPriorityPlaceholder")}</option>
        {PRIORITIES.map((p) => (
          <option key={p} value={p}>
            {priorityLabel[p]}
          </option>
        ))}
      </select>
      <Tooltip text={t("q.reviewSelectedHelp")}>
        <Link className="button" to={studyLink(courseId, "PRACTICE", { itemIds: ids.slice(0, 100) })}>
          {t("concept.reviewOwn")}
        </Link>
      </Tooltip>
      {!readOnly && (
        <button type="button" className="danger" disabled={busy || deleting} onClick={onDelete}>
          {t("common.delete")}
        </button>
      )}
      <button type="button" className="link" onClick={onClear}>
        {t("q.clearSelection")}
      </button>
    </div>
  );
}
