#!/usr/bin/env node
// parse-findings.mjs — turn the sl-overall-review report (v0.10+) into JSON.
// No deps. Reads the report text on stdin, emits a normalized document on stdout.
// See SKILL.md Step 1 and references/gitlab-api.md for the contract.
//
// Input (stdin): the Markdown report printed by /sl-overall-review, e.g.
//   **Don't merge.** 1 blocker: B1
//   ...
//   ### B1 · Login query is open to injection · blocker
//   `auth/login.py:42` · quality, security-audit
//
//   **The problem:** The name is pasted into the SQL string unescaped.
//
//   **Example:** A visitor types `' OR 1=1 --` into the name field.
//
//   **What happens now:** The query matches every row, so the visitor is
//   logged in as the first user, usually the admin.
//
//   **What should happen:** No user has that name, so the login is refused.
//
//   **Suggested fix:** Pass the name as a query parameter.
//
//   ```python
//   cur.execute("SELECT * FROM users WHERE name = %s", (name,))
//   ```
//
// Parsing goes by structure, not by words, so a report in any language parses:
//   heading        #{1,6} <B|I><n> · <title> · <severity label>
//   location line  the first non-blank line under the heading:
//                  `<file>:<line>` · <reviewer>[, <reviewer>]   (backticks optional)
//   sections       a line that starts with a bold label and its colon —
//                  "**<label>:** <text>" — opens a section; it runs to the next
//                  label. The label text itself is never interpreted: the first
//                  section is the problem, the last one the suggested fix.
//   fenced blocks  ``` or ~~~ — nothing inside one is interpreted, so a diff's
//                  "- old" / "+ new" lines, "# comments" and "---" stay content.
//   end            the next finding heading, a horizontal rule (---) outside a
//                  fenced block, or end of input.
// Line breaks inside a finding are kept: tables and code blocks depend on them.
// Everything outside a finding (verdict, summary, overview table, hint) is ignored.
// Only the severity label is matched by name (English, Russian).
//
// Output (stdout):
//   {
//     "findings": [
//       {"id":"B1","category":"bug","severity":"blocker","severity_label":"blocker",
//        "title":"...","reviewers":["security-audit"],"file":"auth/login.py","line":42,
//        "sections":[{"label":"The problem","text":"..."}, ...],
//        "body":"**The problem:** ...\n\n**Example:** ...",
//        "fp":"ab12cd34"}
//     ],
//     "summary": {"count":1},
//     "warnings": ["..."]
//   }
// severity is "blocker" | "should" | "optional", or null when the label is unknown.
// body is everything under the location line, verbatim — what gets posted.
// fp is the first 8 hex of sha256("<file>|<line>|<first section's text>") with
// whitespace collapsed — the idempotency fingerprint.
// Exit: 0 always (no findings -> warning); 2 if stdin is unreadable.

import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";

const HEADING = /^ {0,3}#{1,6}\s+(.*\S)\s*$/;
const FINDING_ID = /^([BI])(\d+)$/i;
const RULE = /^ {0,3}(?:-{3,}|\*{3,}|_{3,})\s*$/;
const FENCE = /^ {0,3}(`{3,}|~{3,})(.*)$/;
// **Label:** text  or  **Label**: text — at the start of the line, colon required.
const SECTION = /^(\*\*|__)((?:(?!\1).)+?)(?:[:：]\1|\1[:：])\s*(.*)$/;
const LOCATION = /^(.+):(\d+)$/;

const SEVERITY_LABELS = {
  blocker: ["blocker", "blocking", "блокер", "блокирует"],
  should: ["should fix", "should-fix", "should", "желательно"],
  optional: ["optional", "nice to have", "по желанию"],
};
const CATEGORY = { B: "bug", I: "improvement" };

const norm = (s) => s.trim().toLowerCase().replace(/\s+/g, " ");
const unwrap = (s) => s.trim().replace(/^(`+|\*\*|__)([\s\S]*?)\1$/, "$2").trim();
const severityOf = (label) => {
  const key = norm(label);
  for (const [canon, names] of Object.entries(SEVERITY_LABELS)) if (names.includes(key)) return canon;
  return null;
};
// Join lines, dropping blank ones at both ends.
const block = (lines) => lines.join("\n").replace(/^(?:[ \t]*\n)+/, "").replace(/\s+$/, "");
const sha8 = (s) => createHash("sha256").update(s).digest("hex").slice(0, 8);

let raw;
try {
  raw = readFileSync(0, "utf8");
} catch (e) {
  process.stdout.write(JSON.stringify({ error: `cannot read stdin: ${e.message}` }) + "\n");
  process.exit(2);
}

const findings = [];
const warnings = [];
const seen = new Set();
let current = null;
let fence = null; // {char, len, at} while inside a fenced block of the current finding

