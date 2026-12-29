import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { XpIcon } from "../../app/AppShell";
import { DrawingPad } from "../../components/DrawingPad";
import { ChoicePicker } from "./ChoicePicker";
import { HelpTip } from "../../components/HelpTip";
import { Icon } from "../../components/Icon";
import { useI18n } from "../../i18n";
import { useAnswerDictation } from "./useAnswerDictation";
import { type Card } from "./useStudySession";
import type { Session } from "./useStudySession";
import { QuestionImage } from "./CardParts";

export function Answer({
  card,
  s,
  submitting,
  language,
  openConcept,
}: {
  card: Card;
  s: Session;
  submitting: boolean;
  language: string;
  openConcept: (conceptId: string) => void;
}) {
  const { t } = useI18n();
  const editor = useRef<HTMLTextAreaElement>(null);
  useEffect(() => editor.current?.focus(), [card.question.id]);
  const dictation = useAnswerDictation(language, card.question.id, `${card.concept_title}. ${card.question.text}`, s.appendDictation);
  const stopDictation = dictation.stop;
  useEffect(() => {
    if (submitting) stopDictation();
  }, [submitting, stopDictation]);

  const onKeyDown = (event: ReactKeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
      event.preventDefault();
      if (!dictation.waiting) void s.submit();
    }
  };

  const drawing = card.answer_format === "DRAWING";
  if (card.answer_format === "CHOICE" && card.choices) {
    return (
      <article className="card answer-card">
        <div className="answer-top">
          <span className="eyebrow">{card.concept_title}</span>
          <span className="answer-top-right">
            <PotentialXp card={card} />
          </span>
        </div>
        <h2 className="question">{card.question.text}</h2>
        {card.question_image && <QuestionImage itemId={card.learning_item_id} />}
        <HintBox card={card} s={s} disabled={submitting} revealedOnly />
        <ChoicePicker
          questionId={card.question.id}
          choices={card.choices}
          order={s.choiceOrder}
          multiple={card.multiple ?? false}
          picked={s.picked}
          onChange={s.setPicked}
          onSubmit={() => void s.submit()}
          disabled={submitting}
        />
        <div className="choice-bar">
          <button type="button" className="primary composer-submit" disabled={!s.canSubmit || submitting} onClick={() => void s.submit()}>
            {submitting ? t("study.evaluating") : t("choice.check")} <kbd aria-hidden="true">Ctrl/⌘ Enter</kbd>
          </button>
        </div>
        <div className="answer-help" role="group" aria-label={t("study.helpGroup")}>
          <HintBox card={card} s={s} disabled={submitting} askOnly />
          <StudyConceptButton card={card} s={s} disabled={submitting} openConcept={openConcept} />
          <button type="button" className="help-chip" disabled={submitting || s.working} onClick={() => void s.skip()}>
            <Icon name="skip" size={18} /> {t("study.skip")}
          </button>
        </div>
      </article>
    );
  }
  return (
    <article className="card answer-card">
      <div className="answer-top">
        <span className="eyebrow">{card.concept_title}</span>
        <span className="answer-top-right">
          <PotentialXp card={card} />
          <HelpTip text="help.study" topic={t("study.answering")} guide="answer" />
        </span>
      </div>
      <h2 className="question">{card.question.text}</h2>
      {card.question_image && <QuestionImage itemId={card.learning_item_id} />}
      <HintBox card={card} s={s} disabled={submitting} revealedOnly />
      {drawing && (
        <>
          <p className="hint">{t("study.drawHint")}</p>
          <DrawingPad key={card.question.id} onChange={s.setDrawing} disabled={submitting} />
        </>
      )}
      <div className={dictation.listening ? "composer listening" : "composer"}>
        <label className={drawing ? "drawing-note-label" : "sr-only"} htmlFor="answer">
          {drawing ? t("study.note") : t("study.yourAnswer")}
        </label>
        <textarea
          id="answer"
          ref={editor}
          value={s.draft}
          onChange={(e) => s.setDraft(e.target.value)}
          onKeyDown={onKeyDown}
          disabled={submitting}
          rows={drawing ? 2 : 7}
          className={drawing ? "drawing-note" : undefined}
          placeholder={drawing ? t("study.notePlaceholder") : t("study.answerPlaceholder")}
        />
        {dictation.listening && dictation.interim && (
          <p className="interim" aria-live="polite">
            {dictation.interim}
          </p>
        )}
        <div className="composer-bar">
          {dictation.supported && !drawing ? (
            <button
              type="button"
              className={dictation.listening ? "mic listening" : "mic"}
              aria-pressed={dictation.listening}
              disabled={submitting || dictation.transcribing}
              title={t(dictation.onServer ? "study.dictationServer" : "study.dictationOn")}
              onClick={() => void (dictation.listening ? dictation.stop() : dictation.start())}
            >
              {dictation.transcribing ? t("study.transcribing") : dictation.listening ? t("study.stopListening") : t("study.speak")}
            </button>
          ) : (
            <span />
          )}
          <button type="button" className="primary composer-submit" disabled={!s.canSubmit || submitting || dictation.waiting} onClick={() => void s.submit()}>
            {submitting ? t("study.evaluating") : t("study.submit")} <kbd>Ctrl/⌘ Enter</kbd>
          </button>
        </div>
      </div>
      {dictation.error && (
        <p className="banner warning" role="status">
          {dictation.error}
        </p>
      )}
      <div className="answer-help" role="group" aria-label={t("study.helpGroup")}>
        <HintBox card={card} s={s} disabled={submitting} askOnly />
        <StudyConceptButton card={card} s={s} disabled={submitting} openConcept={openConcept} />
        <button type="button" className="help-chip" disabled={submitting || s.working} onClick={() => void s.skip()}>
          <Icon name="skip" size={18} /> {t("study.skip")}
        </button>
      </div>
      {!drawing && !dictation.supported && <p className="hint">{t("study.dictationOff")}</p>}
    </article>
  );
}

