/** A price as people type it ("9,90", "9.90", "1.234,50"), in cents; empty is free, null isn't a
 * price. Prices have two decimals at most, so three digits after a mark are thousands. */
export function priceInCents(typed: string): number | null {
  const text = typed.trim();
  if (!text) return 0;
  const parts = /^(\d+|\d{1,3}(?:\.\d{3})+(?!\.)|\d{1,3}(?:,\d{3})+(?!,))(?:[.,](\d{1,2}))?$/.exec(text);
  if (!parts) return null;
  return Number(parts[1]!.replace(/[.,]/g, "")) * 100 + Number((parts[2] ?? "").padEnd(2, "0"));
}
