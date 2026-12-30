import { useId, useMemo, type ReactNode } from "react";
import type { Schemas } from "../../api/client";
import { PRIORITIES } from "../../components/PriorityBadge";
import { useLabels } from "../../components/useLabels";
import { useI18n } from "../../i18n";
import type { QuestionFilter } from "./questionView";

/** Search, priority, and where to look: a chapter (and a topic in it), or the whole course. */
export function QuestionFilters({
  chapters,
  items,
  filter,
  onChange,
  children,
}: {
  chapters: Schemas["ChapterOutline"][];
  items: Schemas["LearningItemRead"][];
  filter: QuestionFilter;
  onChange: (change: Partial<QuestionFilter>) => void;
  /** The buttons that follow the filters. */
  children: ReactNode;
}) {
  const { t } = useI18n();
  const { priorityLabel } = useLabels();
  const id = useId();
  const perPriority = useMemo(() => {
    const counts = new Map<number, number>();
    for (const item of items) counts.set(item.priority, (counts.get(item.priority) ?? 0) + 1);
    return counts;
  }, [items]);
  const topics = chapters.find((c) => c.id === filter.chapterId)?.topics ?? [];
  return (
    <div className="toolbar">
      <label className="sr-only" htmlFor={id}>
        {t("q.search")}
      </label>
      <input id={id} type="search" placeholder={t("q.searchPlaceholder")} value={filter.text} onChange={(e) => onChange({ text: e.target.value })} />
      <label className="sr-only" htmlFor={`${id}-priority`}>
        {t("priority.label")}
      </label>
      <select
        id={`${id}-priority`}
        className="priority-filter"
        value={filter.priority ?? ""}
        onChange={(e) => onChange({ priority: e.target.value ? Number(e.target.value) : null })}
      >
        <option value="">{t("q.allPriorities")}</option>
        {PRIORITIES.map((p) => (
          <option key={p} value={p}>
            {t("q.priorityOnly", { label: priorityLabel[p] ?? "", n: perPriority.get(p) ?? 0 })}
          </option>
        ))}
      </select>
      {chapters.length > 1 && (
        <select aria-label={t("q.chapterFilter")} value={filter.chapterId} onChange={(e) => onChange({ chapterId: e.target.value, topicId: "" })}>
          <option value="">{t("q.allChapters")}</option>
          {chapters.map((chapter) => (
            <option key={chapter.id} value={chapter.id}>
              {chapter.title}
            </option>
          ))}
        </select>
      )}
      {topics.length > 1 && (
        <select aria-label={t("q.topicFilter")} value={filter.topicId} onChange={(e) => onChange({ topicId: e.target.value })}>
          <option value="">{t("q.allTopics")}</option>
          {topics.map((topic) => (
            <option key={topic.id} value={topic.id}>
              {topic.title}
            </option>
          ))}
        </select>
      )}
      {children}
    </div>
  );
}
