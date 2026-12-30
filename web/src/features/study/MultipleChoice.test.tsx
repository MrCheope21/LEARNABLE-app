import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fixtures } from "../../test/fixtures";
import { mockApi, ok, sequence } from "../../test/mockApi";
import { renderApp } from "../../test/render";
import { drawOrder } from "./ChoicePicker";

const course = fixtures.session.course_id;
const choiceCard = {
  ...fixtures.card_learn,
  card: {
    ...fixtures.card_learn.card,
    introduction: null,
    answer_format: "CHOICE",
    choices: ["Il mutuante", "Il mutuatario", "La banca d'Italia"],
    multiple: false,
  },
};

describe("multiple choice", () => {
  afterEach(() => vi.restoreAllMocks());

  it("draws every option into every place", () => {
    const seen = [0, 1, 2, 3].map(() => new Set<number>());
    for (let n = 0; n < 500; n += 1) {
      const order = drawOrder(4);
      expect([...order].sort()).toEqual([0, 1, 2, 3]);
      order.forEach((index, place) => seen[place]?.add(index));
    }
    expect(seen.map((s) => s.size)).toEqual([4, 4, 4, 4]);
  });

  it("draws a new order each time the question is shown, and keeps it in the result", async () => {
    const user = userEvent.setup();
    const reference = {
      ...fixtures.answer_result.reference,
      choices: choiceCard.card.choices.map((text, i) => ({ text, correct: i === 1 })),
      picked: [1],
    };
    mockApi([
      ["POST", /\/review-sessions$/, ok(fixtures.session)],
      ["GET", /\/review-sessions\/[^/]+\/next$/, ok(choiceCard)],
      ["POST", /\/review-sessions\/[^/]+\/answers$/, ok({ ...fixtures.answer_result, reference })],
      ["POST", /\/review-sessions\/[^/]+\/end$/, ok(fixtures.session)],
      ["GET", /\/courses\/[^/]+$/, ok({ id: course, title: "Diritto", language: "it" })],
    ]);
    const random = vi.spyOn(Math, "random").mockReturnValue(0);
    renderApp(`/study/${course}?intent=LEARN`);

    const radios = await screen.findAllByRole("radio");
    const texts = (nodes: HTMLElement[]) => nodes.map((n) => n.querySelector(".choice-text")?.textContent);
    const labels = () => screen.getAllByRole("radio").map((r) => r.closest("label") as HTMLElement);
    expect(radios).toHaveLength(3);
    const first = texts(labels());
    expect(first).toEqual(["Il mutuatario", "La banca d'Italia", "Il mutuante"]);

    random.mockReturnValue(0.99); // no swaps: the next draw is the stored order
    await user.click(screen.getByRole("radio", { name: /Il mutuatario/ }));
    await user.click(screen.getByRole("button", { name: "Check" }));
    const rows = await screen.findByRole("list", { name: "The options and your answer" });
    expect(texts([...rows.children] as HTMLElement[])).toEqual(first);

    await user.click(screen.getByRole("button", { name: /Continue/ }));
    await screen.findAllByRole("radio");
    expect(texts(labels())).toEqual(choiceCard.card.choices);
  });

  it("answers by picking an option and sends its position", async () => {
    const user = userEvent.setup();
    const { requests } = mockApi([
      ["POST", /\/review-sessions$/, ok(fixtures.session)],
      ["GET", /\/review-sessions\/[^/]+\/next$/, sequence(choiceCard, fixtures.card_done)],
      ["POST", /\/review-sessions\/[^/]+\/answers$/, ok(fixtures.answer_result)],
      ["POST", /\/review-sessions\/[^/]+\/end$/, ok(fixtures.session)],
      ["GET", /\/courses\/[^/]+$/, ok({ id: course, title: "Diritto", language: "it" })],
    ]);
    renderApp(`/study/${course}?intent=LEARN`);

    expect(await screen.findByText("Pick the right answer.")).toBeInTheDocument();
    const check = screen.getByRole("button", { name: "Check" });
    expect(check).toBeDisabled();
    // No text box for a multiple-choice question.
    expect(screen.queryByRole("textbox")).toBeNull();
    await user.click(screen.getByRole("radio", { name: /Il mutuatario/ }));
    await user.click(check);
    await waitFor(() => expect(requests.some((r) => r.path.endsWith("/answers"))).toBe(true));
    const sent = requests.find((r) => r.path.endsWith("/answers"));
    expect(sent?.body).toMatchObject({ choices: [1] });
  });

  it.each([
    ["⌘", "{Meta>}{Enter}{/Meta}"],
    ["Ctrl", "{Control>}{Enter}{/Control}"],
  ])("sends the picked option with %s+Enter, and nothing while none is picked", async (_, keys) => {
    const user = userEvent.setup();
    const { requests } = mockApi([
      ["POST", /\/review-sessions$/, ok(fixtures.session)],
      ["GET", /\/review-sessions\/[^/]+\/next$/, sequence(choiceCard, fixtures.card_done)],
      ["POST", /\/review-sessions\/[^/]+\/answers$/, ok(fixtures.answer_result)],
      ["POST", /\/review-sessions\/[^/]+\/end$/, ok(fixtures.session)],
      ["GET", /\/courses\/[^/]+$/, ok({ id: course, title: "Diritto", language: "it" })],
    ]);
    renderApp(`/study/${course}?intent=LEARN`);
    const answers = () => requests.filter((r) => r.path.endsWith("/answers"));

    const option = await screen.findByRole("radio", { name: /Il mutuatario/ });
    await user.keyboard(keys);
    expect(answers()).toHaveLength(0);
    await user.click(option);
    await user.keyboard(keys);
    await waitFor(() => expect(answers()).toHaveLength(1));
    expect(answers()[0]?.body).toMatchObject({ choices: [1] });
  });

  it("picks the option whose letter is pressed, in the order on screen", async () => {
    const user = userEvent.setup();
    const { requests } = mockApi([
      ["POST", /\/review-sessions$/, ok(fixtures.session)],
      ["GET", /\/review-sessions\/[^/]+\/next$/, sequence(choiceCard, fixtures.card_done)],
      ["POST", /\/review-sessions\/[^/]+\/answers$/, ok(fixtures.answer_result)],
      ["POST", /\/review-sessions\/[^/]+\/end$/, ok(fixtures.session)],
      ["GET", /\/courses\/[^/]+$/, ok({ id: course, title: "Diritto", language: "it" })],
    ]);
    vi.spyOn(Math, "random").mockReturnValue(0); // shown: Il mutuatario, La banca d'Italia, Il mutuante
    renderApp(`/study/${course}?intent=LEARN`);
    const option = (name: RegExp) => screen.getByRole("radio", { name });

    await screen.findAllByRole("radio");
    await user.keyboard("d"); // no fourth option
    // The browser's own shortcuts (copy, select all, switch tab) stay the browser's.
    await user.keyboard("{Meta>}c{/Meta}{Control>}a{/Control}{Meta>}1{/Meta}");
    screen.getAllByRole("radio").forEach((r) => expect(r).not.toBeChecked());
    await user.keyboard("c");
    expect(option(/Il mutuante/)).toBeChecked();
    await user.keyboard("{Shift>}B{/Shift}");
    expect(option(/La banca d'Italia/)).toBeChecked();
    await user.keyboard("1");
    expect(option(/Il mutuatario/)).toBeChecked();
    await user.keyboard("b{Meta>}{Enter}{/Meta}");
    await waitFor(() => expect(requests.some((r) => r.path.endsWith("/answers"))).toBe(true));
    expect(requests.find((r) => r.path.endsWith("/answers"))?.body).toMatchObject({ choices: [2] });
  });

  it("adds and removes options by letter when several are right; a held key counts once", async () => {
    const user = userEvent.setup();
    mockApi([
      ["POST", /\/review-sessions$/, ok(fixtures.session)],
      ["GET", /\/review-sessions\/[^/]+\/next$/, ok({ ...choiceCard, card: { ...choiceCard.card, multiple: true } })],
      ["GET", /\/courses\/[^/]+$/, ok({ id: course, title: "Diritto", language: "it" })],
    ]);
    renderApp(`/study/${course}?intent=LEARN`);
    const checked = () => screen.getAllByRole("checkbox").map((b) => (b as HTMLInputElement).checked);

    await screen.findAllByRole("checkbox");
    await user.keyboard("a");
    await user.keyboard("{c>3/}");
    expect(checked()).toEqual([true, false, true]);
    await user.keyboard("a");
    expect(checked()).toEqual([false, false, true]);
  });
});
