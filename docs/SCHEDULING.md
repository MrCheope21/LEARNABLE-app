# Scheduling

Status: **Implemented and tested** (Phase 11 core, 2026-09-24):
`backend/app/services/scheduling/` (policy, ladder, persistence), the ReviewOutcomeResolver in
`backend/app/services/evaluation/resolver.py`, and the session logic that drives them in
`backend/app/services/review/`. Tests: `test_scheduling_policy.py` (pure),
`test_outcome_resolver.py` (pure), `test_review.py` (through the API).

## 1. The non-negotiable rule: AI does not schedule

```
User Answer → AI Evaluation (evidence) → ReviewOutcomeResolver → Review Outcome
            → [user override] → SchedulingPolicy → next state / level / due date
```

The AI returns semantic evidence only (classification, scores, points, misconceptions,
context sufficiency, feedback). It has **no outcome field**: a deterministic, versioned
`ReviewOutcomeResolver` turns evidence into AGAIN / HARD / GOOD, and the `SchedulingPolicy` alone
computes every state, level, interval and date (spec §42, §104). This keeps the memory engine
deterministic, testable without any AI, auditable, and independent of which model is configured.

## 2. SchedulingPolicy abstraction

`app/services/scheduling/policy.py`. Pure: no database, no AI, no clock (callers pass `now` and a
`MemorySnapshot`, and persist the result through `store.py`).

```
process_learning(snapshot, outcome, now) -> Transition   # first retrieval of a NEW item (LEARN)
process_review(snapshot, outcome, now)   -> Transition   # an encoded item
pause(snapshot, now)  -> snapshot
resume(snapshot, now) -> snapshot
mastery_estimate(snapshot) -> float                       # progress displays only
```

The spec's `initialize` is `process_learning` with a success outcome, and `calculateNextReview`
happens inside each transition. A `Transition` carries `before`, `after`, `outcome`,
`reviewed_at` and `lateness`. Every Learning Item stores the policy name and version it started
with (`get_policy(name, version)`), so a later default never re-interprets existing items.

## 3. ChessableStyleSchedulingPolicy (MVP default, `chessable` v3)

The ladder lives only in `app/services/scheduling/config.py`. Changing a value means a new
policy version, because every history row records the version that produced it.

| Level | Interval |
|---|---|
| 1 | 4 hours |
| 2 | 1 day |
| 3 | 3 days |
| 4 | 1 week |
| 5 | 2 weeks |
| 6 | 1 month (30 days) |
| 7 | 3 months (91 days) |
| 8 | 6 months (182 days) |

**Policy v3 (owner decision, 2026-10-17): a failed review goes to level zero.** AGAIN on an
encoded item sends it to level 0 (state RELEARNING, due immediately, timer reset), not to level
1. In a session the item stays required until it is answered well once; that good answer starts
it again at level 1. v2 (earlier) held the level on HARD and dropped gently on a first lapse;
v1 predates both. Stored rows keep the version that produced them; the migration moved existing
states to v3.

**Policy v4 (owner decision, 2026-12-19): some successes step back one level.** HARD, and a right
answer given after opening the concept, drop the item one level (from level 1 to level 0, due
now). It isn't a lapse. The migration moved existing states to v4; levels change only with the
next answer.

Transitions (owner decisions, 2026-09-24; AGAIN on a review is level 0 since v3, HARD since v4):

| | Encoding (NEW item, LEARN) | Review (encoded item) |
|---|---|---|
| **AGAIN** | stays NEW, asked again in the session (≤3 times) | **back to level 0** (v3); a lapse (+1 `lapse_count`, state RELEARNING) if the item was REVIEW/MASTERED; failing at level 1 or while relearning is not a new lapse |
| **HARD** | level 1 | **−1 level** (v4), and the item is **marked hard** (+1 `hard_count`) |
| **GOOD** | level 1 | +1 level |
| **EASY** | level 2 | +2 levels |

- **Help never moves the item up (owner decisions, 2026-11-29 and 2026-12-19).** With the hint, a
  GOOD/EASY review keeps its level and that level's interval (level 0 stays due now). After
  opening the concept (`POST /review-sessions/{id}/concept-help`, `concept_opened` on the reveal
  and the answer) it drops one level. The step back happens when the answer is graded: opening
  the concept and then skipping changes nothing. HARD drops one level with or without help, never
  two. AGAIN is still a fail. In CONSOLIDATION a helped answer is not one of the three good answers, so the item comes
  back. XP is still earned, halved (docs/XP_AND_ACTIVITY.md). Not in LEARN, where the answer is
  on screen anyway.
