import { courseProgressKey, dashboardKey, homeKey, weakSpotsKey } from "../../api/queryKeys";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import type { Schemas } from "../../api/client";
import { courses } from "../../api/endpoints";
import { XpIcon } from "../../app/AppShell";
import { BrandLogo } from "../../brand/BrandLogo";
import { ErrorBanner } from "../../components/QueryState";
import type { MessageKey } from "../../i18n/messages/en";
import { SourcePanel, type SourceRef } from "../source/SourcePanel";
import { Icon } from "../../components/Icon";
import { QueuePanel } from "./QueuePanel";
import { ConceptPanel } from "./ConceptPanel";
import { useI18n } from "../../i18n";
import { recognitionLanguage } from "./useDictation";
import { useStudySession, type Card } from "./useStudySession";
import type { Session } from "./useStudySession";
import { Answer } from "./AnswerCard";
import { Result } from "./ResultCard";
import { Finished } from "./SessionDone";
import { Points, Sources, ReferenceDrawing } from "./CardParts";
import { MathText } from "../../components/MathText";

/** Builds the session request from the URL: /study/:courseId?intent=…&mode=…&concepts=a,b */
export function sessionRequestFrom(params: URLSearchParams): Schemas["SessionCreate"] {
  const intent = (params.get("intent") ?? "SCHEDULED_REVIEW") as Schemas["SessionIntent"];
  const mode = params.get("mode") as Schemas["SelectionMode"] | null;
  const concepts = params.get("concepts");
  const items = params.get("items");
  return {
    intent,
    selection_mode: items ? "SELECTED" : mode,
    concept_ids: concepts ? concepts.split(",").filter(Boolean) : null,
    learning_item_ids: items ? items.split(",").filter(Boolean) : null,
    // A chosen set is asked in full (up to 100); otherwise a session is 20 questions.
    limit: items ? Math.min(100, items.split(",").filter(Boolean).length || 20) : 20,
    update_schedule: false,
  };
}

/**
 * A focused study session (docs/PROJECT_SPEC.md §65): one question at a time, then the backend's
 * evaluation, with the source material beside it. Keyboard: Ctrl/⌘+Enter submits, Enter
 * continues, 1–4 grade when a grade is needed; at the end Enter goes to the dashboard and
 * Ctrl/⌘+Enter to what comes next.
 */
export function StudyPage() {
  // Going on from a finished session to another one is a new page, though the route is the same.
  return <StudySession key={useLocation().key} />;
}

function StudySession() {
  const { t } = useI18n();
  const { courseId = "" } = useParams();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  // Stable for the page's life: a new session must not start on every render.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const request = useMemo(() => sessionRequestFrom(searchParams), []);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const resumeId = useMemo(() => searchParams.get("session"), []);
  const s = useStudySession(courseId, request, resumeId);
  const [source, setSource] = useState<SourceRef | null>(null);
  // One side panel at a time: a source passage, or the whole concept.
  const [conceptPanel, setConceptPanel] = useState<string | null>(null);
  const [queueOpen, setQueueOpen] = useState(false);
  const openSource = (ref: SourceRef) => {
    setConceptPanel(null);
    setQueueOpen(false);
    setSource(ref);
  };
  const openConcept = (conceptId: string) => {
    setSource(null);
    setQueueOpen(false);
    setConceptPanel(conceptId);
  };
  const openQueue = () => {
    setSource(null);
    setConceptPanel(null);
    setQueueOpen((open) => !open);
  };
  const queryClient = useQueryClient();
  const course = useQuery({ queryKey: ["course", courseId], queryFn: () => courses.get(courseId) });
  const intent = s.session?.intent ?? request.intent;
  const consolidating = intent === "CONSOLIDATION";

  // Streak, goal, XP and due counts change with every graded answer: keep them fresh.
  const graded = Object.keys(s.outcomes).length;
  useEffect(() => {
    if (graded === 0) return;
    void queryClient.invalidateQueries({ queryKey: dashboardKey });
    void queryClient.invalidateQueries({ queryKey: homeKey });
    void queryClient.invalidateQueries({ queryKey: courseProgressKey(courseId) });
    void queryClient.invalidateQueries({ queryKey: weakSpotsKey(courseId) });
  }, [graded, queryClient, courseId]);

  const close = async (to: string) => {
    // A consolidation batch stays open so it can be resumed exactly where it stopped.
    if (!consolidating) await s.end();
    void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
    navigate(to);
  };

  const card = "card" in s.phase ? s.phase.card : null;
  // While a result is shown the server has already moved on: count the slot just answered.
  const position =
    s.session && s.session.total > 0
      ? Math.max(1, Math.min(s.session.position + (s.phase.kind === "result" ? 0 : 1), s.session.total))
      : null;

  return (
    <div className="study">
      <header className="study-header">
        <Link to="/" className="home-link study-home" aria-label={t("nav.home")}>
          <BrandLogo form="mark" height={26} />
        </Link>
        <div className="study-where">
          <ol className="breadcrumb" aria-label={t("breadcrumb.aria")}>
            <li>
              <Link to={`/courses/${courseId}`}>{course.data?.title ?? t("course.fallback")}</Link>
            </li>
            {card && (
              <li>
                <Link to={`/courses/${courseId}/concepts/${card.concept_id}`}>{card.concept_title}</Link>
              </li>
            )}
          </ol>
          <div className="study-meta">
            <span className="eyebrow">{t(`study.intent.${intent}` as MessageKey)}</span>
            {card?.round && card.rounds_total ? (
              <span className="round-badge">{t("study.round", { n: card.round, total: card.rounds_total })}</span>
            ) : null}
            {s.session && !s.session.affects_schedule && <span className="pill">{t("study.ownReview")}</span>}
          </div>
        </div>
        <div className="study-tools">
          {s.session && s.session.xp_earned > 0 && (
            <span className="xp-chip" aria-label={t("study.xpSessionAria", { n: s.session.xp_earned })}>
              <XpIcon /> {t("community.xp", { n: s.session.xp_earned })}
            </span>
          )}
          {s.session && !consolidating && s.session.total > 1 && s.session.position < s.session.total && (
            <button type="button" className="queue-toggle" aria-pressed={queueOpen} onClick={openQueue}>
              <Icon name="list" size={16} /> <span>{t("queue.open", { n: s.session.total - s.session.position })}</span>
            </button>
          )}
          <button type="button" className="study-end" onClick={() => void close(`/courses/${courseId}`)}>
            {consolidating ? t("study.leaveResume") : t("study.end")}
          </button>
        </div>
        {position !== null && s.session && (
          <div className="study-progress">
            <span className="study-progress-track" aria-hidden="true">
              <span style={{ width: `${(Math.min(s.session.position, s.session.total) / s.session.total) * 100}%` }} />
            </span>
            <span className="counter" aria-label={t("study.progressAria")}>
              {t("study.progress", { n: position, total: s.session.total })}
            </span>
          </div>
        )}
      </header>

      <div className={source || conceptPanel || queueOpen ? "study-body with-panel" : "study-body"}>
        <main className="study-main">
          <ErrorBanner error={s.error} onDismiss={s.clearError} />
          <PhaseView
            s={s}
            openSource={openSource}
            openConcept={openConcept}
            courseId={courseId}
            language={recognitionLanguage(course.data?.language)}
            onClose={() => void close("/")}
          />
        </main>
        {source && <SourcePanel source={source} onClose={() => setSource(null)} />}
        {queueOpen && s.session && (
          <QueuePanel
            sessionId={s.session.id}
            working={s.working}
            onClose={() => setQueueOpen(false)}
            onPick={(itemId) => {
              setQueueOpen(false);
              void s.pick(itemId);
            }}
          />
        )}
        {conceptPanel && (
          <ConceptPanel
            courseId={courseId}
            conceptId={conceptPanel}
            onClose={() => setConceptPanel(null)}
            onNext={
              s.phase.kind === "result" && !s.phase.result.needs_self_grade && !s.phase.result.needs_repeat
                ? () => {
                    setConceptPanel(null);
                    void s.loadNext();
                  }
                : undefined
            }
            working={s.working}
          />
        )}
      </div>
    </div>
  );
}

