# sl-overall-review

End-to-end code review of the changes on your current branch against a base branch you pick. The skill runs a fixed set of independent reviewers in parallel (one per concern), consolidates and de-duplicates the findings, and prints a Markdown report in your language that renders in both Claude Code and Codex CLI: the merge verdict first, what changed in plain words, an overview table of the findings, then each finding explained through a reproducible example — the problem, a concrete case, what happens now, what should happen, a suggested fix.

It does **not** modify code, run tests, or commit — review and report only. The report ends with a one-line hint of what to reply if you want the blockers fixed.

## When to use

Trigger phrases the host agent recognises:

- "review my changes" / "do an overall review" / "review this branch" / "code review against main"
- The slash command `/sl-overall-review`, optionally with a profile argument: `/sl-overall-review security`, `/sl-overall-review performance`, `/sl-overall-review bug-fix`, …

The skill prompts for the base branch interactively (offers `main`/`master`, current upstream, recent branches, plus a manual entry).

## Workflow at a glance

1. **Collect base-branch candidates** via `scripts/list-base-branches.sh`.
2. **Ask the user** which base to diff against.
3. **Compute** `git merge-base`, `git diff`, and `git log <base>..HEAD` as shared context, and write down in plain words what the change is for (kept out of the reviewers' briefs so it doesn't anchor them).
4. **Pick a profile** — explicit argument wins; otherwise auto-detect from the diff (paths, file types, commit messages). Then layer on any matching add-on reviewers (e.g. `migration-safety` when a schema change rides along with app code).
5. **Run the profile's reviewers (plus any add-ons) in parallel** — one sub-agent per reviewer in Claude Code; same prompt in Codex with a push to split into parallel sub-agents (or sequentially with a clean lens-switch as fallback).
6. **Consolidate**: re-read each cited location, reproduce the issue on a concrete case (values that occur in the project, inputs a neighbouring system can really send), discard false positives, deduplicate, assign severity (`blocker`/`should fix`/`optional`) and category (bug / improvement), and rewrite each finding as a title plus its sections — the problem, an example, what happens now, what should happen, a suggested fix.
7. **Output** the report: verdict → what changed → overview table → findings → closing sentence + fix hint. That's the entire reply.

## Profiles

Each profile is a fixed list of reviewers. Pick a profile by explicit argument (case-insensitive, with synonyms) or let the skill auto-detect from the diff. See [`references/profiles.md`](references/profiles.md) for full selection rules and synonyms.

| Profile       | Reviewers                                                                  | Use when                                                |
|---------------|----------------------------------------------------------------------------|---------------------------------------------------------|
| `universal`   | quality, implementation, architecture, testing, simplification, documentation, dead-code | Mixed or ambiguous diffs (the default fallback)         |
| `bug-fix`     | quality, regression, scope-creep, testing, error-handling, dead-code       | Focused fix; commit messages say "fix"/"bug"/"crash"    |
| `feature`     | quality, implementation, architecture, testing, documentation, api-contract, dead-code   | New capability or new public API surface                |
| `refactor`    | quality, simplification, architecture, scope-creep, testing, dead-code                   | Renames, extractions, no behavioural deltas             |
| `research`    | research-completeness, evidence-quality, documentation                     | Design docs, ADRs, RFC drafts                           |
| `performance` | performance, algorithm-efficiency, quality, testing, dead-code                                   | Hot loops, caches, async boundaries, N+1, large data    |
| `security`    | security-audit, quality, testing, error-handling, dead-code                | Auth/crypto/secrets/session changes; dependency-only    |
| `migration`   | migration-safety, quality, testing, dependency-audit, dead-code            | Migration-dominated diffs (only schema/migration files) |
| `algorithm`   | algorithm-efficiency                                                       | Invoke the algorithm / network-efficiency lens on its own |
| `messaging`   | messaging-patterns                                                         | Invoke the Kafka/RabbitMQ/Artemis reliability lens on its own |
| `skill`       | prompt-overconstraint, prompt-context-economy, prompt-interface-design, prompt-portability, skill-discovery, skill-catalogue-integrity | The diff *is* prompt artifacts — a `SKILL.md` and its bundle, a subagent or slash-command definition, `CLAUDE.md` |
| `docs`        | documentation                                                              | Only `*.md` / `docs/` changed                           |

