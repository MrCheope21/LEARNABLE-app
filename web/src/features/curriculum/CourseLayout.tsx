import { courseProgressKey, outlineKey } from "../../api/queryKeys";
import { useQuery, type QueryClient } from "@tanstack/react-query";
import { NavLink, Outlet, useParams } from "react-router-dom";
import { courses } from "../../api/endpoints";
import { ReadOnlyCourseProvider } from "../../components/CourseAccess";
import { useI18n } from "../../i18n";
import { CurriculumTree } from "./CurriculumTree";

/** After a rename: every view that shows a course, chapter, topic or concept title. */
export function refreshTitles(queryClient: QueryClient, courseId: string) {
  for (const key of [outlineKey(courseId), courseProgressKey(courseId), ["course", courseId], ["course-summary", courseId], ["concept"], ["dashboard"], ["courses"]]) {
    void queryClient.invalidateQueries({ queryKey: key });
  }
}

/**
 * A Course workspace: the whole curriculum tree stays visible on the left while you work on
 * one Chapter, Topic or Concept on the right (desktop-first, docs/WEB_ARCHITECTURE.md §5).
 */
export function CourseLayout() {
  const { courseId = "", chapterId, topicId, conceptId } = useParams();
  const course = useQuery({ queryKey: ["course", courseId], queryFn: () => courses.get(courseId) });
  const outline = useQuery({ queryKey: outlineKey(courseId), queryFn: () => courses.outline(courseId) });
  const readOnly = Boolean(course.data?.marketplace_listing_id);
  const { t } = useI18n();

  return (
    <ReadOnlyCourseProvider value={readOnly}>
    <div className="course-workspace">
      <nav className="tree" aria-label={t("course.curriculum")}>
        <NavLink end to={`/courses/${courseId}`} className="tree-course">
          {course.data?.title ?? t("course.fallback")}
        </NavLink>
        <CurriculumTree courseId={courseId} outline={outline} chapterId={chapterId} topicId={topicId} conceptId={conceptId} />
        {!readOnly && (
          <NavLink to={`/courses/${courseId}/material`} className="tree-extra">
            {t("course.allMaterial")}
          </NavLink>
        )}
        <NavLink to={`/courses/${courseId}/questions`} className="tree-extra">
          {t("course.manageQuestions")}
        </NavLink>
        <NavLink to={`/courses/${courseId}/leaderboard`} className="tree-extra">
          {t("course.leaderboardLink")}
        </NavLink>
        <NavLink to={`/courses/${courseId}/weak-spots`} className="tree-extra">
          {t("course.weakSpots")}
        </NavLink>
      </nav>
      <div className="workspace-main">
        <Outlet />
      </div>
    </div>
    </ReadOnlyCourseProvider>
  );
}
