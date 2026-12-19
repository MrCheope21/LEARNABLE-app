import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useDeferredValue, useMemo, useState } from "react";
import { useParams } from "react-router-dom";
import type { Schemas } from "../../api/client";
import { courses, learningItems } from "../../api/endpoints";
import { courseItemsKey, courseProgressKey, outlineKey } from "../../api/queryKeys";
import { useCollapsed } from "../../components/Collapsible";
import { useReadOnlyCourse } from "../../components/CourseAccess";
import { HelpTip } from "../../components/HelpTip";
import { ErrorBanner, QueryState } from "../../components/QueryState";
import { useLabels } from "../../components/useLabels";
import { useI18n } from "../../i18n";
import type { MessageKey } from "../../i18n/messages/en";
import { BulkBar } from "./BulkBar";
import { Breadcrumbs } from "./Consolidate";
import { MoveForm } from "./MoveForm";
import { QuestionFilters } from "./QuestionFilters";
import { filterQuestions, groupQuestions, type QuestionFilter } from "./questionView";
import { QuestionGroups } from "./QuestionGroups";
import { removalFor, type Removal } from "./selection";

type Item = Schemas["LearningItemRead"];
type Chapter = Schemas["ChapterOutline"];

/** Long courses render a page of questions at a time. */
const PAGE = 100;
const NO_CHAPTERS: Chapter[] = [];
const NO_ITEMS: Item[] = [];

/**
 * Every question of a Course in one place: select one or many, then delete, pause, resume or
 * move them (into a concept, or into a topic where each keeps its own concept); edit one
 * inline. The server applies bulk actions all or nothing.
 */