Synonyms accepted on the command line: `bug`/`fix`/`bugfix` → `bug-fix`, `perf` → `performance`, `sec` → `security`, `doc`/`docs` → `docs`, `feat` → `feature`, `mig` → `migration`, `ref` → `refactor`, `res` → `research`, `algo`/`alg`/`algorithms` → `algorithm`, `mq`/`kafka`/`rabbit`/`rabbitmq`/`artemis`/`jms`/`messaging` → `messaging`, `sk`/`skills`/`agent-skill`/`agent-skills`/`prompt`/`prompts`/`prompting` → `skill`, `uni`/`all` → `universal`.

### The `skill` profile

The only profile that reviews **prompt artifacts instead of application code**. Its subject is the thing the agent loads: a `SKILL.md` and everything bundled with it, subagent definitions (`.claude/agents/*.md`), slash commands (`.claude/commands/*.md`), `CLAUDE.md` / `AGENTS.md`, Codex prompts.

### Add-on reviewers

Some signals add a single lens on top of the base profile instead of switching the whole profile. The add-on reviewer is appended to the base profile's reviewer list (no base reviewer is dropped), and the run is announced as `<base> + <add-on>` (e.g. `feature + migration-safety`):

- **`migration-safety`** — added when a diff touches schema/migration artifacts (schema-DDL `*.sql`, ORM column add/drop/type changes, migration directories) but is *not* migration-dominated. This is why a stray `.sql` inside a feature diff no longer collapses the whole review into the `migration` profile — you keep the general review and gain the safety lens.
- **`dependency-audit`** — added when dependency manifests change alongside other code (the dependency-only case stays a full `security` variant).
- **`messaging-patterns`** — added when the diff touches message-broker code (`@KafkaListener`/`@RabbitListener`/`@JmsListener`, Kafka Streams topologies, Kafka/AMQP/JMS clients, or broker config). Layers the broker-reliability lens on top so message-loss bugs are caught inside any base profile.
- **`prompt-overconstraint`** — added when the diff touches a prompt artifact (`SKILL.md`, `.claude/agents/*.md`, `.claude/commands/*.md`, `CLAUDE.md`, `AGENTS.md`) but is *not* prompt-artifact-dominated. A `CLAUDE.md` tweak riding along with a feature keeps its base profile and gains the one `skill` lens worth spending on a stray prompt edit: a rule added next to a code change is the likeliest to contradict what another layer already says, and a contradiction costs every later run.

## Reviewers

Each reviewer is a narrow lens with its own prompt in [`references/reviewers/<name>.md`](references/reviewers/). Below is the short version — full focus lists, dedup rules, and report-shape conventions live in the reviewer files.

### quality

Correctness, security basics, and simplicity in one pass. When `security-audit` or `performance` also run, this reviewer drops their concerns to avoid duplicates.

- Logic errors — off-by-one, wrong operators, broken conditionals
- Edge cases — empty/null inputs, boundaries, concurrent access
- Error handling completeness; no silent failures
- Resource management — leaks, missing cleanup
- Race conditions in async/concurrent code
- Basic input validation and injection vulnerabilities
- Hardcoded secrets or credentials in code
- Over-abstraction / premature optimisation

### implementation

Does the code actually achieve the goal it claims? Style is out of scope.

- Requirement coverage — every stated aspect addressed
- Correctness of approach — right problem being solved
- Wiring and integration — components actually connected
- Completeness — no missing pieces that block the feature
- Logic flow from input to output
- Edge cases at boundaries

### architecture

Structural soundness. Distinct from `simplification` (which owns "too much structure" — redundant layers) and `implementation` (does it work / is it wired); `architecture` owns "wrong or inconsistent structure". Cites the existing pattern before flagging a divergence.

- Detects the codebase's established architecture (layering, module boundaries, dependency direction) before judging
- Conformance — code in the wrong layer/module, dependency-direction violations, parallel abstractions reinventing existing ones
- Best practices for new services/features with no precedent — separation of concerns, coupling/cohesion, no cycles
- Clear boundaries & ownership; well-defined transaction/consistency boundaries
- Leaky abstractions crossing a boundary (DB rows, HTTP shapes, vendor SDK types)
- Patterns used because they earn their keep, not cargo-culted

