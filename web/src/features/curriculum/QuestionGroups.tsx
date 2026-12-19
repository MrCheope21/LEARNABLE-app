import { memo, useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { reorder } from "../../api/endpoints";
import { CollapsibleSection } from "../../components/Collapsible";
import { SortableList } from "../../components/SortableList";
import { useLabels } from "../../components/useLabels";
import { useI18n } from "../../i18n";
import type { ChapterGroup, ConceptGroup } from "./questionView";
import { QuestionRow, type RowActions } from "./QuestionRow";

type Shared = RowActions & {
  courseId: string;
  selected: ReadonlySet<string>;
  /** The question whose editor is open. */
  editing: string | null;
  busy: boolean;
  /** A search is on: every section is open, and there's no reordering of a partial list. */
  searching: boolean;
  onToggleSection: (id: string) => void;
  onReordered: () => void;
};

/** The questions by chapter, topic and concept; each group collapses and can be selected whole. */
export const QuestionGroups = memo(function QuestionGroups({
  groups,
  isCollapsed,
  ...shared
}: Shared & { groups: ChapterGroup[]; isCollapsed: (id: string) => boolean }) {
  const { searching, selected, editing, onSelect, onToggleSection } = shared;
  const section = (id: string, label: string) => ({
    id,
    label,
    // Search results are never hidden inside a collapsed section.
    expanded: searching || !isCollapsed(id),
    onToggle: () => onToggleSection(id),
  });
  return groups.map(({ chapter, ids, topics }) => (
    <CollapsibleSection
      key={chapter.id}
      {...section(chapter.id, chapter.title)}
      as="section"
      className="card question-group"
      labelledBy={`qc-${chapter.id}`}
      heading={
        <>
          <GroupCheckbox label={chapter.title} ids={ids} selected={selected} onToggle={onSelect} />
          <h2 id={`qc-${chapter.id}`}>{chapter.title}</h2>
        </>
      }
    >
      {topics.map(({ topic, ids: topicIds, concepts }) => (
        <CollapsibleSection
          key={topic.id}
          {...section(topic.id, topic.title)}
          className="question-topic"
          heading={
            <>
              <GroupCheckbox label={topic.title} ids={topicIds} selected={selected} onToggle={onSelect} />
              <h3>{topic.title}</h3>
            </>
          }
        >
          {concepts.map((group) => (
            <ConceptQuestions
              key={group.concept.id}
              {...shared}
              {...group}
              expanded={searching || !isCollapsed(group.concept.id)}
              editing={group.items.some((i) => i.id === editing) ? editing : null}
            />
          ))}
        </CollapsibleSection>
      ))}
    </CollapsibleSection>
  ));
});

type ConceptProps = Shared & ConceptGroup & { expanded: boolean };

/** The same for this concept: a selection that changed elsewhere in the course doesn't count. */
function sameForConcept(before: ConceptProps, after: ConceptProps): boolean {
  return (Object.keys(after) as (keyof ConceptProps)[]).every(
    (key) => before[key] === after[key] || (key === "selected" && after.items.every((i) => before.selected.has(i.id) === after.selected.has(i.id))),
  );
}

const ConceptQuestions = memo(function ConceptQuestions({
  concept,
  items,
  expanded,
  courseId,
  selected,
  editing,
  busy,
  searching,
  onToggleSection,
  onReordered,
  onSelect,
  onEdit,
  onSaved,
  onDelete,
  onPause,
}: ConceptProps) {
  const { t } = useI18n();
  const { count } = useLabels();
  const row = (item: ConceptGroup["items"][number]) => (
    <QuestionRow
      item={item}
      selected={selected.has(item.id)}
      editing={editing === item.id}
      busy={busy}
      onSelect={onSelect}
      onEdit={onEdit}
      onSaved={onSaved}
      onDelete={onDelete}
      onPause={onPause}
    />
  );
  const [only] = items;
  // A concept holding one question (as imports make them): the question alone.
  if (items.length === 1 && only) return <div className="question-single">{row(only)}</div>;
  return (
    <CollapsibleSection
      id={concept.id}
      label={concept.title}
      expanded={expanded}
      onToggle={() => onToggleSection(concept.id)}
      className="question-concept"
      heading={
        <>
          <GroupCheckbox label={concept.title} ids={items.map((i) => i.id)} selected={selected} onToggle={onSelect} />
          <Link to={`/courses/${courseId}/concepts/${concept.id}`}>{concept.title}</Link>
        </>
      }
      collapsedSummary={<span className="hint">{count("unit.question", items.length)}</span>}
    >
      <SortableList
        className="question-list"
        items={items}
        itemLabel={(item) => item.questions[0]?.text ?? item.title}
        disabledReason={searching ? t("q.clearToReorder") : undefined}
        onReorder={async (ids) => {
          await reorder.learningItems(concept.id, ids);
          onReordered();
        }}
        renderItem={row}
      />
    </CollapsibleSection>
  );
}, sameForConcept);

/** Selects every shown question inside a chapter, topic or concept; partly selected shows a dash. */
function GroupCheckbox({
  label,
  ids,
  selected,
  onToggle,
}: {
  label: string;
  ids: string[];
  selected: ReadonlySet<string>;
  onToggle: (ids: string[], on: boolean) => void;
}) {
  const { t } = useI18n();
  const ref = useRef<HTMLInputElement>(null);
  const count = ids.filter((id) => selected.has(id)).length;
  useEffect(() => {
    if (ref.current) ref.current.indeterminate = count > 0 && count < ids.length;
  }, [count, ids.length]);
  return (
    <input
      ref={ref}
      type="checkbox"
      className="group-checkbox"
      checked={ids.length > 0 && count === ids.length}
      onChange={(e) => onToggle(ids, e.target.checked)}
      aria-label={t("q.groupSelect", { label })}
    />
  );
}
