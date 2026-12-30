import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { Schemas } from "../../api/client";
import { fixtures } from "../../test/fixtures";
import { mockApi, ok, sequence } from "../../test/mockApi";
import { renderApp } from "../../test/render";

const course = fixtures.session.course_id;
const concept = fixtures.concept;
const NEXT_CONCEPT = "22222222-2222-2222-2222-222222222222";
const OTHER_COURSE = "33333333-3333-3333-3333-333333333333";

function card(overrides: Partial<Schemas["CourseCard"]> = {}): Schemas["CourseCard"] {
  return {
    id: course,
    title: "Diritto bancario",
    description: "",
    language: "it",
    paused: false,
    marketplace_author: null,
    archived_at: null,
    created_at: "2026-09-01T10:00:00Z",
    last_studied_at: null,
    concepts_total: 3,
    concepts_studied: 1,
    items_trained: 3,
    items_introduced: 1,
    due_now: 0,
    new_ready: 0,
    learn: { kind: "none", concept: null, session_id: null },
    ...overrides,
  };
}

function dashboard(...courses: Schemas["CourseCard"][]): Schemas["Dashboard"] {
  return {
    as_of: "2026-09-24T18:30:00Z",
    timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    today: "2026-09-24",
    next_step: { kind: "all_caught_up" },
    courses,
    xp: { total: 0, today: 0 },
    streak: { current: 0, today_complete: false, last_7_days: [] },
    goal: { target: 20, done: 1, unit: "answers" },
    planner: { as_of: "2026-09-24T18:30:00Z", horizons: [{ key: "now", due_by: "2026-09-24T18:30:00Z", items: 0 }] },
    activity: { start: "2026-07-06", end: "2026-09-27", today: "2026-09-24", days: [] },
  };
}

const plan = {
  concept_id: concept.id, concept_active: true, unfinished: null, unfinished_items: 0, new_items: 0,
  batch_items: 0, rounds_per_item: 3, answers_in_batch: 0, remaining_after_batch: 0,
};
const batch = { ...fixtures.card_done, session: { ...fixtures.card_done.session, id: "batch-1", intent: "CONSOLIDATION", concept_ids: ["first-concept"], xp_earned: 0 } };
const review = { ...fixtures.card_done, session: { ...fixtures.card_done.session, intent: "SCHEDULED_REVIEW", xp_earned: 0 } };
const question = { ...fixtures.card_learn, card: { ...fixtures.card_learn.card!, introduction: null } };

function backend(home: Schemas["Dashboard"], options: { waiting?: number; next?: unknown[] } = {}) {
  return mockApi([
    ["GET", /\/dashboard$/, ok(home)],
    ["GET", /\/auth\/me$/, ok({ id: "u1", email: "ada@example.com", timezone: "Europe/Rome", daily_goal: 20 })],
    ["POST", /\/review-sessions$/, ok(review.session)],
    ["GET", /\/review-sessions\/[^/]+\/next$/, sequence(...(options.next ?? [review]))],
    ["GET", /\/concepts\/[^/]+\/consolidation$/, ok({ ...plan, new_items: options.waiting ?? 0 })],
    ["GET", /\/concepts\/[^/]+\/learning-items$/, ok([])],
    ["GET", /\/concepts\/[^/]+$/, ok(concept)],
    ["GET", /\/courses\/[^/]+\/outline$/, ok(fixtures.outline)],
    ["GET", /\/courses\/[^/]+\/progress$/, ok(fixtures.progress)],
    ["GET", /\/courses\/[^/]+$/, ok({ id: course, title: "Diritto bancario", language: "it" })],
  ]);
}

const onDashboard = () => screen.findByLabelText("Search courses");
const started = (requests: { method: string; path: string }[]) => requests.filter((r) => r.method === "POST" && r.path.endsWith("/review-sessions"));

