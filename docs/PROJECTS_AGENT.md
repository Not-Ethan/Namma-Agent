# Projects — Faber, the coding agent

Project chats are a **locked room** for a coding agent that works in the
project's **workspace folder**. Set the folder on the project page under
*Coding agent*, or in the new-project dialog.

| Agent | Composer | Job |
|---|---|---|
| **Faber** | Build | reads the repo, edits precisely, runs the checks, commits on request |
| **Mensor** | Plan | read-only: explores, then writes a plan to `.namma/plans/` |

Press **Tab** in an empty composer to switch Build ⇄ Plan, as in opencode.

## Faber's crew (sub-agents)

`dispatch_crew` sends a focused sub-agent through Namma's delegation runtime.
Each crew member has a persona and only non-destructive tools:

| Crew | Role | Tools |
|---|---|---|
| **Explorator** | codebase scout | code_read, code_glob, code_grep, code_tree, git_status, git_diff |
| **Censor** | code reviewer | code_read, code_grep, git_diff, git_status |
| **Probator** | tester | code_check, code_read, code_grep, git_status |
| **Scriptor** | docs writer | code_read, code_glob, code_grep |

## The build planner (behaviour tree)

`core/coding_tree.py` ticks before the model on every turn:

- **no workspace** → asks for one; the code tools can't run without it;
- **`/undo`** → the app reverts the last file change itself, then the model
  confirms;
- **`/init`** (write AGENTS.md), **`/review`** (Censor on the diff), **`/test`**
  (run the checks), **`/diff`** → a fixed procedure and a narrowed toolset;
- **failing checks** + "fix it" → the failures ride the note;
- **edits not verified since** → the note says to run `code_check` before
  claiming it works;
- off-topic requests → redirected to Agent mode.

## Safety rails

- Every path is relative to the workspace, and paths outside it are refused.
- `code_edit` replaces an exact, unique snippet, and refuses a file not read in
  this chat or changed on disk since.
- Every write is recorded in the chat's change log. The **Changes** panel above
  the composer shows each file's diff with **Revert**.
- `code_edit`, `code_write`, `code_bash` and `git_commit` ask for approval through
  the normal gate. `code_check` only runs the project's configured or detected
  check commands, which is why crew sub-agents may use it.
- AGENTS.md (or CLAUDE.md) is loaded into the prompt on every turn.

## In normal chats

When a plain chat is really project work ("build me a … app", "my repo", stack
traces, code), a banner offers Projects (`core/routing.py`). It shows at most
once per chat.

## How it relates to opencode

The design started from reverse-engineering the installed opencode 1.18.25
(MIT). Its Bun single-file binary embeds the JS bundle, so the bundle was carved
out and analysed with REA's JavaScript analyzer (`analyze_javascript_application`;
149k AST nodes in the two chunks holding the tool registry). Findings that shaped
this room:

- opencode's tool registry: bash, edit, write, read, glob, grep, question,
  skill, todowrite, webfetch, websearch, task (sub-agents) and lsp;
- its permission keys include `external_directory` and `doom_loop`;
- sub-agents run with `todowrite` and `task` denied unless allowed, and inherit
  the parent's deny rules;
- primary agents `build` / `plan`, plus the `/init` (AGENTS.md) and `/review`
  commands.

Nothing was copied. Each piece was rebuilt on Namma's own registry, approval
gate, change log, delegation runtime and behaviour-tree planner.

## Tool catalogue

Generated from the live registry (`GET /api/rooms/catalog`; the *Toolkit* card
on the project page).

### Faber — Build

The coding agent: reads, edits, runs checks and commits in the workspace.

