import { dashboardKey } from "../../api/queryKeys";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import type { Schemas } from "../../api/client";
import { concepts, dashboard } from "../../api/endpoints";
import { XpIcon } from "../../app/AppShell";
import { studyMinutes, userGrades } from "../../components/labels";
import { useLabels } from "../../components/useLabels";
import { useI18n } from "../../i18n";
import { learnTarget } from "../courses/CourseParts";
import { studyLink } from "./studyLink";
import type { Session } from "./useStudySession";

/** Where a finished review goes on: this course's due questions, then the course with most due. */
function nextReview(data: Schemas["Dashboard"] | undefined, courseId: string): { courseId: string; due: number } | null {
  const due = (data?.courses ?? []).filter((c) => c.due_now > 0 && !c.paused && c.archived_at === null);
  const next = due.find((c) => c.id === courseId) ?? due.sort((a, b) => b.due_now - a.due_now)[0];
  return next ? { courseId: next.id, due: next.due_now } : null;
}

/**
 * The last screen of a set: Enter is "Done", Ctrl/⌘+Enter goes on to what comes next.
 * `findNext` asks the server again, so an answer given a moment ago counts; null: nothing is left,
 * and going on is then the same as "Done".
 */
function useWayOut(onClose: () => void, findNext: () => Promise<string | null>) {
  const navigate = useNavigate();
  const doneButton = useRef<HTMLButtonElement>(null);
  const leaving = useRef(false);
  const [working, setWorking] = useState(false);
  const done = () => {
    leaving.current = true;
    onClose();
  };
  const goOn = async () => {
    if (working || leaving.current) return;
    setWorking(true);
    const to = await findNext();
    if (leaving.current) return; // "Done" pressed, or the page left, meanwhile
    // The finished session is not a page to come back to.
    if (to) navigate(to, { replace: true });
    else done();
  };
  useEffect(() => {
    leaving.current = false;
    doneButton.current?.focus();
    return () => {
      leaving.current = true;
    };
  }, []);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Enter" || event.altKey || event.shiftKey) return;
      const further = event.metaKey || event.ctrlKey;
      const control = event.target instanceof HTMLElement ? event.target.closest("a, button, input, textarea") : null;
      // Enter on another control (reached with Tab) is that control's.
      if (!further && !event.repeat && control && control !== doneButton.current) return;
      event.preventDefault(); // not also a click on the focused button
      if (event.repeat) return; // still held down from the last question
      if (further) void goOn();
      else done();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });
  return { doneButton, done, goOn: () => void goOn(), working };
}

export function Finished({ s, onClose }: { s: Session; onClose: () => void }) {
  return s.session?.intent === "CONSOLIDATION" ? <ConsolidationDone s={s} onClose={onClose} /> : <ReviewDone s={s} onClose={onClose} />;
}

function ReviewDone({ s, onClose }: { s: Session; onClose: () => void }) {
  const { t } = useI18n();
  const { outcomeLabel } = useLabels();
  const [now] = useState(() => Date.now());
  const courseId = s.session?.course_id ?? "";
  const home = useQuery({ queryKey: dashboardKey, queryFn: dashboard.get });
  const dueNow = home.data?.planner.horizons.find((h) => h.key === "now")?.items ?? (home.data ? 0 : undefined);
  const next = nextReview(home.data, courseId);
  const { doneButton, done, goOn, working } = useWayOut(onClose, async () => {
    const found = nextReview((await home.refetch()).data, courseId);
    return found && studyLink(found.courseId, "SCHEDULED_REVIEW");
  });
  const counts = userGrades
    .map((grade) => [grade, Object.values(s.outcomes).filter((o) => o === grade).length] as const)
    .filter(([, count]) => count > 0);
  const answered = Object.keys(s.outcomes).length;
  const wentWell = Object.values(s.outcomes).filter((o) => o === "GOOD" || o === "EASY").length;
  const started = s.session ? Date.parse(s.session.started_at) : now;
  const minutes = Math.max(1, Math.round((now - started) / 60_000));
  return (
    <div className="state">
      <h2>{t("study.complete")}</h2>
      {s.session && s.session.xp_earned > 0 && (
        <p className="xp-chip">
          <XpIcon /> {t("study.xpSessionPlus", { n: s.session.xp_earned })}
        </p>
      )}
      <p>
        {t("study.answeredIn", { answers: t(answered === 1 ? "unit.answer.one" : "unit.answer.other", { n: answered }), min: minutes })}
        {answered > 0 && ` ${t("study.wentWell", { n: wentWell })}`}
      </p>
      <ul className="inline-list">
        {counts.map(([grade, count]) => (
          <li key={grade}>
            {outcomeLabel[grade]}: {count}
          </li>
        ))}
      </ul>
      {answered > 0 && (
        <p className="hint">
          {wentWell * 10 >= answered * 7
            ? t("study.steady")
            : t("study.comeBack")}
        </p>
      )}
      {dueNow !== undefined && (
        <p className="hint">
          {dueNow > 0
            ? t("study.stillDue", { n: dueNow, min: studyMinutes(dueNow) })
            : t("study.nothingDue")}
        </p>
      )}
      <div className="actions finish-actions">
        <button ref={doneButton} type="button" className="primary" onClick={done}>
          {t("study.done")} <kbd aria-hidden="true">Enter</kbd>
        </button>
        {next && (
          <button type="button" className="review" disabled={working} onClick={goOn}>
            {t("review.button")} <span className="count-badge">{next.due.toLocaleString()}</span> <kbd aria-hidden="true">Ctrl/⌘ Enter</kbd>
          </button>
        )}
      </div>
    </div>
  );
}

