import type { Schemas } from "../../api/client";

type Item = Schemas["LearningItemRead"];
type Chapter = Schemas["ChapterOutline"];
type Topic = Schemas["TopicOutline"];
type Concept = Topic["concepts"][number];

export type QuestionFilter = { text: string; priority: number | null; chapterId: string; topicId: string };

export type ConceptGroup = { concept: Concept; items: Item[] };
export type TopicGroup = { topic: Topic; ids: string[]; concepts: ConceptGroup[] };
export type ChapterGroup = { chapter: Chapter; ids: string[]; topics: TopicGroup[] };

/** The questions matching every filter; the text is looked for in titles, wordings and answers. */
export function filterQuestions(items: Item[], { text, priority, chapterId, topicId }: QuestionFilter): Item[] {
  const needle = text.trim().toLocaleLowerCase();
  const has = (value: string) => value.toLocaleLowerCase().includes(needle);
  return items.filter(
    (item) =>
      (priority === null || item.priority === priority) &&
      (!chapterId || item.chapter_id === chapterId) &&
      (!topicId || item.topic_id === topicId) &&
      (!needle || has(item.title) || has(item.expected_knowledge) || item.questions.some((q) => has(q.text))),
  );
}

/** The first `limit` questions in course order, under their chapter, topic and concept. Groups without any are left out. */
export function groupQuestions(chapters: Chapter[], questions: Item[], limit: number): { groups: ChapterGroup[]; shown: number } {
  const rank = new Map<string, number>();
  for (const chapter of chapters) for (const topic of chapter.topics) for (const concept of topic.concepts) rank.set(concept.id, rank.size);
  const page = [...questions].sort((a, b) => (rank.get(a.concept_id) ?? 0) - (rank.get(b.concept_id) ?? 0) || a.order - b.order).slice(0, limit);
  const byConcept = new Map<string, Item[]>();
  for (const item of page) {
    const list = byConcept.get(item.concept_id);
    if (list) list.push(item);
    else byConcept.set(item.concept_id, [item]);
  }
  const groups: ChapterGroup[] = [];
  for (const chapter of chapters) {
    const topics: TopicGroup[] = [];
    for (const topic of chapter.topics) {
      const concepts = topic.concepts.flatMap((concept) => {
        const items = byConcept.get(concept.id);
        return items ? [{ concept, items }] : [];
      });
      if (concepts.length > 0) topics.push({ topic, ids: concepts.flatMap((c) => c.items.map((i) => i.id)), concepts });
    }
    if (topics.length > 0) groups.push({ chapter, ids: topics.flatMap((t) => t.ids), topics });
  }
  return { groups, shown: page.length };
}