| Tool | Changes things? | What it does |
|---|---|---|
| `ask_question` | no | Put a real question card with an answer field in the chat — choose one, choose many, true/false, number, fill in the blank, put in order, short answer, explain in your wo |
| `code_bash` | yes — asks first | Run a shell command in the workspace folder (build, run, install, scripts) |
| `code_check` | no | Run the project's checks — kind test, lint, types or all — from the project's settings or auto-detected (pytest, npm test, ruff, tsc, cargo, go) |
| `code_edit` | yes — asks first | Replace an exact, unique snippet in a file you've read (old_string → new_string; replace_all for every occurrence) |
| `code_glob` | no | Find files by glob pattern, such as `**/*.ts`; newest first |
| `code_grep` | no | Search file contents by regex (ripgrep when installed) |
| `code_read` | no | Read a file with line numbers (offset/limit for long files) |
| `code_tree` | no | Show the workspace folder tree (ignores .git, node_modules, build output). |
| `code_write` | yes — asks first | Create a file (or fully replace one you've read) with the given content. |
| `dispatch_crew` | no | Send a focused sub-agent from Faber's crew: explorator (find code, read-only), censor (review the diff for bugs), probator (run checks, report failures), scriptor (draft  |
| `git_commit` | yes — asks first | Stage everything (add_all, default true) and commit with the message |
| `git_diff` | no | The working-tree diff (or staged with staged=true), optionally for one path. |
| `git_status` | no | Git branch, changed files and the last commits in the workspace. |
| `project_instructions` | no | Read the project's AGENTS.md (or CLAUDE.md) plus the detected stack and check commands; explains how to create AGENTS.md when missing. |
| `read_document` | no | Extract text from a document (pdf/docx/pptx/xlsx/html/epub/txt/md/csv via MarkItDown) for reading or summarising. |
| `remember_project_note` | no | Save a durable detail to the CURRENT project's dedicated memory so it is never forgotten (a decision, requirement, name, preference, or fact about the project) |
| `render_diagram` | no | Draw a diagram and show it inline as a crisp, downloadable PNG |
| `search_project_history` | no | Search what was said in THIS project's earlier chat sessions (cross-session recall) |
| `update_todos` | no | Show/refresh your live TODO plan in the chat UI |
| `web_extract` | no | Fetch a web page and return its readable text. |
| `web_search` | no | Search the web (DuckDuckGo) and return ranked results. |

### Mensor — Plan

Read-only planner: explores the code and writes the plan.

| Tool | Changes things? | What it does |
|---|---|---|
| `ask_question` | no | Put a real question card with an answer field in the chat — choose one, choose many, true/false, number, fill in the blank, put in order, short answer, explain in your wo |
| `code_glob` | no | Find files by glob pattern, such as `**/*.ts`; newest first |
| `code_grep` | no | Search file contents by regex (ripgrep when installed) |
| `code_read` | no | Read a file with line numbers (offset/limit for long files) |
| `code_tree` | no | Show the workspace folder tree (ignores .git, node_modules, build output). |
| `dispatch_crew` | no | Send a focused sub-agent from Faber's crew: explorator (find code, read-only), censor (review the diff for bugs), probator (run checks, report failures), scriptor (draft  |
| `git_diff` | no | The working-tree diff (or staged with staged=true), optionally for one path. |
| `git_status` | no | Git branch, changed files and the last commits in the workspace. |
| `project_instructions` | no | Read the project's AGENTS.md (or CLAUDE.md) plus the detected stack and check commands; explains how to create AGENTS.md when missing. |
| `read_document` | no | Extract text from a document (pdf/docx/pptx/xlsx/html/epub/txt/md/csv via MarkItDown) for reading or summarising. |
| `remember_project_note` | no | Save a durable detail to the CURRENT project's dedicated memory so it is never forgotten (a decision, requirement, name, preference, or fact about the project) |
| `render_diagram` | no | Draw a diagram and show it inline as a crisp, downloadable PNG |
| `save_plan` | no | Mensor: save the implementation plan (markdown) to .namma/plans/ in the workspace. |
| `search_project_history` | no | Search what was said in THIS project's earlier chat sessions (cross-session recall) |
| `update_todos` | no | Show/refresh your live TODO plan in the chat UI |
| `web_extract` | no | Fetch a web page and return its readable text. |
| `web_search` | no | Search the web (DuckDuckGo) and return ranked results. |

## Files

`core/coding_tools.py`, `core/coding_tree.py`, `core/rooms.py` (agents + crew),
`server/rooms_api.py`; web UI: `components/rooms/CodingAgentPanel.jsx`,
`RoomPanels.jsx` (Changes panel), Composer (Build/Plan switch, project slash
commands). Tests: `test_projects_agent.py`, `webui/src/test/rooms.test.jsx`.
