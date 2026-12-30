import { useEffect, useRef, useState } from "react";
import { learningItems } from "../../api/endpoints";
import { XpIcon } from "../../app/AppShell";
import { AuthImage } from "../../components/AuthImage";
import { ChoiceResult } from "./ChoicePicker";
import { ErrorBanner } from "../../components/QueryState";
import { dateTime, userGrades } from "../../components/labels";
import { useLabels } from "../../components/useLabels";
import { type SourceRef } from "../source/SourcePanel";
import { Icon } from "../../components/Icon";
import { useI18n } from "../../i18n";
import { DisputeForm } from "./DisputeForm";
import { EvaluationView, GapLine } from "./EvaluationView";
import { type AnswerView, type Card } from "./useStudySession";
import type { Session } from "./useStudySession";
import { Points, Sources, QuestionImage, ReferenceDrawing } from "./CardParts";
import { MathText } from "../../components/MathText";

export function Result({
  card,
  result,
  s,
  openSource,
  openConcept,
}: {
  card: Card;
  result: AnswerView;
  s: Session;
  openSource: (source: SourceRef) => void;
  openConcept: (conceptId: string) => void;
}) {
  const { t } = useI18n();
  const { outcomeLabel, outcomeExplanation } = useLabels();
  const [disputing, setDisputing] = useState(false);
  // Green on most scores: the student repeats the answer (it then counts as correct) instead of
  // grading; they can still choose to grade it themselves.
  const [selfGradingFor, setSelfGradingFor] = useState<string | null>(null);
  const selfGrading = selfGradingFor === result.answer_id;
  const repeating = result.needs_repeat && !selfGrading;
  const gradeMode = (result.needs_self_grade && !repeating) || disputing;
  // The repeated text belongs to one answer: a new answer starts empty.
  const [draft, setDraft] = useState<{ answerId: string; text: string }>({ answerId: "", text: "" });
  const again = draft.answerId === result.answer_id ? draft.text : "";
  const continueButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!result.needs_self_grade) continueButton.current?.focus();
  }, [result.answer_id, result.needs_self_grade]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      // Enter still held down from sending the answer: it must not skip past the result.
      if (event.key === "Enter" && event.repeat) {
        event.preventDefault();
        return;
      }
      const target = event.target as HTMLElement | null;
      if (target && (target.tagName === "TEXTAREA" || target.tagName === "INPUT")) return;
      // Ctrl/⌘+Enter goes on to the next question, like Enter on "Continue".
      if (event.key === "Enter" && (event.metaKey || event.ctrlKey) && !gradeMode && !repeating) {
        event.preventDefault(); // not also a click on the focused button
        if (!s.working) void s.loadNext();
        return;
      }
      if (gradeMode && ["1", "2", "3", "4"].includes(event.key)) {
        const grade = userGrades[Number(event.key) - 1];
        if (grade) {
          event.preventDefault();
          setDisputing(false);
          void s.override(grade);
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [gradeMode, repeating, s]);

  const evaluation = result.evaluation;
  const outcome = result.final_outcome;
  const evaluationFailed = evaluation && evaluation.status !== "COMPLETED";
  const showDispute = disputing && evaluation?.status === "COMPLETED";
  const gradeTitle = result.needs_self_grade
    ? t("study.gradeHow")
    : showDispute
      ? t("study.gradeYourself")
      : t("study.yourGrade");

  const tone = outcome ? outcome.toLowerCase() : repeating ? "good" : "pending";
  const shown = result.second_opinion ?? evaluation;
  return (
    <article className="card result">
      {/* 1. The verdict: what happened, what it earned, when it comes back. */}
      <header className={`verdict verdict-${tone}`}>
        <div className="outcome" aria-live="polite">
          {outcome ? (
            <>
              <span className={`outcome-badge outcome-${outcome.toLowerCase()}`}>{outcomeLabel[outcome]}</span>
              {result.override_outcome && <span className="hint">{t("study.gradedByYou")}</span>}
            </>
          ) : repeating ? (
            <span className="outcome-badge outcome-good">{t("study.repeat.badge")}</span>
          ) : (
            <span className="outcome-badge">{t("study.needsGrade")}</span>
          )}
        </div>
        <Award result={result} />
        <ScheduleNote result={result} />
        {shown && <GapLine evaluation={shown} />}
      </header>

      {/* 2. The question and what was answered. */}
      <div className="result-question">
        <span className="eyebrow">{card.concept_title}</span>
        <h2 className="question">{card.question.text}</h2>
        {card.question_image && <QuestionImage itemId={card.learning_item_id} />}
      </div>
      {result.has_drawing ? (
        <section className="drawing-compare" aria-label={t("study.drawingCompare")}>
          <figure>
            <figcaption>{t("study.yourDrawing")}</figcaption>
            <AuthImage
              queryKey={["answer-drawing", result.answer_id]}
              load={() => learningItems.answerDrawing(result.answer_id)}
              alt={t("study.yourDrawing")}
              className="drawing-image"
            />
            {result.text && <p className="hint">{result.text}</p>}
          </figure>
          {result.reference.drawing && (
            <figure>
              <figcaption>{t("study.reference")}</figcaption>
              <ReferenceDrawing itemId={result.learning_item_id} />
            </figure>
          )}
        </section>
      ) : result.reference.choices ? (
        <ChoiceResult choices={result.reference.choices} order={s.choiceOrder} picked={result.reference.picked ?? []} />
      ) : (
        <section className="your-answer" aria-label={t("study.yourAnswer")}>
          <h3>{t("study.yourAnswer")}</h3>
          <p>{result.text}</p>
        </section>
      )}

      {/* 3. Why: the evaluation. */}
      {shown && (
        <section className="evaluation" aria-label={t("study.evaluation")}>
          {result.second_opinion && (
            <div className="revision-banner" role="status">
              <strong>
                <Icon name="review" size={16} /> {t("study.revised")}
              </strong>
              {result.second_opinion.user_argument && <blockquote>“{result.second_opinion.user_argument}”</blockquote>}
            </div>
          )}
          <EvaluationView evaluation={shown} previous={result.second_opinion ? evaluation ?? undefined : undefined} />
          {result.second_opinion && evaluation && (
            <details className="original-evaluation">
              <summary>{t("study.originalEval")}</summary>
              <EvaluationView evaluation={evaluation} />
            </details>
          )}
        </section>
      )}
      {result.repeat && (
        <section className="evaluation repeat-evaluation" aria-label={t("study.repeat.evalTitle")}>
          <h3>{t("study.repeat.evalTitle")}</h3>
          <EvaluationView evaluation={result.repeat} />
        </section>
      )}

      {/* 4. The reference answer: open when it's needed, a tap away otherwise. */}
      <details className="reference" open={!outcome || outcome === "AGAIN" || repeating}>
        <summary>{t("study.referenceSummary")}</summary>
        <p className="reading"><MathText text={result.reference.expected_knowledge} /></p>
        {result.reference.essential_points.length > 0 && (
          <Points title={t("study.keyPoints")} points={result.reference.essential_points} />
        )}
        <Sources sources={result.reference.sources} openSource={openSource} />
      </details>

      {/* 5. What to do now. */}
      {repeating && !disputing && (
        <section className="repeat-panel" aria-labelledby="repeat-title">
          <h3 id="repeat-title">{t("study.repeat.title")}</h3>
          <p className="hint">{t("study.repeat.body")}</p>
          <label htmlFor="repeat-text">{t("study.repeat.label")}</label>
          <textarea id="repeat-text" rows={4} value={again} maxLength={10000} onChange={(e) => setDraft({ answerId: result.answer_id, text: e.target.value })} />
          <div className="actions">
            <button type="button" className="primary" disabled={s.working || !again.trim()} onClick={() => void s.repeat(again.trim())}>
              {t("study.repeat.submit")}
            </button>
            <button type="button" className="link" disabled={s.working} onClick={() => setSelfGradingFor(result.answer_id)}>
              {t("study.repeat.selfGrade")}
            </button>
          </div>
          <ErrorBanner error={s.error} />
        </section>
      )}
      {gradeMode ? (
        <section className="grades" aria-label={t("study.yourGrade")}>
          {showDispute && !result.second_opinion && evaluation?.ai_provider !== "choice" && (
            <DisputeForm working={s.working} onAsk={s.dispute} testAi={evaluation?.ai_provider === "mock"} />
          )}
          <h3>{gradeTitle}</h3>
          <div className="grade-row">
            {userGrades.map((grade, index) => (
              <button
                key={grade}
                type="button"
                className={`grade grade-${grade.toLowerCase()}`}
                disabled={s.working || grade === result.final_outcome}
                onClick={() => {
                  setDisputing(false);
                  void s.override(grade);
                }}
              >
                <strong>{outcomeLabel[grade]}</strong>
                <span>{outcomeExplanation[grade]}</span>
                <kbd>{index + 1}</kbd>
              </button>
            ))}
          </div>
          <div className="actions">
            {evaluationFailed && (
              <button type="button" disabled={s.working} onClick={() => void s.retryEvaluation()}>
                {t("study.retryEval")}
              </button>
            )}
            {disputing && (
              <button type="button" className="link" onClick={() => setDisputing(false)}>
                {t("common.cancel")}
              </button>
            )}
            {result.needs_self_grade && (
              <button type="button" className="link" disabled={s.working} onClick={() => void s.skip()}>
                {t("study.skipNow")}
              </button>
            )}
            <button type="button" className="study-concept" onClick={() => openConcept(card.concept_id)}>
              <Icon name="book" size={18} /> {t("study.studyConcept")}
            </button>
          </div>
        </section>
      ) : (
        <div className="result-bar">
          {!repeating && (
            <button ref={continueButton} type="button" className="primary result-continue" disabled={s.working} onClick={() => void s.loadNext()}>
              {t("common.continue")} <kbd>Enter</kbd>
            </button>
          )}
          <button type="button" className="study-concept" onClick={() => openConcept(card.concept_id)}>
            <Icon name="book" size={18} /> {t("study.studyConcept")}
          </button>
          {!repeating && (
            <button type="button" className="link" disabled={s.working} onClick={() => setDisputing(true)}>
              {t("study.disagree")}
            </button>
          )}
        </div>
      )}
    </article>
  );
}

