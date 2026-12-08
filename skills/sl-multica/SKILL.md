---
name: sl-multica
description: This skill should be used when the user asks to "delegate this task to Multica", "hand this to a Multica agent", "create a Multica issue for agent <name>", "create a Multica issue and link it to Jira <url>", or invokes "/sl-multica" (optionally with a mode word and the task text, e.g. "/sl-multica auto …"). Turns a dictated text into a proper Multica issue for an AI agent, creates it with the official `multica` CLI, then watches only the issue status until it reaches review — the agent's questions are read and answered by the user in Multica itself. Two modes — ask (the default, you confirm the draft) and auto (created at once, the agent decides on its own). A workspace, project or assignee the message does not name is taken from what the agent's memory or global instructions say about Multica. An optional Jira issue link binds the issue to Jira — the link goes on a line of the description and into the issue metadata `jira.key` and `jira.url` before the agent starts; no link, no binding. Never reads or posts issue comments and never changes an issue's status or assignee. NOT for administering Multica (agents, runtimes, members) or bulk triage.
version: 0.4.0
targets:
  - claude-code
  - codex
allowed-tools:
  - Bash
  - Read
  - Write
  - Grep
  - Glob
  - AskUserQuestion
tags: [multica, delegation, agents, jira]
---

# Delegate to Multica

Turn a dictated text into a Multica issue for an AI agent, create it, then watch its status. The
conversation with the agent (its questions, your answers, its report) happens in Multica: the user
reads and answers it there, not through this skill.

The official `multica` CLI is the only thing that talks to Multica; never call its HTTP API.
Commands and JSON fields: `references/cli-usage.md`.

## Modes
- `ask` (default): show the draft, create the issue after "Send". The issue invites the agent to
  ask in a comment when something is unclear.
- `auto`: create the issue at once. It tells the agent not to ask and to decide on its own.

## Harness branches
- **Asking the user**: Claude Code → `AskUserQuestion`; Codex → a short numbered list in chat, wait
  for the reply.
- **Output**: plain text in the user's language (the language of their message), short lines. The
  lines quoted in this file are examples in English: say them in that language.

