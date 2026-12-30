import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import type { Schemas } from "../../api/client";
import { learningItems } from "../../api/endpoints";
import { PRIORITIES } from "../../components/PriorityBadge";
import { ErrorBanner } from "../../components/QueryState";
import { useLabels } from "../../components/useLabels";
import { useI18n } from "../../i18n";

type Item = Schemas["LearningItemRead"];

/** Edits the item's title, wordings, expected answer and key points. Memory state is kept. */
export function ItemEditor({ item, onSaved }: { item: Item; onSaved: () => void }) {
  const { t } = useI18n();
  const { priorityLabel } = useLabels();
  const [title, setTitle] = useState(item.title);
  const [wordings, setWordings] = useState(item.questions.map((q) => ({ id: q.id as string | null, text: q.text })));
  const [removed, setRemoved] = useState<string[]>([]);
  const [answer, setAnswer] = useState(item.expected_knowledge);
  const [points, setPoints] = useState(item.essential_points.join("\n"));
  const [hint, setHint] = useState(item.hint ?? "");
  const [priority, setPriority] = useState(item.priority);
  // Multiple choice: on when the item has options; off sends [] to turn it back into a written answer.
  const [choosing, setChoosing] = useState(item.answer_format === "CHOICE");
  const [options, setOptions] = useState<{ text: string; correct: boolean }[]>(
    item.choices?.length ? item.choices.map((c) => ({ text: c.text, correct: c.correct })) : [
      { text: "", correct: true },
      { text: "", correct: false },
      { text: "", correct: false },
    ],
  );
  const filled = options.filter((o) => o.text.trim());
  const optionsValid = !choosing || (filled.length >= 2 && filled.some((o) => o.correct));
  const save = useMutation({
    mutationFn: async () => {
      const keyPoints = points
        .split("\n")
        .map((p) => p.trim())
        .filter(Boolean)
        .slice(0, 10);
      const choices = choosing
        ? filled.map((o) => ({ text: o.text.trim(), correct: o.correct }))
        : item.answer_format === "CHOICE"
          ? []
          : undefined;
      await learningItems.update(item.id, {
        title: title.trim(),
        expected_knowledge: answer,
        essential_points: keyPoints,
        hint: hint.trim(),
        priority,
        ...(choices !== undefined ? { choices } : {}),
      });
      for (const id of removed) await learningItems.deleteQuestion(id);
      for (const wording of wordings) {
        const text = wording.text.trim();
        if (!text) continue;
        if (wording.id === null) await learningItems.addQuestion(item.id, text);
        else if (text !== item.questions.find((q) => q.id === wording.id)?.text) await learningItems.updateQuestion(wording.id, text);
      }
    },
    onSuccess: onSaved,
  });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    save.mutate();
  };
  const kept = wordings.filter((w) => w.text.trim()).length;

  return (
    <form className="item-editor" onSubmit={submit} aria-label={t("q.editAria")}>
      <label>
        {t("q.titleLabel")}
        <input value={title} maxLength={200} required onChange={(e) => setTitle(e.target.value)} />
      </label>
      <fieldset>
        <legend>{t("q.wordings")}</legend>
        {wordings.map((wording, index) => (
          <div key={wording.id ?? `new-${index}`} className="wording">
            <label className="sr-only" htmlFor={`wording-${item.id}-${index}`}>
              {t("q.wording", { n: index + 1 })}
            </label>
            <textarea
              id={`wording-${item.id}-${index}`}
              rows={2}
              value={wording.text}
              onChange={(e) => setWordings(wordings.map((w, i) => (i === index ? { ...w, text: e.target.value } : w)))}
            />
            <button
              type="button"
              className="link danger"
              disabled={wordings.length <= 1}
              onClick={() => {
                if (wording.id) setRemoved([...removed, wording.id]);
                setWordings(wordings.filter((_, i) => i !== index));
              }}
            >
              {t("common.remove")}
            </button>
          </div>
        ))}
        <button type="button" className="link" onClick={() => setWordings([...wordings, { id: null, text: "" }])}>
          {t("q.addWording")}
        </button>
      </fieldset>
      {item.answer_format !== "DRAWING" && (
        <fieldset className="choice-editor">
          <legend>{t("choice.editorTitle")}</legend>
          <label className="toggle">
            <input type="checkbox" checked={choosing} onChange={(e) => setChoosing(e.target.checked)} />
            {t("choice.enable")}
          </label>
          {choosing && (
            <>
              <p className="hint">{t("choice.editorHint")}</p>
              <ol className="choice-edit-list">
                {options.map((option, index) => (
                  <li key={index}>
                    <input
                      aria-label={t("choice.optionN", { n: index + 1 })}
                      value={option.text}
                      maxLength={500}
                      onChange={(e) => setOptions(options.map((o, i) => (i === index ? { ...o, text: e.target.value } : o)))}
                    />
                    <label className="choice-correct">
                      <input
                        type="checkbox"
                        checked={option.correct}
                        onChange={(e) => setOptions(options.map((o, i) => (i === index ? { ...o, correct: e.target.checked } : o)))}
                      />
                      {t("choice.correct")}
                    </label>
                    <button type="button" className="link danger" disabled={options.length <= 2} onClick={() => setOptions(options.filter((_, i) => i !== index))}>
                      {t("common.remove")}
                    </button>
                  </li>
                ))}
              </ol>
              {options.length < 8 && (
                <button type="button" className="link" onClick={() => setOptions([...options, { text: "", correct: false }])}>
                  {t("choice.addOption")}
                </button>
              )}
              {!optionsValid && <p className="error">{t("choice.invalid")}</p>}
            </>
          )}
        </fieldset>
      )}
      <label>
        {choosing ? t("choice.explanation") : t("q.expected")}
        <textarea rows={choosing ? 3 : 5} value={answer} onChange={(e) => setAnswer(e.target.value)} />
      </label>
      <label>
        {t("priority.label")}
        <select value={priority} onChange={(e) => setPriority(Number(e.target.value))}>
          {PRIORITIES.map((p) => (
            <option key={p} value={p}>
              {priorityLabel[p]}
            </option>
          ))}
        </select>
      </label>
      <label>
        {t("q.keyPoints")}
        <textarea rows={3} value={points} onChange={(e) => setPoints(e.target.value)} />
      </label>
      <label>
        {t("q.hintField")} <span className="hint">{t("q.hintHelp")}</span>
        <textarea rows={2} maxLength={300} value={hint} onChange={(e) => setHint(e.target.value)} />
      </label>
      <ErrorBanner error={save.error} />
      <div className="actions">
        <button type="submit" className="primary" disabled={save.isPending || !title.trim() || kept === 0 || !optionsValid}>
          {save.isPending ? t("common.saving") : t("common.save")}
        </button>
      </div>
    </form>
  );
}