function PhaseView({
  s,
  openSource,
  openConcept,
  courseId,
  language,
  onClose,
}: {
  s: Session;
  openSource: (source: SourceRef) => void;
  openConcept: (conceptId: string) => void;
  courseId: string;
  language: string;
  onClose: () => void;
}) {
  const { t } = useI18n();
  const phase = s.phase;
  switch (phase.kind) {
    case "starting":
      return (
        <div className="state" role="status">
          {t("study.preparing")}
        </div>
      );
    case "introduction":
      return <Introduction card={phase.card} onReady={s.beginRecall} openSource={openSource} />;
    case "answering":
    case "submitting":
      return (
        <Answer
          card={phase.card}
          s={s}
          submitting={phase.kind === "submitting"}
          language={language}
          openConcept={openConcept}
        />
      );
    case "result":
      return <Result card={phase.card} result={phase.result} s={s} openSource={openSource} openConcept={openConcept} />;
    case "finished":
      return <Finished s={s} onClose={onClose} />;
    case "empty":
      return (
        <div className="state">
          <h2>{t("study.empty.title")}</h2>
          <p>{t("study.empty.body")}</p>
          <Link className="button primary" to={`/courses/${courseId}`}>
            {t("study.empty.back")}
          </Link>
        </div>
      );
    case "failed":
      return (
        <div className="state error-state" role="alert">
          <p>{phase.message}</p>
          <button type="button" onClick={() => void (s.session ? s.loadNext() : s.start())}>
            {t("common.tryAgain")}
          </button>
        </div>
      );
  }
}

function Introduction({
  card,
  onReady,
  openSource,
}: {
  card: Card;
  onReady: () => void;
  openSource: (source: SourceRef) => void;
}) {
  const { t } = useI18n();
  const intro = card.introduction;
  const ready = useRef<HTMLButtonElement>(null);
  useEffect(() => ready.current?.focus(), []);
  if (!intro) return null;
  return (
    <article className="card">
      <span className="eyebrow">{t("study.newMaterial")}</span>
      <h2>{intro.title}</h2>
      {intro.objective && <p className="hint">{intro.objective}</p>}
      {intro.drawing && (
        <ReferenceDrawing itemId={card.learning_item_id} />
      )}
      <p className="reading"><MathText text={intro.expected_knowledge} /></p>
      {intro.essential_points.length > 0 && <Points title={t("study.keyPoints")} points={intro.essential_points} />}
      <Sources sources={intro.sources} openSource={openSource} />
      <button ref={ready} type="button" className="primary large" onClick={onReady}>
        {t("study.ready")} <kbd>Enter</kbd>
      </button>
    </article>
  );
}
