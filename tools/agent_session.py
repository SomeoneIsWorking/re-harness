#!/usr/bin/env python3
"""Start and list separate Claude Code sessions, one per project.

A session started here is a top-level background session (``claude --bg``),
not a subagent: it runs in the project's own directory, picks up that
project's CLAUDE.md/AGENTS.md and memory, and the user can attach to it,
read its logs, or stop it like any session they started themselves.

  agent_session.py start <repo> --name <name> --prompt-file <file>
  agent_session.py start <repo> --name <name> --prompt "<text>"
  agent_session.py list [--all]
  agent_session.py revive <name-or-id>... [--repo DIR [--conversation ID]]
  agent_session.py update
  agent_session.py autoupdate [--install]

``start`` accepts Claude Code's trust prompt for a directory under ~/repo (the
user's own repos), refuses an untrusted one elsewhere or when a live session
already has the name or the directory,
runs ``claude --bg`` with the repo as its working directory (no ``cd`` in a
shell) and Remote Control on under the same name, so the user sees it from
every device, then confirms through ``claude agents --json`` that the new session
is up in that directory. It prints the id and the commands to follow it.

``revive`` brings an ended background session back as itself through
``claude respawn <id>``, as the agents view does: the same id, conversation and
Remote Control entry, and no new message. A name picks the newest ended session
with it; a name that is already running is refused, so a project never has two.
Never revive by ``claude --resume`` into a new session: that makes a second
session with the same name. Only a session no longer listed at all (killed
outright) is resumed, with ``--repo DIR``: its newest conversation there, under
the same name and with Remote Control. ``--conversation ID`` names the conversation
where several ran in that repo.

``update`` runs ``claude update``, then restarts each background session that
runs an older binary: an idle one through ``claude respawn <id>``; a working
one is stopped and resumed with a note that it was updated and should carry
on, since a restart interrupts its turn and kills its background jobs. The
remote-control user service (claude_rc.py) on an older binary is restarted a
minute later, so the session that ran the update can finish its reply, and it
reattaches its conversation. It ends by listing each session's running version.

``autoupdate`` does the same unattended, restarting a session only while it is
quiet (session_activity.py: no tool call running, no background task or shell);
a busy one waits for the next pass. ``--install`` writes and enables a systemd
user timer that runs it every 15 minutes.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import claude_rc
import session_activity


def project_plugin(repo: Path):
    """The re-harness plugin a project install put above `repo` (install_skills.py --project)."""
    for folder in (repo, *repo.parents):
        plugin = folder / ".claude/re-harness"
        if (plugin / ".claude-plugin/plugin.json").is_file():
            return plugin
    return None


TOP_LEVEL_REFUSED_MODELS = ("sonnet", "haiku")

def sessions(ended: bool = False) -> list[dict]:
    """Live sessions; with `ended`, background sessions that finished or were stopped too."""
    argv = ["claude", "agents", "--json"] + (["--all"] if ended else [])
    reply = subprocess.run(argv, check=True, capture_output=True, text=True)
    return json.loads(reply.stdout or "[]")



CONFIG = Path.home() / ".claude.json"
# The user's own repos; the tool accepts the trust prompt only under here.
OWN_REPOS = Path.home() / "repo"


def trusted(repo: Path) -> bool:
    """Claude Code records an accepted trust prompt per directory."""
    projects = json.loads(CONFIG.read_text()).get("projects", {})
    return bool(projects.get(str(repo), {}).get("hasTrustDialogAccepted"))


def trust(repo: Path) -> None:
    """Record the trust prompt as accepted for `repo`, as the dialog would.
    Written to a sibling file and renamed, so a reader never sees half a file."""
    config = json.loads(CONFIG.read_text())
    entry = config.setdefault("projects", {}).setdefault(str(repo), {})
    entry["hasTrustDialogAccepted"] = True
    staged = CONFIG.with_name(CONFIG.name + ".agent_session")
    staged.write_text(json.dumps(config, indent=2))
    staged.replace(CONFIG)
    print("trusted %s (the user's own repos accept the prompt through this "
          "tool)" % repo)


def refuse(message: str) -> None:
    print("agent_session: " + message, file=sys.stderr)
    sys.exit(2)


def start(args: argparse.Namespace) -> int:
    repo = Path(args.repo).expanduser().resolve()
    if not repo.is_dir():
        refuse("%s is not a directory" % repo)
    if not trusted(repo):
        if not repo.is_relative_to(OWN_REPOS):
            refuse("%s is not a trusted workspace and is outside %s; the user "
                   "accepts it once by running `claude` there" % (repo,
                                                                OWN_REPOS))
        trust(repo)
    if args.prompt_file:
        prompt = Path(args.prompt_file).expanduser().read_text()
    else:
        prompt = args.prompt or ""
    if not prompt.strip():
        refuse("the prompt is empty")
    if args.model and any(m in args.model.lower() for m in TOP_LEVEL_REFUSED_MODELS):
        refuse("a top-level session never runs on Sonnet or Haiku (AGENTS.md, Tooling): %r"
               % args.model)
    for live in sessions():
        if live.get("name") == args.name:
            refuse("a session named %r is already running (id %s, %s)" %
                   (args.name, live.get("id"), live.get("cwd")))
        if live.get("cwd") == str(repo) and not args.allow_shared_dir:
            refuse("session %r (id %s) already runs in %s; pass "
                   "--allow-shared-dir to start a second one there" %
                   (live.get("name"), live.get("id"), repo))
    argv = ["claude", "--bg", "--name", args.name, "--remote-control", args.name]
    plugin = project_plugin(repo)
    if plugin:
        argv += ["--plugin-dir", str(plugin)]
    if args.model:
        argv += ["--model", args.model]
    if args.effort:
        argv += ["--effort", args.effort]
    argv.append(prompt)
    launched = subprocess.run(argv, cwd=repo, capture_output=True, text=True)
    output = launched.stdout + launched.stderr
    if launched.returncode != 0:
        refuse("claude --bg failed (%d): %s" % (launched.returncode,
                                                output.strip()))
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        for live in sessions():
            if live.get("name") == args.name:
                if live.get("cwd") != str(repo):
                    refuse("session %s started in %s, not %s" %
                           (live.get("id"), live.get("cwd"), repo))
                print("started %r: id %s in %s (%s)" %
                      (args.name, live.get("id"), repo, live.get("state")))
                print("  follow: claude logs %s | attach: claude attach %s | "
                      "stop: claude stop %s" % ((live.get("id"),) * 3))
                return 0
        time.sleep(1)
    match = re.search(r"\b[0-9a-f]{8}\b", output)
    refuse("claude --bg returned but no session named %r appeared in "
           "`claude agents --json` within 30 s (it printed: %s)" %
           (args.name, match.group(0) if match else output.strip()))
    return 2


def running_version(pid: int | None) -> str:
    """Claude Code runs from versions/<version>; a session's binary names it."""
    if pid is None:
        return "stopped"
    try:
        return Path(os.readlink("/proc/%d/exe" % pid)).name
    except OSError:
        return "stopped"


