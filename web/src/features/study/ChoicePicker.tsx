import { useEffect } from "react";
import { useI18n } from "../../i18n";

export const LETTERS = "ABCDEFGH";

/**
 * The order to show `count` options in, drawn at random (Fisher-Yates): positions in the stored
 * list. Drawn anew each time a question is shown, so a place on screen says nothing.
 */
export function drawOrder(count: number): number[] {
  const order = Array.from({ length: count }, (_, i) => i);
  for (let i = order.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [order[i], order[j]] = [order[j] as number, order[i] as number];
  }
  return order;
}

/**
 * A multiple-choice question's options, in the drawn `order`, as radio buttons (one correct
 * option) or check boxes (several). The letter on screen (A-H) or its number (1-8) picks an
 * option, Ctrl/⌘+Enter sends the answer.
 * `picked` holds positions in the stored list.
 */
export function ChoicePicker({
  questionId,
  choices,
  order,
  multiple,
  picked,
  onChange,
  onSubmit,
  disabled,
}: {
  questionId: string;
  choices: string[];
  order: number[];
  multiple: boolean;
  picked: number[];
  onChange: (picked: number[]) => void;
  onSubmit: () => void;
  disabled?: boolean;
}) {
  const { t } = useI18n();
  const toggle = (index: number) => {
    if (disabled) return;
    if (!multiple) onChange([index]);
    else onChange(picked.includes(index) ? picked.filter((i) => i !== index) : [...picked, index]);
  };
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
        event.preventDefault(); // not also a click on the focused button
        if (!disabled && !event.repeat && picked.length > 0) onSubmit();
        return;
      }
      if (event.target instanceof HTMLElement && /^(INPUT|TEXTAREA|SELECT)$/.test(event.target.tagName) && event.target.getAttribute("type") !== "radio" && event.target.getAttribute("type") !== "checkbox") return;
      if (event.metaKey || event.ctrlKey || event.altKey) return; // copy, select all, switch tab
      const position = event.key.length === 1 ? Math.max("12345678".indexOf(event.key), LETTERS.indexOf(event.key.toUpperCase())) : -1;
      if (position >= 0 && position < order.length) {
        event.preventDefault();
        if (!event.repeat) toggle(order[position] as number);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });
  return (
    <fieldset className="choices" disabled={disabled}>
      <legend className="hint">{multiple ? t("choice.pickAll") : t("choice.pickOne")}</legend>
      {order.map((index, position) => (
        <label key={index} className={picked.includes(index) ? "choice-option picked" : "choice-option"}>
          <input
            type={multiple ? "checkbox" : "radio"}
            name={`choice-${questionId}`}
            checked={picked.includes(index)}
            onChange={() => toggle(index)}
          />
          <span className="choice-letter" aria-hidden="true">
            {LETTERS[position]}
          </span>
          <span className="choice-text">{choices[index]}</span>
        </label>
      ))}
    </fieldset>
  );
}

/**
 * After answering a multiple-choice question: every option, the right ones in green, a wrong
 * pick in red, and which were the student's. In the order (and with the letters) just seen.
 */
export function ChoiceResult({
  choices,
  order,
  picked,
}: {
  choices: { text: string; correct: boolean }[];
  order: number[];
  picked: number[];
}) {
  const { t } = useI18n();
  // The options were edited while the question was open: the drawn order no longer fits.
  const shown = order.length === choices.length ? order : choices.map((_, i) => i);
  return (
    <ul className="choice-result" aria-label={t("choice.resultAria")}>
      {shown.map((index, position) => {
        const choice = choices[index];
        if (!choice) return null;
        const mine = picked.includes(index);
        const state = choice.correct ? (mine ? "right" : "missed") : mine ? "wrong" : "other";
        return (
          <li key={index} className={`choice-result-row ${state}`}>
            <span className="choice-letter" aria-hidden="true">
              {LETTERS[position]}
            </span>
            <span className="choice-text">{choice.text}</span>
            <span className="choice-mark">
              {state === "right" && t("choice.markRight")}
              {state === "missed" && t("choice.markMissed")}
              {state === "wrong" && t("choice.markWrong")}
            </span>
          </li>
        );
      })}
    </ul>
  );
}