function closeCurrent() {
  if (!current) return;
  const { id } = current;
  if (fence) {
    // A fence left open by the end of the finding. With nothing after it, it is
    // the tail of a wrapper around the pasted report, not part of the finding.
    if (current._body.slice(fence.at + 1).every((l) => !l.trim())) {
      const dropped = current._body.length - fence.at;
      current._body.length = fence.at;
      const last = current._sections[current._sections.length - 1];
      if (last) last.lines.splice(-dropped);
    } else {
      warnings.push(`finding ${id}: code fence is not closed`);
    }
    fence = null;
  }
  const sections = current._sections.map((s) => ({ label: s.label, text: block(s.lines) }));
  const body = block(current._body);

  if (!current.file) warnings.push(`finding ${id}: no file:line found under the heading`);
  if (!current.reviewers.length) warnings.push(`finding ${id}: no reviewer found under the heading`);
  if (sections.length === 0) {
    warnings.push(`finding ${id}: no labelled sections found — a report from sl-overall-review before 0.10.0 has to be re-run`);
  } else if (sections.length === 1) {
    warnings.push(`finding ${id}: only one section ("${sections[0].label}"); expected the problem and a suggested fix`);
  }
  for (const s of sections) {
    if (!s.text) warnings.push(`finding ${id}: section "${s.label}" is empty`);
  }
  if (current._stray && sections.length) warnings.push(`finding ${id}: text before the first section label`);

  const first = sections.length ? sections[0].text : body;
  findings.push({
    id,
    category: current.category,
    severity: current.severity,
    severity_label: current.severity_label,
    title: current.title,
    reviewers: current.reviewers,
    file: current.file,
    line: current.line,
    sections,
    body,
    fp: sha8(`${current.file}|${current.line ?? ""}|${first.replace(/\s+/g, " ").trim()}`),
  });
  current = null;
}

function openFinding(parts) {
  const id = unwrap(parts[0]).toUpperCase();
  const m = id.match(FINDING_ID);
  if (seen.has(id)) warnings.push(`finding ${id}: duplicate ID`);
  seen.add(id);
  let title = "";
  let severityLabel = "";
  if (parts.length >= 3) {
    severityLabel = unwrap(parts[parts.length - 1]);
    title = parts.slice(1, -1).join(" · ").trim();
  } else {
    title = parts.slice(1).join(" · ").trim();
    warnings.push(`finding ${id}: heading has no severity segment; severity set to null`);
  }
  const severity = severityLabel ? severityOf(severityLabel) : null;
  if (severityLabel && !severity) {
    warnings.push(`finding ${id}: severity label "${severityLabel}" not recognized; severity set to null`);
  }
  current = {
    id,
    category: CATEGORY[m[1].toUpperCase()],
    severity,
    severity_label: severityLabel,
    title,
    reviewers: [],
    file: "",
    line: null,
    _located: false,
    _stray: false,
    _body: [],
    _sections: [],
  };
}

// `auth/login.py:42` · quality, security-audit
function readLocation(text) {
  const [where, ...rest] = text.split(/\s+·\s+/);
  const loc = unwrap(where).match(LOCATION);
  if (!loc) return false;
  current.file = loc[1].trim();
  current.line = Number(loc[2]);
  current.reviewers = rest
    .join(" · ")
    .split(",")
    .map((s) => unwrap(s))
    .filter(Boolean);
  return true;
}

// A line of the finding's body: kept verbatim, and filed under the open section.
function keep(line) {
  current._body.push(line);
  const last = current._sections[current._sections.length - 1];
  if (last) last.lines.push(line);
  else if (line.trim()) current._stray = true;
}

for (const rawLine of raw.split(/\r?\n/)) {
  const line = rawLine.replace(/\s+$/, "");
  const fenceLine = line.match(FENCE);

  // Outside a finding the report has no code blocks, so a fence there can only
  // be a wrapper around the pasted report.
  if (!current && fenceLine) continue;

  if (current && fence) {
    keep(line);
    if (fenceLine && fenceLine[1][0] === fence.char && fenceLine[1].length >= fence.len && !fenceLine[2].trim()) {
      fence = null;
    }
    continue;
  }

  // An opening ``` fence cannot carry a backtick in its info string (that is inline code).
  if (current && fenceLine && !(fenceLine[1][0] === "`" && fenceLine[2].includes("`"))) {
    fence = { char: fenceLine[1][0], len: fenceLine[1].length, at: current._body.length };
    current._located = true;
    keep(line);
    continue;
  }

  const h = line.match(HEADING);
  if (h) {
    const parts = h[1].split(/\s+·\s+/);
    if (FINDING_ID.test(unwrap(parts[0]))) {
      closeCurrent();
      openFinding(parts);
      continue;
    }
    if (!current) continue;
    warnings.push(`finding ${current.id}: heading inside the finding kept as text: "${h[1]}"`);
  } else if (RULE.test(line)) {
    closeCurrent();
    continue;
  }

  if (!current) continue; // verdict, summary, overview table, closing sentence, hint

  if (!line.trim()) {
    if (current._located) keep("");
    continue;
  }

  const section = line.match(SECTION);
  if (!current._located) {
    current._located = true;
    if (!section && readLocation(line.trim())) continue;
    warnings.push(`finding ${current.id}: line under the heading is not "<file>:<line> · <reviewer>": "${line.trim()}"`);
    if (!section) continue;
  }

  if (section) {
    current._body.push(line);
    current._sections.push({ label: section[2].trim(), lines: [section[3]] });
    continue;
  }
  keep(line);
}
closeCurrent();

if (findings.length === 0) {
  warnings.push("no finding blocks matched the expected format");
}

const summary = { count: findings.length };
process.stdout.write(JSON.stringify({ findings, summary, warnings }, null, 2) + "\n");
process.exit(0);