def installed_version() -> str:
    claude = shutil.which("claude")
    if claude is None:
        refuse("claude is not on PATH")
    return Path(claude).resolve().name


def last_model(transcript: Path) -> str:
    """The model the conversation last ran on; a bare resume or the `opus` alias can start an older one."""
    found = re.findall(r'"model":"(claude-[^"]+)"', transcript.read_text(errors="replace"))
    return found[-1] if found else ""


def resume_conversation(name: str, repo: Path, conversation: str | None = None) -> bool:
    """Resumes a conversation run in repo, the newest by default, as a background session named name.

    For a session that no longer shows in ``claude agents --all`` (killed outright), so
    ``claude respawn`` cannot find it. Its conversation file is still on disk.
    """
    for live in sessions():
        if live.get("sessionId") == conversation if conversation else live.get("cwd") == str(repo):
            print("%s already has a live session: %r (id %s); a renamed agent is still itself, so "
                  "nothing was resumed" % (repo, live.get("name"), live.get("id")), file=sys.stderr)
            return False
    project = Path.home() / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(repo))
    transcripts = sorted(project.glob("%s.jsonl" % (conversation or "*")), key=lambda f: f.stat().st_mtime)
    if not transcripts:
        print("no conversation %sof %s in %s" % (conversation + " " if conversation else "", repo, project),
              file=sys.stderr)
        return False
    chosen = transcripts[-1].stem
    model = last_model(transcripts[-1])
    print("%s is not listed; resuming its conversation %s" % (name, chosen))
    return subprocess.run(["claude", "--bg", "--resume", chosen, *(["--model", model] if model else []), "--name", name,
                           "--remote-control", name], cwd=repo).returncode == 0