### testing

Test coverage and test quality. Catches fake tests as well as missing ones.

- Missing tests for new code paths
- Untested error paths
- Tests verify behaviour, not implementation details
- Both success and error paths covered
- Fake-test detection — always-pass, hardcoded outputs, ignored errors
- Tests are independent (any order, no shared state)

### simplification

Detect over-engineering. Reports the simpler alternative for every flagged pattern.

- Wrapper/factory layers that add nothing
- Generic solutions for specific problems
- Pass-through indirection
- Future-proofing for hypothetical needs
- Unnecessary fallbacks that never trigger
- DTO/mapper overkill, layer cake anti-pattern

### dead-code

Plain unused code — distinct from `simplification` (over-abstraction) and `dependency-audit` (leftover imports after dep removal). Verifies before reporting (greps repo, checks interface/reflection/entry-point usage).

- Unused symbols with no callers anywhere
- Unused parameters with no contract requiring them
- Unused imports / module bindings
- Unreachable code after `return`/`raise`/`throw`
- Dead `if`/`switch` branches gated on constants
- Orphaned tests whose subject was deleted/renamed
- Commented-out code blocks; stale TODO/FIXME

### documentation

Catches missing user-facing docs (README) and AI-agent docs (CLAUDE.md). Skips internal refactors and bug fixes that restore documented behaviour.

- README updates for new features, CLI flags, APIs, config options
- Behaviour changes affecting users; breaking changes
- CLAUDE.md updates for new architectural patterns or conventions
- New build/test commands; project structure changes

### regression

Specifically for bug fixes: did the fix re-introduce a previously-fixed bug, miss adjacent edge cases, or treat the symptom instead of the root cause?

- Prior fixes in the same area still hold
- Original failing case + surrounding edge cases on the same code path
- Callers and peer paths depending on the modified behaviour
- Symptom vs root cause analysis
- A test that would have caught the original bug

### scope-creep

Compares the diff against the stated task (free-form text, recent user message, or commit messages). Skips itself if no task description is available.

- Files touched that aren't required for the task
- Refactors, renames, or formatting piggy-backed on
- New abstractions or helpers beyond what the task needs
- Behaviour changes outside the task's scope
- Dependencies added/removed without a clear tie

### error-handling

The failure-paths reviewer. Goes beyond `quality` to enumerate every category of error mishandling.

- Swallowed errors (bare `except: pass`, log-and-ignore)
- Missing handling around fallible calls (I/O, network, parsing, subprocess)
- Wrong exception types — too broad or too narrow
- Lost context — re-raised without preserving cause/stack
- Logging gaps — wrong levels, sensitive data in error messages
- Retry logic — no backoff, retries on non-retryable errors, infinite retries
- Cleanup on failure — files, connections, locks, transactions
- User-facing errors — opaque messages or leaked internals

### security-audit

Security-only review. Does **not** duplicate `quality`'s correctness findings.

- Input validation at trust boundaries
- Injection — SQL, command, LDAP, XSS, path traversal, template
- Authentication — credential handling, session management, MFA bypasses
- Authorization — missing checks, IDOR, privilege escalation
- Secrets — hardcoded creds/keys/tokens; leaks via logs or errors
- Cryptography — weak algorithms, hardcoded IVs, insecure RNG
- Information disclosure — stack traces, internal IDs leaked to users
- CSRF/SSRF, unsafe deserialization

### performance

Real, measurable performance issues. Explicitly skips micro-optimisations on cold paths. When `algorithm-efficiency` also runs, it owns the algorithmic-complexity and network-call findings; this reviewer keeps the runtime-resource concerns.

- N+1 queries — looped queries that should be batched or joined
- Quadratic or worse complexity on inputs that grow
- Per-iteration allocations in hot paths
- Synchronous I/O in async code (or vice versa)
- Missing caching where the same expensive call recurs in a loop
- Missing pagination/streaming on large result sets
- Lock contention — too-broad critical sections, wrong granularity
- Memory growth — unbounded collections, missing TTLs, leaks

### algorithm-efficiency

Algorithmic complexity and the cost of network/IO interactions. Coordinates with `performance`: owns complexity, data-structure choice, redundant recomputation, and network-call patterns, leaving runtime-resource issues (I/O blocking, allocations, locks, memory) to `performance`.

