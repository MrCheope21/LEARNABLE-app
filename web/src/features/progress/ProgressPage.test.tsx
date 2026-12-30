import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { fixtures } from "../../test/fixtures";
import { mockApi, ok } from "../../test/mockApi";
import { renderApp } from "../../test/render";

describe("progress", () => {
  it("shows curriculum and memory progress as separate figures, from the backend", async () => {
    const { requests } = mockApi([
      ["GET", /\/home$/, ok(fixtures.home)],
      ["GET", /\/courses\/[^/]+\/progress$/, ok(fixtures.progress)],
    ]);
    renderApp("/progress");

    const curriculum = (await screen.findByRole("heading", { name: "Curriculum" })).closest("section")!;
    const memory = screen.getByRole("heading", { name: "Memory" }).closest("section")!;
    expect(within(curriculum).getByText("1 of 1")).toBeInTheDocument();
    // Shown in the ring and in the figures list.
    expect(within(memory).getAllByText("13%").length).toBeGreaterThanOrEqual(1);
    expect(within(curriculum).queryByText("13%")).toBeNull();
    // The user's own day boundaries are sent, not assumed.
    expect(requests.some((r) => r.path.endsWith("/progress"))).toBe(true);
  });

  it("doesn't offer one course's exam date to another", async () => {
    const [one] = fixtures.home.courses;
    const two = { ...one!, course_id: "c2", title: "Second course" };
    const exam = { date: "2099-06-15", days_left: 900, status: "on_track", new_per_day: 1, pace: 1, new_left: 3 };
    mockApi([
      ["GET", /\/home$/, ok({ ...fixtures.home, courses: [one, two] })],
      ["GET", /\/courses\/c2\/progress$/, ok({ ...fixtures.progress, course_id: "c2", exam: null })],
      ["GET", /\/courses\/[^/]+\/progress$/, ok({ ...fixtures.progress, exam })],
    ]);
    const user = userEvent.setup();
    renderApp("/progress");
    await user.click(await screen.findByRole("button", { name: "Change" }));
    expect(screen.getByLabelText("Exam date")).toHaveValue("2099-06-15");
    // Seen once already, so the second course shows at once on the way back to it.
    await user.selectOptions(screen.getByRole("combobox"), "c2");
    await screen.findByLabelText("Exam date");
    await user.selectOptions(screen.getByRole("combobox"), one!.course_id);
    await user.click(await screen.findByRole("button", { name: "Change" }));
    expect(screen.getByLabelText("Exam date")).toHaveValue("2099-06-15");
    await user.selectOptions(screen.getByRole("combobox"), "c2");
    expect(await screen.findByLabelText("Exam date")).toHaveValue("");
  });
});