function ConsolidationDone({ s, onClose }: { s: Session; onClose: () => void }) {
  const { t } = useI18n();
  const results = Object.values(s.results);
  const rounds = results.filter((r) => r.final_outcome).length;
  const correct = results.filter((r) => r.xp?.correct).length;
  const conceptId = s.session?.concept_ids?.[0] ?? null;
  const courseId = s.session?.course_id ?? "";
  const plan = useQuery({
    queryKey: ["consolidation", conceptId],
    queryFn: () => concepts.consolidationPlan(conceptId ?? ""),
    enabled: conceptId !== null,
  });
  const home = useQuery({ queryKey: dashboardKey, queryFn: dashboard.get });
  const waiting = plan.data?.new_items ?? 0;
  /** The rest of this concept first, then what the course's Learn button opens. */
  const nextIn = (left: number, data: Schemas["Dashboard"] | undefined) => {
    if (left > 0 && conceptId) return { to: `/courses/${courseId}/concepts/${conceptId}`, label: t("study.nextBatch") };
    const learn = data?.courses.find((c) => c.id === courseId)?.learn;
    if (!learn || learn.kind === "setup" || learn.session_id === s.session?.id) return null;
    const { to, label } = learnTarget(courseId, learn, t);
    return to ? { to, label } : null;
  };
  const next = nextIn(waiting, home.data);
  const { doneButton, done, goOn, working } = useWayOut(onClose, async () => {
    const [left, fresh] = await Promise.all([conceptId ? plan.refetch() : null, home.refetch()]);
    return nextIn(left?.data?.new_items ?? 0, fresh.data)?.to ?? null;
  });
  return (
    <div className="card" style={{ display: "grid", gap: "1rem" }}>
      <h2>{t("study.batchDone")}</h2>
      <dl className="summary-grid">
        <div>
          <dt>{t("study.correctAnswers")}</dt>
          <dd>
            {correct} / {rounds}
          </dd>
        </div>
        <div>
          <dt>{t("study.xpThisSession")}</dt>
          <dd>+{s.session?.xp_earned ?? 0}</dd>
        </div>
        <div>
          <dt>{t("study.whatNext")}</dt>
          <dd style={{ fontSize: "1rem", fontWeight: 500 }}>
            {t("study.whatNextBody")}
          </dd>
        </div>
      </dl>
      <p className="hint">
        {waiting > 0
          ? t("study.batchNotAll", { waiting: t(waiting === 1 ? "study.waiting.one" : "study.waiting.other", { n: waiting }) })
          : t("study.allRounds")}
      </p>
      <div className="actions finish-actions">
        {next && (
          <button type="button" className="learn" disabled={working} onClick={goOn}>
            {next.label} <kbd aria-hidden="true">Ctrl/⌘ Enter</kbd>
          </button>
        )}
        <button ref={doneButton} type="button" className={next ? undefined : "primary"} onClick={done}>
          {t("study.done")} <kbd aria-hidden="true">Enter</kbd>
        </button>
      </div>
    </div>
  );
}