- State after a success: LEARNING at level 1, REVIEW above it, MASTERED at the top level
  (reviews continue every 6 months).
- The next due date counts from the moment of the review, early or late (spec §47): lateness is
  recorded on the history row, and progress is never erased because a review was late.
- `marked_hard` stays set while the most recent answer was HARD; GOOD or EASY clear it, AGAIN
  doesn't (the item was reset and is still a problem). `hard_count` is kept forever. *(Decided
  by the coding agent; the owner can change it.)*
- Pause/resume (item level, spec §56): resume adds the paused time to the due date, so a paused
  item comes back with the interval it had left instead of overdue. Pausing a Concept or section
  only excludes items from pools; their schedule keeps running.
- `mastery_estimate`: level / 8, discounted per lapse (×1/(1 + 0.25·lapses)). An estimate for
  progress screens; never used to schedule.

## 3a. Marked-hard questions and the "hard only" review

The owner wants to review only the questions marked hard. This is a **PRACTICE** session with
selection mode `MARKED_HARD`. Like all practice, it **does not change the schedule by default**
(task §5.1), and the user can opt in with `update_schedule: true`.

*This replaces an earlier note in this file saying hard-only answers go through the
SchedulingPolicy. Practice that silently moved the schedule would let extra drilling of hard
items make them look better remembered than they are.*

## 3b. ReviewOutcomeResolver (`outcome_resolver_v1`)

`app/services/evaluation/resolver.py`, pure. The thresholds are in one `ResolverThresholds`
dataclass.

| Evidence | Outcome |
|---|---|
| `context_sufficient: false` | none → the user grades it. Never the case for a question without source passages: its reference answer is the authority |
| `UNCERTAIN`, or `confidence` < 0.5 | none |
| `WRONG` / `MISCONCEPTION` | AGAIN (none if `correctness` > 0.6: self-contradicting) |
| `PARTIALLY_CORRECT` with `correctness` ≥ 0.6 and `completeness` ≥ 0.5 | HARD |
| other `PARTIALLY_CORRECT` | AGAIN |
| `CORRECT` with `completeness` < 0.7 or `conceptual_understanding` < 0.6 | HARD |
| `CORRECT` otherwise | GOOD (none if `correctness` < 0.6: self-contradicting) |

- **EASY never comes from an evaluation.** An answer shows correctness, not how easy recall
  was; the user can grade EASY themselves.
