---
id: 0002
title: Auto-update Claude Code and the agents on it
status: in progress
created: 2026-12-05
---

# Auto-update Claude Code and the agents on it

## Request

The user, 2026-12-05, Fedora, after asking whether Claude can update itself and the other agents,
asked for an automatic updater that updates a session when nothing runs in its background and the
agent is idle, waiting for model output or between tool calls.

## Design

- A systemd user timer runs `agent_session.py autoupdate` on a schedule: `claude update`, then each
  session on an older binary is restarted on the new one only while it is quiet; a busy one is left
  for the next pass.
- Quiet means no tool call in progress and nothing in the background: no running tool (tracked by
  PreToolUse/PostToolUse hooks), no background task or queued message in its job state, and no shell
  process under it. Idle, waiting on model output and between tool calls all count as quiet.
- An idle session is respawned; one mid-turn is stopped and resumed with the update note, as
  `agent_session.py update` does. The claude-rc service restarts the same way when its session is
  quiet.
