# A decision layer for the agent: game-AI ideas applied to an LLM

*Research note, 2026-11-27. Owner question:*

> The model's decisions aren't good, even in setup. Is it possible to make it
> pick only the right choices? Game NPCs act convincingly with no AI model at
> all. If we combine the model with that kind of lightweight system, one that
> doesn't slow the agent down, maybe the model ends up picking only the right
> choices.

## Short answer

The intuition is right, with one correction. A lightweight deterministic layer
can't make the model *pick* only right choices, but it can make sure the
*system* only acts on right choices wherever "right" can be checked. You get
there by moving the checkable decisions out of the model:

1. **Take away decisions that have one correct answer.** If the app's state
   already says what must happen (the user named a service whose token isn't
   stored, so the secure field must appear), a rule should do it. The model
   isn't asked.
2. **Filter the choices the model is offered.** Show only the options that make
   sense in the current state (the tools for this step of a flow, not all 120).
3. **Check the model's choice before acting on it,** and after: preconditions,
   postconditions and claim checks ("you said *connected*; the status says
   *failed*").
4. **Leave the open-ended part to the model,** where its judgement is the
   point: wording, planning and reading messy input.

Game studios ship exactly this split. The parts of an NPC that look smart are
mostly cheap, designer-authored rules running every frame. The expensive
planning runs rarely and only over options the rules have already narrowed.

The first two rules of this layer for Namma Agent landed with this note (see
*What landed*). They fix the two failures you reported, and they add nothing
measurable to a turn.

---

## 1. What game AI actually does

Rockstar hasn't published how GTA VI's NPCs work, so nothing here describes
that game. What studios *have* published is a small toolbox, and every big
open-world game uses some mix of it:

| Technique | What it is | Famous published use |
|---|---|---|
| **Finite-state machines** | A character is in one state (patrol, alert, flee) and switches on events. | Most games since the 1980s |
| **Behaviour trees** | A tree of conditions and actions, re-evaluated often; the first branch whose conditions hold wins. | *Halo 2* (Damian Isla, GDC 2005); now the default in Unreal and Unity |
| **Utility AI** | Every possible action gets a score from curves over the situation (hunger, danger, distance), and the best score wins. | Dave Mark and Kevin Dill (GDC 2010, 2015); *The Sims* |
| **Goal-oriented action planning (GOAP)** | Actions declare preconditions and effects, and a small search finds a sequence that reaches a goal. | *F.E.A.R.* (Jeff Orkin, "Three States and a Plan", GDC 2006) |
| **Hierarchical task networks (HTN)** | Big tasks decompose into smaller ones using designer-written methods. | *Killzone 2*, *Horizon Zero Dawn* |
| **Blackboards and perception** | A shared memory of facts ("player last seen at X") that every system reads, so decisions use one consistent world state. | Common across all of the above |
| **Level of detail for AI** | Far-away characters run cheap logic; close ones run the full stack. | Open-world crowds |

What makes these feel smart isn't intelligence:

- **They react to state, every tick.** Decisions are re-checked continuously
  against the real world state, so a character never acts on stale beliefs.
- **They are authored.** A designer decided "when the player draws a weapon,
  civilians flee". It is right because someone made it right and tested it.
- **They are cheap,** microseconds per decision, so they run constantly.
- **The planner works over a narrowed menu.** GOAP in *F.E.A.R.* searched a few
  dozen actions whose preconditions already held, never everything.

## 2. Why the agent made the wrong calls

Every failure in your report is a decision with a knowable right answer that
was left to the model:

| What happened | The right answer was knowable from… | Why the model missed it |
|---|---|---|
| Agent mode said "send me the token" in chat instead of opening the secure field | the request names the GitHub preset, and its token isn't stored | The rule lived in the Setup-mode prompt. Agent mode's prompt is long and general, and "ask for the token" is the most likely continuation in its training data. |
| "I can give you the token" → "Please send it" | the previous turn named GitHub | The model answered the literal message, not the flow it was in. |
| The last todo kept spinning after the task finished | the turn ended normally, and only that step was unfinished | The todo tool's own description says not to spend a round trip ticking the last step, because the final answer shows it's done. The UI took the list literally. |

These are structural, not "the model is bad":

- **It samples.** Even a 95 %-reliable instruction fails one turn in twenty, and
  a setup flow has several such decisions in a row.
- **Instructions compete.** Prompt rules are suggestions weighed against
  thousands of others; the longer the prompt, the weaker each one.
- **It can't see the app.** The model doesn't know the UI shows a spinner, or
  that a secure field exists, unless the prompt tells it every time.
- **Too many options.** Tool-selection accuracy drops as the number of tools
  grows. That is why tool search exists (decision log, 2026-11-25).

## 3. Evidence that hybrids beat "smarter prompts"

- **StateFlow** (Wu et al., 2024) models an LLM task as a state machine: each
  state has its own instructions and allowed actions, and transitions follow
  rules or tool output. On InterCode-SQL and ALFWorld it reported 13 % and 28 %
  higher success than ReAct at about 5× and 3× lower cost.
- **LLM-Modulo** (Kambhampati et al., ICML 2024) argues that LLMs can't plan
  reliably on their own but are strong generators inside a loop with external
  verifiers that accept or reject each candidate. Soundness comes from the
  verifiers.
- **SayCan** (Ahn et al., 2022) scores each candidate action by
  `LLM usefulness × affordance` (can this action succeed in the current
  state?). The language model proposes; a cheap state-grounded function vetoes
  what can't work. This is utility AI with an LLM term.
- **Agentless** (Xia et al., 2024) beat agent frameworks on SWE-bench Lite with
  a fixed three-phase pipeline (localise, repair, validate) at a fraction of
  the cost. Fixed structure removed whole classes of wrong decisions.
- **Constrained decoding and structured outputs** guarantee well-formed tool
  arguments by construction: the decoder can only emit tokens the schema
  allows. That is the strongest form of "only the right choices", available
  for syntax rather than meaning.
- **Rails frameworks** (NeMo Guardrails' Colang flows; Anthropic's "Building
  effective agents", 2024: use predefined workflows where the path is known,
  agents where it isn't) make the same split in production systems.

The common thread is that reliability comes from structure around the model,
not from the model alone.

## 4. Can the model be made to pick only right choices?

| Kind of decision | Example | What the layer can do | Guarantee |
|---|---|---|---|
| **Determined by state** | open the secure field; tick the finished step; never reply to our own WhatsApp echo | A rule makes the call (a **reflex**) | Full, within the rule's trigger |
| **Wrong options are checkable** | "MCP server connected"; "file written"; tool arguments | Preconditions before a tool runs, postconditions after, claim checks on the final answer, retry with the error | Wrong actions are blocked or caught; the model may need another try |
| **Narrowable** | which tools apply now; which persona fits a sub-task | A state machine exposes only this step's tools; a utility score ranks candidates | Fewer and better options, so fewer mistakes, but not zero |
| **Open-ended** | the wording of a reply; how to split a research task | The model decides | None. That's the model's job. |

So: yes for the first two rows, which is where your reports sit; "much better"
for the third; and no for the fourth, by design.

## 5. Proposed architecture

```
          user message + app state (blackboard: config, vault names, MCP status,
          todo list, link states, the turn's tools so far)
                                │
   ┌────────────────────────────┼─────────────────────────────┐
   │ 1 Reflexes      cheap rules that fire on a clear trigger; │  core/reflexes.py
   │                 they act, and the timeline shows it       │  (landed)
   │ 2 Flows         per-task state machines (MCP setup,      │  next
   │                 provider onboarding, WhatsApp link): each │
   │                 state sends only its own tools + rules    │
   │ 3 Verifiers     pre/post-conditions on tools, and claim   │  next
   │                 checks on the final answer                │
   │ 4 Utility       scores for open choices (tool search      │  later
   │                 ranking, persona for a sub-agent)         │
   └────────────────────────────┼─────────────────────────────┘
                                │
                        the model (generate → tools → loop)
```

Design rules, from the games and the papers:

- **Fire only on unambiguous signals.** A reflex that guesses intent becomes a
  new source of wrong decisions. The secure-field reflex needs a named preset,
  a missing secret and setup words, all three.
- **Fail in the harmless direction.** A misfire may show an extra secure field
  or tick a finished step. It must never run a destructive tool or hide an
  error.
- **Make it visible.** Every reflex emits a `reflex` event, shown in the
  activity timeline as "Decision layer: …", so you can tell when the layer, not
  the model, made a call. That is also how bad rules get found.
- **Keep it small and tested.** Each rule is a pure function with offline
  tests, and adds no model calls or network. The cost is microseconds per turn.
- **The state is the source of truth,** never the model's claim about it (the
  game-AI blackboard).

## 6. What landed (2026-11-27)

`namma_agent/core/reflexes.py`, wired into `core/agent.py` at the end of a turn,
tests in `tests/test_reflexes.py` and `tests/test_setup_mode.py`:

- **Secure-field reflex.** Runs in Agent *and* Setup mode, for the owner's own
  turns in the app (never on Telegram & co., where the card can't render).
  It fires when the message names a preset with a missing required secret and
  has setup intent ("configure", "connect", "token", …), or when a credential
  follow-up ("I can give you the token") comes within four turns of a message
  that named the service. It then opens the field exactly as `request_secret`
  would, unless the model already did.
- **Plan-closing reflex.** When a turn ends normally and the only unfinished
  todo is the step still marked running, it is ticked. Pending steps stay
  pending; a stopped turn keeps its marker. The panel no longer spins after a
  turn ends: an unfinished step shows a paused icon.

### The setup planner: a behaviour tree in front of the model (2026-11-27)

The owner's next report showed the model still failing the fixed parts of
setup on gpt-5.6-terra: "What can you do?" in Setup mode got the general
assistant's abilities, and after the GitHub token was saved the model promised
to connect, then claimed `mcp_add_server` "isn't exposed" (it was sent every
turn). The fix is the hybrid this note proposed, built for setup first
(`core/behavior_tree.py`, `core/setup_tree.py`, wired before the model in
`core/agent.py`):

```
Selector setup_planner
├─ Sequence mcp_preset            (Setup and Agent mode)
│   ├─ names_a_preset?            preset in the message, "[setup] saved NAME",
│   │                             or a follow-up ("add it") to the chat's goal
│   └─ Selector mcp_state
│       ├─ remove?            → narrow to remove/list tools
│       ├─ secret missing?    → OPEN THE SECURE FIELD (the tree does it)
│       ├─ not configured?    → params ready? → ADD THE SERVER (approval card),
│       │                       wait up to 8 s, READ BACK ITS STATUS
│       │                       else ask for the missing params
│       └─ report its status (connected / connecting / failed + reason)
└─ Sequence setup_mode_only       (Setup mode)
    └─ Selector topic
        ├─ capabilities?  → no tools; describe setup work only
        ├─ off-topic?     → no tools; one line, point to Agent mode
        ├─ providers / Google / email / messaging?  → that topic's tools + web
        └─ another MCP server?  → MCP tools + web search for its official setup
(nothing matched → the model with every setup tool)
```

- **Hybrid, not fully deterministic.** The tree decides the branch and does the
  fixed steps; the model still writes every reply and handles whatever the
  tree didn't foresee. It receives a `[setup planner: …]` note (the facts, what
  was done, the next step) and, in Setup mode, only the tools of that branch.
- **Locked scope.** The Setup prompt now says setup mode only configures the
  app, and a tool call outside the step's tools is refused, not run. Web search
  stays available wherever a fix or a new service may need it.
- **Agent mode** gets only the MCP branch, with full tools and an
  informational note, and only on an explicit setup verb ("connect", "set up",
  …), so "check my GitHub PR status" is untouched.
- **Cost and latency.** No extra model calls; fewer tool schemas make the one
  call smaller. Live on gpt-5.6-terra: three Setup turns ("What can you do?",
  a poem request, "connect github mcp server") took one model call each and
  about 1.4K tokens per turn; all three behaved as designed.
- Every decision shows in the timeline as "Setup planner: …", and the trace of
  visited nodes is logged.

## 7. Roadmap

Ordered by how many wrong decisions each removes per unit of work:

0. ~~MCP setup flow~~ — done as the setup planner above.
1. **Claim check for connections** (verifier). After `mcp_add_server`,
   `integration_status` or a WhatsApp action, compare the final answer's
   "connected/working" claims with the live status. Append a correction when
   they disagree.
2. **MCP setup flow** (state machine). States: pick preset → secret present? →
   add server → connect → list tools → done. Each state sends its few tools and
   one rule. Expected effect, per StateFlow: fewer steps and fewer tokens on
   setup turns.
3. **Tool preconditions.** For example, `mcp_add_server` for a preset with a
   missing secret returns "call request_secret first" before doing anything.
   The model learns the order from the refusal.
4. **Persona utility.** When `delegate_task` gets no persona, score the goal
   against each persona's `best_for` (keyword overlap, no model call) and
   suggest the best match in the tool result. Never forced.
5. **Eval harness.** Extend `scripts/delegation_eval.py` into a decision eval:
   scripted setup conversations; measure the reflex fire rate and the model's
   own miss rate per model. A falling miss rate shows which rules can retire.

## Limits

- Rules only cover what someone anticipated. The model is still the fallback
  for everything new.
- Too many rules turn into the brittleness that pushed games toward utility AI
  and planners. Keep reflexes few and specific, and promote a pattern to a flow
  when several rules start interacting.
- A reflex can hide a model regression. The timeline notice and the eval's miss
  rate keep that visible.

## References

- D. Isla, "Handling Complexity in the Halo 2 AI", GDC 2005.
- J. Orkin, "Three States and a Plan: The A.I. of F.E.A.R.", GDC 2006.
- D. Mark, K. Dill, "Improving AI Decision Modeling Through Utility Theory", GDC 2010;
  D. Mark, "Building a Better Centaur: AI at Massive Scale", GDC 2015.
- Y. Wu et al., "StateFlow: Enhancing LLM Task-Solving through State-Driven Workflows", 2024.
- S. Kambhampati et al., "LLMs Can't Plan, But Can Help Planning in LLM-Modulo Frameworks", ICML 2024.
- M. Ahn et al., "Do As I Can, Not As I Say: Grounding Language in Robotic Affordances" (SayCan), 2022.
- C. S. Xia et al., "Agentless: Demystifying LLM-based Software Engineering Agents", 2024.
- Anthropic, "Building effective agents", December 2024.
- NVIDIA NeMo Guardrails documentation (Colang flows).
