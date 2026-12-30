import { describe, expect, it } from "vitest";
import { priceInCents } from "./price";

describe("the price as typed", () => {
  it.each([
    ["", 0],
    ["0", 0],
    ["9", 900],
    ["9,90", 990],
    ["9.90", 990],
    ["9,9", 990],
    ["1.234,50", 123450],
    ["1,234.50", 123450],
    ["1.234", 123400],
    ["1234,50", 123450],
    [" 19,99 ", 1999],
  ])("%s is %i cents", (typed, cents) => {
    expect(priceInCents(typed)).toBe(cents);
  });

  // Never "free" by mistake.
  it.each(["9,,90", "1.23.4", ",", "12,34,56", "1,234,50", "0,1234"])("%s isn't a price", (typed) => {
    expect(priceInCents(typed)).toBeNull();
  });
});
