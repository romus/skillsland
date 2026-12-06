# The reply / interaction loop

> Mode names in this file map to the skill's modes: **semi-auto** = `ask`,
> **full-auto** = `proxy`. The third mode, `auto`, is defined in SKILL.md
> ("Answering by mode"); it shares the kicks, budget and termination rules below. Post comments the
> way SKILL.md "How to post" says (a file piped to `--content-stdin`). For "rerun" use
> `multica issue rerun-task <run-id> --issue <id> --fresh` (older CLIs: `multica issue rerun <id>`).

## How a Multica agent talks to you
- An agent cannot stop and wait for input. When it needs you, it posts ONE comment and its run
  ENDS. The runtime brief tells every provider to do this. It usually sets the issue to `blocked`
  too, but don't rely on the status alone.
- Claude Code runs there with `AskUserQuestion` disabled. For Codex, any interactive request other
  than approvals fails the turn; you see that as `run_failed`.
- When a run fails and Multica does not retry it, Multica itself posts the error as a comment by the
  agent with `type: system`. That is a failure notice, not the agent talking: mc_await leaves it out
  of `new_comments` (it is in `system_comments`) and reports `run_failed`.
- The first run is started by the assignment, so its comment is top-level. Every later run is
  started by a comment and must reply inside that comment's thread. The conversation therefore
  becomes one thread:

  ```
  agent Q1 (top-level) -> your A1 (parent Q1) -> agent Q2 or result (parent A1)
      -> your A2 (parent Q2) -> ...
  ```
- Your reply starts a new run. It sees your text as `[NEW COMMENT]` and usually resumes the agent's
  previous session: Claude via `--resume`, Codex via its per-issue session store. The agent sets
  `in_progress` again itself.

## Loop skeleton
```
cursor = issue.created_at; last_status = issue.status; turns = 0; kicks = 0; idle = 0
write the brief
loop:
    mode = latest mode from the user's messages
    r = mc_await --issue ID --cursor cursor --me ME --last-status last_status --timeout T
    if not r.ok: handle r.error.code (cli-usage.md) and stop or retry deliberately
    cursor, last_status = r.cursor, r.issue.status
    if r.reason == "timeout":
        heartbeat(r); idle = idle + 1 if not r.active_runs else 0
        if idle >= 3: STOP("nothing is running and nothing new")
        continue
    idle = 0
    if r.reason == "agent_turn_ended":
        kicks = 0
        kinds = classify(r.new_comments, r.issue.status)
        if "question" in kinds:
            if escalation_needed(question): ask the user, post their answer
            else: draft = compose(...); semi-auto: approve/edit then post; full-auto: post
            (hold the post until the reset if r.failure.class == "limit")
            verify a run is queued; turns += 1
            if mode == full-auto and turns >= max_turns: STOP("max turns")
        elif "done" in kinds: STOP("ready for review")
        else: report the info; continue
    elif r.reason in ("run_failed", "run_stuck", "run_completed_silent"):
        kick(r)                      # see "Kicks"; automatic in both modes
        if budget spent: STOP("kicks did not help")
    elif r.reason == "status_changed": STOP("moved to " + r.issue.status)
```

## Classifying the agent's comment
Read the whole comment and the issue status together:
- **question / blocker**: explicit questions ("Should I...?", "Which...?"), options to pick from,
  "I need", "blocked on", "waiting for", missing access or credentials, or a `blocked` status.
  One comment often mixes a progress report with questions; any open question makes it this kind.
- **ready for review / done**: `in_review` or `done` status, "done", "implemented", "opened PR",
  a PR or MR link, a summary of changes, no open question.
  - "Done. Should I also do X?" is both. Answer the question (usually "no, keep scope") and still
    finish.
- **info / progress** (`type: progress_update`, or a report without a question while the issue
  stays `in_progress`): report and keep waiting. If the run has ended, `run_completed_silent` or
  `agent_turn_ended` with no question means the agent stopped without finishing. Ask it for a
  status (full-auto) or ask the user (semi-auto).