function PotentialXp({ card }: { card: Card }) {
  const { t } = useI18n();
  const potential = card.potential_xp;
  if (!potential) return null;
  if (!potential.eligible) {
    return (
      <span className="potential muted" title={t("study.noXp")}>
        {t("study.noXpShort")}
        <span className="sr-only"> {t("study.noXp")}</span>
      </span>
    );
  }
  const revealed = card.hint?.revealed ?? false;
  return (
    <span className="potential" title={t("study.levelXp", { level: potential.level })}>
      <span className="xp-chip">
        <XpIcon /> {t("study.correctXp", { n: revealed ? potential.xp_with_hint : potential.xp })}
      </span>
      {revealed && <span className="hint">{t("study.halfXp")}</span>}
    </span>
  );
}

/**
 * "Need a nudge?": the cost (half XP) is stated first, then the hint shows how many points the
 * answer has to cover and a key term from each. The server records the reveal.
 */
function HintBox({ card, s, disabled, revealedOnly = false, askOnly = false }: { card: Card; s: Session; disabled: boolean; revealedOnly?: boolean; askOnly?: boolean }) {
  const { t } = useI18n();
  const [confirming, setConfirming] = useState(false);
  const hint = card.hint;
  if (!hint) return null;
  if (hint.revealed) {
    if (askOnly) return null;
    const terms = hint.terms ?? [];
    return (
      <div className="hint-card hint-reveal" role="note" aria-label={t("study.hintLabel")}>
        <span className="hint-title">
          <Icon name="bulb" size={18} /> {t("study.hintLabel")}
        </span>
        {hint.point_count ? <p>{t(hint.point_count === 1 ? "study.hintPoints.one" : "study.hintPoints.other", { n: hint.point_count })}</p> : null}
        {terms.length > 0 ? (
          <>
            <span className="hint">{t("study.hintThink")}</span>
            <span className="hint-chips">
              {terms.map((term) => (
                <span key={term} className="hint-chip">
                  {term}
                </span>
              ))}
            </span>
          </>
        ) : (
          hint.text && <p>{hint.text}</p>
        )}
      </div>
    );
  }
  if (!hint.available || revealedOnly) return null;
  if (!confirming) {
    return (
      <button type="button" className="help-chip hint-ask" disabled={disabled} onClick={() => setConfirming(true)}>
        <Icon name="bulb" size={18} /> {t("study.showHint")}
      </button>
    );
  }
  return (
    <div className="hint-confirm hint-reveal">
      <p>{t("study.hintHalves")}</p>
      <div className="actions" style={{ marginTop: 0 }}>
        <button
          type="button"
          className="primary"
          disabled={disabled || s.working}
          onClick={() => {
            void s.revealHint();
            setConfirming(false);
          }}
        >
          {t("study.revealHint")}
        </button>
        <button type="button" className="link" onClick={() => setConfirming(false)}>
          {t("common.cancel")}
        </button>
      </div>
    </div>
  );
}

/**
 * "Study this concept" before answering. Seeing the concept shows the answer, so where a hint
 * exists it is recorded first (half XP), exactly like "Show hint"; the user is told before.
 */
function StudyConceptButton({
  card,
  s,
  disabled,
  openConcept,
}: {
  card: Card;
  s: Session;
  disabled: boolean;
  openConcept: (conceptId: string) => void;
}) {
  const { t } = useI18n();
  const [confirming, setConfirming] = useState(false);
  // Looking at the concept before answering is studying it again: even a right answer drops the
  // question one level. Not when learning (the answer is on screen anyway) or once it was opened.
  const counts = s.session?.intent !== "LEARN" && s.session?.affects_schedule !== false && !card.hint?.concept_opened;
  if (confirming) {
    return (
      <div className="hint-confirm hint-reveal" role="note">
        <p>{t("study.conceptCosts")}</p>
        <div className="actions" style={{ marginTop: 0 }}>
          <button
            type="button"
            className="primary"
            disabled={disabled || s.working}
            onClick={() => {
              void s.lookAtConcept().then(() => openConcept(card.concept_id));
              setConfirming(false);
            }}
          >
            {t("study.openConcept")}
          </button>
          <button type="button" className="link" onClick={() => setConfirming(false)}>
            {t("common.cancel")}
          </button>
        </div>
      </div>
    );
  }
  return (
    <button type="button" className="help-chip" disabled={disabled} onClick={() => (counts ? setConfirming(true) : openConcept(card.concept_id))}>
      <Icon name="book" size={18} /> {t("study.dontRemember")}
    </button>
  );
}
