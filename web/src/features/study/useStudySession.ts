import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, userMessage, type Schemas } from "../../api/client";
import { useI18n } from "../../i18n";
import { study } from "../../api/endpoints";
import { drawOrder } from "./ChoicePicker";
import { drafts } from "./drafts";
import { questionImageKey } from "../../api/queryKeys";
import { learningItems } from "../../api/endpoints";

export type Card = Schemas["Card"];
export type AnswerView = Schemas["AnswerResult"];

export type Phase =
  | { kind: "starting" }
  | { kind: "introduction"; card: Card }
  | { kind: "answering"; card: Card }
  | { kind: "submitting"; card: Card }
  | { kind: "result"; card: Card; result: AnswerView }
  | { kind: "finished" }
  | { kind: "empty" }
  | { kind: "failed"; message: string };

/**
 * Drives one study session (LEARN, SCHEDULED_REVIEW or PRACTICE). The backend picks questions,
 * evaluates, resolves outcomes and moves the schedule; this only follows it. It never computes a
 * memory level, an outcome or a due date.
 */
export function useStudySession(courseId: string, request: Schemas["SessionCreate"], resumeId: string | null = null) {
  const { t } = useI18n();
  const [phase, setPhase] = useState<Phase>({ kind: "starting" });
  const [session, setSession] = useState<Schemas["SessionRead"] | null>(null);
  const [draft, setDraftState] = useState("");
  // The answer was (at least partly) dictated; the backend records how it was given.
  const [dictated, setDictated] = useState(false);
  // A drawing question's answer (a data URL), or null while nothing is drawn.
  const [drawing, setDrawing] = useState<string | null>(null);
  // A multiple-choice question's picked options (positions in card.choices).
  const [picked, setPicked] = useState<number[]>([]);
  // The order its options are shown in: drawn when the card arrives, kept through its result.
  const [choiceOrder, setChoiceOrder] = useState<number[]>([]);
  const draftRef = useRef("");
  const [error, setError] = useState<unknown>(null);
  const [working, setWorking] = useState(false);
  // Final outcome per answer: an override replaces its answer's entry.
  const [outcomes, setOutcomes] = useState<Record<string, Schemas["ReviewOutcome"]>>({});
  // Every answer's latest result in this sitting (for the end-of-session summary).
  const [results, setResults] = useState<Record<string, AnswerView>>({});
  const sessionRef = useRef<Schemas["SessionRead"] | null>(null);
  const started = useRef(false);
  // The card after the result on screen, asked for while the student reads the result. Dropped
  // by anything that may change what comes next (a new grade, a repeat, a pick).
  const ahead = useRef<Promise<Schemas["SessionCard"]> | null>(null);
  const loading = useRef(false);
  const queryClient = useQueryClient();

  const record = useCallback((result: AnswerView) => {
    const outcome = result.final_outcome;
    if (outcome) setOutcomes((current) => ({ ...current, [result.answer_id]: outcome }));
    setResults((current) => ({ ...current, [result.answer_id]: result }));
    // The session's XP so far comes back with every result.
    sessionRef.current = result.session;
    setSession(result.session);
    const { id, position, total } = result.session;
    // Not after the last question: asking for the next one is what closes the session.
    if (!outcome || result.needs_self_grade || result.needs_repeat || position >= total) return;
    const next = study.next(id);
    ahead.current = next;
    next.then(
      ({ card }) => {
        if (!card?.question_image) return;
        const itemId = card.learning_item_id;
        void queryClient.prefetchQuery({ queryKey: questionImageKey(itemId), queryFn: () => learningItems.questionImage(itemId), staleTime: Infinity });
      },
      () => {
        if (ahead.current === next) ahead.current = null; // asked again on "Continue"
      },
    );
  }, [queryClient]);

  /** Shows the session's next card. `given`: the card, when the server has just sent it. */
  const loadNext = useCallback(async (given?: Schemas["SessionCard"]) => {
    const current = sessionRef.current;
    if (!current || loading.current) return; // "Continue" pressed twice
    loading.current = true;
    const asked = given ? null : ahead.current;
    ahead.current = null;
    try {
      const next = given ?? (await (asked ?? study.next(current.id)));
      sessionRef.current = next.session;
      setSession(next.session);
      const card = next.card;
      if (next.done || !card) {
        setPhase({ kind: "finished" });
        return;
      }
      setChoiceOrder(drawOrder(card.choices?.length ?? 0));
      if (card.pending_answer_id) {
        // An earlier answer to this card still has no outcome (e.g. the evaluation failed):
        // show it as its result so it can be graded or re-evaluated.
        const pending = await study.getAnswer(card.pending_answer_id);
        setPhase({ kind: "result", card, result: pending });
        return;
      }
      const saved = drafts.load(card.question.id);
      setDraftState(saved);
      draftRef.current = saved;
      setDictated(false);
      setDrawing(null);
      setPicked([]);
      setPhase(card.introduction ? { kind: "introduction", card } : { kind: "answering", card });
    } catch (e) {
      setPhase({ kind: "failed", message: userMessage(e, t) });
    } finally {
      loading.current = false;
    }
  }, [t]);

  const start = useCallback(async () => {
    setPhase({ kind: "starting" });
    let first: Schemas["SessionCard"];
    try {
      // A stored session (e.g. an unfinished consolidation batch) is resumed, never recreated.
      // Either way the session arrives together with its card.
      const created = resumeId ? null : await study.start(courseId, request);
      first = created ? (created.first ?? (await study.next(created.id))) : await study.next(resumeId!);
      sessionRef.current = first.session;
    } catch (e) {
      // The only conflict when starting: nothing qualifies right now (docs/API.md empty_pool).
      if (e instanceof ApiError && e.status === 409) setPhase({ kind: "empty" });
      else setPhase({ kind: "failed", message: userMessage(e, t) });
      return;
    }
    await loadNext(first);
  }, [courseId, request, resumeId, loadNext, t]);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    void start();
  }, [start]);

  const setDraft = useCallback(
    (text: string) => {
      setDraftState(text);
      draftRef.current = text;
      if (!text.trim()) setDictated(false);
      if (phase.kind === "answering") drafts.save(phase.card.question.id, text);
    },
    [phase],
  );

  /** Adds a dictated phrase after what is already written. */
  const appendDictation = useCallback(
    (phrase: string) => {
      if (!phrase) return;
      const current = draftRef.current.trimEnd();
      setDraft(current ? `${current} ${phrase}` : phrase);
      setDictated(true);
    },
    [setDraft],
  );

  const beginRecall = useCallback(() => {
    if (phase.kind === "introduction") setPhase({ kind: "answering", card: phase.card });
  }, [phase]);

  const drawn = phase.kind === "answering" && phase.card.answer_format === "DRAWING";
  const choosing = phase.kind === "answering" && phase.card.answer_format === "CHOICE";
  const canSubmit =
    phase.kind === "answering" && (choosing ? picked.length > 0 : drawn ? drawing !== null : draft.trim().length > 0);

  const submit = useCallback(async () => {
    const current = sessionRef.current;
    if (phase.kind !== "answering" || !current || !canSubmit) return;
    const card = phase.card;
    setPhase({ kind: "submitting", card });
    setError(null);
    try {
      const result = await study.answer(
        current.id,
        card.question.id,
        draft.trim(),
        dictated ? "VOICE" : "TEXT",
        card.answer_format === "DRAWING" ? (drawing ?? undefined) : undefined,
        card.answer_format === "CHOICE" ? picked : undefined,
      );
      // The backend has the answer: the local copy can go.
      drafts.clear(card.question.id);
      setDraftState("");
      draftRef.current = "";
      setDictated(false);
      setDrawing(null);
      setPicked([]);
      record(result);
      setPhase({ kind: "result", card, result });
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        // The session moved on (e.g. the answer arrived but the response was lost): resync.
        // The draft stays saved.
        await loadNext();
        return;
      }
      setPhase({ kind: "answering", card });
      setError(e);
    }
  }, [phase, draft, dictated, drawing, picked, canSubmit, record, loadNext]);

  const withResult = useCallback(
    async (action: (result: AnswerView) => Promise<AnswerView>) => {
      if (phase.kind !== "result") return;
      setWorking(true);
      setError(null);
      ahead.current = null;
      try {
        const updated = await action(phase.result);
        record(updated);
        setPhase({ kind: "result", card: phase.card, result: updated });
      } catch (e) {
        setError(e);
      } finally {
        setWorking(false);
      }
    },
    [phase, record],
  );

  /** The user's own grade. The AI evaluation stays as it was; this is stored beside it. */
  const override = useCallback(
    (outcome: Schemas["ReviewOutcome"]) => withResult((r) => study.override(r.answer_id, outcome)),
    [withResult],
  );

  /** A mostly green answer, repeated after reviewing the reference: it counts as correct. */
  const repeat = useCallback((text: string) => withResult((r) => study.repeat(r.answer_id, text)), [withResult]);

  /** Asks the evaluator again with the student's objection; no grade changes. */
  const dispute = useCallback(
    (argument: string) => withResult((r) => study.dispute(r.answer_id, argument)),
    [withResult],
  );

  /** Reveals the hint for the current question. The server records it first (half XP). */
  const revealHint = useCallback(async () => {
    const current = sessionRef.current;
    if (!current || phase.kind !== "answering") return;
    const card = phase.card;
    setWorking(true);
    setError(null);
    try {
      const hint = await study.hint(current.id);
      setPhase({ kind: "answering", card: { ...card, hint } });
    } catch (e) {
      setError(e);
    } finally {
      setWorking(false);
    }
  }, [phase]);

  /** Records that the concept is looked at before answering: help, like the hint. */
  const lookAtConcept = useCallback(async () => {
    const current = sessionRef.current;
    if (!current || phase.kind !== "answering") return;
    const card = phase.card;
    setWorking(true);
    setError(null);
    try {
      const hint = await study.conceptHelp(current.id);
      setPhase({ kind: "answering", card: { ...card, hint } });
    } catch (e) {
      setError(e);
    } finally {
      setWorking(false);
    }
  }, [phase]);

  const retryEvaluation = useCallback(
    () => withResult((r) => study.retryEvaluation(r.answer_id)),
    [withResult],
  );

  const skip = useCallback(async () => {
    const current = sessionRef.current;
    if (!current) return;
    setWorking(true);
    try {
      await loadNext(await study.skip(current.id));
    } catch (e) {
      setError(e);
    } finally {
      setWorking(false);
    }
  }, [loadNext]);

  /** Makes another question the next one, then shows it. */
  const pick = useCallback(
    async (learningItemId: string) => {
      const current = sessionRef.current;
      if (!current) return;
      setWorking(true);
      setError(null);
      try {
        await loadNext(await study.pick(current.id, learningItemId));
      } catch (e) {
        setError(e);
      } finally {
        setWorking(false);
      }
    },
    [loadNext],
  );

  const end = useCallback(async () => {
    const current = sessionRef.current;
    if (!current || current.ended_at) return;
    try {
      await study.end(current.id);
    } catch {
      // Ending is housekeeping; leaving the screen shouldn't fail on it.
    }
  }, []);

  return {
    phase,
    session,
    draft,
    setDraft,
    appendDictation,
    setDrawing,
    picked,
    setPicked,
    choiceOrder,
    canSubmit,
    error,
    clearError: () => setError(null),
    working,
    outcomes,
    results,
    start,
    loadNext,
    pick,
    beginRecall,
    submit,
    override,
    repeat,
    dispute,
    revealHint,
    lookAtConcept,
    retryEvaluation,
    skip,
    end,
  };
}

export type Session = ReturnType<typeof useStudySession>;