## Composing an answer
- Ground every answer in, in this order:
  1. what the user told you in this session;
  2. the original task and its acceptance criteria;
  3. the thread so far;
  4. the code in `context_dirs`.

  Read the relevant files before answering code questions.
- Be decisive and specific: pick one option, name files, functions, commands and versions. Say
  what is out of scope. Keep it short. Use the user's voice (you post as the user); no "as an AI".
- If the agent asked several questions, answer them all in one comment, numbered.
- Never: start with `/note`; mention `@all` or any member (`mention://member/...`); paste secrets.
  An agent mention `[@Name](mention://agent/<uuid>)` is only needed as a fallback when a plain reply
  did not queue a run.
- If you cannot ground the answer, don't guess: escalate.

## Escalation (even in full-auto)
Ask the user instead of answering when the question involves:
- secrets, credentials, tokens, or access to systems;
- destructive or irreversible actions: deleting or dropping data, force-push, deleting branches or
  resources, running migrations on shared environments, production deploys;
- scope changes, new dependencies with licensing or cost impact, architecture or product decisions
  not settled by the task or code;
- anything where you would be guessing.

The executor runs unattended (bypassed permissions or auto-approval), so an answer is an
instruction it will carry out.

## Kicks
A kick gets a stalled executor moving again. It is recovery, not an answer, so it happens
automatically in both modes: post it without asking, even in semi-auto, and tell the user one line
per kick ("MUL-123: run failed (runtime restarted), kicked it."). Only answers to the agent's
questions go through approval in semi-auto.

### The three moves
- **Resume comment** (the default). A top-level comment on the issue wakes the assignee, and the new
  run usually resumes the agent's previous session, with all its context:
  ```
  Your previous run stopped before finishing (<cause in a few words>). Continue from where you left
  off. If you need something from me, ask in a comment.
  ```
  Post it with `--content-stdin`, like any comment. Then check `multica issue runs <id> --active
  --output json` is non-empty. If it is empty, fall back to `multica issue rerun <id>`.
- **Rerun**: `multica issue rerun <id> --output json`. It starts a FRESH session: the agent re-reads
  the issue and its comments but loses its working memory. Use it only when the session itself is
  broken (class `session`) or a resume comment did not queue a run. It cancels queued runs but
  never a running one.
- **Cancel, then resume comment**: `multica issue cancel-task <run-id> --issue <id> --output json`,
  then the resume comment ("I stopped your previous run: no output for 70 min."). Use it for a run
  stuck `running`. The cancelled run is not reported back to you.

### What to do
| mc_await result | move |
|---|---|
| `run_failed`, `failure.class` `limit` | wait for the reset, then resume comment |
| `run_failed`, `transient` | resume comment |
| `run_failed`, `session` | rerun |
| `run_failed`, `config` | no kick: show `failure.reason` + `failure.message`, stop |
| `run_failed`, `cancelled` | ask the user (someone else cancelled it) |
| `run_failed`, `unknown` | one resume comment, then escalate |
| `run_stuck`, phase `running` | cancel, then resume comment |
| `run_stuck`, phase `queued` | no kick: tell the user about the runtime, keep waiting |
| `run_completed_silent` | nudge: "Please post a short status: what is done, what is left, and any question for me." |