def revive(args: argparse.Namespace) -> int:
    if args.conversation and (not args.repo or len(args.sessions) != 1):
        refuse("--conversation needs --repo and exactly one name")
    known = sessions(ended=True)
    failed = []
    for wanted in args.sessions:
        # A session's state can read blocked or failed after its process died (a power loss).
        running = [s for s in known if wanted in (s.get("name"), s.get("id"))
                   and running_version(s.get("pid")) != "stopped"]
        if running:
            print("%s is already running (id %s)" % (wanted, running[0].get("id")))
            continue
        ended = sorted((s for s in known if wanted in (s.get("name"), s.get("id"))
                        and s.get("id")), key=lambda s: s.get("startedAt") or 0)
        if not ended:
            if args.repo and resume_conversation(wanted, Path(args.repo).expanduser().resolve(), args.conversation):
                continue
            print("no background session named or with id %r%s" % (
                wanted, "" if args.repo else "; pass --repo DIR to resume its newest conversation"),
                file=sys.stderr)
            failed.append(wanted)
            continue
        session = ended[-1]
        if subprocess.run(["claude", "respawn", session["id"]], cwd=session["cwd"]).returncode != 0:
            failed.append(wanted)
    if failed:
        print("could not revive: %s" % " ".join(failed), file=sys.stderr)
        return 1
    return 0


def list_sessions(args: argparse.Namespace) -> int:
    live = sessions(ended=getattr(args, "all", False))
    current = installed_version()
    for session in live:
        version = running_version(session.get("pid"))
        print("%-8s %-24s %-8s %-9s%s %s" % (
            session.get("id"), session.get("name"), session.get("state"),
            version, " " if version in (current, "stopped") else "*",
            session.get("cwd")))
    print("%d session(s); installed %s, * runs an older version" %
          (len(live), current))
    return 0


RESUME_NOTE = ("Claude Code was updated to %s and this session was restarted on "
               "it, which interrupted your turn and stopped any background jobs "
               "it had running. If you were in the middle of something, continue "
               "it, and rerun any background job that was cut off.")


DAEMON_LOG = Path.home() / ".claude" / "daemon.log"


def daemon_log_size() -> int:
    return DAEMON_LOG.stat().st_size if DAEMON_LOG.exists() else 0


def wait_settled(short: str, offset: int) -> None:
    """Resuming before the daemon logs the stop as settled starts a copy instead."""
    deadline = time.monotonic() + 60
    marker = "bg settled %s " % short
    while True:
        with DAEMON_LOG.open(errors="replace") as log:
            log.seek(offset)
            if marker in log.read():
                return
        if time.monotonic() > deadline:
            refuse("the daemon did not settle session %s within 60 s" % short)
        time.sleep(0.5)


def restart_working(session: dict, version: str) -> int:
    """Interrupts a working session and resumes it on the new binary with a note."""
    offset = daemon_log_size()
    subprocess.run(["claude", "stop", session["id"]], check=True, capture_output=True)
    wait_settled(session["id"], offset)
    remote = ["--name", session["name"], "--remote-control", session["name"]] if session.get("name") else []
    return subprocess.run(["claude", "--bg", "--resume", session["sessionId"], *remote,
                           RESUME_NOTE % version], cwd=session["cwd"]).returncode


def restart_on(session: dict, version: str) -> int:
    """Restarts a background session on `version`: respawn when idle, else stop and resume with a note."""
    working = session.get("state") == "working" or session.get("status") == "busy"
    if working:
        return restart_working(session, version)
    return subprocess.run(["claude", "respawn", session["id"]]).returncode


def stale_background(version: str) -> list[dict]:
    # respawn --all would also restart current sessions; go one by one.
    return [s for s in sessions() if s.get("id")
            and running_version(s.get("pid")) not in (version, "stopped")]


def update(args: argparse.Namespace) -> int:
    before = installed_version()
    subprocess.run(["claude", "update"], check=True)
    after = installed_version()
    print("claude %s -> %s" % (before, after) if after != before
          else "claude %s is the latest" % after)
    failed = [s["id"] for s in stale_background(after) if restart_on(s, after) != 0]
    if not claude_rc.restart_if_stale(after, delay=60):
        stale = [s.get("name") for s in sessions() if not s.get("id")
                 and running_version(s.get("pid")) not in (after, "stopped")]
        for name in stale:
            print("left %s running: not a background session or the claude-rc service" % name)
    list_sessions(args)
    if failed:
        print("could not restart: %s" % " ".join(failed), file=sys.stderr)
        return 1
    return 0


