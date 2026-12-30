import { describe, expect, it } from "vitest";
import type { Schemas } from "../../api/client";
import { filterQuestions, groupQuestions } from "./questionView";

type Item = Schemas["LearningItemRead"];

const item = (id: string, concept_id: string, order = 0, extra: Partial<Item> = {}) =>
  ({ id, concept_id, order, topic_id: "t1", chapter_id: "c1", title: id, expected_knowledge: "", priority: 1, questions: [{ id: `${id}-q`, text: `Text of ${id}` }], ...extra }) as unknown as Item;
const chapters = [
  { id: "c1", topics: [{ id: "t1", concepts: [{ id: "k1" }, { id: "k2" }] }, { id: "t2", concepts: [{ id: "k3" }] }] },
  { id: "c2", topics: [{ id: "t3", concepts: [{ id: "k4" }] }] },
] as unknown as Schemas["ChapterOutline"][];
const everything = { text: "", priority: null, chapterId: "", topicId: "" };

describe("the question list", () => {
  it("puts the first questions in course order under their groups and leaves empty groups out", () => {
    const items = [item("d", "k4"), item("c", "k2"), item("b", "k1", 1), item("a", "k1", 0)];
    const { groups, shown } = groupQuestions(chapters, items, 3);
    expect(shown).toBe(3);
    expect(groups.map((g) => [g.chapter.id, g.ids])).toEqual([["c1", ["a", "b", "c"]]]);
    expect(groups[0]!.topics.map((t) => t.topic.id)).toEqual(["t1"]);
    expect(groups[0]!.topics[0]!.concepts.map((c) => c.items.map((i) => i.id))).toEqual([["a", "b"], ["c"]]);
    expect(items.map((i) => i.id)).toEqual(["d", "c", "b", "a"]);
  });

  it("searches titles, wordings and answers, together with the other filters", () => {
    const items = [item("a", "k1"), item("b", "k1", 1, { priority: 2, expected_knowledge: "Il Mutuo" }), item("mutuo", "k4", 0, { chapter_id: "c2" })];
    const ids = (change: object) => filterQuestions(items, { ...everything, ...change }).map((i) => i.id);
    expect(ids({})).toHaveLength(3);
    expect(ids({ text: " MUTUO " })).toEqual(["b", "mutuo"]);
    expect(ids({ text: "text of a" })).toEqual(["a"]);
    expect(ids({ text: "mutuo", priority: 2 })).toEqual(["b"]);
    expect(ids({ chapterId: "c2" })).toEqual(["mutuo"]);
  });
});