function ScheduleNote({ result }: { result: AnswerView }) {
  const { t } = useI18n();
  const schedule = result.schedule;
  if (schedule) {
    if (schedule.next_state === "NEW") {
      return <p className="hint">{t("study.notMemorized")}</p>;
    }
    return (
      <p className="hint">
        {t("study.levelNext", { from: schedule.previous_level, to: schedule.next_level, when: dateTime(schedule.next_due_at) })}
      </p>
    );
  }
  if (result.intent === "PRACTICE" && result.final_outcome) {
    return <p className="hint">{t("study.practiceNote")}</p>;
  }
  return null;
}

function Award({ result }: { result: AnswerView }) {
  const { t } = useI18n();
  const xp = result.xp;
  if (!xp) return null;
  if (!xp.correct) {
    const selfGraded = result.override_outcome !== null && result.resolved_outcome === null;
    return (
      <p className="award award-pop" aria-live="polite">
        <span className="xp-chip">
          <XpIcon /> {t("study.plusZero")}
        </span>
        <span className="hint">
          {selfGraded
            ? t("study.onlyCorrectSelf")
            : t("study.onlyCorrect")}
        </span>
      </p>
    );
  }
  const parts = [t("study.awardCorrect"), `+${xp.xp} XP`];
  if (xp.hint_used) parts.push(t(result.concept_opened && result.schedule ? "study.awardConcept" : "study.awardHint"));
  return (
    <p className="award award-pop" aria-live="polite">
      <span className="xp-chip">
        <XpIcon /> {parts.join(" \u00b7 ")}
      </span>
      {xp.level !== null && xp.level !== undefined && (
        <span className="hint">{xp.hint_used ? t("study.levelXpHalf", { level: xp.level, base: xp.base_xp }) : t("study.levelXp", { level: xp.level })}</span>
      )}
    </p>
  );
}
