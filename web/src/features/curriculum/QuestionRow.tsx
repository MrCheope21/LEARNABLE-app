import { memo } from "react";
import type { Schemas } from "../../api/client";
import { useReadOnlyCourse } from "../../components/CourseAccess";
import { FormatBadge } from "../../components/FormatBadge";
import { Icon } from "../../components/Icon";
import { PriorityBadge, PrioritySelect } from "../../components/PriorityBadge";
import { useLabels } from "../../components/useLabels";
import { useI18n } from "../../i18n";
import { ItemEditor } from "./ItemEditor";
import { QuestionImageEditor } from "./QuestionImageEditor";
import { ReferenceDrawingEditor } from "./ReferenceDrawingEditor";

type Item = Schemas["LearningItemRead"];

/**
 * What a row can ask for. The page keeps these functions the same between renders: a tick or a
 * keystroke then redraws only the rows it changes, not every question of the course.
 */
export type RowActions = {
  onSelect: (ids: string[], on: boolean) => void;
  onEdit: (id: string) => void;
  onSaved: () => void;
  onDelete: (item: Item) => void;
  onPause: (item: Item) => void;
};

export const QuestionRow = memo(function QuestionRow({
  item,
  selected,
  onSelect,
  editing,
  onEdit,
  onSaved,
  onDelete,
  onPause,
  busy,
}: {
  item: Item;
  selected: boolean;
  editing: boolean;
  busy: boolean;
} & RowActions) {
  const { t } = useI18n();
  const { memoryStateLabel } = useLabels();
  const first = item.questions[0]?.text ?? item.title;
  const others = item.questions.length - 1;
  const readOnly = useReadOnlyCourse();
  return (
    <div className={selected ? "question-row selected" : "question-row"}>
      <input type="checkbox" checked={selected} onChange={(e) => onSelect([item.id], e.target.checked)} aria-label={t("q.select", { text: first })} />
      <div className="question-text">
        <span>
          {first} <PriorityBadge priority={item.priority} />
          <FormatBadge format={item.answer_format} />
        </span>
        <span className="hint">
          {others > 0 && `${t(others === 1 ? "q.otherWordings.one" : "q.otherWordings.other", { n: others })} · `}
          {memoryStateLabel[item.review_state.state]}
          {item.paused && ` · ${t("card.paused")}`}
          {!item.in_training && ` · ${t("concept.notTraining")}`}
        </span>
      </div>
      <span className="row-actions">
        {readOnly ? (
          <PrioritySelect item={item} onSaved={onSaved} />
        ) : (
          <button type="button" className="link" aria-expanded={editing} onClick={() => onEdit(item.id)}>
            {editing ? t("common.close") : t("common.edit")}
          </button>
        )}
        <button type="button" className="link" disabled={busy} onClick={() => onPause(item)} title={item.paused ? t("q.resumeOneHint") : t("q.pauseOneHint")}>
          {item.paused ? t("q.resumeOne") : t("q.pauseOne")}
        </button>
        {!readOnly && (
          <button type="button" className="icon-button danger" disabled={busy} onClick={() => onDelete(item)} aria-label={t("q.deleteOne", { text: first })} title={t("common.delete")}>
            <Icon name="trash" size={18} />
          </button>
        )}
      </span>
      {editing && !readOnly && (
        <>
          <ItemEditor item={item} onSaved={onSaved} />
          <QuestionImageEditor item={item} onChanged={onSaved} />
          <ReferenceDrawingEditor item={item} onChanged={onSaved} />
        </>
      )}
    </div>
  );
});
