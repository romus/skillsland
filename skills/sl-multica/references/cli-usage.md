# `multica` CLI usage for sl-multica

Verified against multica-ai/multica `main` (September 2026). The CLI is a thin client over the
Multica REST API (`Authorization: Bearer mul_...`, workspace in `X-Workspace-ID`); you never need
the API directly. This skill posts the description from a file:
`cat <file> | multica issue create ... --description-stdin` (same as the `printf ... |` example
below, but safe for any quoting).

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
multica workspace get [<id|slug|prefix>] --output json   # no argument: the default workspace: {"id","name","slug",...}
multica workspace list --output json         # all your workspaces: [{"id","name","slug",...}]
multica agent list --output json             # [{"id","name","runtime_id","runtime_bound","runtime_availability","status","model",...}]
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
multica issue assign <id> --to-id <uuid> --output json
```
- `--project` takes the project's UUID or a UUID prefix, never its title. Find it by title:
  ```
  multica project list [--search <text>] --output json   # a JSON array: [{"id","title","status","archived_at",...}]
  ```
  `--search` keeps projects whose title contains the text (case ignored); archived projects are
  left out. Creating an issue in an archived project fails.
- The issue object: `id`, `identifier` (e.g. `MUL-123`), `number`, `title`, `description`,
  `status`, `status_category`, `priority`, `assignee_type`, `assignee_id`, `project_id`, `metadata`,
  `created_at`, `updated_at`, ...
- Assigning an agent (on create or `assign`) starts a run. `issue create` has no `--no-start`: to
  set something up before the agent's first run, create the issue without an assignee, then
  `multica issue assign <id> --to-id <agent-uuid> --output json`. When a write starts no run, the
  CLI prints `no run started: <reason>` to stderr (e.g. backlog status, runtime offline); the JSON
  carries `run_outcome` = `{"status": "queued" | "coalesced" | "deferred" | "blocked", "reason_code"}`.
  `deferred` waits for an offline runtime to come back.
- `<id>` accepts the UUID or the key (`MUL-123`). A key costs an extra lookup request on every call
  and a full UUID does not, so use the UUID in commands and show the key to the user.
- Statuses: `backlog`, `todo`, `in_progress`, `in_review`, `blocked`, `done`, `cancelled`, plus
  workspace-defined ones. `status_category` is one of `unstarted`, `started`, `done`, `closed`. An
  agent that needs an answer usually posts a comment and sets `blocked`; it sets `in_progress`
  again when it resumes and `in_review` when it is done.
- `--description-file` must be inside the current directory (otherwise add
  `--allow-external-file`). Prefer stdin.
- Web link: `<app_url>/<workspace-slug>/issues/<identifier>`.

## Issue metadata
A flat key-value map on each issue. Agents read it when a run starts.
```
multica issue metadata set <id> --key <k> --value <v> [--type string|number|bool] --output json
```
- Keys match `^[a-zA-Z_][a-zA-Z0-9_.-]{0,63}$` (`jira.key`, `jira.url` are fine). Values are
  primitives only (string, number, bool); at most 50 keys and 8 KB per issue.
- Without `--type` the value is JSON-sniffed (`42` becomes a number, `true` a bool). Pass
  `--type string` for keys and URLs.
- `set` is a PUT: setting the same value again changes nothing.
- A server older than the metadata feature answers 404.