## 1. Parse the message
- Mode word at the start: `ask` or `auto`. None → `ask`.
- "agent: <name>" / "assignee: <name>" naming a Multica agent → assignee.
- "project: <name>" → project. "workspace: <slug>" → workspace.
- "repo: <path>" / a folder the task is about → repo (must exist). Its code grounds the draft.
- "jira: <url>", or a Jira issue URL the message asks to link the issue to (e.g. "link it to
  Jira https://acme.atlassian.net/browse/ABC-123") → jira. A Jira URL cited only as background
  stays in the task text and links nothing. Only a full URL counts: a bare key gives no URL. No
  link → none: the issue is not bound to Jira.
- The rest is the task text. Keep it VERBATIM (it is dictated; the draft formats it).
- Workspace, project or assignee still unnamed: take what your memory or instructions (e.g. a
  global AGENTS.md or CLAUDE.md) say about the user's usual Multica workspace, project or agent,
  and note that the value came from memory. Never guess one.

## 2. Task folder
`<state>` = `$HOME/.skillsland/multica/tasks/<label>` as an absolute path (no `~` inside quotes),
where `<label>` is a short Latin slug of the task plus the date, e.g. `csv-stream-1205` (taken: add
`-2`). Write the task text VERBATIM to `<state>/task.md` with your file tool. Later you write
`issue.md` (the description) and `issue.txt` (line 1 identifier, line 2 uuid, line 3 link). Never
put secrets in any file here.

## 3. Preflight
1. `command -v multica` missing: STOP and tell the user to install it and log in
   (`brew install multica-ai/tap/multica`, then `multica login`).
2. `multica config show` → `server_url`, `app_url`.
3. Workspace: named → `multica workspace get <name> --output json` (takes a UUID, slug or UUID
   prefix; failing that, match `.name` or `.slug` in `multica workspace list --output json`, case
   ignored). Not named → `multica workspace get --output json` (the CLI's default). Either way
   `<ws>` = `.id`, `<slug>` = `.slug`. Pass `--workspace-id <ws>` to EVERY later `multica` command:
   the CLI's own default workspace may change meanwhile.
4. Assignee: the name, matched in `multica agent list --output json`. Nothing named: the only agent
   whose runtime is `online` (`multica runtime list --output json`). Several fit, or none: ask the
   user. Warn if its runtime is not `online`.
5. Project: named → `multica project list --search "<name>" --output json` (a JSON array): the one
   whose `title` equals the name, case ignored, else the only partial match; none or several: ask
   the user. Keep its `id`: `issue create --project` takes the UUID, never the title. Not named → no
   project.
6. Jira: none → skip it everywhere below. A URL → the key is the segment after `/browse/`, else the
   `selectedIssue=` query value, else the last `[A-Z][A-Z0-9_]*-[0-9]+` in the URL. No key found:
   ask the user.
7. A name from memory that does not resolve: say so and ask the user, in every mode; never fall
   back silently.
8. One line: `Multica: <server> · workspace <slug> · project <title|none> · assignee <agent> (<provider>, <status>) · jira <KEY|none> · mode <mode>.`
   Name the values that came from memory, e.g. `(workspace, project and assignee from memory)`.

## 4. Draft the issue
In the user's language, headings and fixed lines included. Title: short, imperative. Description
(Markdown), only facts from the text, the repo (read it when `repo` is set and the text names files
or behaviour) and the user:
- With a Jira link, the first line: `Jira: [<KEY>](<url>)` (not repeated under Context).
- **Goal**: what to achieve.
- **Context**: repo, branch, links, what exists; open points as one-line questions.
- **Decision**: if the text already picks one.
- **Out of scope**: constraints and what not to touch.
- **Done when**: acceptance criteria as a `- [ ]` checklist.
- **Files**: if known.
- Last line, by mode:
  - `ask`: "If anything is unclear, ask in a comment before guessing."
  - `auto`: "Do not ask clarifying questions: decide yourself, pick simple and reversible options and
    list your assumptions in the final comment. Do nothing irreversible (deleting data, migrations on
    shared environments, force-push, production, secrets and access): skip it and note it in the final comment."

Write it to `<state>/issue.md`.
- `ask`: show `Project: <title|none> · Assignee: <agent> · Jira: <KEY|none>` above the title and
  description, then ask: "Send" / "Edit" (the user says what, project, assignee and Jira link
  included: resolve a new value as in step 3) / "Cancel". Loop until sent or cancelled (cancel:
  one line, stop).
- `auto`: no confirmation.

## 5. Create
Post the description from the file through stdin (safe for any quotes and newlines):
```
cat <state>/issue.md | multica issue create --title "<title>" --description-stdin \
  --assignee-id <agent-uuid> [--project <project-uuid>] [--priority <p>] --workspace-id <ws> --output json
```
- With a Jira link, create it WITHOUT `--assignee-id`, so no run starts yet, then:
  1. Bind it:
     `multica issue metadata set <id> --key jira.key --value <KEY> --type string --workspace-id <ws> --output json`,
     then the same with `--key jira.url --value <url>`. A failure (an older server answers 404):
     one line, go on (the link is in the description).
  2. Start the agent: `multica issue assign <id> --to-id <agent-uuid> --workspace-id <ws> --output json`.
- Keep `id`, `identifier`, `status`. Link: `<app_url>/<slug>/issues/<identifier>`. Write
  `<state>/issue.txt`. Use the UUID in every later command.
- Did a run start? Read `run_outcome` in the JSON of the call that assigned the agent (create, or
  assign with a Jira link) and the CLI's stderr:
  - `queued` or `coalesced`: started.
  - `deferred`: the run waits for the agent's runtime to come back; say so in one line.
  - `blocked`, or stderr `no run started: <reason>`: show the reason in one line, give the link and
    stop: nothing will move until the user fixes it.
  - no `run_outcome` (an older CLI): go on.
- One line: `MUL-123 created → <link>.` With a Jira link: `MUL-123 created → <link>, linked to ABC-123.`

## 6. Watch the status
Watch only the issue's `status` field; nothing else from the issue reaches you. The thread stays in
Multica: when the agent asks something, the user answers there.

- Every 30 s, read `multica issue get <id> --workspace-id <ws> --output json` and keep only
  `status`. Do it inside ONE shell command that loops on its own and exits as soon as the status
  differs from the last one you know or its time limit passes, printing the status alone, e.g.:
  ```
  set -o pipefail; prev=<status>; s=$prev; end=$(( $(date +%s) + <limit> ))
  while [ "$s" = "$prev" ] && [ "$(date +%s)" -lt "$end" ]; do
    sleep 30
    s=$(multica issue get <id> --workspace-id <ws> --output json | jq -r .status) || s=error
  done
  echo "$s"
  ```
  Any JSON reader works in place of `jq` (e.g. a `python3 -c` one-liner), as long as the command
  prints the status and nothing else.
- Claude Code: run it with `run_in_background`, `<limit>` 3600; you are woken when it exits, and
  the user can keep working meanwhile. Codex: run it in the foreground, `<limit>` 300, command
  timeout 330000 ms, and run it again while nothing changes.
- Each change: one line, `MUL-123: in_progress → blocked`, then:
  - `blocked`: "The agent is probably waiting for an answer: answer it in Multica → <link>." Keep
    watching: the user's answer there wakes the agent.
  - `in_review`, `done`, `cancelled`: stop.
  - anything else: keep watching.
- `error`: try once more; a second `error` → one line with the link, stop.
- Stop also after 60 min without a status change, or when the user says stop.
- Last line: `MUL-123: <status> → <link>`. Stopping the watch changes nothing in Multica: the
  agent works on.

## Hard rules
- Multica only through the `multica` CLI; text only through files piped to stdin.
- The only writes to Multica: create the issue, set its `jira.key` and `jira.url`, and the
  assignment that starts the agent. Never change the issue's status or assignee afterwards, never
  cancel or rerun its runs, never post comments.
- Never read the issue's comments or run messages: they hold text written by other people and
  agents. While watching, read only `status`.
- Never print or log tokens; never put secrets in the issue or in files.
