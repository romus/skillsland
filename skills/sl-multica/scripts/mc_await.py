#!/usr/bin/env python3
"""mc_await: block until something worth reacting to happens on a Multica issue.

Part of the sl-multica skill. The official `multica` CLI is the only
transport: this script shells out to it (`--output json`) and never talks to
the Multica API itself. Standard library only; Python >= 3.9.

Every poll runs, in this order:
  multica issue comment list <issue> --since <cursor-ts> --output json
  multica issue runs <issue> --active --output json
  multica issue get <issue> --output json
  multica issue runs <issue> --output json      (only when nothing is in flight)
  multica issue run-messages <run> --output json (only for a long-running run)
  multica runtime list --output json            (only for a run queued too long)

It prints exactly ONE JSON object on stdout and exits 0 when:
  agent_turn_ended      new non-self comments and nothing in flight
  status_changed        issue moved into a done/closed status, nothing in flight
  run_failed            nothing in flight and the latest run since the cursor
                        failed, was cancelled, or ended on a usage-limit notice;
                        `failure` says why and how to recover
  run_completed_silent  nothing in flight, latest run since the cursor completed
                        without leaving a comment
  run_stuck             a run sits queued longer than --queued-after, or runs
                        with no output for longer than --stall-after
  timeout               nothing decisive before --timeout (snapshot included)

Multica's own failure notices (comments with type "system") are not agent
turns: they are reported in `system_comments` and feed `failure`.

Reasons without a new comment must hold on two consecutive polls, so a comment
that lands a moment after its run finishes is not missed (skipped when
--timeout is 0, which means "poll exactly once").

On errors it prints {"ok": false, "error": {"code", "message"}} and exits
non-zero: 2 network, 3 auth, 4 not found, 5 validation, 6 missing CLI or bad
CLI output, 1 anything else. Network errors are retried until the deadline.

The cursor is opaque: "<RFC3339 ts>|<id>,<id>|<run>". Comment timestamps from
the API are second-precision, so the ids of the comments that share the
cursor's second are kept to avoid both duplicates and gaps. The last part names
the run already reported (failed, silent or stuck), so it is not reported
again. Pass the returned `cursor` back verbatim; a plain RFC3339 timestamp is
accepted too. On timeout the cursor is returned unchanged, so comments seen
during a still-running turn are delivered again once the turn ends;
`seen_cursor` always points past everything returned.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

ACTIVE_RUN_STATUSES = {"queued", "dispatched", "running", "waiting_local_directory"}
WAITING_RUN_STATUSES = {"queued", "dispatched", "waiting_local_directory", "deferred"}
FAILED_RUN_STATUSES = {"failed", "cancelled"}
TERMINAL_STATUS_CATEGORIES = {"done", "closed"}
TERMINAL_STATUSES = {"done", "cancelled"}  # used when status_category is absent

# failure_reason -> recovery class (server/pkg/taskfailure/failure.go, daemon/poisoned.go).
# "limit" also comes from the error text: the server matches substrings and
# files e.g. "Rate limit reached for tokens" under context_overflow.
LIMIT_REASONS = {"agent_error.provider_quota_limit", "agent_error.provider_capacity_or_rate_limit"}
FAILURE_CLASSES = {
    "config": {
        "agent_error.provider_auth_or_access", "agent_error.missing_config",
        "agent_error.model_not_found_or_unavailable", "agent_error.runtime_version_unsupported",
        "agent_error.runtime_missing_executable", "runtime_access_denied",
        "environment_prepare_failed", "local_directory_error", "invalid_task_identity",
        "api_invalid_request",
    },
    "session": {"agent_error.context_overflow", "codex_resume_oversized"},
    "transient": {
        "runtime_offline", "runtime_recovery", "runtime_reconnect_timeout", "queued_expired",
        "timeout", "idle_watchdog", "codex_semantic_inactivity", "iteration_limit",
        "runtime_cli_timeout", "skill_bundle_unavailable", "agent_error.provider_network",
        "agent_error.provider_server_error", "agent_error.process_failure",
        "agent_error.empty_or_unparseable_output", "agent_error.agent_timeout",
    },
    "cancelled": {"cancelled", "manual"},
}
LIMIT_RE = re.compile(
    r"usage limit|hit your (?:usage )?limit|limit reached|rate[ _-]?limit|quota|too many requests"
    r"|overloaded|no capacity available|insufficient[ _]balance|balance is too low"
    r"|\b(?:402|429|529)\b|try again (?:at|in)\b",
    re.I,
)
# A completed run's fallback comment is the executor's final output. Only a
# short one that reads like a provider's limit notice counts as a limit hit.
LIMIT_NOTICE_RE = re.compile(
    r"hit your (?:usage )?limit|usage limit reached|limit reached\s*[|·∙•]"
    r"|(?:5-hour|weekly|session|daily) limit reached",
    re.I,
)
LIMIT_NOTICE_MAX_CHARS = 400
MESSAGE_MAX_CHARS = 500

# `multica` exit codes (server/internal/cli/errors.go) -> our error codes.
CLI_EXIT_CODES = {2: "network_error", 3: "auth_error", 4: "not_found", 5: "validation_error"}

COMMENT_FIELDS = ("id", "parent_id", "author_type", "author_id", "type", "content", "created_at",
                  "source_task_id")
RUN_FIELDS = (
    "id", "agent_id", "runtime_id", "status", "created_at", "started_at", "completed_at",
    "failure_reason", "error", "attempt", "max_attempts", "trigger_comment_id", "parent_task_id",
)
ISSUE_FIELDS = ("id", "identifier", "title", "status", "status_category", "assignee_type", "assignee_id")
RUNTIME_FIELDS = ("id", "name", "provider", "status", "last_seen_at")

MAX_NETWORK_BACKOFF = 60.0
PROGRESS_REFRESH = 60.0  # seconds between run-messages reads of a long-running run
RUNTIME_FRESHNESS = 150.0  # server: a runtime without a heartbeat this long is offline

# The CLI resolves an issue key (MUL-123) with an extra request on every call;
# a full UUID skips that, so switch to the UUID once `issue get` returns it.
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


class AwaitError(Exception):
    def __init__(self, code: str, message: str, exit_code: int):
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = exit_code


# --- timestamps & cursor ------------------------------------------------------

_TS_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})[Tt ](\d{2}:\d{2}:\d{2})(\.\d+)?([Zz]|[+-]\d{2}:\d{2})$"
)


def parse_ts(value: str) -> datetime:
    """Parse RFC3339 / RFC3339Nano (Go's formats) into an aware datetime."""
    match = _TS_RE.match(value.strip())
    if not match:
        raise ValueError(f"not an RFC3339 timestamp: {value!r}")
    date, clock, frac, tz = match.groups()
    micros = int(((frac or ".")[1:] + "000000")[:6])
    tz = "+00:00" if tz in ("Z", "z") else tz
    return datetime.fromisoformat(f"{date}T{clock}{tz}").replace(microsecond=micros)


def format_ts(dt: datetime) -> str:
    dt = dt.astimezone(timezone.utc)
    frac = f".{dt.microsecond:06d}" if dt.microsecond else ""
    return dt.strftime("%Y-%m-%dT%H:%M:%S") + frac + "Z"


class Cursor:
    def __init__(self, ts: datetime, ids: frozenset = frozenset(), run: str = ""):
        self.ts = ts
        self.ids = frozenset(ids)
        self.run = run  # "<run-id>" (ended run reported) or "<run-id>@queued|running" (stuck)

    @classmethod
    def parse(cls, raw: str) -> "Cursor":
        ts_part, _, rest = raw.partition("|")
        ids_part, _, run = rest.partition("|")
        return cls(parse_ts(ts_part), frozenset(i for i in ids_part.split(",") if i), run)

    def format(self) -> str:
        out = format_ts(self.ts)
        if self.ids or self.run:
            out += "|" + ",".join(sorted(self.ids))
        if self.run:
            out += "|" + self.run
        return out

    def is_new(self, comment: dict) -> bool:
        ts = parse_ts(comment["created_at"])
        return ts > self.ts or (ts == self.ts and comment["id"] not in self.ids)

    def advance(self, new_comments: list, run: str | None = None) -> "Cursor":
        """Move past every comment in `new_comments` (all of them must be new)."""
        latest, ids = self.ts, set(self.ids)
        for comment in new_comments:
            ts = parse_ts(comment["created_at"])
            if ts > latest:
                latest, ids = ts, {comment["id"]}
            elif ts == latest:
                ids.add(comment["id"])
        return Cursor(latest, frozenset(ids), self.run if run is None else run)


# --- usage-limit reset times ----------------------------------------------------

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_EPOCH_RE = re.compile(r"limit reached\|(\d{10})\b", re.I)
_UNIT = r"(?:days?|d|hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)\b"
_IN_RE = re.compile(
    r"(?:try again|retry|resets?|available again)\s+(?:in|after)\s+"
    rf"((?:\d+(?:\.\d+)?\s*{_UNIT}[\s,]*(?:and\s+)?)+)",
    re.I,
)
_UNIT_RE = re.compile(rf"(\d+(?:\.\d+)?)\s*({_UNIT})", re.I)
_AT_RE = re.compile(
    r"(?:resets?|try again at|available again at)\s+(?:at\s+|on\s+)?"
    r"(?:(?P<mon>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+"
    r"(?P<day>\d{1,2})(?:st|nd|rd|th)?,?\s*(?:(?P<year>\d{4}),?\s*)?(?:at\s+)?)?"
    r"(?P<hour>\d{1,2})(?::(?P<min>\d{2}))?\s*(?P<ampm>[ap]\.?m\.?)?"
    r"(?:\s*\((?P<tz>UTC|[A-Za-z_]+(?:/[A-Za-z0-9_+\-]+)+)\))?",
    re.I,
)


def _zone(name: str | None):
    if name and name.upper() == "UTC":
        return timezone.utc
    if name and ZoneInfo is not None:
        try:
            return ZoneInfo(name)
        except Exception:
            pass
    return datetime.now().astimezone().tzinfo  # the executor's zone is unknown: assume ours


def parse_reset(text: str, ref: datetime) -> datetime | None:
    """When a provider's usage limit resets, read from its error text.

    `ref` is when the message was produced (run completed_at or comment time).
    Understands Claude Code ("usage limit reached|<epoch>", "resets 3pm
    (Europe/Moscow)", "resets Oct 7, 5pm"), Codex ("try again at 5:12 PM",
    "try again in 2 days 3 hours") and "retry after 30s". Wall-clock times
    without a zone are read in this machine's local zone.
    """
    if not text:
        return None
    match = _EPOCH_RE.search(text)
    if match:
        return datetime.fromtimestamp(int(match.group(1)), timezone.utc)
    match = _IN_RE.search(text)
    if match:
        seconds = 0.0
        for number, unit in _UNIT_RE.findall(match.group(1)):
            unit = unit.lower()
            scale = 86400 if unit.startswith("d") else 3600 if unit.startswith("h") else \
                60 if unit.startswith("m") else 1
            seconds += float(number) * scale
        if seconds:
            return ref + timedelta(seconds=seconds)
    for match in _AT_RE.finditer(text):
        hour, minute, ampm = int(match["hour"]), int(match["min"] or 0), match["ampm"]
        if not ampm and match["min"] is None:
            continue  # a bare number is not a time
        if ampm:
            if not 1 <= hour <= 12:
                continue
            hour = hour % 12 + (12 if ampm.lower().startswith("p") else 0)
        elif hour > 23:
            continue
        if minute > 59:
            continue
        zone = _zone(match["tz"])
        local_ref = ref.astimezone(zone)
        if match["mon"]:
            month = _MONTHS.index(match["mon"].lower()[:3]) + 1
            year = int(match["year"]) if match["year"] else local_ref.year
            try:
                when = datetime(year, month, int(match["day"]), hour, minute, tzinfo=zone)
            except ValueError:
                continue
            if not match["year"] and when < ref - timedelta(days=1):
                when = when.replace(year=year + 1)
        else:
            when = datetime(local_ref.year, local_ref.month, local_ref.day, hour, minute, tzinfo=zone)
            if when <= ref:
                when += timedelta(days=1)
        return when.astimezone(timezone.utc)
    return None


# --- multica CLI ----------------------------------------------------------------

class Multica:
    def __init__(self, binary: str, profile: str | None, workspace_id: str | None,
                 debug: bool, call_timeout: float = 90.0):
        self.binary = binary
        self.global_flags = []
        if profile:
            self.global_flags += ["--profile", profile]
        if workspace_id:
            self.global_flags += ["--workspace-id", workspace_id]
        self.debug = debug
        self.call_timeout = call_timeout

    def json(self, *args: str):
        cmd = [self.binary, *args, *self.global_flags]
        started = time.monotonic()
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=self.call_timeout)
        except FileNotFoundError:
            raise AwaitError(
                "cli_missing",
                f"`{self.binary}` not found. Install it (brew install multica-ai/tap/multica) "
                "or pass --multica / set MULTICA_BIN.",
                6,
            )
        except subprocess.TimeoutExpired:
            raise AwaitError("network_error", f"`{' '.join(args)}` timed out after {self.call_timeout:.0f}s", 2)
        if self.debug:
            print(f"[mc_await] {' '.join(cmd)} -> {proc.returncode} "
                  f"({time.monotonic() - started:.2f}s)", file=sys.stderr)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip().splitlines()
            message = detail[-1] if detail else f"exit code {proc.returncode}"
            code = CLI_EXIT_CODES.get(proc.returncode, "cli_error")
            raise AwaitError(code, f"multica {' '.join(args[:3])}: {message}",
                             proc.returncode if proc.returncode in CLI_EXIT_CODES else 1)
        try:
            return json.loads(proc.stdout) if proc.stdout.strip() else None
        except json.JSONDecodeError:
            raise AwaitError("bad_output", f"multica {' '.join(args[:3])} did not print JSON", 6)