TIMER = "claude-autoupdate"
UNIT_DIR = Path.home() / ".config" / "systemd" / "user"


def install_timer() -> int:
    shell = os.environ.get("SHELL") or refuse("SHELL is not set")
    tool = Path(__file__).resolve()
    command = "exec uv run --frozen --project %s python %s autoupdate" % (tool.parent.parent, tool)
    UNIT_DIR.mkdir(parents=True, exist_ok=True)
    (UNIT_DIR / (TIMER + ".service")).write_text("\n".join([
        "[Unit]", "Description=Update Claude Code and restart quiet sessions on it", "",
        "[Service]", "Type=oneshot", "ExecStart=%s -i -c '%s'" % (shell, command), ""]))
    (UNIT_DIR / (TIMER + ".timer")).write_text("\n".join([
        "[Unit]", "Description=Run %s every 15 minutes" % TIMER, "",
        "[Timer]", "OnBootSec=10min", "OnUnitActiveSec=15min", "",
        "[Install]", "WantedBy=timers.target", ""]))
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "--user", "enable", "--now", TIMER + ".timer"], check=True)
    print("installed and started %s.timer (every 15 minutes)" % TIMER)
    return 0


def autoupdate(args: argparse.Namespace) -> int:
    if args.install:
        return install_timer()
    before = installed_version()
    subprocess.run(["claude", "update"], check=True, capture_output=True)
    after = installed_version()
    if after != before:
        print("claude %s -> %s" % (before, after))
    records = {r.get("sessionId"): r for r in session_activity.live_sessions()}
    failed = []
    for session in stale_background(after):
        reason = session_activity.busy_reason(records.get(session.get("sessionId"), session))
        if reason:
            print("left %s on %s for now: %s" % (session.get("name"), running_version(session.get("pid")), reason))
            continue
        print("restarting %s on %s" % (session.get("name"), after))
        if restart_on(session, after) != 0:
            failed.append(session["id"])
    if claude_rc.running_versions() - {after}:
        pids = claude_rc.service_pids()
        busy = [(r.get("name"), session_activity.busy_reason(r)) for r in records.values() if r.get("pid") in pids]
        busy = [(name, reason) for name, reason in busy if reason]
        if busy:
            print("left %s on its old binary for now: %s" % (claude_rc.UNIT, "; ".join("%s: %s" % b for b in busy)))
        else:
            claude_rc.schedule_restart(5)
    if failed:
        print("could not restart: %s" % " ".join(failed), file=sys.stderr)
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    begin = commands.add_parser("start", help="start a named session in a repo")
    begin.add_argument("repo")
    begin.add_argument("--name", required=True)
    prompt = begin.add_mutually_exclusive_group(required=True)
    prompt.add_argument("--prompt-file")
    prompt.add_argument("--prompt")
    begin.add_argument("--model")
    begin.add_argument("--effort")
    begin.add_argument("--allow-shared-dir", action="store_true")
    begin.set_defaults(run=start)
    show = commands.add_parser("list", help="list live sessions")
    show.add_argument("--all", action="store_true", help="also list ended background sessions")
    show.set_defaults(run=list_sessions)
    back = commands.add_parser(
        "revive", help="bring ended background sessions back as themselves (claude respawn), with no message")
    back.add_argument("sessions", nargs="+", metavar="name-or-id")
    back.add_argument("--repo", help="for a session no longer listed: resume the newest "
                      "conversation run in this repo under the given name")
    back.add_argument("--conversation", metavar="ID", help="with --repo: resume this conversation, not the newest")
    back.set_defaults(run=revive)
    upgrade = commands.add_parser(
        "update", help="update Claude Code and restart background sessions and the claude-rc service on it")
    upgrade.set_defaults(run=update)
    auto = commands.add_parser(
        "autoupdate", help="update Claude Code and restart only the sessions that are quiet (for a timer)")
    auto.add_argument("--install", action="store_true", help="write and enable the systemd user timer that runs it")
    auto.set_defaults(run=autoupdate)
    args = parser.parse_args()
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
