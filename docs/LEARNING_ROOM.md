# The Learning Room — Magister and Paedagogus

The Learning Room is a **locked room**: its chats belong to two dedicated agents,
the same way Setup mode belongs to the Architectus. The composer shows the room's
agent with a lock instead of the mode list, and the server resolves the agent
from the *session*, so a lesson can't be switched into a general agent by accident.

| Agent | Where | Job |
|---|---|---|
| **Magister** (teacher) | a module's chat | teaches one module: visuals, questions, feedback, mastery |
| **Paedagogus** (path guide) | the topic's path chat | designs and reshapes the path, pace and teaching preferences |
| **Interpres** (doubt desk) | a module's side Doubts tab | answers doubts about the module from the live lesson, without interrupting it |

## How a lesson runs: model + behaviour tree

Every turn first ticks a behaviour tree (`core/learning_tree.py`) over the lesson
state, then hands the model a short `[lesson planner: …]` note and only the
tools that step needs. The model writes every reply and draws every visual; the
tree does the parts that must not drift:

- **Grading.** A question card's answer arrives as `[answer q=ID] {json}`. Objective
  types (choose one / many, true-false, number, fill-in, ordering) are graded by
  the app (`core/learning_model.grade`) before the model sees the turn. The model
  is told the verdict; it never marks its own question. Short, descriptive and
  code answers go to the model with the question's rubric (`grade_answer`).
- **Lesson state.** warm-up → teach → check → feedback / re-teach → confidence
  gate → done, stored per module in `learning_lessons` (objectives with mastery,
  the open question, counters).
- **Guardrails.** One open question at a time. A stuck learner gets a hint, never
  the answer. Teaching for two turns without a check prompts a check. Each
  objective gets a visual. Off-topic requests are redirected. A module completes
  only through the mastery gate plus the learner's own "yes, I'm confident".

Lessons stream live, exactly like any other chat: same activity timeline, same
message bubbles. Each diagram or image lands in place the moment its render
tool finishes.

### The learner model

- **Mastery per objective**: Bayesian Knowledge Tracing (prior 0.25, learn 0.15,
  slip 0.10, guess set per question type), mastered at 0.95.
- **Spaced review**: a Leitner box per concept (1, 2, 4, 8, 16, 32 days). Due cards
  become warm-up questions.
- **Calibration**: every answer carries the learner's confidence (guessing,
  fairly sure, certain). Confident and wrong is logged as a misconception.
- **Analytics**: accuracy overall, per question type and per module, median
  answer time, hints used. The dashboard's *Learner insights* panel shows all of
  it, plus reviews due, open misconceptions, the study shelf (flashcard decks and
  cheat sheets) and suggested next steps.

### Question types

`single` (choose one), `multi` (choose all that apply), `true_false`, `numeric`
(with tolerance), `fill_blank` (accepted answers), `ordering`, `short`,
`descriptive` and `code` (teacher-graded against a rubric). **Any type can be a
visual question**: pass `visual: {url}` (an image from `render_diagram` /
`fetch_image`) or `visual: {mermaid}`. The card renders the figure above the
answer field.

### Why this design (research)

Google's LearnLM work frames good AI tutoring around five principles: active
learning, managing cognitive load, curiosity, adapting to the learner, and
metacognition. The 2025 classroom trials point the same way. Guardrailed,
Socratic tutors matched or beat the comparison groups, while unguarded,
answer-giving tutors hurt unassisted exam scores. The tree enforces the
guardrails, the learner model handles adaptation and spacing, and the
confidence ratings support metacognition.