def pick(obj: dict | None, fields) -> dict | None:
    if obj is None:
        return None
    return {k: obj.get(k) for k in fields if k in obj}


def is_self(comment: dict, me: str) -> bool:
    return comment.get("author_type") == "member" and comment.get("author_id") == me


def is_terminal(issue: dict) -> bool:
    category = issue.get("status_category")
    if category:
        return category in TERMINAL_STATUS_CATEGORIES
    return issue.get("status") in TERMINAL_STATUSES


def latest_run(history: list) -> dict | None:
    # The server lists runs newest first; max() keeps the first of equal
    # (second-precision) timestamps, i.e. the server's order.
    return max(history, key=lambda r: parse_ts(r["created_at"])) if history else None


def already_reported(run: dict, cursor: Cursor) -> bool:
    if run["id"] == cursor.run:
        return True
    # A run reported stuck gets cancelled by the caller: that cancellation is not news.
    return run.get("status") == "cancelled" and cursor.run.startswith(run["id"] + "@")


def failure_class(status: str, reason: str, message: str) -> str:
    if status == "cancelled" or reason in FAILURE_CLASSES["cancelled"]:
        return "cancelled"
    if reason in LIMIT_REASONS:
        return "limit"
    if reason in FAILURE_CLASSES["config"]:
        return "config"
    if LIMIT_RE.search(message or ""):
        return "limit"
    for name in ("session", "transient"):
        if reason in FAILURE_CLASSES[name]:
            return name
    return "unknown"


