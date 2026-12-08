# sl-multica

Hands a development task to an AI agent in [Multica](https://github.com/multica-ai/multica) and
drives it to a result — from a text you dictate. The skill opens a **new Rex terminal session**
where a local Codex (or Claude Code, when you ask for it) turns the text into a proper issue, creates it, waits for
the Multica agent, answers its questions and reports back. Your own window stays free: it only
opens the session and does not watch it. The issue draft, the agent's questions and the report all
appear in the new session.

One task = one Rex session = one local agent that drives it.

## Usage

```text
/sl-multica add streaming CSV export to reports, repo: ~/work/reports
/sl-multica auto fix the flaky test in billing, agent: Backend
/sl-multica proxy claude move the config to YAML, project: Platform
/sl-multica add the export endpoint, link it to Jira https://acme.atlassian.net/browse/REP-42
/sl-multica MUL-123 continue           # resume a task after the session died
/sl-multica MUL-123 send back with changes: drop the new endpoint
delegate this to Multica: …            # natural language works too
```

Everything after the options is the task text; it is passed on verbatim.

| In the message | Meaning |
|---|---|
| `ask` / `auto` / `proxy` at the start | The mode (see below). Default: `ask`. |
| `claude` or `codex` | Which local agent drives the task. Default: `codex`; Claude Code only when you name it. |
| `workspace: <slug>` | The Multica workspace. Default: from memory, else the `multica` CLI's default workspace. |
| `agent: <name>` | The Multica agent to assign. Default: from memory, else the only agent with an online runtime; otherwise you are asked. |
| `project: <name>` | The Multica project for the issue, by its title. Default: from memory, else none. |
| `repo: <path>` | The repo the task is about. The session opens there and answers can rest on its code. |
| `jira: <url>` or "link it to Jira <url>" | The Jira issue to bind to. Default: none, no binding. See below. |
| `MUL-123` | Resume that issue instead of creating a new one. |

## Defaults from memory

If your tasks usually go to the same workspace, project and agent, tell your agent once and stop
typing them. The skill keeps no settings of its own: a workspace, project or agent the message does
not name is taken from what the agent's memory or global instructions say about Multica.

- **Codex** (the default driver): just say it, e.g. "remember: in Multica I file tasks in workspace
  acme, project Platform, for agent Backend". Codex memories are global, so the driver sees them.
  Or put the same line in `~/.codex/AGENTS.md`.
- **Claude Code**: put the line in `~/.claude/CLAUDE.md`. "Remember …" in Claude Code saves it for
  the current folder only, and the driver runs in another one (the repo, or `~/.skillsland/multica`).

Order: what you say in the message, then the memory of the session where you typed `/sl-multica`,
then the driver's memory, then the fallbacks in the table above. The driver resolves each name on
every run and says which values came from memory; a name it cannot find is asked about, never
replaced silently. The `ask` draft shows the project and the agent, so you can change them before
sending. If you only ever use one workspace, `multica workspace switch <slug>` is enough for it.

## Linking a Jira issue

Give the full link to a Jira issue (`…/browse/ABC-123`, or a board link with `selectedIssue=ABC-123`).
The driver then:

1. puts the link as the first line of the issue description: `Jira: [ABC-123](<url>)`;
2. creates the issue without an assignee, so the agent does not start yet;
3. fills the issue metadata `jira.key` = `ABC-123` and `jira.url` = the link;
4. assigns the agent, which starts the executor: its first run already sees the metadata.

A bare key (`ABC-123`) is not enough: it gives no URL, and `/sl-multica ABC-123` means "resume
that issue". A Jira link mentioned only as background in the task text binds nothing. If setting
the metadata fails (an older self-hosted Multica server), the driver says so, still starts the
agent and notes it in the report: the link is in the description anyway.

## Modes

| Mode | Issue | The agent's questions |
|---|---|---|
| `ask` (default) | You see a draft; it is created after "Send". | Every answer is drafted and you approve it. |
| `auto` | Created at once; the issue tells the agent not to ask. | Fixed answers: decide yourself, pick the simple reversible option. |
| `proxy` | Created at once; the agent may ask. | The local agent answers for you from the task, the thread and the code. |

Switch any time in the driver session: "switch to auto", "answer for me", "let me approve".

In every mode the driver recovers stalled runs on its own (a failed run, a run with no output,
a provider's usage limit: it waits for the reset) and never decides these for you: secrets and
access, destructive or irreversible actions, scope / architecture / product decisions the task
and code do not settle, anything it would be guessing.

## In the driver session

| Say (in any language) | It does |
|---|---|
| "status" / "check" | The issue's state and its runs, in one or two lines. |
| "what is it doing" | The tail of the current run's messages. |
| "kick" | Kicks a stalled agent now. |
| "stop" | Cancels the current run. |
| "reassign to <name>" | Reassigns the issue. |

At the end you get a report: the link, the Jira key, the final status, the agent's last comment, pull
requests, token usage, every answer posted on your behalf, and open questions.

## Requirements

- **`multica` CLI**, logged in: `brew install multica-ai/tap/multica`, then `multica login`.
  It is the only thing that talks to Multica; the skill never calls the HTTP API.
- **Rex terminal** with its `rex` CLI: the skill opens and renames sessions with it.
- **Codex CLI** (`codex`) as the default local driver, or **Claude Code** (`claude`) when you
  ask for it.
- **Python ≥ 3.9** for `scripts/mc_await.py` (standard library only).

## How the driver is started

| Driver | Command | Permissions |
|---|---|---|
| Codex, a `dcodex` command is on your PATH | `dcodex -C <cwd> "<prompt>"` | Whatever your wrapper sets. |
| Codex, no `dcodex` | `codex -C <cwd> -s workspace-write -a never …` | Sandboxed to the workspace and the task folder, network on, no approval prompts. |
| Claude Code | `claude "<prompt>" --permission-mode acceptEdits --allowedTools …` | Only `multica`, `mc_await.py`, `cat`, `rex` and read tools are pre-approved. |

`dcodex` is an optional wrapper of your own, expected to be
`exec codex --dangerously-bypass-approvals-and-sandbox "$@"`: Codex with no approval prompts and
**no sandbox**. Putting it on PATH is how you opt in; the driver then reads the Multica thread
(comments by agents and other people) with full access to your machine, so use it only where you
accept that.

Waiting differs by driver. Claude Code waits in the background and is woken when something
happens. Codex polls in the foreground in 5-minute steps, and each step costs a turn of your
Codex limits; before a wait longer than about an hour it offers to end the session and resume
later.

## State

Each task has a folder under `~/.skillsland/multica/tasks/<label>/`:

| File | Content |
|---|---|
| `task.md` | Your dictated text, verbatim. |
| `issue.md`, `issue.txt` | The issue description; its key, UUID and link. |
| `brief.md` | Server, workspace, project, assignee, Jira link, mode, plan and standing instructions. Used to resume, always in the workspace recorded here. |
| `replies/NNN.md` | Every comment posted to the agent. |
| `report.md` | The final report. |
| `request.md` | On a resume: what you asked for now. |

No secrets are written there. A dead session loses nothing: Multica holds the thread, and a
resume starts from a snapshot of it.

## `mc_await.py`

The waiting primitive. It polls the issue through the `multica` CLI and prints one JSON object
when something needs attention.

```bash
python3 scripts/mc_await.py --issue MUL-123 --timeout 540
```

| Flag | Meaning |
|---|---|
| `--issue` | Issue UUID or key. Required. |
| `--cursor` | The cursor from the previous result (default: the issue's creation time). |
| `--me` | Your user UUID (default: `multica user profile get`). |
| `--last-status` | The status from the previous result, to catch a move to done or cancelled. |
| `--timeout` | Seconds to wait; `0` polls once (default 540). |
| `--interval` | Seconds between polls (default 15). |
| `--queued-after` | Report a run waiting in the queue longer than this (default 900, `0` = off). |
| `--stall-after` | Report a running run with no output for this long (default 3600, `0` = off). |
| `--profile`, `--workspace-id`, `--multica`, `--debug` | Passed to, or about, the `multica` CLI. |

`reason` in the result: `agent_turn_ended`, `run_failed`, `run_completed_silent`, `run_stuck`,
`status_changed`, `timeout`. Errors come as `{"ok": false, "error": {"code", "message"}}` with
a non-zero exit code (2 network, 3 auth, 4 not found, 5 validation, 6 CLI missing or bad
output, 1 anything else). Details: [references/cli-usage.md](references/cli-usage.md).

## Limitations

- The driver stops and reports after 8 answers in `auto` / `proxy`, after 3 kicks without
  progress, when the agent repeats a question, or when the executor's limit resets more than
  6 hours away. Resume with `/sl-multica MUL-123 continue`.
- It does not change an issue's status or assignee unless you ask.
- Not for administering Multica (agents, runtimes, members) or bulk triage.
- Prompts to the user and the issue are written in the user's language.
- Without `repo:` the `proxy` mode cannot rest its answers on code.
