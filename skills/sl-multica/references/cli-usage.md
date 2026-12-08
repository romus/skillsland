# `multica` CLI usage for sl-multica

> Two notes on top of the reference below (December 2026 docs).
> `multica issue rerun <id>` is deprecated; prefer `multica issue rerun-task <run-id> --issue <id>
> [--fresh] --output json` and fall back to `issue rerun` only if the CLI does not know `rerun-task`.
> This skill posts text from a file: `cat <file> | multica ... --description-stdin|--content-stdin`
> (same as the `printf ... |` examples below, but safe for any quoting).

Verified against multica-ai/multica `main` (September 2026). The CLI is a thin client over the
Multica REST API (`Authorization: Bearer mul_...`, workspace in `X-Workspace-ID`); you never need
the API directly.

## Global flags, output, exit codes
- Global flags (anywhere after the command): `--profile <name>`, `--workspace-id <uuid>`
  (or env `MULTICA_WORKSPACE_ID`), `--server-url <url>`, `--debug` (full error chain on stderr).
- The workspace: `--workspace-id`, then `MULTICA_WORKSPACE_ID`, then the profile's default (set by
  `multica workspace switch`). The flag and the env take the UUID only (sent as is): turn a slug into
  it with `multica workspace get <slug>`.
- JSON output: pass `--output json` wherever it is shown below. Several commands default to a
  table, so always pass it.