- Quadratic-or-worse complexity on growable inputs; nested/repeated scans
- Data-structure mismatch — linear lookups in a loop where a set/dict/index is O(1)
- Redundant recomputation — loop-invariant work, missing memoization
- Network/IO inside loops — per-iteration fetch/query/image read that should be batched, parallelized, prefetched, or cached
- Repeated identical requests; chatty sequential round-trips; over-/under-fetching
- Two-tier fix for network issues: client-side optimisation first; if blocked by a third-party API, a concrete API-shape change (batch/multi-get endpoint, bulk IDs, pagination, embedded resources, ETags, webhooks)

### migration-safety

Production-safety review for schema and infrastructure migrations. Reports outage risk, data loss, and rollback impossibility.

- NOT NULL columns added without server-side default or backfill plan
- Column/table drops without a deprecation/grace period
- Type changes that may truncate or fail on existing data
- Index ops on large tables without `CONCURRENTLY` or equivalent
- Backfill scripts — batched, idempotent, resumable, lock-bounded
- Rollback path; data still recoverable after forward migration
- Application/migration ordering during rollout (expand/contract)
- Replication impact on large migrations

### messaging-patterns

Message-broker reliability across Kafka (incl. Spring Kafka / Kafka Streams), RabbitMQ (Spring AMQP), and Artemis / ActiveMQ (JMS). The headline failure mode is silent message loss from acking/committing before processing finishes.

- Ack/commit before processing completes → message lost on crash
- At-least-once consumed without idempotency/dedup → duplicate side effects
- No dead-letter / poison-message path → infinite redelivery or stalled partition/queue
- Swallowed listener exception that acks a failed message as success
- Producer-side loss — fire-and-forget send without awaiting broker confirmation
- Non-atomic DB-commit + ack (dual write) with no outbox/transaction
- Kafka — `enable.auto.commit`, missing `DefaultErrorHandler`/DLT, `acks=all`/idempotence, poll-timeout rebalance, Streams `processing.guarantee`
- RabbitMQ — `AcknowledgeMode.NONE`/`autoAck`, requeue loops, missing DLX, publisher confirms, durability
- Artemis/JMS — `AUTO_ACKNOWLEDGE` vs client/transacted ack, persistence, redelivery/DLQ limits

### api-contract

Public-contract impact. Flags everything that consumers will have to adapt to.

- Public function signatures — added/removed/reordered parameters, type changes
- Removed or renamed module exports
- Network/IPC contracts — request/response schemas, status codes, headers
- CLI surface — removed/renamed flags, changed defaults
- Configuration — removed/renamed keys, changed semantics
- Database schema — column drops, type changes, NOT NULL adds
- Semver implications and whether the version bump is correct

### dependency-audit

Dependency-level concerns — versions, licences, supply chain. Code-level vulnerabilities are `security-audit`'s job.

- Version pinning per project policy
- Major version bumps and required migrations
- Licence compatibility
- Supply chain — reputable source, not typosquat, maintained
- Transitive dependencies introduced
- Removed deps — leftover imports, configuration, generated files
- Lockfile consistency

### research-completeness

Runs against research artefacts (notes, design docs, ADRs), not implementation code.

- Question coverage — original task fully addressed, not partially
- Alternatives — credible alternative approaches mentioned and compared
- Trade-offs stated for each option, not just one
- Known constraints (budget, time, compatibility) factored in
- Open questions called out explicitly
- Clear recommendation, not a neutral punt
- Scope drift from the original question, explained when present

### evidence-quality

Also for research artefacts — flags unsupported claims and hand-wavy reasoning.

- Codebase claims tied to file paths and line numbers
- External-system claims linked to docs, RFCs, source
- Numbers and benchmarks — methodology described, data reproducible
- Comparisons — "better than" comes with explicit criterion
- Confidence calibration — distinguishes "verified" from "assumed"
- Citations for specific behaviour (commit SHA, doc URL, code line)
- No outdated references to deleted code or removed APIs

### prompt-overconstraint

The `skill` profile's headline lens, and the one that attaches as an add-on. Flags rules that are wrong for a legitimate subset of requests, and instructions the model must spend reasoning reconciling rather than acting on.

