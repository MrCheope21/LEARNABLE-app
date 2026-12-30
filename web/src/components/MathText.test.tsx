import { render, screen } from "@testing-library/react";
import { MathText } from "./MathText";

const show = (text: string) => render(<p data-testid="text"><MathText text={text} /></p>);

test("typesets formulas on their own line and within a sentence", async () => {
  const { container } = show("Growth rate: $$r = \\left(\\frac{FV}{PV}\\right)^{1/t} - 1$$ Here \\(t = 4\\) years.");
  expect(await screen.findAllByText("t", { exact: false })).not.toHaveLength(0);
  await vi.waitFor(() => expect(container.querySelectorAll(".katex")).toHaveLength(2));
  expect(container.querySelectorAll(".formula-block")).toHaveLength(1);
  expect(container.querySelectorAll("mfrac")).toHaveLength(1); // read aloud as a fraction
  expect(container.textContent).toContain("Growth rate:");
  expect(container.textContent).toContain("years.");
  expect(container.textContent).not.toContain("$$");
});

test("leaves ordinary text and money alone", () => {
  const text = "It costs $5, then $7.\nNew line: 1.05^2 (up 10%).";
  const { container } = show(text);
  expect(screen.getByTestId("text").textContent).toBe(text);
  expect(container.querySelector(".formula")).toBeNull();
});

test("a formula can't add HTML, and a wrong one doesn't break the page", async () => {
  const { container } = show("$$\\href{javascript:alert(1)}{x} <img src=x onerror=alert(1)>$$ and $$\\frac{1$$ end");
  await vi.waitFor(() => expect(container.querySelectorAll(".formula")).toHaveLength(2));
  expect(container.querySelector("a, img")).toBeNull();
  expect(container.textContent).toContain("end");
});
