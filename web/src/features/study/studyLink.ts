import type { Schemas } from "../../api/client";

export function studyLink(
  courseId: string,
  intent: Schemas["SessionIntent"],
  options: { mode?: Schemas["SelectionMode"]; conceptIds?: string[]; itemIds?: string[] } = {},
): string {
  const params = new URLSearchParams({ intent });
  if (options.mode) params.set("mode", options.mode);
  if (options.conceptIds?.length) params.set("concepts", options.conceptIds.join(","));
  if (options.itemIds?.length) params.set("items", options.itemIds.join(","));
  return `/study/${courseId}?${params.toString()}`;
}