describe("the keyboard at the end of a set", () => {
  it("Enter after new questions is Done and goes to the dashboard", async () => {
    backend(dashboard(card()), { next: [batch] });
    renderApp(`/study/${course}?session=batch-1`);
    await screen.findByText("Batch consolidated");
    await userEvent.setup().keyboard("{Enter}");
    expect(await onDashboard()).toBeInTheDocument();
  });

  it("Enter after a review is Done and goes to the dashboard, but not while still held down", async () => {
    backend(dashboard(card({ due_now: 4 })));
    renderApp(`/study/${course}?intent=SCHEDULED_REVIEW`);
    await screen.findByText("Session complete");
    fireEvent.keyDown(document.body, { key: "Enter", repeat: true });
    expect(screen.getByText("Session complete")).toBeInTheDocument();
    await userEvent.setup().keyboard("{Enter}");
    expect(await onDashboard()).toBeInTheDocument();
  });

  it.each([
    ["⌘", "{Meta>}{Enter}{/Meta}"],
    ["Ctrl", "{Control>}{Enter}{/Control}"],
  ])("%s+Enter after new questions opens the next concept to study", async (_, keys) => {
    const learn = { kind: "study" as const, concept: { id: NEXT_CONCEPT, title: "Deposito", study_state: "ACTIVE" as const }, session_id: null };
    const { requests } = backend(dashboard(card({ learn })), { next: [batch] });
    renderApp(`/study/${course}?session=batch-1`);
    await screen.findByText("Batch consolidated");
    await userEvent.setup().keyboard(keys);
    await waitFor(() => expect(requests.some((r) => r.path.endsWith(`/concepts/${NEXT_CONCEPT}`))).toBe(true));
    expect(screen.queryByText("Batch consolidated")).not.toBeInTheDocument();
  });

  it("⌘+Enter stays in the concept while some of its questions still wait", async () => {
    const learn = { kind: "study" as const, concept: { id: NEXT_CONCEPT, title: "Deposito", study_state: "ACTIVE" as const }, session_id: null };
    const { requests } = backend(dashboard(card({ learn })), { next: [batch], waiting: 2 });
    renderApp(`/study/${course}?session=batch-1`);
    await screen.findByText("Batch consolidated");
    await userEvent.setup().keyboard("{Meta>}{Enter}{/Meta}");
    await waitFor(() => expect(requests.some((r) => r.path.endsWith("/concepts/first-concept"))).toBe(true));
    expect(requests.some((r) => r.path.endsWith(`/concepts/${NEXT_CONCEPT}`))).toBe(false);
  });

  it("⌘+Enter after a review starts the next one of the same course", async () => {
    const { requests } = backend(dashboard(card({ due_now: 4 }), card({ id: OTHER_COURSE, due_now: 9 })), { next: [review, question] });
    renderApp(`/study/${course}?intent=SCHEDULED_REVIEW`);
    await screen.findByText("Session complete");
    await userEvent.setup().keyboard("{Meta>}{Enter}{/Meta}");
    expect(await screen.findByLabelText("Your answer")).toBeInTheDocument();
    expect(started(requests).map((r) => r.path.split("/").at(-2))).toEqual([course, course]);
  });

  it("⌘+Enter goes on with another course in use when this one has nothing due", async () => {
    const paused = card({ id: "44444444-4444-4444-4444-444444444444", due_now: 50, paused: true });
    const { requests } = backend(dashboard(card(), paused, card({ id: OTHER_COURSE, due_now: 9 })), { next: [review, question] });
    renderApp(`/study/${course}?intent=SCHEDULED_REVIEW`);
    await screen.findByText("Session complete");
    await userEvent.setup().keyboard("{Meta>}{Enter}{/Meta}");
    expect(await screen.findByLabelText("Your answer")).toBeInTheDocument();
    expect(started(requests).map((r) => r.path.split("/").at(-2))).toEqual([course, OTHER_COURSE]);
  });

  it("⌘+Enter goes to the dashboard when nothing is left", async () => {
    backend(dashboard(card()));
    renderApp(`/study/${course}?intent=SCHEDULED_REVIEW`);
    await screen.findByText("Session complete");
    await userEvent.setup().keyboard("{Meta>}{Enter}{/Meta}");
    expect(await onDashboard()).toBeInTheDocument();
  });

  it("⌘+Enter on a result goes to the next question, like Enter", async () => {
    const pending = { ...question, card: { ...question.card, pending_answer_id: "a1" } };
    const next = { ...question, card: { ...question.card, question: { ...question.card.question, id: "q2", text: "Cos'è il deposito?" } } };
    mockApi([
      ["POST", /\/review-sessions$/, ok(review.session)],
      ["GET", /\/review-sessions\/[^/]+\/next$/, sequence(pending, next)],
      ["GET", /\/answers\/[^/]+$/, ok(fixtures.answer_result)],
      ["GET", /\/courses\/[^/]+$/, ok({ id: course, title: "Diritto bancario", language: "it" })],
    ]);
    renderApp(`/study/${course}?intent=SCHEDULED_REVIEW`);
    await screen.findByRole("button", { name: /Continue/ });
    fireEvent.keyDown(document.body, { key: "Enter", metaKey: true });
    expect(await screen.findByText("Cos'è il deposito?")).toBeInTheDocument();
  });
});