def describe_failure(run: dict, message: str, cls: str, source: str, ref: datetime) -> dict:
    resets = parse_reset(message, ref) if cls == "limit" else None
    return {
        "run_id": run["id"],
        "reason": run.get("failure_reason") or None,
        "class": cls,
        "message": (message or "")[:MESSAGE_MAX_CHARS],
        "resets_at": format_ts(resets) if resets else None,
        "source": source,
    }


def diagnose_failure(run: dict | None, system: list, others: list):
    """(failure, limit_notice_comment) for the latest ended run, or (None, None)."""
    if run is None:
        return None, None
    status = run.get("status")
    if status in FAILED_RUN_STATUSES:
        notices = [c for c in system if c.get("source_task_id") == run["id"]] or system
        message = run.get("error") or (notices[-1].get("content") if notices else "") or ""
        cls = failure_class(status, run.get("failure_reason") or "", message)
        ref = parse_ts(run.get("completed_at") or run["created_at"])
        return describe_failure(run, message, cls, "run", ref), None
    if status == "completed" and len(others) == 1:
        notice = others[0]
        content = notice.get("content") or ""
        if (notice.get("author_type") == "agent"
                and notice.get("source_task_id") in (None, run["id"])
                and len(content) <= LIMIT_NOTICE_MAX_CHARS and LIMIT_NOTICE_RE.search(content)):
            ref = parse_ts(notice["created_at"])
            return describe_failure(run, content, "limit", "comment", ref), notice
    return None, None