- Categorical absolutes — `Never …`, `ALWAYS …`, hard caps, `Don't … unless the user asks`
- Direct contradictions across three seams: inside one file, between a `SKILL.md` and its `references/`, and between the artifact and the `CLAUDE.md` it loads beside
- Prescribed step-by-step procedure where the goal plus the tools would do
- Emphasis inflation that devalues emphasis where it matters
- Constraints with no stated rationale, so nobody downstream dares remove them
- Guidance written as if the author knows the user's request
- **Does not flag** guardrails on high-stakes areas — read-only guarantees, confirm gates, no-commit rules

### prompt-context-economy

Context that is always loaded but only sometimes needed.

- A monolith that should be a tree of files loaded at the right time
- The "central repository for every known practice" myth in practice
- The same instruction in two places — one home per instruction
- Tool usage documented in the prompt body instead of the tool's own description
- A closing recap written for a positional recency bias that no longer exists
- Stating the obvious — anything derivable by looking at the repo
- A `CLAUDE.md` spending its tokens on repo shape instead of **gotchas**
- **Never proposes deleting** rare-but-crucial content — that moves behind progressive disclosure; and a format spec a downstream consumer parses is a contract, not verbosity

### prompt-interface-design

Narrating what the artifact could encode.

- Tool-usage examples where an expressive parameter or enum would teach it for free
- Parameters that need prose to explain — bare strings where an enum belongs
- Prose where the artifact itself is higher fidelity (mockup > description > screenshot; a spec may be a test suite)
- Taste stated as prose where a rubric would let a verifier apply it
- A helper script whose contract lives in the prompt instead of `--help`
- **Scoped to tool/interface examples** — output templates and reference artifacts are recommended, not findings

### prompt-portability

The artifact assumes a runtime it does not have.

- Claude Code-only tools (`Agent`, `AskUserQuestion`, `LSP`, `Artifact`) with no inline fallback while `targets:` declares `codex`
- `allowed-tools:` narrower than what the body invokes, or listing tools never used
- Output needing more than standard Markdown (raw HTML, Mermaid), or a table too wide for a narrow terminal
- Bundle paths that break when Codex flattens the skill into one `~/.codex/prompts/<name>.md`
- bash-4 syntax on macOS bash 3, GNU flags on BSD userland
- `jq` / `gh` / `glab` used without a presence probe
- Referenced files missing from the bundle, or bundled files nothing references

### skill-discovery

Whether the artifact ever loads. Not from the article — the article says nothing about frontmatter or skill selection; this is repo convention.

- `description` with no literal trigger phrase — a tagline, not a discovery key
- Missing the `/<name>` invocation form
- Triggers only in English where the repo's skills carry the user's other working languages
- No `NOT for …` clause against a plausible near-neighbour
- Trigger phrases overlapping a sibling, making selection arbitrary
- `name` not matching the directory; missing or non-semver `version`
- Description promising what the body doesn't deliver, or hiding a limit it enforces
- **Skips** always-loaded artifacts (`CLAUDE.md`, `AGENTS.md`) — they aren't selected by description

### skill-catalogue-integrity

The one repo-specific lens. Returns nothing unless the repo is a skills catalogue — it checks for a `manifest.json` with a `skills` array first and stops if there is none.

- Manifest `name`/`version` vs `SKILL.md` frontmatter — the validator enforces equality
- Orphan `skills/<dir>` with no manifest entry; a manifest `path` that doesn't exist
- The hand-maintained surfaces CI does **not** check: the root README "Available skills" tables and "Repo layout" block
- Counts asserted in prose — verified against the filesystem, not trusted
- A format change without checking its downstream consumer (`sl-gitlab-review-comments` parses these very blocks)
- Bundled files nothing references, or referenced paths not in the bundle

## Output format

The reply is one Markdown report; it renders in both Claude Code and Codex CLI (`0.131` or newer — older versions show the raw markup). Labels follow the user's language; IDs, paths and reviewer names stay verbatim. Top to bottom:

