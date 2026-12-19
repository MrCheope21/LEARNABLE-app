import { dashboardKey } from "../../api/queryKeys";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { concepts, dashboard } from "../../api/endpoints";
import { XpIcon } from "../../app/AppShell";
import { studyMinutes, userGrades } from "../../components/labels";
import { useLabels } from "../../components/useLabels";
import { useI18n } from "../../i18n";
import type { Session } from "./useStudySession";

export function Finished({ s, onClose }: { s: Session; onClose: () => void }) {
  const { t } = useI18n();
  const { outcomeLabel } = useLabels();
  const [now] = useState(() => Date.now());
  const dueNow = useQuery({
    queryKey: dashboardKey,
    queryFn: dashboard.get,
    select: (d) => d.planner.horizons.find((h) => h.key === "now")?.items ?? 0,
  });
  if (s.session?.intent === "CONSOLIDATION") return <ConsolidationDone s={s} onClose={onClose} />;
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
      {dueNow.data !== undefined && (
        <p className="hint">
          {dueNow.data > 0
            ? t("study.stillDue", { n: dueNow.data, min: studyMinutes(dueNow.data) })
            : t("study.nothingDue")}
        </p>
      )}
      <button type="button" className="primary" onClick={onClose}>
        {t("study.done")}
      </button>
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
  const waiting = plan.data?.new_items ?? 0;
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
      <div className="actions">
        {waiting > 0 && conceptId && (
          <Link className="button learn" to={`/courses/${courseId}/concepts/${conceptId}`}>
            {t("study.nextBatch")}
          </Link>
        )}
        <button type="button" className={waiting > 0 ? undefined : "primary"} onClick={onClose}>
          {t("study.done")}
        </button>
      </div>
    </div>
  );
}
