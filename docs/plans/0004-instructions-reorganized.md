---
id: 0004
title: Global instructions reorganized, shorter, with each rule's check named
status: in-progress
created: 2026-12-05
---

# Global instructions reorganized

## Request

The user, 2026-12-05, Fedora, after I said the global instructions are long and dense and a model
follows a long rulebook unevenly: "Yea please reorganize the global instructions, you can launch a
workflow on that too". Then: "I think it should be fine if we can properly categorize and layer
the instructions" and "And trim them".

## Design

- Three layers, each holding only what applies at its scope: the global instructions (every
  session, every project), the skills (loaded for one domain), and a repo's own `AGENTS.md`
  (that repo's facts). A rule lives in the narrowest layer that covers every case it applies to.
- Inside the global layer, rules are grouped into named categories, each with one job.
- Trimmed: merged duplicates, no narration, one short line per rule where possible.
- `instructions/AGENTS.md` keeps every rule's meaning; nothing is dropped. A rule that belongs to
  one domain moves into its skill and the instructions link to it; duplicates of a skill's text
  are deleted (the Docs rule already says so).
- Ordered by how much a slip costs: the working loop and records first, then communication, code,
  tooling, git, files, machines.
- Each rule is one short line where it can be; the user's quoted words and dates stay.
- A rule a tool or hook enforces names it, so the reader knows which rules are checked and which
  rely on reading.
- Proof: a rule-by-rule inventory of the old file maps every rule to its place in the new one or a
  skill, checked independently.

## Progress

- 2026-12-05: recorded.
