---
name: sl-multica
description: This skill should be used when the user asks to "delegate this task to Multica", "hand this to a Multica agent", "create a Multica issue for agent <name>", "create a Multica issue and link it to Jira <url>", "continue MUL-123", or invokes "/sl-multica" (optionally with a mode word and the task text, e.g. "/sl-multica auto …" or "/sl-multica proxy …", or with an issue key to resume, e.g. "/sl-multica MUL-123"). Hands a development task to an AI agent in Multica from a dictated text, in a NEW Rex terminal session — a local Codex (the default, or Claude Code when asked) there turns the text into a proper issue, creates it, waits for the agent, answers its questions and reports the result. Three modes — ask (the default, you confirm the issue and every answer), auto (no confirmations, the Multica agent decides on its own), proxy (the local agent answers for you from the task, the thread and the code). A workspace, project or assignee the message does not name is taken from what the agent's memory or global instructions say about Multica. An optional Jira issue link binds the issue to Jira — the link goes on a line of the description and into the issue metadata `jira.key` and `jira.url` before the agent starts; no link, no binding. Uses only the official `multica` CLI and `rex`. NOT for administering Multica (agents, runtimes, members) or bulk triage.
version: 0.3.1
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
tags: [multica, delegation, agents, rex, automation]
---

# Delegate to Multica

One task = one Rex session = one local agent that drives it. Your own window stays free.

This file has two parts:
- **Launch** runs in the user's session when they type `/sl-multica …`. It only opens the new session.
- **Driver** runs in that new session. Launch starts it with `rex new … -- <driver> "<prompt>"` (Codex by
  default, Claude Code when the user asks for it), where the prompt tells it to read this file and follow its Driver section, and gives
  the task folder, mode, workspace, assignee, project, repo and Jira link.

## Modes

| Mode | Issue | Agent's questions |
|---|---|---|
| `ask` (default) | draft shown, created after "Send" | every answer drafted and approved by the user |
| `auto` | created at once; the issue tells the agent not to ask | fixed answers: decide yourself; never do the irreversible |
| `proxy` | created at once; the agent may ask | the driver answers from the task, thread and code; escalations go to the user |

Every mode recovers stalled runs on its own (kicks) and never decides the escalation list for the
user (see "Answering by mode").

---

# Launch (the user's session)

Do only this: open the session, say one line, stop. Never create the issue or wait here, and never
follow, check or touch the new session afterwards: it drives and watches the task on its own.

