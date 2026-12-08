# sl-multica

Hands a development task to an AI agent in [Multica](https://github.com/multica-ai/multica) from a
text you dictate. The skill turns the text into a proper issue, creates it with the `multica` CLI
and then watches the issue's status until the agent is done. It all happens in the session where
you typed `/sl-multica`.

The conversation with the agent stays in Multica: when the agent asks something, you read and
answer it there. The skill never reads the issue's comments and never posts any.

## Usage

```text
/sl-multica add streaming CSV export to reports, repo: ~/work/reports
/sl-multica auto fix the flaky test in billing, agent: Backend
/sl-multica move the config to YAML, project: Platform
/sl-multica add the export endpoint, link it to Jira https://acme.atlassian.net/browse/REP-42
delegate this to Multica: …            # natural language works too
```

Everything after the options is the task text; it is passed on verbatim.

| In the message | Meaning |
|---|---|
| `ask` / `auto` at the start | The mode (see below). Default: `ask`. |
| `workspace: <slug>` | The Multica workspace. Default: from memory, else the `multica` CLI's default workspace. |
| `agent: <name>` | The Multica agent to assign. Default: from memory, else the only agent with an online runtime; otherwise you are asked. |
| `project: <name>` | The Multica project for the issue, by its title. Default: from memory, else none. |
| `repo: <path>` | The repo the task is about. The draft can rest on its code. |
| `jira: <url>` or "link it to Jira <url>" | The Jira issue to bind to. Default: none, no binding. See below. |

## Modes

| Mode | Issue | The agent's questions |
|---|---|---|
| `ask` (default) | You see a draft; it is created after "Send". | The issue invites the agent to ask; you answer in Multica. |
| `auto` | Created at once. | The issue tells the agent not to ask and to pick simple, reversible options. |

## Status watch

After the issue is created, the skill checks its status every 30 seconds and prints one line per
change (`MUL-123: in_progress → blocked`). It reads only the `status` field: nothing written by
the agent or other people reaches the local agent.

- `blocked`: the agent is probably waiting for an answer. The skill gives you the link; your answer
  in Multica wakes the agent, and the watch goes on.
- `in_review`, `done`, `cancelled`: the watch ends with the link.
- It also ends after 60 minutes without a change, or when you say stop. The agent keeps working in
  Multica either way.

Claude Code watches in the background, so the session stays free. Codex checks in 5-minute
foreground steps, and each step costs a turn of your Codex limits.

## Defaults from memory

If your tasks usually go to the same workspace, project and agent, tell your agent once and stop
typing them. The skill keeps no settings of its own: a workspace, project or agent the message does
not name is taken from what the agent's memory or global instructions say about Multica.

- **Codex**: just say it, e.g. "remember: in Multica I file tasks in workspace acme, project
  Platform, for agent Backend". Codex memories are global. Or put the same line in
  `~/.codex/AGENTS.md`.
- **Claude Code**: put the line in `~/.claude/CLAUDE.md` (applies everywhere), or say "remember …"
  (applies to the current folder).

The skill resolves each name on every run and says which values came from memory; a name it cannot
find is asked about, never replaced silently. The `ask` draft shows the project and the agent, so
you can change them before sending. If you only ever use one workspace,
`multica workspace switch <slug>` is enough for it.

## Linking a Jira issue

Give the full link to a Jira issue (`…/browse/ABC-123`, or a board link with `selectedIssue=ABC-123`).
The skill then:

1. puts the link as the first line of the issue description: `Jira: [ABC-123](<url>)`;
2. creates the issue without an assignee, so the agent does not start yet;
3. fills the issue metadata `jira.key` = `ABC-123` and `jira.url` = the link;
4. assigns the agent, which starts its first run: that run already sees the metadata.

A bare key (`ABC-123`) is not enough: it gives no URL. A Jira link mentioned only as background in
the task text binds nothing. If setting the metadata fails (an older self-hosted Multica server),
the skill says so and still starts the agent: the link is in the description anyway.

## What it writes to Multica

Only the issue itself: it creates the issue, sets `jira.key` / `jira.url` when you give a link,
and assigns the agent (which starts it). It never changes the issue's status or assignee later,
never cancels or reruns runs, and never posts comments.

## Requirements

- **`multica` CLI**, logged in: `brew install multica-ai/tap/multica`, then `multica login`.
  It is the only thing that talks to Multica; the skill never calls the HTTP API.
- **`jq`** (or any JSON reader, e.g. `python3`) for the status watch.

## State

Each task has a folder under `~/.skillsland/multica/tasks/<label>/`:

| File | Content |
|---|---|
| `task.md` | Your dictated text, verbatim. |
| `issue.md` | The issue description that was posted. |
| `issue.txt` | The issue key, UUID and link. |

No secrets are written there.

## Limitations

- The skill does not answer the agent: questions, review and follow-ups are yours, in Multica.
- The watch sees statuses only. A run that fails without changing the status shows up as "no
  change for 60 minutes"; check the issue in Multica.
- Not for administering Multica (agents, runtimes, members) or bulk triage.
- Prompts to the user and the issue are written in the user's language.
