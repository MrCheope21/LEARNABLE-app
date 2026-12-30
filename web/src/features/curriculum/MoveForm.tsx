import { useId, useState, type FormEvent } from "react";
import type { Schemas } from "../../api/client";
import { useI18n } from "../../i18n";

type Chapter = Schemas["ChapterOutline"];

type MoveTarget = {
  target_concept_id?: string;
  target_topic_id?: string;
  delete_emptied_concepts: boolean;
};

/** Where the selected questions go: a concept, or a topic where each keeps its own concept. */
export function MoveForm({
  chapters,
  count,
  busy,
  onMove,
  onCancel,
}: {
  chapters: Chapter[];
  count: number;
  busy: boolean;
  onMove: (target: MoveTarget) => void;
  onCancel: () => void;
}) {
  const { t } = useI18n();
  const [target, setTarget] = useState("");
  const [removeEmpty, setRemoveEmpty] = useState(true);
  const selectId = useId();
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const [kind, id] = target.split(":");
    if (!id) return;
    if (kind === "concept") onMove({ target_concept_id: id, delete_emptied_concepts: removeEmpty });
    else onMove({ target_topic_id: id, delete_emptied_concepts: removeEmpty });
  };
  return (
    <form className="card move-form" onSubmit={submit} aria-label={t("q.moveAria")}>
      <label htmlFor={selectId}>
        {t("q.moveHeading", { questions: t(count === 1 ? "unit.question.one" : "unit.question.other", { n: count }) })}
      </label>
      <select id={selectId} value={target} onChange={(e) => setTarget(e.target.value)} required>
        <option value="" disabled>
          {t("q.choose")}
        </option>
        {chapters.map((chapter) => (
          <optgroup key={chapter.id} label={chapter.title}>
            {chapter.topics.map((topic) => [
              <option key={topic.id} value={`topic:${topic.id}`}>
                {t("q.topicOption", { title: topic.title })}
              </option>,
              ...topic.concepts.map((concept) => (
                <option key={concept.id} value={`concept:${concept.id}`}>
                  {t("q.conceptOption", { title: concept.title })}
                </option>
              )),
            ])}
          </optgroup>
        ))}
      </select>
      <label className="toggle">
        <input type="checkbox" checked={removeEmpty} onChange={(e) => setRemoveEmpty(e.target.checked)} />
        {t("q.removeEmpty")}
      </label>
      <p className="hint">{t("q.moveHint")}</p>
      <div className="actions" style={{ marginTop: 0 }}>
        <button type="submit" className="primary" disabled={!target || busy}>
          {t("q.move")}
        </button>
        <button type="button" className="link" onClick={onCancel}>
          {t("common.cancel")}
        </button>
      </div>
    </form>
  );
}