class Watch:
    """Per-invocation memory for stuck detection: run output progress and runtimes."""

    def __init__(self, mc: Multica):
        self.mc = mc
        self.progress = {}  # run id -> {"seq", "at", "checked"}
        self.runtimes = None
        self.runtimes_checked = 0.0

    def last_output(self, run: dict) -> datetime | None:
        state = self.progress.setdefault(run["id"], {"seq": 0, "at": None, "checked": None})
        if state["checked"] is None or time.monotonic() - state["checked"] >= PROGRESS_REFRESH:
            args = ["issue", "run-messages", run["id"], "--output", "json"]
            if state["seq"]:
                args += ["--since", str(state["seq"])]
            for message in self.mc.json(*args) or []:
                state["seq"] = max(state["seq"], int(message.get("seq") or 0))
                if message.get("created_at"):
                    at = parse_ts(message["created_at"])
                    state["at"] = max(state["at"], at) if state["at"] else at
            state["checked"] = time.monotonic()
        return state["at"]

    def runtime(self, runtime_id: str | None) -> dict | None:
        if not runtime_id:
            return None
        if self.runtimes is None or time.monotonic() - self.runtimes_checked >= PROGRESS_REFRESH:
            self.runtimes = self.mc.json("runtime", "list", "--output", "json") or []
            self.runtimes_checked = time.monotonic()
        found = next((r for r in self.runtimes if r.get("id") == runtime_id), None)
        if found is None:
            return None
        out = pick(found, RUNTIME_FIELDS)
        seen = found.get("last_seen_at")
        fresh = bool(seen) and (datetime.now(timezone.utc) - parse_ts(seen)).total_seconds() < RUNTIME_FRESHNESS
        out["online"] = found.get("status") == "online" and fresh
        return out

    def stuck(self, in_flight: list, cursor: Cursor, queued_after: float, stall_after: float) -> dict | None:
        if not in_flight:
            return None
        run = max(in_flight, key=lambda r: parse_ts(r["created_at"]))
        now = datetime.now(timezone.utc)
        if run.get("status") in WAITING_RUN_STATUSES:
            phase, limit, since = "queued", queued_after, parse_ts(run["created_at"])
        elif run.get("status") == "running":
            phase, limit = "running", stall_after
            since = parse_ts(run.get("started_at") or run["created_at"])
        else:
            return None
        if not limit or (now - since).total_seconds() < limit or cursor.run == f"{run['id']}@{phase}":
            return None
        runtime = None
        if phase == "running":
            last = self.last_output(run)
            since = max(since, last) if last else since
            if (now - since).total_seconds() < limit:
                return None
        else:
            runtime = self.runtime(run.get("runtime_id"))
        return {
            "run_id": run["id"],
            "phase": phase,
            "status": run.get("status"),
            "since": format_ts(since),
            "idle_seconds": int((now - since).total_seconds()),
            "runtime": runtime,
        }


