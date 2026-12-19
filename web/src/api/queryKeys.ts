/** The names cached server data is kept under, in one place: a page can refresh another's data
 * without importing that page. */
export const meKey = ["me"] as const;
export const dashboardKey = ["dashboard"] as const;
export const inboxKey = ["inbox"] as const;
export const homeKey = ["home"] as const;
export const outlineKey = (courseId: string) => ["outline", courseId] as const;
export const courseProgressKey = (courseId: string) => ["progress", courseId] as const;
export const weakSpotsKey = (courseId: string) => ["weak-spots", courseId] as const;
export const courseItemsKey = (courseId: string) => ["course-items", courseId] as const;
export const consolidationKey = (conceptId: string) => ["consolidation", conceptId] as const;
export const questionImageKey = (itemId: string) => ["question-image", itemId] as const;