- "None" never guesses: the answer waits for the user's grade (or a retried evaluation).
- **Overrides** (the user's grade) never erase the AI evaluation or the resolved outcome. If the
  answer already moved the schedule, the transition is replayed from the stored previous state
  as a new history row that supersedes the old one, and only while it is the item's latest
  review. Later history is never rewritten.

### 3c. Repeating a mostly green answer (owner decision, 2026-10-10)

The answer screen scores four things: correct, complete, understanding, precise. A score of 0.8
or more is green ("Strong"). When an answer is **green on at least 3 of the 4**, the evaluator is
sure of its judgement (`confidence >= 0.5`, enough context) and calls it CORRECT or
PARTIALLY_CORRECT, and the resolver would grade it **HARD** (passed, but with difficulty), the
answer is **not graded yet**: `needs_repeat` is true. The student reviews the reference answer and
repeats it (`POST /answers/{id}/repeat`). The attempt then counts as a correct first answer:
final outcome **GOOD**, normal XP, and the item **keeps its level** (since 2026-12-19; also when
the student grades it GOOD or EASY themselves). The AI's
evaluation and `resolved_outcome` stay as written, for the record.

- **A poor answer still fails.** If the resolver would grade it AGAIN (for instance three green
  scores but so incomplete it doesn't pass), no repeat is offered: it is graded AGAIN and the
  schedule restarts as for any failed review. The repeat is a chance to correct a near miss, not
  a way around failing.
- **The repeat is evaluated** like any answer (since 2026-10-17). Repeated well (resolver GOOD):
  the first answer is final GOOD, full XP, and the item keeps its level. Anything less (HARD,
  AGAIN): the first answer is final AGAIN, the item goes to level 0 and must be answered well
  again in the session. If the repeat can't be judged the student grades the first answer. The
  repeat is stored as its own Answer (`repeat_of_id`), not as a pending card.
- The student may instead grade the answer themselves (override), as for any ungraded answer.
- Not offered in PRACTICE sessions, for drawn answers, or when the evaluation is inconclusive
  (those keep going to the student's own grade).
- Thresholds live in `services/evaluation/resolver.py` (`GREEN_SCORE`, `GREEN_NEEDED`).

## 4. Session intents (what may move the schedule)

| Intent | Items | Schedule |
|---|---|---|
| LEARN | NEW (not encoded) | encoding success initializes it |
| SCHEDULED_REVIEW | encoded and due: all of them (most overdue first), or the ones chosen from the due list (`selection_mode: SELECTED`, course order) | every final outcome goes through the policy |
| PRACTICE | encoded, chosen by mode | unchanged unless `update_schedule` |
| CONSOLIDATION | NEW items of one Concept, until answered well three times | only its third good answer (§4a) |
| EXAM | — | not available yet; must never move the schedule by accident |

### Choosing what to review (2026-11-08)

- `GET /courses/{id}/review-queue`: every question due now, in the order they were added to the
  course (chapter, topic, concept, question), with its chapter/topic/concept titles, level, hard
  mark and days overdue. The web page `/review/:courseId` groups it, with search, filters
  (all / marked hard / overdue) and checkboxes per question, topic or chapter.
- A scheduled review of chosen questions (`SCHEDULED_REVIEW` + `SELECTED` + `learning_item_ids`)
  asks only those that are due, in course order, and moves the schedule like any review.
- During a review (not consolidation): `GET /review-sessions/{id}/queue` lists what is left and
  `POST /review-sessions/{id}/pick` makes one of those the next question. The question that was
  next moves back one slot; nothing is dropped, answered or skipped. A pick between answers
  chooses the question after the one just answered.

## 4a. Consolidation: three good answers, one encoding

"I have studied this concept" starts a `CONSOLIDATION` session (`POST /concepts/{id}/consolidation`,
`app/services/review/consolidation.py`): a batch of up to 5 NEW items. Each item is asked until it
has been answered **well three times** (GOOD or EASY; HARD and AGAIN don't count), not
necessarily in a row. Every answer that isn't good adds one more slot for that item
(`services/review/progress.py`, at most `MAX_LEARN_ATTEMPTS`), so the batch size is a minimum.

- Answers before the third good one are stored (Answer + Evaluation, `consolidation_round`) but
  **don't** go through the policy: they happen minutes apart and prove nothing about long-term
  retention.
- The **third good** answer goes through `process_learning` with its outcome, like a first
  retrieval in LEARN: GOOD/HARD → level 1 (4 hours), EASY → level 2. One Review history row,
  intent `CONSOLIDATION`; overrides replay it like any other.
- An item that never reaches three good answers stays NEW and comes back in a later batch.
- The card shows "Good answer n of 3". The session is stored and resumable; asking again
  resumes the unfinished batch. XP is separate and never read here (docs/XP_AND_ACTIVITY.md).

## 5. Future scheduling policies

The protocol supports additional implementations without changing callers (spec §45):
`FSRSPolicy`, `AdaptiveSchedulingPolicy`, `CustomSchedulingPolicy`. A new policy gets a name and
version in the registry (`_POLICIES`), and its own interpretation of `mastery_estimate`. Per-Course
selection (`CourseSettings.scheduling_policy`) is not wired yet.

## 6. Independent item-level scheduling

Two Learning Items under the same Concept can be at completely different levels (spec §26).
The policy only ever sees one item's snapshot, so an AGAIN on one item can't touch a sibling
(tested).

## 7. Question Formulations share one state

All formulations of a Learning Item share its single ReviewState (spec §27). Sessions rotate
wording: the least asked formulation first, then the least recently asked.

## 8. Auditability

Every transition writes an append-only `reviews` row: previous/next state, level and due date,
outcome, intent, `reviewed_at`, lateness, policy name + version, the full previous snapshot, and
`supersedes_review_id` / `superseded` for overrides (spec §86). The answer keeps the resolved
outcome, the resolver version, the override and the final outcome; evaluations are kept as
written.

## 9. Testing (spec §77)

Pure tests cover: correct / incorrect / hard / easy answers, encoding, lapses, relearning,
mastered, overdue reviews, early reviews, pause/resume, independent items, and the resolver's
fixtures A–I (spec §78). API tests cover: practice not modifying state, scheduled review
modifying it, overrides with replay, formulation sharing, and pool eligibility.