1. **Parse** the user's message:
   - mode word at the start: `ask`, `auto` or `proxy`. None → `ask`.
   - `claude` or `codex` → the driver. Default `codex`:
     Claude Code drives only when the user asks for it. Read it as a launch word, like the mode;
     a task text that is about one of these tools does not pick the driver.
   - "agent: <name>" / "assignee: <name>" naming a Multica agent → assignee.
   - "project: <name>" → project. "workspace: <slug>" → workspace.
   - "repo: <path>" / a folder the task is about → repo (must exist).
     No repo: fine for `ask`/`auto`; for `proxy` say in one line that answers cannot rest on code.
   - "jira: <url>", or a Jira issue URL the message asks to link the issue to (e.g. "link it to
     Jira https://acme.atlassian.net/browse/ABC-123") → jira. A Jira URL cited only as background
     stays in the task text and links nothing. Only a full URL counts: a bare key gives no URL, and
     `/sl-multica ABC-123` means resume. No link → `none`: the issue is not bound to Jira.
   - The rest is the task text. Keep it VERBATIM (it is dictated; the driver formats it).
   - Workspace, project or assignee still unnamed: take what your memory or instructions (e.g. a
     global AGENTS.md or CLAUDE.md) say about the user's usual Multica workspace, project or agent,
     if they say anything, and mark that value `(from memory)`. Never guess one, and run no
     `multica` command to check it: the driver resolves and checks every name.
2. **Task folder** `<state>` (absolute paths everywhere, no `~` inside quotes):
   - New task: `$HOME/.skillsland/multica/tasks/<label>`, where `<label>` is a short Latin slug of the
     task plus the date, e.g. `csv-stream-1205` (taken: add `-2`). Write the task text VERBATIM to
     `<state>/task.md` with your file tool.
   - Resume, `/sl-multica MUL-123 [continue | <what to do now>]`: the folder whose `brief.md` starts with
     `# MUL-123:` (grep `$HOME/.skillsland/multica/tasks/*/brief.md`); none → `.../tasks/MUL-123`.
     `<label>` = `MUL-123`. If the user said more than "continue", write it to `<state>/request.md`.
3. **Prompt** for the new session, one line:
   `You drive a Multica task. Read <skill_dir>/SKILL.md and follow its Driver section. Task folder: <state>. Mode: <ask|auto|proxy>. Workspace: <slug|none>. Assignee: <name|none>. Project: <name|none>. Repo: <path|none>. Jira: <url|none>.`
   A value taken from memory gets ` (from memory)` after it, e.g. `Project: Platform (from memory).`
   No double quotes inside it, values included (it goes into a double-quoted shell argument).
   Resume: add `Issue: MUL-123.` `<skill_dir>` is the folder of this file.
4. **Open** the session in `<cwd>` = the repo, else `$HOME/.skillsland/multica` (a stable folder, so
   Claude Code asks "trust this folder?" once, not on every launch):
   ```
   # Codex (default), when `command -v dcodex` prints a path: use that absolute path as <dcodex>
   rex new <label> -c <cwd> --window driver --json -- <dcodex> -C <cwd> "<prompt>"
   # Codex, when there is no `dcodex`
   rex new <label> -c <cwd> --window driver --json -- codex -C <cwd> -s workspace-write -a never \
     -c sandbox_workspace_write.network_access=true --add-dir <state> "<prompt>"
   # Claude (only when the user asked for it)
   rex new <label> -c <cwd> --window driver --json -- claude "<prompt>" \
     --permission-mode acceptEdits \
     --allowedTools "Bash(multica:*)" "Bash(python3 <skill_dir>/scripts/mc_await.py:*)" "Bash(cat:*)" "Bash(rex:*)" Read Grep Glob \
     --add-dir <skill_dir> <state>
   ```
   `dcodex` is the user's own wrapper, `exec codex --dangerously-bypass-approvals-and-sandbox "$@"`:
   Codex with no approval prompts and no sandbox. Having it on PATH is the user's choice to run the
   driver that way; without it the driver stays in the sandbox (second form).
   Only if the user asked to skip all permission checks: Claude `--dangerously-skip-permissions`
   in place of `--permission-mode … --allowedTools …` (keep `--add-dir`); Codex without `dcodex`
   `--dangerously-bypass-approvals-and-sandbox` in place of `-s … -a … -c …`.
5. `ask` mode: show the session in the app, `rex do session.select session_id=<.session_id>`
   (ignore a failure).
6. Tell the user ONE line in their language, e.g.
   `Opened Rex session csv-stream-1205 (Codex, mode ask): the issue draft and everything after it will be there.`
   With a Jira link, name its key, e.g. `(Codex, mode ask, linked to ABC-123)`. If step 5 failed in `ask` mode, add "switch to it in the Rex sidebar".
7. **Stop.** End your turn: the skill is done in this session. Do NOT, now or later in this session:
   - read, capture or wait on the new session's output (no `rex` reads or waits on it);
   - poll it or check that the driver started;
   - answer its prompts (e.g. Claude Code's "trust this folder?": the user does that there);
   - run `mc_await.py` or any `multica` command here.

   If the user later asks about the task here, point them to that session, or to
   `/sl-multica MUL-123 status` to open a fresh one if it died.

---

# Driver (the new session)

You are the brain; the official `multica` CLI is the only thing that talks to Multica. Never call
the HTTP API, never post by other means. `scripts/mc_await.py` is your waiting primitive.

How a Multica agent asks (details in `references/reply-loop.md`): it cannot pause. It posts ONE
comment with its question (often also sets `blocked`) and its run ENDS. A reply under that comment,
or a top-level comment on an issue assigned to it, starts a new run that usually resumes its session.

## Paths and state
- `<skill_dir>`: the folder of this SKILL.md (from the launch prompt). `<state>`: the task folder
  from the launch prompt. Always use them as ABSOLUTE paths: the permission allowlist matches
  `python3 <skill_dir>/scripts/mc_await.py` exactly.
- The launch prompt gives `mode`, workspace, assignee, project, repo, the Jira link and, on a
  resume, the key.
  Where it names a value it wins over `brief.md`; on a resume the workspace is the exception (D0).
- `<ws>`: the workspace UUID, found in D0. Pass `--workspace-id <ws>` to EVERY `multica` command and
  every `mc_await.py` call of this session, the ones quoted in this file and in the references
  included: the CLI's own default workspace may change while the task runs.
- `<state>/task.md`: the user's dictated text (absent on a resume by key).
- `<state>/request.md`: on a resume, what the user asked for now (optional).
- You write: `issue.md` (the description), `issue.txt` (line 1 identifier, line 2 uuid, line 3 link),
  `brief.md`, `replies/NNN.md` (every comment you post), `report.md` (at the end).
- `brief.md`:
  ```
  # MUL-123: <title>
  - issue: <uuid>
  - server: <server url>
  - workspace: <slug> (<uuid>)
  - project: <title> (<uuid>), or none
  - assignee: <agent name> (<uuid>)
  - jira: <KEY> (<url>), or none
  - mode: ask, max_turns: 8
  - repo: <path or none>
  - created: <YYYY-MM-DD>

  ## Plan
  <the user's request in their words (verbatim if short) and how they want it driven>

  ## Standing instructions
  - <date>: <a lasting instruction from this session, e.g. "switched to auto">
  ```
  Never put secrets in any file here.

## Harness branches
- **Asking the user**: Claude Code → `AskUserQuestion`; Codex → a short numbered list in chat, wait
  for the reply.
- **Waiting**: `python3 <skill_dir>/scripts/mc_await.py …`. Claude Code: `run_in_background` with
  `--timeout 3600` (you are woken when it exits). Codex: foreground `--timeout 300` with the command
  timeout at 330000 ms.
- **Output**: plain text in the user's language (the language of `task.md` and of their messages),
  short lines. The lines quoted in this file are examples in English: say them in that language.
- **Resume hint** (whenever you stop before done): "In the session with the skill: `/sl-multica MUL-123 continue`".

## How to post
Write the text to a file with your file tool, then pipe it (works with any quotes and newlines):
```
cat <state>/issue.md | multica issue create --title "<title>" --description-stdin \
  --assignee-id <agent-uuid> [--project <project-uuid>] [--priority <p>] --workspace-id <ws> --output json
# with a Jira link: the same, without --assignee-id (D2 assigns after the metadata is set)
cat <state>/replies/003.md | multica issue comment add <issue-uuid> --parent <comment-id> --content-stdin --workspace-id <ws> --output json
```
Never start a comment with `/note`; never include `@all` or any `mention://member/…` link (they stop
the agent from being woken); never include secrets.

## D0: Preflight
Commands and JSON fields: `references/cli-usage.md`.
1. Take the values from the launch prompt and read `task.md`. If `brief.md` exists, or the prompt
   names a key ("Issue: MUL-123"), this is a resume: settle only the workspace (steps 2–5; the one
   in `brief.md` comes before every other source: take its UUID, or resolve its slug as in step 5),
   then go to "Resume". The issue already has its project and assignee.
2. `command -v multica` missing: STOP and tell the user to install and log in
   (`brew install multica-ai/tap/multica`, then `multica login`).
3. `multica user profile get --output json` → `me` = `.id`. `multica config show` → `app_url`.
4. Workspace, assignee and project, each by the first that names it: the user (a prompt value without
   `(from memory)`, or the task text); a `(from memory)` value in the prompt; what your own memory or
   instructions say about the user's usual Multica workspace, project or agent (count it as from
   memory too). Never guess one. These are names: resolve each in steps 5–7. A name from memory that
   does not resolve: say so and ask the user, in EVERY mode; never fall back silently.
5. Workspace: named → `multica workspace get <name> --output json` (takes a UUID, slug or UUID
   prefix; failing that, match `.name` or `.slug` in `multica workspace list --output json`, case
   ignored). Not named → `multica workspace get --output json` (the CLI's default). Either way
   `<ws>` = `.id`, `slug` = `.slug`.
6. Assignee: the name, matched in `multica agent list --output json`. Nothing named: the only agent
   whose runtime is `online` (`multica runtime list --output json`). Several fit, or none: ask the
   user, in EVERY mode (it chooses who works, it is not an answer to the agent). Warn if its runtime
   is not `online`.
7. Project: named → `multica project list --search "<name>" --output json` (a JSON array): the one
   whose `title` equals the name, case ignored, else the only partial match; none or several: ask the
   user, in EVERY mode (it chooses where the issue goes). Keep its `id`: `issue create --project`
   takes the UUID, never the title. Not named → no project.
8. Jira: `none` → no binding, skip it everywhere below. A URL → the key is the segment after
   `/browse/`, else the `selectedIssue=` query value, else the last `[A-Z][A-Z0-9_]*-[0-9]+` in the
   URL. No key found: ask the user, in EVERY mode (it decides what the issue is bound to).
9. One line: `Multica: <user> @ <server>, workspace <slug>, project <title|none>, assignee <agent> (<provider>, <status>), jira <KEY|none>, mode <mode>.`
   Name the values that came from memory, e.g. `(workspace, project and assignee from memory)`.

## D1: Draft the issue
In the user's language, headings and fixed lines included. Title: short, imperative. Description (Markdown), only facts from the text,
the repo (read it when `repo` is set and the text names files or behaviour) and the user:
- With a Jira link, the first line: `Jira: [<KEY>](<url>)` (not repeated under Context).
- **Goal**: what to achieve.
- **Context**: repo, branch, links, what exists; open points as one-line questions.
- **Decision**: if the text already picks one.
- **Out of scope**: constraints and what not to touch.
- **Done when**: acceptance criteria as a `- [ ]` checklist.
- **Files**: if known.
- Last line, by mode:
  - `ask`, `proxy`: "If anything is unclear, ask in a comment before guessing."
  - `auto`: "Do not ask clarifying questions: decide yourself, pick simple and reversible options and
    list your assumptions in the final comment. Do nothing irreversible (deleting data, migrations on
    shared environments, force-push, production, secrets and access): skip it and note it in the final comment."

Write it to `<state>/issue.md`.
- `ask`: show `Project: <title|none> · Assignee: <agent> · Jira: <KEY|none>` above the title and
  description, then ask: "Send" / "Edit" (the user says what, project, assignee and Jira link
  included: resolve a new value as in D0) /
  "Cancel". Loop until sent or cancelled (cancel: write `report.md` "cancelled", stop).
- `auto`, `proxy`: no confirmation.

## D2: Create
- Post it (How to post). Keep `id`, `identifier`, `status`, `created_at`. Link:
  `<app_url>/<slug>/issues/<identifier>`. Use the UUID in every later command.
- Write `issue.txt` and `brief.md`. Rename this Rex session: `rex session rename "<identifier>"`
  (ignore a failure).
- With a Jira link (the issue was created unassigned, so no run has started yet):
  1. Bind it:
     `multica issue metadata set <id> --key jira.key --value <KEY> --type string --workspace-id <ws> --output json`,
     then the same with `--key jira.url --value <url>`. A failure (an older server answers 404):
     one line, go on (the link is in the description) and note it in the report.
  2. Start the executor: `multica issue assign <id> --to-id <agent-uuid> --workspace-id <ws> --output json`.
     If it prints `no run started: …`, show that reason.
- `multica issue runs <id> --active --output json` must be non-empty; if empty, warn (no runtime or
  no permission) and ask how to proceed.
- One line: `MUL-123 created → <link>. Driving it in mode <mode>.` With a Jira link:
  `MUL-123 created → <link>, linked to ABC-123. Driving it in mode <mode>.`
- Loop state: `cursor = created_at`, `last_status = status`, `turns = 0`, `kicks = 0`.

## D3: The loop
Full detail: `references/reply-loop.md`. Each iteration:
1. Re-read the mode from the user's latest message in THIS session: "switch to auto" → `auto`;
   "answer for me" / "switch to proxy" → `proxy`; "let me approve" / "switch to ask" → `ask` (match
   the meaning, in any language). It takes effect now; add a line to "Standing instructions".
2. Wait: `python3 <skill_dir>/scripts/mc_await.py --issue <id> --cursor <cursor> --me <me> --last-status <last_status> --workspace-id <ws> --timeout <T>`.
3. `"ok": false` → act on `error.code` (`references/cli-usage.md`); never loop blindly.
4. Always `cursor = result.cursor`, `last_status = result.issue.status`.
5. By `result.reason`:
   - `agent_turn_ended`: classify `new_comments` (`references/reply-loop.md` "Classifying"):
     question/blocker → "Answering by mode"; ready for review/done → Step 4 (answer a trailing
     question first); progress → one line, keep waiting; another person's comment → show it, do not
     answer it. A real agent comment resets `kicks = 0`.
   - `run_failed`, `run_stuck`, `run_completed_silent`: kick (`references/reply-loop.md` "Kicks"),
     automatic in every mode, one line per kick.
   - `status_changed`: Step 4.
   - `timeout`: one-line heartbeat, wait again. `new_comments` on a timeout belong to a turn still
     running: do not answer them yet.

## Answering by mode
One answer per agent turn, covering all its questions (numbered if the agent numbered them). Write
it to `<state>/replies/NNN.md`, post it as a reply under the agent's comment (How to post), then
check a run was queued (`multica issue runs <id> --active --output json`). Not queued: re-post once
with `[@<Agent Name>](mention://agent/<agent-uuid>)`, then `multica issue rerun-task <run-id> --issue <id>`
(older CLIs: `multica issue rerun <id>`). `turns += 1`. While a limit wait is on, hold every post
until the reset.

**Escalation list** (all modes): secrets, credentials, access; destructive or irreversible actions
(dropping data, force-push, deleting branches or resources, migrations on shared environments,
production); scope, architecture or product decisions the task and code do not settle; new
dependencies with cost or licensing impact; anything you would be guessing. The Multica agent runs
unattended, so an answer is an instruction it will carry out.

- **`ask`**: draft a grounded answer (in this order: what the user said, the task and its criteria,
  the thread, the code in `repo`; read the files). Show a card:
  ```
  MUL-123 · the agent asks: "<the question, short>"
  Draft: "<answer>"
  Based on: <criterion / comment / file>
  ```
  Options: "Send" / "I'll answer" (take the user's next message as the answer, in their words) /
  "Let it decide" (post the `auto` answer below). Free text = edits to the draft: apply, show again.
  Cannot ground it: show the question without a draft and ask the user.
- **`proxy`**: draft the same grounded answer and post it without asking; tell the user one line
  (`MUL-123: answered "…"`). Escalation list hit, or cannot ground it: do NOT post; ask the user as in
  `ask`, and flag this tab: `rex do client.tab.unread block_id="$REX_BLOCK"` (ignore a failure).
  `turns >= max_turns` (8) → Step 4.
- **`auto`**: post without asking, one line to the user:
  - escalation list hit: "Don't do this. Leave it as is and note it in the final comment; I'll decide."
  - anything else: "Decide yourself: pick the simplest reversible option and note the assumption in the final comment."
  - the agent repeats a question after this answer, or `turns >= max_turns` (8) → Step 4.

## Step 4: Stop and report
Stop when: the issue is `in_review` or `done` and the last agent comment asks nothing; `max_turns`
in `auto`/`proxy`; the kick budget is spent, a `config` failure, or the same failure right after a
kick; the executor's limit resets more than 6 h away; the agent repeats a question after your answer;
three timeouts in a row with nothing in flight and nothing new; the user says stop.

Report in plain text and write the same to `<state>/report.md`:
- the link, final status, the agent's last comment in two lines;
- the Jira key, if linked, and whether setting its metadata failed;
- PRs: `multica issue pull-requests <id> --output json`; usage: `multica issue usage <id> --output json`;
- in `auto`/`proxy`: every answer you posted on the user's behalf (from `replies/`), one line each;
- open questions and anything the agent marked as skipped.

Flag this tab (`rex do client.tab.unread block_id="$REX_BLOCK"`, ignore a failure). Offer next
steps: `multica issue status <id> done`, "send back with changes" (a comment, back to D3), or leave it in
review. Not done: end with the resume hint.

## Control phrases (in this session, any time; match the meaning, in any language)
- "status" / "check": `multica issue get <id> --output json` + `multica issue runs <id> --output json`; one or two lines.
- "kick": kick now (`references/reply-loop.md` "Kicks").
- "what is it doing": `multica issue run-messages <run-id> --since <seq> --output json`, last few entries, truncated.
- "stop": `multica issue cancel-task <run-id> --issue <id> --output json`.
- "reassign to <name>": `multica issue assign <id> --to "<name>"`.
- mode words: see D3.1.

## Resume
Typically after this session or its predecessor died. Never answer twice.
1. Preflight (D0, the resume steps).
2. Read `brief.md` and `issue.txt`. No brief (only a key in the prompt, the issue made elsewhere):
   `multica issue get <key> --output json`, take the mode from the prompt, the assignee and
   project from the issue (`assignee_id`, `project_id`) and the Jira link from its `metadata`
   (`jira.key`, `jira.url`; absent → none), write `issue.txt` and `brief.md`. Not found (exit 4): it may live in another workspace; name the one you looked in and
   ask. Rename the Rex session to the key either way.
3. Snapshot: `python3 <skill_dir>/scripts/mc_await.py --issue <id> --me <me> --workspace-id <ws> --timeout 0` (no
   cursor: the whole history). `turns = self_comment_count`, `kicks = 0`.
4. One line on where things stand, then the first match:
   - `brief.md` has a Jira link and names an assignee, the issue has none and `latest_run` is
     null → D2 stopped before the executor started: finish its Jira steps (setting the metadata
     again is harmless), then continue D3.
   - `stuck` set → kick (`run_stuck`).
   - `active_runs` non-empty → a turn is running: continue D3 with `cursor = result.seen_cursor`.
   - the newest agent item in `new_comments` is newer than `last_self_comment` (or there is none) →
     the agent waits for you: "Answering by mode".
   - `failure` set → kick by `failure.class`; but if `last_self_comment` is newer than
     `latest_run.completed_at`, your kick was posted and woke nothing: `rerun-task` instead.
   - your comment is the newest and nothing is in flight → resume comment (or the nudge).
   - `in_review`/`done` and nothing asked → Step 4.

   Then continue D3 with `cursor = result.cursor` (unless noted).
5. `<state>/request.md` exists: it is what the user wants now ("send back with changes: …", "status",
   "stop"). Do that instead of step 4, using the snapshot as context, and add a lasting instruction
   from it to "Standing instructions".

## Hard rules
- Multica only through the `multica` CLI and `mc_await.py`; text only through files piped to stdin.
- Never print or log tokens; never paste secrets into comments or files.
- Do not change the issue's status or assignee unless the user asked. D2's assignment after the
  Jira metadata is part of creating the issue, not a change.
- The escalation list holds in every mode; when in doubt, ask the user.