# --- main loop --------------------------------------------------------------------

def run(args) -> dict:
    mc = Multica(args.multica, args.profile, args.workspace_id, args.debug)
    watch = Watch(mc)

    me = args.me
    if not me:
        profile = mc.json("user", "profile", "get", "--output", "json") or {}
        me = profile.get("id")
        if not me:
            raise AwaitError("bad_output", "`multica user profile get` returned no id", 6)

    ref = args.issue
    if args.cursor:
        try:
            cursor = Cursor.parse(args.cursor)
        except ValueError as exc:
            raise AwaitError("validation_error", f"bad --cursor: {exc}", 5)
    else:
        issue = mc.json("issue", "get", ref, "--output", "json") or {}
        if not issue.get("created_at"):
            raise AwaitError("bad_output", "`multica issue get` returned no created_at", 6)
        cursor = Cursor(parse_ts(issue["created_at"]))
        ref = issue["id"] if UUID_RE.match(issue.get("id") or "") else ref

    # Ask for one extra second: the server compares `created_at > since` at full
    # precision while it prints second-precision timestamps. Cursor.is_new()
    # drops what was already delivered.
    since = format_ts(cursor.ts - timedelta(seconds=1))
    confirmations = 1 if args.timeout == 0 else 2
    started = time.monotonic()
    deadline = started + args.timeout
    last_status = args.last_status
    pending, pending_polls = None, 0
    polls, network_errors = 0, 0

    while True:
        try:
            comments = mc.json("issue", "comment", "list", ref, "--since", since, "--output", "json") or []
            active = mc.json("issue", "runs", ref, "--active", "--output", "json") or []
            issue = mc.json("issue", "get", ref, "--output", "json") or {}
            ref = issue["id"] if UUID_RE.match(issue.get("id") or "") else ref
            in_flight = [r for r in active if r.get("status") in ACTIVE_RUN_STATUSES]
            history = [] if in_flight else (mc.json("issue", "runs", ref, "--output", "json") or [])
            # A deferred run is a scheduled retry: `--active` leaves it out.
            in_flight += [r for r in history if r.get("status") == "deferred"]
            stuck = watch.stuck(in_flight, cursor, args.queued_after, args.stall_after)
            network_errors = 0
        except AwaitError as exc:
            if exc.code != "network_error":
                raise
            network_errors += 1
            backoff = min(args.interval * (2 ** network_errors), MAX_NETWORK_BACKOFF)
            if time.monotonic() + backoff > deadline:
                raise
            time.sleep(backoff)
            continue
        polls += 1

        if last_status is None:
            last_status = issue.get("status")
        new_all = [c for c in comments if cursor.is_new(c)]
        live = [c for c in new_all if not c.get("deleted_at")]
        own = [c for c in live if is_self(c, me)]
        system = [c for c in live if not is_self(c, me) and c.get("type") == "system"]
        others = [c for c in live if not is_self(c, me) and c.get("type") != "system"]
        latest = latest_run(history)
        ended = latest if latest and not in_flight else None
        unhandled = ended if (ended and parse_ts(ended["created_at"]) >= cursor.ts
                              and not already_reported(ended, cursor)) else None
        failure, notice = diagnose_failure(unhandled, system, others)
        if notice is not None:
            others = [c for c in others if c is not notice]

        reason, candidate = None, None
        if not in_flight:
            if others:
                reason = "agent_turn_ended"
            elif notice is not None:
                reason = "run_failed"
            elif is_terminal(issue) and issue.get("status") != last_status:
                candidate = "status_changed"
            elif failure:
                candidate = "run_failed"
            elif unhandled and unhandled.get("status") == "completed":
                candidate = "run_completed_silent"
        elif stuck:
            candidate = "run_stuck"
        key = (candidate, issue.get("status"), latest and latest.get("id"),
               stuck and stuck["run_id"]) if candidate else None
        pending_polls = pending_polls + 1 if key and key == pending else (1 if key else 0)
        pending = key
        if candidate and pending_polls >= confirmations:
            reason = candidate

        timed_out = reason is None and time.monotonic() + args.interval > deadline
        if reason or timed_out:
            if reason == "run_stuck":
                handled = f"{stuck['run_id']}@{stuck['phase']}"
            elif reason and ended:
                handled = ended["id"]
            else:
                handled = None
            seen = cursor.advance(new_all, handled)
            return {
                "ok": True,
                "reason": reason or "timeout",
                "timed_out": timed_out,
                "issue": pick(issue, ISSUE_FIELDS),
                "new_comments": [pick(c, COMMENT_FIELDS) for c in others],
                "system_comments": [pick(c, COMMENT_FIELDS) for c in system],
                "last_self_comment": pick(max(own, key=lambda c: parse_ts(c["created_at"])),
                                          ("id", "parent_id", "created_at")) if own else None,
                "self_comment_count": len(own),
                "active_runs": [pick(r, RUN_FIELDS) for r in in_flight],
                "latest_run": pick(latest, RUN_FIELDS),
                "failure": failure,
                "stuck": stuck,
                # On timeout the caller has not handled anything yet: keep the cursor.
                "cursor": (cursor if timed_out else seen).format(),
                # Past everything returned. Use it only when you have read these
                # comments as history (e.g. when resuming) and must skip them.
                "seen_cursor": seen.format(),
                "me": me,
                "polls": polls,
                "elapsed_seconds": round(time.monotonic() - started, 1),
            }
        time.sleep(args.interval)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mc_await.py",
        description="Block until a Multica issue needs attention (new agent turn, failure, "
                    "stuck run, status change) or --timeout passes. Prints one JSON object.",
    )
    parser.add_argument("--issue", required=True, help="issue UUID or key, e.g. MUL-123")
    parser.add_argument("--cursor", help="cursor from a previous result, or an RFC3339 timestamp "
                                         "(default: the issue's creation time = all comments)")
    parser.add_argument("--me", help="your user UUID (default: `multica user profile get`)")
    parser.add_argument("--last-status", help="issue status from the previous result, to detect a "
                                              "move to done/cancelled that happened in between")
    parser.add_argument("--timeout", type=float, default=540.0,
                        help="seconds to wait before returning 'timeout' (0 = poll once; default 540)")
    parser.add_argument("--interval", type=float, default=15.0, help="seconds between polls (default 15)")
    parser.add_argument("--queued-after", type=float, default=900.0,
                        help="report run_stuck when a run waits (queued, dispatched, deferred) "
                             "longer than this many seconds (0 = off; default 900)")
    parser.add_argument("--stall-after", type=float, default=3600.0,
                        help="report run_stuck when a running run prints nothing for this many "
                             "seconds (0 = off; default 3600)")
    parser.add_argument("--multica", default=os.environ.get("MULTICA_BIN", "multica"),
                        help="path to the multica CLI (default: $MULTICA_BIN or `multica`)")
    parser.add_argument("--profile", help="multica --profile to pass through")
    parser.add_argument("--workspace-id", help="multica --workspace-id to pass through")
    parser.add_argument("--debug", action="store_true", help="log every CLI call to stderr")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.timeout < 0 or args.interval <= 0 or args.queued_after < 0 or args.stall_after < 0:
            raise AwaitError("validation_error", "--timeout, --queued-after and --stall-after must "
                                                 "be >= 0 and --interval > 0", 5)
        result = run(args)
    except AwaitError as exc:
        print(json.dumps({"ok": False, "error": {"code": exc.code, "message": exc.message}},
                         ensure_ascii=False))
        return exc.exit_code
    except KeyboardInterrupt:
        print(json.dumps({"ok": False, "error": {"code": "interrupted", "message": "interrupted"}}))
        return 130
    except Exception as exc:  # e.g. the CLI's JSON changed shape: still answer in JSON
        print(json.dumps({"ok": False, "error": {"code": "internal_error",
                                                 "message": f"{type(exc).__name__}: {exc}"}},
                         ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
