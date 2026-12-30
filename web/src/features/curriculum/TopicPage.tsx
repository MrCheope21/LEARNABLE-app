import { courseProgressKey, outlineKey } from "../../api/queryKeys";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { Link, useParams } from "react-router-dom";
import { courses, progress, reorder } from "../../api/endpoints";
import { EditableTitle } from "../../components/EditableTitle";
import { QueryState } from "../../components/QueryState";
import { SortableList } from "../../components/SortableList";
import { percent } from "../../components/labels";
import { useLabels } from "../../components/useLabels";
import { useI18n } from "../../i18n";
import { refreshTitles } from "./CourseLayout";
import { Breadcrumbs } from "./Consolidate";

export function TopicPage() {
  const { t } = useI18n();
  const { studyStateLabel } = useLabels();
  const { courseId = "", topicId = "" } = useParams();
  const queryClient = useQueryClient();
  const outline = useQuery({ queryKey: outlineKey(courseId), queryFn: () => courses.outline(courseId) });
  const courseProgress = useQuery({ queryKey: courseProgressKey(courseId), queryFn: () => progress.course(courseId) });
  const masteryOf = useMemo(() => {
    const topic = courseProgress.data?.chapters.flatMap((c) => c.topics).find((t) => t.id === topicId);
    return new Map(topic?.concepts.map((c) => [c.id, c.memory.mastery]));
  }, [courseProgress.data, topicId]);

  return (
    <div className="page">
      <QueryState query={outline}>
        {(chapters) => {
          const topic = chapters.flatMap((c) => c.topics).find((t) => t.id === topicId);
          if (!topic) return <p className="state">{t("topic.gone")}</p>;
          return (
            <>
              <Breadcrumbs courseId={courseId} topicId={topic.id} current={topic.title} />
              <div className="page-header">
                <EditableTitle
                  title={topic.title}
                  description={topic.description}
                  label={t("label.topic")}
                  onSave={async (values) => {
                    await courses.updateTopic(topic.id, values);
                    refreshTitles(queryClient, courseId);
                  }}
                />
              </div>
              <section className="card">
                <h2>{t("topic.concepts")}</h2>
                {topic.concepts.length === 0 ? (
                  <p className="hint">{t("topic.empty")}</p>
                ) : (
                  <SortableList
                    items={topic.concepts}
                    itemLabel={(concept) => concept.title}
                    onReorder={async (ids) => {
                      await reorder.concepts(topicId, ids);
                      refreshTitles(queryClient, courseId);
                    }}
                    renderItem={(concept) => (
                      <>
                        <Link to={`/courses/${courseId}/concepts/${concept.id}`}>{concept.title}</Link>
                        {concept.needs_source_review && <span className="pill warning">{t("topic.needsReview")}</span>}
                        <span className="row-meta">
                          {t("topic.conceptMeta", { state: studyStateLabel[concept.study_state], mastery: percent(masteryOf.get(concept.id)) })}
                        </span>
                      </>
                    )}
                  />
                )}
              </section>
            </>
          );
        }}
      </QueryState>
    </div>
  );
}
