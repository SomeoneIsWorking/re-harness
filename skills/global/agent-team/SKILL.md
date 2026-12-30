---
name: agent-team
description: "How the user's Claude sessions across their machines work as one team: reaching a session, names, coordinators, file ownership, what a message carries, peer messages. Use before sending or answering a cross-session message, starting a coordinator, or splitting work between agents."
---

# Agents across machines

The user's Claude sessions across their machines work as one team through `SendMessage`. Which
machines exist, how each is reached and which session coordinates are private facts in the user's
private user-records repo (`~/repo/shared/user-records/DEVICES.md`), never in this public repo.

- Reach another session by its name from `ListAgents`, adding the row's `[ref]` when a name shows on
  two rows. To reply, copy the incoming message's `from` exactly as `to`. A background coordinator
  or project agent meant to be reached from another machine starts with `--remote-control <name>`
  as well as `--name <name>`.
- Check that the session is alive before messaging it: its process runs and its transcript moved
  recently (`session_activity.py show`, the transcript's last entry), and its Remote Control entry
  is not archived (`get_session`; an archived one is unarchived, and a disconnected one is
  respawned once it is idle). A dead one is revived first.
- Give each session a name no other machine uses, with the machine in it when two machines run the
  same role (`psx-mac`, not a second `psx`) (`agent_session.py start` refuses a name live on this
  machine).
- `crossSessionInbound` is `accept` in user settings on every machine; a held message means fix that
  setting rather than approving messages one by one.
- A coordinator reads what is on the agenda from `catalog.py agenda` (`project-state`), not from memory or messages.
- One grand coordinator (the user's main session, named in the user-records devices file) sits over one coordinator or agent per
  project. A project's coordinator runs it day to day and sends the grand coordinator only
  milestones and anything touching another project or a machine's security limits. The grand coordinator relays to the user and between projects and does not do a
  project agent's work. Hands-on work of its own (investigating, editing, building, long checks) runs in background
  subagents, so its chat stays free for the user; in the chat it only relays, answers and decides (user, 2026-12-29).
- A question for the user is asked once, in the session that needs the answer (user, 2026-12-24). An agent that takes
  an answer only from the user directly asks in its own session, with everything needed to decide, and tells the
  coordinator at most that a question waits there; it does not send the question on. The coordinator then points the
  user to that session and does not ask it again itself.
- The grand coordinator looks for idle agents every hour, above all at night, when the machines are free: one with open work
  is told to go on, a finished one is closed (user, 2026-12-30). An agent whose next step is known takes it instead of ending on a report.
- A coordinator does not relay an agent's options to the user or ask which agent takes a bug: it
  hands the decision and the work to the owning or nearest agent, which decides, does it itself or
  through a subagent, and reports the result.
- Every area of code has one owning agent, named when the work is split. Another agent that needs a
  change there sends it to the owner through its coordinator rather than editing in parallel;
  uncommitted edits in someone else's area are left alone.
- A message leads with a first line that stands on its own. Report landed work by commit hash with
  its measurement, and handoffs with the exact files, functions and contract involved.
- A machine the others cannot reach pulls the work it takes part in; it is never pushed to it.