- [Google's pedagogical framework (LearnLM)](https://services.google.com/fh/files/misc/googlespedagogicalframework.pdf)
- [LearnLM: improving Gemini for learning](https://arxiv.org/html/2412.16429v3)
- [AI tutoring in UK classrooms: an exploratory RCT](https://arxiv.org/abs/2512.23633v1)
- [What the research shows about generative AI in tutoring (Brookings)](https://brookings.edu/articles/what-the-research-shows-about-generative-ai-in-tutoring)

## The doubt desk (Interpres)

In a module chat, **Ask a doubt** (on the lesson strip) opens the side panel on
its **Doubts** tab: a separate chat for that module, answered by **Interpres**.
Ask "why multiply?" or "explain that diagram again" without interrupting the
lesson. The main chat keeps its place, its open question and its state.

- **It knows the lesson.** Every doubt turn rebuilds Interpres's context from the
  live lesson:
  - the module's scope and the learner model;
  - topic memory, including the running example;
  - the lesson state: objectives with mastery, the idea being taught now, the open question;
  - the lesson transcript itself: Magister's explanations with their Mermaid
    diagrams, the questions asked, and the learner's answers.

  So its answers use the same example, terms and pictures as the lesson.
- **It doesn't run the lesson.** No quizzes, no lesson-state changes, and it never
  answers the open lesson question (a hint at most). Doubts about later modules
  get a one-line preview, and off-topic requests are redirected.
- **Doubts flow back.** Each doubt is saved per module, and Magister's prompt lists
  the recent ones ("if one shows a gap in what you're teaching, address it").
- One doubt chat per module, kept with the topic and deleted with it. It isn't
  listed in the sidebar and doesn't trigger background notifications.

Code: `core/learning_tree.plan_doubt` / `doubt_block` / `lesson_transcript`,
`core/memory_rooms` (doubt rows), `POST /api/learning/{topic}/module/{module}/doubts`,
`components/rooms/DoubtChat.jsx`, the side panel's Doubts tab.

## How memory works

Memory is kept at three levels:

| Level | What it holds | Where |
|---|---|---|
| **Per module** | the module's own chat thread (each module is a separate chat), and its lesson state: phase, objectives with mastery, the open question, counters | the module's session; `learning_lessons` row |
| **Per topic** (shared by every module) | module recaps written at completion, the running example, the learner's goals and background (`remember_learning_note`), Magister's analysis (`record_understanding`), standing teaching preferences, every answer (`learning_attempts`), spaced-review cards, misconceptions, the study shelf | `scope_memory` (learning, topic id) and the learning tables |
| **Global** | completed-module recaps and learning notes also flow into Engram, the app-wide memory graph, so other chats can recall what you studied | Engram |

When a module starts, its prompt carries the topic-level memory: recaps of
earlier modules, the learner model, preferences, recent checks, and reviews due.
That's how module 3 builds on modules 1 and 2 even though each is its own chat.

## The lesson cycle

Every lesson turn follows **teach one idea → check**. After a right answer, the
planner names the next objective to teach. An objective that was already taught
is *practised*, not re-taught: one harder application question, with no new
explanation and no redrawn picture. A right pick out of two options can be luck
(mastery below 0.6), so it stays on the same idea. If a teaching turn is about to
end without a question, the agent loop nudges once, in the same turn.

**Pictures** are drawn only when structure or flow is the point. They are inline
```mermaid blocks written where they belong, rendered by the same renderer as
every chat (zoom, image and code views). A picture is never redrawn later in the
module. No guard forces a picture into a turn. A photo or simulation the model
makes before writing anything lands after the first paragraph, not above the
lesson.

**Questions must make the learner think.** `ask_question` refuses a check whose
answer is essentially a sentence of the explanation just above it, or a visual
question that re-attaches the picture already shown. Visual questions carry their
own figure. The question card always appears at the end of the reply.

**Confidence check.** "Do you feel confident about this module?" comes with
**Yes, I'm confident** / **Not yet — let's review** buttons, and the first "yes"
completes the module. Module intros offer **I'm ready** as a button.

## Path chat (Paedagogus)

Its tree (`build_path_tree`) recognises: no path yet → design it; reshape
(add / remove / split / move / rename) → `edit_module` or `set_learning_plan`;
standing preferences → `set_teaching_preference`; pace → `set_study_pace`;
depth → `set_topic_depth`; progress questions → a live report from the
learner model; "teach me" → the module chat with Magister.

## In normal chats

When a plain Agent or Chat conversation is really learning, a banner offers the
Learning Room. The signal is a run of "teach me / explain step by step / why
does…" across the last few messages, not one keyword (`core/routing.py`). It
shows at most once per chat.

## Tool catalogue

Generated from the live registry (`core/rooms.catalog`, also served at
`GET /api/rooms/catalog` and shown in the dashboard's *Toolkit* card).

### Magister — Teacher

Teaches one module at a time: visuals, questions, feedback, mastery.

| Tool | Changes things? | What it does |
|---|---|---|
| `ask_question` | no | Put a real question card with an answer field in the chat — choose one, choose many, true/false, number, fill in the blank, put in order, short answer, explain in your wo |
| `fetch_image` | no | Find a real, license-clean photo/illustration online (Openverse) and show it inline as a downloadable artifact |
| `give_hint` | no | Log that you're giving a hint for the open question (a scaffold the learner model accounts for), then give it. |
| `grade_answer` | no | Grade the learner's latest short / descriptive / code answer against the rubric: correct (bool), score 0–1, one-line feedback, and a misconception if the answer revealed  |
| `learner_snapshot` | no | The learner model for this topic: mastery per module and objective, accuracy by question type, confidence calibration, reviews due, open misconceptions, pace. |
| `list_dir` | no | List entries in a directory. |
| `make_cheatsheet` | no | Make a one-page cheat sheet (markdown: key ideas, formulas/syntax, the running example, pitfalls); shown inline and saved to the study shelf. |
| `make_flashcards` | no | Make a flip-card deck (front/back) for what was just learned; shown inline and saved to the topic's study shelf. |
| `mark_module_complete` | no | Mark a module done once the learner has genuinely understood it (e.g |
| `memory_search` | no | Search long-term memory (facts, preferences, entity relations, past-session traces) with one fused query |
| `note_misconception` | no | Record a misconception the learner showed (text + the evidence), or mark one resolved (resolved_id) |
| `read_document` | no | Extract text from a document (pdf/docx/pptx/xlsx/html/epub/txt/md/csv via MarkItDown) for reading or summarising. |
| `read_file` | no | Read a UTF-8 text file and return its contents |
| `recall_facts` | no | Recall what is known about the user from long-term memory (alias of memory_search). |
| `record_understanding` | no | Save your running read of THIS learner: a 0–100 understanding score and a short analytical note on how they think and where they struggle, so future modules adapt. |
| `remember_learning_note` | no | Save a durable fact about this learning topic or the learner's goal to the topic's dedicated memory. |
| `render_simulation` | no | Build a self-contained interactive HTML/JS simulation (one full <html> document, all CSS/JS inline) — it plays INLINE in the chat in a sandboxed, expandable frame, so the |
| `run_shell` | yes — asks first | Run a NON-INTERACTIVE shell command in this chat's PERSISTENT terminal (PowerShell on Windows, bash on Linux/macOS) and return stdout/stderr |
| `schedule_review` | no | Put a concept on the spaced-review schedule (Leitner boxes: 1, 2, 4, 8, 16, 32 days) |
| `set_lesson_objectives` | no | Set this module's 3–6 concrete, checkable learning objectives (what the learner will be able to DO) |
| `set_teaching_preference` | no | Save a STANDING teaching preference for this topic — how the learner wants to be taught from now on, in every module (e.g |
| `suggest_next_step` | no | Recommend the learner's next best step (review due, misconception to fix, weakest objective, format to practise, ready to advance) — also shown to them as chips. |
| `web_extract` | no | Fetch a web page and return its readable text. |
| `web_search` | no | Search the web (DuckDuckGo) and return ranked results. |
| `write_file` | yes — asks first | Write text to a file (creates/overwrites). |

### Paedagogus — Path guide

Designs and tunes the learning path, pace and teaching preferences.

| Tool | Changes things? | What it does |
|---|---|---|
| `ask_question` | no | Put a real question card with an answer field in the chat — choose one, choose many, true/false, number, fill in the blank, put in order, short answer, explain in your wo |
| `edit_module` | no | Change ONE thing in the learning path: action add (title, summary, position), rename (module_id, title), summary (module_id, summary), remove, move (module_id, position 1 |
| `learner_snapshot` | no | The learner model for this topic: mastery per module and objective, accuracy by question type, confidence calibration, reviews due, open misconceptions, pace. |
| `path_overview` | no | The whole path: modules with status and mastery, depth, preferences and pace. |
| `read_document` | no | Extract text from a document (pdf/docx/pptx/xlsx/html/epub/txt/md/csv via MarkItDown) for reading or summarising. |
| `recall_facts` | no | Recall what is known about the user from long-term memory (alias of memory_search). |
| `remember_learning_note` | no | Save a durable fact about this learning topic or the learner's goal to the topic's dedicated memory. |
| `remove_teaching_preference` | no | Remove a standing teaching preference by its 1-based index or matching text. |
| `set_learning_plan` | no | Create or replace the learning path for the current topic: an ordered list of 5–9 focused modules, each {title, summary} |
| `set_study_pace` | no | Save the learner's study pace: minutes_per_day, days_per_week, reminders (bool), goal_date. |
| `set_teaching_preference` | no | Save a STANDING teaching preference for this topic — how the learner wants to be taught from now on, in every module (e.g |
| `set_topic_depth` | no | Change the topic's target depth: curious, solid, deep or expert. |
| `suggest_next_step` | no | Recommend the learner's next best step (review due, misconception to fix, weakest objective, format to practise, ready to advance) — also shown to them as chips. |
| `web_extract` | no | Fetch a web page and return its readable text. |
| `web_search` | no | Search the web (DuckDuckGo) and return ranked results. |

## Files

`core/rooms.py` (agents, toolsets, preambles), `core/learning_tree.py`,
`core/learning_model.py`, `core/learning_room_tools.py`, `core/memory_rooms.py`,
`server/rooms_api.py`; web UI: `components/rooms/*` (QuestionCard, StudyBlocks,
LearningStudio, RoomPanels, Toolkit). Tests: `test_learning_room.py`,
`webui/src/test/rooms.test.jsx`.