1. **Verdict** — the first line: merge or not, and how many blockers with their IDs.
2. **What changed** — two or three sentences in plain words, no jargon or file names, then one line with branch → base, file count and `+/−`.
3. **Overview table** — one row per finding: ID, severity, reviewer, file and line, the gist in a few words.
4. **Findings** — **bugs** (`B1`, `B2`, …: the code does something wrong or unsafe in a realistic scenario) and **improvements** (`I1`, `I2`, …: it works, but could be better). A finding about wrong behaviour is explained through a reproducible example, in five sections: *the problem* in a sentence or two, a concrete *example* with values that occur in the project, *what happens now* — the actual algorithm step by step, with intermediate values, down to the consequence someone observes — *what should happen* on the same input, and a *suggested fix* with the corrected fragment or a small diff. Small tables, text diagrams and code blocks are used where they make the case easier to follow. A simple finding (style, readability, naming, a missing test or doc) has two sections: the problem and the suggested fix.
5. **Closing sentence** — is the task solved at its core — and a one-line hint of what to reply to get findings fixed.

Example:

````markdown
**Don't merge.** 1 blocker: B1

**What changed**

Delivery was always charged. Now orders from a set amount are delivered for free.

`feat/free-delivery → main` · 3 files · +40 −2

| ID | Severity | Reviewer | Where | Summary |
|----|----------|----------|-------|---------|
| B1 | blocker | quality, regression | `delivery.py:27` | Threshold order pays delivery |
| I1 | optional | quality | `delivery.py:12` | Unclear variable name |

---

### B1 · An order for exactly the threshold amount pays for delivery · blocker
`orders/delivery.py:27` · quality, regression

**The problem:** Delivery becomes free only when the order total is strictly above the threshold. An order for exactly the threshold amount is still charged.

**Example:** A customer fills a basket worth exactly 50.00. The threshold in `settings.py` is `FREE_DELIVERY_FROM = 50`, and the checkout banner promises "free delivery from 50".

| Item | Price |
|------|-------|
| Kettle | 38.00 |
| Filter | 12.00 |

**What happens now:**

```text
total = 38.00 + 12.00         → 50.00
total > FREE_DELIVERY_FROM    → 50.00 > 50 → False
delivery_fee = 4.99
```

The customer is shown 54.99 at checkout instead of 50.00.

**What should happen:** `delivery_fee = 0` and the customer pays 50.00 — the banner and `docs/pricing.md` both say "from 50", which includes 50.

**Suggested fix:** Compare with `>=`.

```diff
- if total > FREE_DELIVERY_FROM:
+ if total >= FREE_DELIVERY_FROM:
      delivery_fee = 0
```

### I1 · The name `x` does not say it holds the order total · optional
`orders/delivery.py:12` · quality

**The problem:** The variable `x` holds the order total and the name does not show it — reading the threshold check means tracing where `x` came from.

**Suggested fix:** Rename `x` to `total`.

---

The feature works, except that B1 charges for a delivery the shop promised for free.
To fix, reply: `fix B1`
````

Order: by severity (`blocker` → `should fix` → `optional`); within one severity, bugs before improvements, then by file path. If two reviewers flag the same `file:line` + issue, they're merged into one finding under both names. With no findings, the report is just the verdict, "What changed" and the closing sentence.

Severity scale:

- `blocker` — production data loss, security breach, hard crash on common input, broken shipped contract (bugs only)
- `should fix` — wrong behaviour in plausible cases, missing tests on a risky change, regression risk, performance cliff under realistic load, lock-contending migration DDL
- `optional` — code smell with limited impact, missing-but-not-critical docs/log/metric, cosmetic issues, naming

The finding block — heading, location line, labelled sections — is parsed by [`sl-gitlab-review-comments`](../sl-gitlab-review-comments/) and posted to the merge request as written, so it is a contract between the two skills.

## Bundled resources

- [`SKILL.md`](SKILL.md) — the prompt the host agent loads
- [`scripts/list-base-branches.sh`](scripts/list-base-branches.sh) — emits JSON of candidate base branches (Step 1)
- [`references/profiles.md`](references/profiles.md) — full profile-to-reviewer mapping, auto-detect rules, synonyms (Step 4)
- [`references/reviewers/<name>.md`](references/reviewers/) — 25 reviewer prompts, one per file (Step 5)
- [`references/prompt-principles.md`](references/prompt-principles.md) — shared context-engineering principles the `skill` profile's six reviewers grade against (Step 5)