- Exit codes: `0` ok, `1` other, `2` network (timeout, DNS, refused, TLS), `3` auth (401/403:
  run `multica login`), `4` not found, `5` validation (400/422; the server's message is shown).
- Timeouts: `MULTICA_HTTP_TIMEOUT` (default 30s) per request.

## Identity and setup
```
multica version
multica auth status                          # stderr: "Server: <url>" / "User: <name> (<email>)" / "Token: <prefix>"
multica config show                          # stdout lines: "server_url: ...", "app_url: ...", "workspace_id: ..."
multica user profile get --output json       # /api/me: {"id","name","email",...}   -> me = .id
multica workspace get [<id|slug|prefix>] --output json   # no argument: the default workspace: {"id","name","slug",...}
multica workspace list --output json         # all your workspaces: [{"id","name","slug",...}]
multica workspace switch <id|slug|prefix>    # sets the profile's default workspace (verifies access)
multica agent list --output json             # [{"id","name","runtime_id","runtime_bound","runtime_availability","status","model",...}]
multica agent get <agent-id> --output json
multica runtime list --output json           # [{"id","name","provider","status","last_seen_at","runtime_mode"}]
```
The executor's provider (claude, codex, ...) is the `provider` of the agent's runtime
(`agent.runtime_id` matched with `runtime.id`). `runtime_bound: false` means the agent has no
runtime at all; `runtime.status` other than `online` means runs will wait in `queued`. The daemon
heartbeats about every 15 s; the server treats a runtime silent for 150 s as offline.

## Issues
```
printf '%s' "$DESCRIPTION" | multica issue create --title "$TITLE" --description-stdin \
  --assignee-id <agent-uuid> [--project <id>] [--priority urgent|high|medium|low|none] --output json
multica issue get <id-or-KEY> --output json
multica issue status <id> <status> [--no-start]
multica issue assign <id> --to "<name>" | --to-id <uuid> [--no-start]
multica issue rerun <id> --output json               # re-enqueue the current agent assignment as a fresh run
multica issue pull-requests <id> --output json
multica issue usage <id> --output json               # token totals across all runs
```
- `--project` takes the project's UUID or a UUID prefix, never its title. Find it by title:
  ```
  multica project list [--search <text>] --output json   # a JSON array: [{"id","title","status","archived_at",...}]
  ```
  `--search` keeps projects whose title contains the text (case ignored); archived projects are
  left out. Creating an issue in an archived project fails with the `multica project restore` command.
- The issue object: `id`, `identifier` (e.g. `MUL-123`), `number`, `title`, `description`,
  `status`, `status_category`, `priority`, `assignee_type`, `assignee_id`, `project_id`, `metadata`,
  `created_at`, `updated_at`, ...
- `issue create` has no `--no-start`. To set something up before the agent's first run, create the
  issue without an assignee, then `multica issue assign <id> --to-id <agent-uuid> --output json`:
  that assignment starts the run. When a write starts no run, the CLI prints
  `no run started: <reason>` to stderr (e.g. backlog status, runtime offline); the JSON carries
  `run_outcome` = `{"status": "queued" | "coalesced" | "deferred" | "blocked", "reason_code"}`.
- `<id>` accepts the UUID or the key (`MUL-123`). A key costs an extra lookup request on every call
  and a full UUID does not, so use the UUID in commands and show the key to the user. mc_await
  switches to the UUID by itself.
- Statuses: `backlog`, `todo`, `in_progress`, `in_review`, `blocked`, `done`, `cancelled`, plus
  workspace-defined ones. `status_category` is one of `unstarted`, `started`, `done`, `closed`.
- Assigning an agent (on create or `assign`) starts a run unless `--no-start` is given.
- `--description-file` / `--content-file` must be inside the current directory (otherwise add
  `--allow-external-file`). Prefer stdin.
- Web link: `<app_url>/<workspace-slug>/issues/<identifier>`.

## Issue metadata
A flat key-value map on each issue. Agents read it when a run starts (`metadata list`).
```
multica issue metadata list <id> --output json                  # {"jira.key": "ABC-123", ...}
multica issue metadata get <id> --key <k> --output json
multica issue metadata set <id> --key <k> --value <v> [--type string|number|bool] --output json
multica issue metadata delete <id> --key <k> --output json
```
- Keys match `^[a-zA-Z_][a-zA-Z0-9_.-]{0,63}$` (`jira.key`, `jira.url` are fine). Values are
  primitives only (string, number, bool); at most 50 keys and 8 KB per issue.
- Without `--type` the value is JSON-sniffed (`42` becomes a number, `true` a bool). Pass
  `--type string` for keys and URLs.
- `set` is a PUT: setting the same value again changes nothing.
- A server older than the metadata feature answers 404. `metadata list` then prints `{}`; `set`
  fails.

## Comments
```
multica issue comment list <id> --since <RFC3339> --output json
printf '%s' "$TEXT" | multica issue comment add <id> [--parent <comment-id>] --content-stdin --output json
```
- List: a flat array, oldest first: `id`, `parent_id`, `author_type` (`member` | `agent`),
  `author_id`, `type` (`comment` | `progress_update` | `system`), `content`, `source_task_id` (the
  run that posted it), `created_at`, `updated_at`, `deleted_at` (only on tombstones),
  `attachments`, `reactions`.
- Comments the server writes on the agent's behalf (author = the agent):
  - `type: system`: a run failed and will not be retried; the content is the run's error.
  - `type: comment` with the run's final output: a run completed without the agent commenting.
    This can be a provider's limit notice ("You've hit your limit · resets 3pm").
- `created_at` is second-precision, while `--since` filters `created_at > since` at full precision.
  mc_await handles this with its cursor; don't hand-roll `--since` polling.
- Without `--since` the default list folds resolved threads; add `--full` to get them verbatim.

**What a comment triggers** (server rules, same for every agent provider):
- Wakes an agent:
  - a reply whose parent is that agent's comment;
  - a top-level comment on an issue assigned to an agent (wakes the assignee);
  - an explicit agent mention `[@Name](mention://agent/<agent-uuid>)` (the id must be a UUID).
- This works in any issue status (`blocked`, `in_review`, even `done`).
- Wakes nobody:
  - content starting with `/note`;
  - comments containing `@all`;
  - comments containing any member mention `mention://member/<uuid>`: a member mention switches
    implicit routing off.
- Your comments count as a person's only when posted with your own token. From inside a Multica
  task (`MULTICA_TOKEN=mat_...`) they are authored by the agent and route nowhere.
- A comment that arrives while a run is still `queued` is merged into that run. One that arrives
  while it is `running` goes to the next run.
- A run started by a comment must answer in that comment's thread. So after your reply, the agent's
  next message arrives as a nested reply (`parent_id` = your comment).

## Runs (executions)
```
multica issue runs <id> --active --output json       # in flight: queued | dispatched | running | waiting_local_directory
multica issue runs <id> --output json                # all runs, newest first
multica issue run-messages <run-id> [--since <seq>] --output json
multica issue cancel-task <run-id> --issue <id> --output json
```
- Run fields: `id`, `agent_id`, `runtime_id`, `status`, `created_at`, `started_at`,
  `completed_at`, `failure_reason`, `error`, `attempt`, `max_attempts`, `trigger_comment_id`,
  `trigger_summary`.
- Terminal statuses: `completed`, `failed`, `cancelled`. `deferred` is a scheduled retry (for a
  `runtime_offline` failure it waits for the runtime to come back). `--active` does NOT list
  `deferred` runs; only the full `issue runs` does.
- Automatic retries (`attempt < max_attempts`, default 2) happen only for `runtime_offline`,
  `runtime_recovery`, `timeout`, `codex_semantic_inactivity`, `agent_error.provider_network` and
  `skill_bundle_unavailable`. The new run inherits the session. Usage and rate limits are never
  retried.
- `failure_reason` values (server `pkg/taskfailure`, daemon `poisoned.go`), grouped the way
  mc_await classifies them (`failure.class`):
  - `limit`: `agent_error.provider_quota_limit`, `agent_error.provider_capacity_or_rate_limit`,
    or any failure whose `error` reads like a limit (the server matches substrings, so "Rate limit
    reached for tokens" can land in `agent_error.context_overflow` and a Claude "5-hour limit
    reached" in `agent_error.unknown`).
  - `transient`: `runtime_offline`, `runtime_recovery`, `runtime_reconnect_timeout`,
    `queued_expired`, `timeout`, `idle_watchdog`, `codex_semantic_inactivity`, `iteration_limit`,
    `runtime_cli_timeout`, `skill_bundle_unavailable`, `agent_error.provider_network`,
    `agent_error.provider_server_error`, `agent_error.process_failure`,
    `agent_error.empty_or_unparseable_output`, `agent_error.agent_timeout`.
  - `session`: `agent_error.context_overflow`, `codex_resume_oversized`.
  - `config`: `agent_error.provider_auth_or_access`, `agent_error.missing_config`,
    `agent_error.model_not_found_or_unavailable`, `agent_error.runtime_version_unsupported`,
    `agent_error.runtime_missing_executable`, `runtime_access_denied`,
    `environment_prepare_failed`, `local_directory_error`, `invalid_task_identity`,
    `api_invalid_request`.
  - `cancelled`: run status `cancelled`, or `cancelled` / `manual`.
  - `unknown`: anything else (e.g. `agent_blocked`, `agent_fallback_message`, legacy
    `agent_error`).
- What the server itself does about stuck runs (slowly):
  - a daemon restart fails its in-flight runs at once (`runtime_recovery`);
  - an offline runtime's runs fail only after a 3 h reconnect grace (`runtime_offline`), and a run
    queued on it fails as `queued_expired` after the same grace;
  - the daemon's idle watchdog ends a run silent for 2 h (`idle_watchdog`); Codex runs inactive for
    10 min end as `codex_semantic_inactivity`;
  - a running run on a healthy runtime is never killed by the server.
- `issue rerun`: a fresh run for the current assignee in a FRESH session (no resume). It cancels
  queued or dispatched runs but not a running one, and does not fail when one is active.
- `issue cancel-task`: works on `queued`, `dispatched`, `running`, `waiting_local_directory` and
  `deferred`; the run ends `cancelled` and is not retried.
- run-messages: a JSON array (json is the default output) of `seq`, `type` (`text`, `tool_use`,
  `tool_result`, `error`), `tool`, `call_id`, `content`, `input`, `output`, `output_truncated`,
  `created_at`. There is no limit or tail flag: use `--since <last seq>` for incremental reads and
  show only a short tail. A long tool call prints nothing until it ends.

## mc_await.py (the waiting primitive)
```
python3 <skill_dir>/scripts/mc_await.py --issue <id-or-KEY> [--cursor <cursor>] [--me <user-uuid>]
    [--last-status <status>] [--timeout 540] [--interval 15]
    [--queued-after 900] [--stall-after 3600]
    [--profile <p>] [--workspace-id <w>] [--multica <path>] [--debug]
```
- Blocks up to `--timeout` seconds (`0` = poll once) and prints ONE JSON object:
  ```
  {"ok": true,
   "reason": "agent_turn_ended" | "run_failed" | "run_completed_silent" | "run_stuck" | "status_changed" | "timeout",
   "timed_out": false,
   "issue": {"id","identifier","title","status","status_category","assignee_type","assignee_id"},
   "new_comments": [{"id","parent_id","author_type","author_id","type","content","created_at","source_task_id"}],
   "system_comments": [...same fields: Multica's failure notices...],
   "last_self_comment": {"id","parent_id","created_at"} | null,
   "self_comment_count": 2,
   "active_runs": [...], "latest_run": {...} | null,
   "failure": {"run_id","reason","class","message","resets_at","source"} | null,
   "stuck": {"run_id","phase","status","since","idle_seconds","runtime"} | null,
   "cursor": "<ts>|<ids>|<run>", "seen_cursor": "...", "me": "<uuid>", "polls": 3, "elapsed_seconds": 41.2}
  ```
- Reasons:
  - `agent_turn_ended`: new real comments (from the agent or another person), nothing in flight.
  - `run_failed`: nothing in flight and the latest run since the cursor failed or was cancelled, or
    completed with nothing but a provider's limit notice as its output (`failure.source` is then
    `comment` and that comment is not in `new_comments`).
  - `run_completed_silent`: the latest run completed and left no comment.
  - `run_stuck`: a run in flight has been `queued` / `dispatched` / `deferred` /
    `waiting_local_directory` longer than `--queued-after` (`stuck.phase` `queued`, with its
    `stuck.runtime` = `{id,name,provider,status,last_seen_at,online}` or null), or `running` with
    no run message for `--stall-after` (`stuck.phase` `running`). `0` turns a check off.
  - `status_changed`: moved to a done/closed status by someone.
  - `timeout`: nothing decisive yet.
- `failure` (set whenever the latest run ended badly and was not reported yet, whatever the
  reason): `class` is `limit` | `transient` | `session` | `config` | `cancelled` | `unknown` (see
  Runs above); `message` is the error text, up to 500 chars; `resets_at` (UTC, only for `limit`)
  is read from the provider's text, or null. Reset formats understood: Claude
  `usage limit reached|<epoch>`, `resets 3pm (Europe/Moscow)`, `resets Oct 7, 5pm`; Codex
  `try again at 5:12 PM`, `try again in 2 days 3 hours`; `retry after 30s`. A time without a zone
  is read in the local zone of the machine running mc_await.
- `stuck` is set only with `run_stuck`, or on a snapshot that crosses a threshold.
- `active_runs` includes a `deferred` retry (which `issue runs --active` omits).
- `new_comments` never contains your own comments, deleted tombstones or `system` notices.
- `self_comment_count`: your comments since the cursor (without `--cursor`: the whole issue).
- Pass `cursor` back verbatim. On `timeout` it is unchanged on purpose. Its last part names the
  run already reported (`<run-id>`, or `<run-id>@queued|running` for a stuck one), which is not
  reported again. Old two-part cursors and plain timestamps are accepted. `seen_cursor` points past
  everything returned; it is for resuming (see SKILL.md).
- Errors: `{"ok": false, "error": {"code", "message"}}` plus a non-zero exit code:

  - `auth_error` (exit 3): the token expired or was revoked. Ask the user to run `multica login`.
    Stop.
  - `not_found` (exit 4): wrong issue key or wrong workspace. Check `multica workspace get` and
    `--workspace-id`. Stop.
  - `validation_error` (exit 5): bad `--cursor` or flags. Fix the call and retry.
  - `network_error` (exit 2): the server is still unreachable after retries until the deadline.
    Tell the user and offer to retry.
  - `cli_missing` / `bad_output` (exit 6): the CLI is missing or incompatible. Install or upgrade it
    with `brew upgrade multica-ai/tap/multica`.
  - `cli_error` (exit 1): show the message and stop.
  - `internal_error` (exit 1): the CLI's JSON did not have the expected shape, e.g. after a Multica
    upgrade. Show the message; run the failing `multica` command by hand with `--output json` to see
    the new shape. Stop.