(A table is fine here: this is for you, not for the user's terminal.)

Notes:
- **Limits.** Multica classifies the executor's usage and rate limits
  (`agent_error.provider_quota_limit`, `agent_error.provider_capacity_or_rate_limit`) but never
  retries them and never reads the reset time. mc_await reads it from the provider's text
  (`failure.resets_at`, UTC). A wall-clock time without a zone is read in your local zone, so the
  guess can be off by the zone difference between the machines; if the next run hits the limit
  again, just wait again. Wait until `resets_at` + 2 min. When it is `null`: 15 min, then 30, then
  60. During the wait:
  - keep calling mc_await with `--timeout` = the time left (capped by the harness), so a new comment
    or a status change is still handled; the reported run is not reported again;
  - post nothing, answers included: a run started now fails on the same limit. In semi-auto you may
    still get a draft approved and post it at the reset;
  - tell the user once: "MUL-123: executor hit its limit, resets 15:02. I'll kick it then."
- **Stuck in the queue** (`stuck.phase` `queued`, default after 15 min): no runtime is taking the
  run. `stuck.runtime.online` false: the Multica daemon on `stuck.runtime.name` is down (the server
  waits up to 3 h before failing the run). Tell the user to start it on that machine, or offer to
  reassign (`multica issue assign <id> --to "<agent>"`). `online` true: the runtime is busy with
  other tasks; say so. A kick would only queue another run behind it.
- **Stuck running** (`stuck.phase` `running`, default after 60 min without any output): a hung
  process or a lost daemon. Multica's own idle watchdog would end it only after 2 h. The brief can
  raise `stall_after` for agents that run long silent builds.
- **Agent tried to ask interactively** (the turn failed right after a question-like message):
  append "If you need something from me, ask it in a comment." to the resume comment.

### Budget
- `kicks += 1` per kick; any real agent comment resets it. At most 3 kicks without agent progress,
  then stop and report.
- The same failure class right after your kick: escalate to the user instead of kicking again
  (limit waits excepted, below).
- At most 3 limit waits in a row. A reset more than 6 h away (e.g. a weekly limit): stop, tell the
  user when it resets, and give the resume hint.

## Termination
Stop, then summarize (SKILL.md Step 4), when any of these holds:
1. **Done**: `in_review` or `done`, and the last agent comment asks nothing.
2. **max_turns** reached (full-auto).
3. **Kicks did not help**: the budget is spent, a `config` failure, or the same failure right after
   a kick.
4. **Long limit**: the executor's limit resets more than 6 h from now.
5. **Idle**: three timeouts in a row with no run in flight and nothing new.
6. **No progress**: the agent repeats the same question after your answer. Show the user both
   rounds.
7. **Status changed** by someone else to `done` or `cancelled`.
8. **User interrupt.**

Unless the issue is done, end with the resume hint (SKILL.md, Harness branches).

## Semi-auto vs full-auto
- **semi-auto** (default): you draft every answer, and post only after the user approves or edits
  it. Kicks (resume comment, nudge, rerun, cancel of a stuck run) do not need approval.
- **full-auto**: you post answers directly, tell the user one line per action, and respect
  `max_turns` and the escalation list.
- Both modes share the kick budget and the escalation list.
- Switching mid-run: re-read the user's latest instruction at the top of every iteration. "switch to
  full-auto" or "switch to proxy" means stop asking from the next iteration. "let me approve" or
  "switch to ask" means go back to drafts (match the meaning, in any language). No restart needed: the issue, cursor and counters carry over.

## Long waits
Agent turns can take minutes to hours, and a limit wait can take hours more.
- In Claude Code, run mc_await in the background with `--timeout 3600` (or the time left until a
  reset, if shorter): you are woken when it returns.
- In Codex, loop foreground calls within the command timeout. Each loop costs a turn of your own
  limits: before a wait longer than ~1 h, offer to end the session and resume after it.

Heartbeats should be one line, e.g. `MUL-123: running for 14 min (codex), no questions yet.` A run
that stays queued is reported by mc_await as `run_stuck` (see Kicks).

## Your own session dies
When your (or the user's) limits run out, the session just ends; there is nothing to save first.
The brief was written at creation, Multica holds the rest, and every step is safe to interrupt: a
new session resumes from a snapshot (SKILL.md "Resume") and sees whether your last answer or kick
was posted and whether it woke the agent.