export function QuestionsPage() {
  const { t } = useI18n();
  const { count: unit } = useLabels();
  const { courseId = "" } = useParams();
  const queryClient = useQueryClient();
  const readOnly = useReadOnlyCourse();
  const outline = useQuery({ queryKey: outlineKey(courseId), queryFn: () => courses.outline(courseId) });
  const items = useQuery({ queryKey: courseItemsKey(courseId), queryFn: () => learningItems.listForCourse(courseId) });
  const chapters = outline.data ?? NO_CHAPTERS;
  const questions = items.data ?? NO_ITEMS;
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [filter, setFilter] = useState<QuestionFilter>({ text: "", priority: null, chapterId: "", topicId: "" });
  const [limit, setLimit] = useState(PAGE);
  const [editing, setEditing] = useState<string | null>(null);
  const [moving, setMoving] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const { isCollapsed, toggle: toggleSection, setAll: setAllSections } = useCollapsed(`learnable.questions-collapsed.${courseId}`);

  // The list follows the search box a moment later, so typing never waits for a long list.
  const listed = useDeferredValue(filter);
  const searching = Boolean(listed.text.trim());
  const visible = useMemo(() => filterQuestions(questions, listed), [questions, listed]);
  const { groups, shown } = useMemo(() => groupQuestions(chapters, visible, limit), [chapters, visible, limit]);
  const hidden = visible.length - shown;

  const refresh = useCallback(() => {
    for (const key of [courseItemsKey(courseId), outlineKey(courseId), courseProgressKey(courseId), ["dashboard"], ["course-summary", courseId], ["items"], ["consolidation"]]) {
      void queryClient.invalidateQueries({ queryKey: key });
    }
  }, [queryClient, courseId]);

  const clearSelection = () => {
    setSelected(new Set());
    setMoving(false);
  };
  const bulk = useMutation({
    mutationFn: (body: Schemas["BulkItemAction"]) => learningItems.bulk(courseId, body),
    onSuccess: (result, body) => {
      const verb = t(`q.verb.${body.action}` as MessageKey);
      const extra = [
        result.created_concepts ? unit("q.newConcepts", result.created_concepts) : null,
        result.deleted_concepts ? unit("q.removedConcepts", result.deleted_concepts) : null,
      ].filter(Boolean);
      setNotice(t("q.noticeBulk", { verb, questions: unit("unit.question", result.affected), extra: extra.length ? ` · ${extra.join(" · ")}` : "" }));
      clearSelection();
      refresh();
    },
  });
  const remove = useMutation({
    mutationFn: ({ removal }: { removal: Removal; questions: number }) =>
      courses.deleteCurriculum(courseId, {
        chapter_ids: removal.chapterIds,
        topic_ids: removal.topicIds,
        concept_ids: removal.conceptIds,
        item_ids: removal.itemIds,
      }),
    onSuccess: (_result, { removal, questions: deleted }) => {
      const removed = removal.chapterIds.length + removal.topicIds.length + removal.conceptIds.length;
      setNotice(
        removed
          ? t("q.noticeDeletedGroups", { questions: unit("unit.question", deleted), groups: unit("unit.group", removed) })
          : t("q.noticeDeleted", { questions: unit("unit.question", deleted) }),
      );
      clearSelection();
      refresh();
    },
  });
  const tidy = useMutation({
    mutationFn: () => learningItems.detectChoices(courseId),
    onSuccess: ({ converted }) => {
      setNotice(t("q.tidyDone", { n: converted }));
      refresh();
    },
  });
  const { mutate: applyBulk } = bulk;
  const { mutate: applyRemoval } = remove;

  // What the rows call. These stay the same from one render to the next (see RowActions).
  const select = useCallback(
    (ids: string[], on: boolean) =>
      setSelected((current) => {
        const next = new Set(current);
        for (const id of ids) {
          if (on) next.add(id);
          else next.delete(id);
        }
        return next;
      }),
    [],
  );
  const edit = useCallback((id: string) => setEditing((current) => (current === id ? null : id)), []);
  const saved = useCallback(() => {
    setEditing(null);
    refresh();
  }, [refresh]);
  // One question at a time: delete it (own course) or leave it out of reviews (any course).
  const removeOne = useCallback(
    (item: Item) => {
      const text = item.questions[0]?.text ?? item.title;
      if (!window.confirm(t("q.deleteOneConfirm", { text: text.length > 120 ? `${text.slice(0, 120)}…` : text }))) return;
      applyRemoval({ removal: removalFor(chapters, questions, new Set([item.id])), questions: 1 });
    },
    [t, chapters, questions, applyRemoval],
  );
  const pauseOne = useCallback(
    (item: Item) => applyBulk({ item_ids: [item.id], action: item.paused ? "resume" : "pause", delete_emptied_concepts: false }),
    [applyBulk],
  );

  const ids = [...selected];
  const allVisibleSelected = visible.length > 0 && visible.every((i) => selected.has(i.id));
  const confirmDelete = () => {
    const removal = removalFor(chapters, questions, selected);
    const also = [
      { n: removal.chapterIds.length, base: "unit.chapter" },
      { n: removal.topicIds.length, base: "unit.topic" },
      { n: removal.conceptIds.length, base: "unit.concept" },
    ]
      .filter(({ n }) => n > 0)
      .map(({ n, base }) => unit(base, n));
    const message = t("q.confirmDelete", {
      questions: unit("unit.question", ids.length),
      also: also.length ? t("q.confirmAlso", { groups: also.join(", ") }) : "",
    });
    if (window.confirm(message)) remove.mutate({ removal, questions: ids.length });
  };
  const changeFilter = (change: Partial<QuestionFilter>) => {
    setFilter((current) => ({ ...current, ...change }));
    if (change.chapterId !== undefined || change.topicId !== undefined) setLimit(PAGE);
  };
  const collapseAll = (collapsed: boolean) =>
    setAllSections(
      chapters.flatMap((c) => [c.id, ...c.topics.flatMap((topic) => [topic.id, ...topic.concepts.map((k) => k.id)])]),
      collapsed,
    );

  return (
    <div className="page questions-page">
      <Breadcrumbs courseId={courseId} current={t("q.title")} />
      <div className="page-header">
        <div className="title-row">
          <h1>{t("q.title")}</h1>
          <HelpTip text="help.questions" topic={t("q.title")} guide="organise" />
        </div>
        <p className="hint">{readOnly ? t("q.introManaged") : t("q.introOwn")}</p>
      </div>

      {!readOnly && (
        <div className="tidy-bar">
          <button type="button" disabled={tidy.isPending} onClick={() => tidy.mutate()}>
            {tidy.isPending ? t("common.pleaseWait") : t("q.tidy")}
          </button>
          <span className="hint">{t("q.tidyHint")}</span>
        </div>
      )}
      <QuestionFilters chapters={chapters} items={questions} filter={filter} onChange={changeFilter}>
        <button type="button" disabled={visible.length === 0} onClick={() => select(visible.map((i) => i.id), !allVisibleSelected)}>
          {allVisibleSelected ? t("q.deselectAll") : t(searching ? "q.selectAllShown" : "q.selectAll", { n: visible.length })}
        </button>
        <button type="button" className="link" disabled={searching} onClick={() => collapseAll(true)}>
          {t("q.collapseAll")}
        </button>
        <button type="button" className="link" disabled={searching} onClick={() => collapseAll(false)}>
          {t("q.expandAll")}
        </button>
      </QuestionFilters>

      {ids.length > 0 && (
        <BulkBar
          courseId={courseId}
          ids={ids}
          moving={moving}
          busy={bulk.isPending}
          deleting={remove.isPending}
          onAction={(change) => bulk.mutate({ item_ids: ids, delete_emptied_concepts: false, ...change })}
          onMove={() => setMoving((v) => !v)}
          onDelete={confirmDelete}
          onClear={() => setSelected(new Set())}
        />
      )}
      {moving && outline.data && ids.length > 0 && (
        <MoveForm
          chapters={chapters}
          count={ids.length}
          busy={bulk.isPending}
          onMove={(target) => bulk.mutate({ item_ids: ids, action: "move", ...target })}
          onCancel={() => setMoving(false)}
        />
      )}
      {notice && (
        <p className="banner info" role="status">
          {notice}
          <button type="button" className="link" onClick={() => setNotice(null)} aria-label={t("common.dismiss")}>
            ×
          </button>
        </p>
      )}
      <ErrorBanner error={bulk.error ?? remove.error ?? tidy.error} />

      <QueryState query={outline}>
        {() => (
          <QueryState query={items}>
            {() =>
              groups.length === 0 ? (
                <p className="state">{listed.text ? t("q.emptySearch") : t("q.empty")}</p>
              ) : (
                <>
                  <QuestionGroups
                    courseId={courseId}
                    groups={groups}
                    isCollapsed={isCollapsed}
                    selected={selected}
                    editing={editing}
                    busy={remove.isPending || bulk.isPending}
                    searching={searching}
                    onToggleSection={toggleSection}
                    onReordered={refresh}
                    onSelect={select}
                    onEdit={edit}
                    onSaved={saved}
                    onDelete={removeOne}
                    onPause={pauseOne}
                  />
                  {hidden > 0 && (
                    <div className="show-more">
                      <span className="hint">{t("q.shownOf", { n: shown, total: visible.length })}</span>
                      <button type="button" onClick={() => setLimit(limit + PAGE * 2)}>
                        {t("q.showMore", { n: Math.min(hidden, PAGE * 2) })}
                      </button>
                    </div>
                  )}
                </>
              )
            }
          </QueryState>
        )}
      </QueryState>
    </div>
  );
}
