# Using your agent on Telegram

Telegram is now a full way to use your agent, not just a notification pipe.
You can chat, work inside projects, take Learning Room lessons and answer their
questions with a tap, switch personas and models, search memory, run routines
and link the phone app. Signal, Discord, Slack, WhatsApp and the terminal REPL
understand the same commands; on those channels the buttons become numbered
lists.

Setup (bot token + chat id) is covered in [COMMS.md](COMMS.md#telegram) and
[DEPLOY_ORACLE.md](DEPLOY_ORACLE.md#part-6--connect-telegram-5-min-phone-only).

## The basics

| You send | What happens |
|---|---|
| any message | A normal turn. Replies quote your message, and a status line shows what the agent is doing ("⚙️ Searching the web…") until the answer arrives |
| 🎤 voice note | Transcribed, then answered (needs `comms.stt` in config) |
| 📷 photo | The agent looks at it; the caption is your question |
| 📄 document | The agent reads it; the caption is your question |
| `!df -h` | Runs a shell command and shows the output |
| `/new` | A fresh conversation (inside a project: a fresh chat in that project) |
| `/chats` | Your recent chats as buttons; tap one to continue it |
| `/mode chat` · `/mode agent` | Chat only, or agent with tools |
| `/model` | Pick the AI model with a button |
| `/where` | Which chat, project or lesson you're in |
| `/home` | Leave a project or lesson and go back to a plain chat |
| `/export` | This chat as a `.zip` (Markdown plus its images) |
| `/help` | The full command list |

Tap **/** in the message bar to see every command with a short description.

## Projects

```
/projects                 → buttons for your projects; tap one to work in it
/project new Website      → create a project and switch into it
/project web              → open the first project whose name contains "web"
/note We deploy on Fridays   → save a project note (always in the project's context)
```

Inside a project your messages go to that project's latest chat. The project's
notes and documents are in context, and the coding agent (Faber) works in the
project's workspace folder. To add a file to the project's knowledge base, send
the document with the caption **`/add`**.

## Learning Room

```
/learn                         → your topics as buttons → tap one → its modules
/learn how neural networks learn deep   → new topic (depth: curious | solid | deep | expert)
/modules                       → modules of the current topic (✅ done · ▶️ next · ○ not started)
/continue                      → open the next module and start the lesson
```

When the teacher asks a question:

- **Multiple choice / true-false:** tap an answer button, or type the letter (`B`).
- **Choose several / put in order:** type the letters, e.g. `A, C` or `C, A, B`.
- **Number, short answer, explain, code:** just reply with your answer.

Answers are graded exactly like the app's question cards and update your
mastery. When the teacher asks "Are you confident?", you get quick-reply buttons.

## You and your agent

| Command | Does |
|---|---|
| `/persona` | Buttons for every personality (Augustus, Seneca, your own…) |
| `/persona seneca` | Switch directly |
| `/memory sister's birthday` | Search what it remembers |
| `/remember I'm vegetarian` | Save a fact about you |
| `/routines` | Your routines as buttons; tap one to run it now |
| `/status` | Model, persona, routines/watchers, usage, linked devices |

## Link the phone app or another computer

Send **`/pair`**. The bot replies with a QR code and a one-time code. Open the
Namma Agent app → *Scan pairing QR code*. The code works once and expires in 10
minutes. `/devices` lists everything that's linked. See
[REMOTE_ACCESS.md](REMOTE_ACCESS.md).

Only the **owner** channel can create pairing codes.

## Approvals in the chat (optional)

By default your owner chat runs risky tools (shell, file writes) without asking,
as it always has. To get **Allow / Deny** buttons before each one, add this to
`data/user_config.yaml`:

```yaml
comms:
  approvals: ask        # auto (default) | ask
```

If you don't answer within 3 minutes, the tool is declined.

## Trust levels

Each channel has a trust level (Settings → Messaging, or the app's More →
Messaging): **owner** has full access, **trusted** has risky tools refused, and
**untrusted** is chat only. Room commands work at every level, but `/pair` is
owner-only. Details: [COMMS.md](COMMS.md#trust-levels--who-is-allowed-to-do-what).
