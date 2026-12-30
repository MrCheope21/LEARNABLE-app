import type { UseQueryResult } from "@tanstack/react-query";
import { memo, useDeferredValue, useMemo, useState } from "react";
import { NavLink } from "react-router-dom";
import type { Schemas } from "../../api/client";
import { CollapseToggle, useCollapsed } from "../../components/Collapsible";
import { QueryState } from "../../components/QueryState";
import { useLabels } from "../../components/useLabels";
import { useI18n } from "../../i18n";

type Chapter = Schemas["ChapterOutline"];
type Topic = Schemas["TopicOutline"];

const NO_CHAPTERS: Chapter[] = [];

/** The chapters, topics and concepts whose title holds the search; a group that matches stays whole. */
function matching(chapters: Chapter[], needle: string): Chapter[] {
  if (!needle) return chapters;
  const hit = (text: string) => text.toLocaleLowerCase().includes(needle);
  return chapters.flatMap((chapter) => {
    if (hit(chapter.title)) return [chapter];
    const topics = chapter.topics.flatMap((topic) => {
      if (hit(topic.title)) return [topic];
      const concepts = topic.concepts.filter((k) => hit(k.title));
      return concepts.length > 0 ? [{ ...topic, concepts }] : [];
    });
    return topics.length > 0 ? [{ ...chapter, topics }] : [];
  });
}

/** The box that looks for a chapter, topic or concept, and the tree it filters. */
export function CurriculumTree({
  courseId,
  outline,
  chapterId,
  topicId,
  conceptId,
}: {
  courseId: string;
  outline: UseQueryResult<Chapter[]>;
  chapterId: string | undefined;
  topicId: string | undefined;
  conceptId: string | undefined;
}) {
  const { t } = useI18n();
  const chapters = outline.data ?? NO_CHAPTERS;
  const [find, setFind] = useState("");
  const tree = useCollapsed(`learnable.tree-collapsed.${courseId}`);
  // Topics start closed (a topic may hold hundreds of concepts): these are the ones opened.
  const openedTopics = useCollapsed(`learnable.tree-opened.${courseId}`);
  // The tree follows the box a moment later, so typing never waits for a thousand concepts.
  const needle = useDeferredValue(find.trim().toLocaleLowerCase());
  const shown = useMemo(() => matching(chapters, needle), [chapters, needle]);
  // The branch holding the page you're on stays open, even if you collapsed it.
  const current = useMemo(() => {
    const holds = (topic: Topic) => topic.id === topicId || topic.concepts.some((k) => k.id === conceptId);
    const chapter = chapters.find((c) => c.id === chapterId || c.topics.some(holds));
    return { chapter: chapter?.id, topic: chapter?.topics.find(holds)?.id };
  }, [chapters, chapterId, topicId, conceptId]);
  // Searching: every branch with a match is open and the rest is left out.
  const searching = Boolean(needle);
  return (
    <>
      <input
        type="search"
        className="tree-find"
        value={find}
        placeholder={t("tree.find")}
        aria-label={t("tree.find")}
        onChange={(e) => setFind(e.target.value)}
      />
      <QueryState query={outline} label={t("course.loadingCurriculum")}>
        {() => (
          <ul>
            {shown.length === 0 && <li className="hint">{t("tree.noMatch")}</li>}
            {shown.map((chapter) => {
              const open = searching || (chapter.id === current.chapter && chapter.id !== chapterId) || !tree.isCollapsed(chapter.id);
              return (
                <li key={chapter.id}>
                  <div className="tree-row">
                    {chapter.topics.length > 0 ? (
                      <CollapseToggle expanded={open} onToggle={() => tree.toggle(chapter.id)} label={chapter.title} controls={`tree-${chapter.id}`} />
                    ) : (
                      <span className="collapse-spacer" />
                    )}
                    <NavLink to={`/courses/${courseId}/chapters/${chapter.id}`} className="tree-chapter">
                      {chapter.title}
                    </NavLink>
                  </div>
                  {chapter.topics.length > 0 && (
                    <ul id={`tree-${chapter.id}`} hidden={!open}>
                      {open &&
                        chapter.topics.map((topic) => (
                          <TopicBranch
                            key={topic.id}
                            courseId={courseId}
                            topic={topic}
                            open={searching || topic.id === current.topic || openedTopics.isCollapsed(topic.id)}
                            onToggle={openedTopics.toggle}
                          />
                        ))}
                    </ul>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </QueryState>
    </>
  );
}

/** A topic, and its concepts only while it is open: a large course has over a thousand links. */
const TopicBranch = memo(function TopicBranch({
  courseId,
  topic,
  open,
  onToggle,
}: {
  courseId: string;
  topic: Topic;
  open: boolean;
  onToggle: (topicId: string) => void;
}) {
  const { studyStateLabel } = useLabels();
  return (
    <li>
      <div className="tree-row">
        {topic.concepts.length > 0 ? (
          <CollapseToggle expanded={open} onToggle={() => onToggle(topic.id)} label={topic.title} controls={`tree-${topic.id}`} />
        ) : (
          <span className="collapse-spacer" />
        )}
        <NavLink to={`/courses/${courseId}/topics/${topic.id}`} className="tree-topic">
          {topic.title}
        </NavLink>
        {topic.concepts.length > 0 && <span className="tree-count">{topic.concepts.length}</span>}
      </div>
      {topic.concepts.length > 0 && (
        <ul id={`tree-${topic.id}`} hidden={!open}>
          {open &&
            topic.concepts.map((concept) => (
              <li key={concept.id}>
                <NavLink
                  to={`/courses/${courseId}/concepts/${concept.id}`}
                  className={`tree-concept state-${concept.study_state.toLowerCase()}`}
                  title={studyStateLabel[concept.study_state]}
                >
                  {concept.title}
                </NavLink>
              </li>
            ))}
        </ul>
      )}
    </li>
  );
});
