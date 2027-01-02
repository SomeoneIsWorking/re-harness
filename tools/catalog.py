#!/usr/bin/env python3
"""catalog.py — a tiny, dependency-free atomic-work and issue catalog.

A greppable registry of atomic tasks, bugs, investigations, blockers, findings,
root causes, and DEAD ENDS for a codebase. One Markdown file per entry under a
catalog dir (default `docs/issues/`), each with a small frontmatter block so it
stays human-readable and `grep`-able even without this tool. Entries can link to
project-state items without becoming the state inventory.

Zero dependencies (Python 3.8+ stdlib only). Run from a project root:

    catalog.py add "shader colors wrong" --symptom "creature meshes render grey" \
        --state-item S014 --tags render,material --status open
    catalog.py search "grey enemy"          # rank by symptom/title/tag/body match
    catalog.py list --status open
    catalog.py show 7
    catalog.py resolve 7 "p_Masks.B is the emissive mask, not zone C"
    catalog.py deadend 7 "tried tinting per-vertex -> wrong, blend is in the DXBC"

Storage: docs/issues/0007-shader-colors-wrong.md  (override with --dir or
$CATALOG_DIR). Entries are plain Markdown; edit them by hand freely.
"""
import argparse
import datetime
import os
import re
import subprocess
import sys
import textwrap


def _default_dir():
    env = os.environ.get("CATALOG_DIR")
    if env:
        return env
    here = os.path.abspath(os.getcwd())
    while True:
        candidate = os.path.join(here, "docs", "issues")
        if os.path.isdir(candidate):
            return candidate
        parent = os.path.dirname(here)
        if parent == here:
            break
        here = parent
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True,
                             text=True, timeout=5)
        if top.returncode == 0 and top.stdout.strip():
            return os.path.join(top.stdout.strip(), "docs", "issues")
    except (OSError, subprocess.SubprocessError):
        pass
    return "docs/issues"


DEFAULT_DIR = _default_dir()
STATUSES = ("open", "investigating", "resolved", "wontfix", "dead-end")
PLAN_STATUSES = ("planned", "in-progress", "done", "dropped")
RECORD_DOCS = ("docs/project-goals.md", "docs/project-state.md")
FM_RE = re.compile(r"^---\n(.*?)\n---\n(.*)$", re.DOTALL)


def _now():
    return datetime.date.today().isoformat()


def _slug(text, maxlen=48):
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (s[:maxlen].rstrip("-")) or "issue"


def _state_item_id(text):
    value = text.upper()
    if not re.fullmatch(r"S\d+", value):
        raise argparse.ArgumentTypeError("must be an ID such as S014")
    return value


def _parse(path):
    """Parse an entry file -> dict(meta..., body=..., path=...). Tolerant."""
    with open(path, encoding="utf-8") as f:
        raw = f.read()
    meta, body = {}, raw
    m = FM_RE.match(raw)
    if m:
        body = m.group(2)
        for line in m.group(1).splitlines():
            if ":" in line:
                k, _, v = line.partition(":")
                meta[k.strip()] = v.strip()
    try:
        meta["id_num"] = int(meta.get("id", "0"))
    except ValueError:
        meta["id_num"] = 0
    meta["tags_list"] = [t for t in re.split(r"[,\s]+", meta.get("tags", "")) if t]
    meta["state_items_list"] = [s.upper() for s in re.split(r"[,\s]+", meta.get("state_items", "")) if s]
    meta["path"] = path
    meta["body"] = body.strip()
    return meta


def _load_all(cdir, *, refuse_if_missing=True):
    # A missing catalog refuses: an empty search would read as "looked and found nothing".
    if not os.path.isdir(cdir):
        if not refuse_if_missing:
            return []
        sys.exit(f"catalog: {os.path.abspath(cdir)} does not exist; "
                 f"set $CATALOG_DIR or --dir, or `catalog.py add --init` to create it")
    out = []
    for name in sorted(os.listdir(cdir)):
        if name.endswith(".md") and name.lower() != "readme.md":
            out.append(_parse(os.path.join(cdir, name)))
    return out


def _find(cdir, ident):
    ident = str(ident).lstrip("#")
    for e in _load_all(cdir):
        if str(e["id_num"]) == ident or e.get("id") == ident:
            return e
    return None


def _write(cdir, meta, body):
    order = ["id", "title", "status", "symptom", "state_items", "tags", "created", "updated"]
    keys = order + [k for k in meta if k not in order and not k.endswith("_list")
                    and k not in ("id_num", "path", "body")]
    fm = "\n".join(f"{k}: {meta[k]}" for k in keys if k in meta and meta[k] != "")
    path = meta["path"]
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"---\n{fm}\n---\n\n{body.strip()}\n")
    return path


def cmd_add(args):
    cdir = args.dir
    if not os.path.isdir(cdir):
        if not args.init:
            sys.stderr.write(f"catalog: {cdir} does not exist; pass --dir for an existing "
                             f"catalog or --init to create it\n")
            raise SystemExit(2)
        os.makedirs(cdir, exist_ok=True)
    nid = max([e["id_num"] for e in _load_all(cdir)], default=0) + 1
    fname = f"{nid:04d}-{_slug(args.title)}.md"
    path = os.path.join(cdir, fname)
    meta = {
        "id": str(nid), "title": args.title, "status": args.status,
        "symptom": args.symptom or "", "tags": ",".join(args.tags or []),
        "state_items": ",".join(args.state_items or []),
        "created": _now(), "updated": _now(), "path": path,
    }
    body = args.body or textwrap.dedent("""\
        ## Root cause


        ## What was tried / dead ends


        ## Resolution
        """)
    _write(cdir, meta, body)
    print(f"created #{nid}: {path}")


def _append_note(cdir, ident, heading, note, new_status=None):
    e = _find(cdir, ident)
    if not e:
        sys.exit(f"no entry #{ident} in {cdir}")
    stamp = _now()
    body = e["body"] + f"\n\n### {heading} ({stamp})\n{note}\n"
    if new_status:
        e["status"] = new_status
    e["updated"] = stamp
    _write(cdir, e, body)
    print(f"updated #{e['id_num']} [{e['status']}]: {e['path']}")


def cmd_resolve(args):
    _append_note(args.dir, args.id, "Resolution", args.note, "resolved")


def cmd_deadend(args):
    _append_note(args.dir, args.id, "Dead end", args.note, None)


def cmd_note(args):
    _append_note(args.dir, args.id, "Note", args.note,
                 args.status if args.status else None)


def cmd_reopen(args):
    _append_note(args.dir, args.id, "Reopened", args.note or "reopened", "open")


def _score(e, terms):
    hay = {
        "symptom": e.get("symptom", "").lower(), "title": e.get("title", "").lower(),
        "state_items": " ".join(e["state_items_list"]).lower(),
        "tags": " ".join(e["tags_list"]).lower(), "body": e["body"].lower(),
    }
    weights = {"symptom": 5, "title": 4, "state_items": 3, "tags": 3, "body": 1}
    score = 0
    for t in terms:
        for field, text in hay.items():
            score += text.count(t) * weights[field]
    return score


def cmd_search(args):
    terms = [t.lower() for t in re.split(r"\s+", args.query.strip()) if t]
    entries = _load_all(args.dir, refuse_if_missing=True)
    scored = [(s, e) for e in entries if (s := _score(e, terms)) > 0]
    scored.sort(key=lambda x: (-x[0], x[1]["id_num"]))
    if not scored:
        print(f"(no matches) in {len(entries)} entr{'y' if len(entries) == 1 else 'ies'} "
              f"under {os.path.abspath(args.dir)} for {terms!r}")
        return
    for score, e in scored[: args.limit]:
        _print_row(e, extra=f"score={score}")
        snip = _snippet(e, terms)
        if snip:
            print(f"      … {snip}")


def _snippet(e, terms, width=120):
    text = f"{e.get('symptom','')} {e['body']}".replace("\n", " ")
    low = text.lower()
    for t in terms:
        i = low.find(t)
        if i >= 0:
            start = max(0, i - 30)
            return text[start:start + width].strip()
    return ""


def _print_row(e, extra=""):
    tags = ",".join(e["tags_list"])
    state_items = ",".join(e["state_items_list"])
    print(f"  #{e['id_num']:<4} [{e.get('status','?'):<13}] {e.get('title','')}"
          + (f"  <{state_items}>" if state_items else "")
          + (f"  ({tags})" if tags else "") + (f"  {extra}" if extra else ""))


def cmd_list(args):
    entries = _load_all(args.dir)
    if args.status:
        entries = [e for e in entries if e.get("status") == args.status]
    if args.tag:
        entries = [e for e in entries if args.tag in e["tags_list"]]
    if args.state_item:
        entries = [e for e in entries if args.state_item in e["state_items_list"]]
    entries.sort(key=lambda e: e["id_num"])
    if not entries:
        print("(no entries)")
        return
    for e in entries:
        _print_row(e)
    print(f"\n{len(entries)} entr{'y' if len(entries)==1 else 'ies'} in {args.dir}")


def cmd_show(args):
    e = _find(args.dir, args.id)
    if not e:
        sys.exit(f"no entry #{args.id} in {args.dir}")
    with open(e["path"], encoding="utf-8") as f:
        sys.stdout.write(f.read())




def record_kind(relpath):
    """'issue' or 'plan' for a record file path relative to its repo, else None."""
    parts = relpath.replace(os.sep, "/").split("/")
    if len(parts) == 3 and parts[0] == "docs" and parts[2].endswith(".md"):
        return {"issues": "issue", "plans": "plan"}.get(parts[1])
    return None


def record_problems(path, kind):
    """What keeps a record from stating its own progress; empty when it does."""
    with open(path, encoding="utf-8") as f:
        raw = f.read()
    if not FM_RE.match(raw):
        return ["no frontmatter: add id, title, status, created"]
    meta = _parse(path)
    allowed = STATUSES if kind == "issue" else PLAN_STATUSES
    problems = [f"missing {k}" for k in ("id", "title", "status") if not meta.get(k)]
    status = meta.get("status")
    if status and status not in allowed:
        problems.append(f"status {status!r} is not one of {', '.join(allowed)}")
    return problems


def cmd_check(args):
    cdir = os.path.abspath(args.dir)
    # A repo root names its own docs/issues.
    if os.path.isdir(os.path.join(cdir, "docs")) and os.path.basename(cdir) != "issues":
        cdir = os.path.join(cdir, "docs", "issues")
    top = os.path.dirname(os.path.dirname(cdir))
    if args.files:
        paths = [os.path.relpath(os.path.abspath(f), top) for f in args.files]
    else:
        paths = [f"docs/{d}/{n}" for d in ("issues", "plans")
                 if os.path.isdir(os.path.join(top, "docs", d))
                 for n in sorted(os.listdir(os.path.join(top, "docs", d)))]
        paths += [f"{d} is missing" for d in RECORD_DOCS if not os.path.isfile(os.path.join(top, d))]
    bad = 0
    for rel in paths:
        if rel.endswith(" is missing"):
            print(rel)
            bad += 1
            continue
        kind = record_kind(rel)
        if kind is None or not os.path.isfile(os.path.join(top, rel)):
            continue
        for problem in record_problems(os.path.join(top, rel), kind):
            print(f"{rel}: {problem}")
            bad += 1
    print(f"{bad} problem{'' if bad == 1 else 's'} in {top}")
    sys.exit(1 if bad else 0)


STATE_WORDS = ("verified", "partial", "blocked", "missing")


def _focus(state_text):
    """The project's current focus, from 'Current focus: X' or a '## Current focus' section."""
    lines = state_text.splitlines()
    for i, line in enumerate(lines):
        if line.lower().startswith("current focus:"):
            return line.split(":", 1)[1].strip()
        if line.strip().lower() == "## current focus":
            return next((x.strip() for x in lines[i + 1:] if x.strip()), "")
    return ""


def project_overview(top):
    """One project's progress in small detail, from its own records."""
    state = open(os.path.join(top, "docs", "project-state.md"), encoding="utf-8").read()
    counts = dict.fromkeys(STATE_WORDS, 0)
    for line in state.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 3 and re.fullmatch(r"S\d+", cells[0]):
            word = next((w for w in STATE_WORDS if cells[2].lower().startswith(w)), None)
            if word:
                counts[word] += 1
    records = {d: _load_all(os.path.join(top, "docs", d), refuse_if_missing=False) for d in ("issues", "plans")}
    active = [e for e in records["plans"] if e.get("status") == "in-progress"]
    when = subprocess.run(["git", "-C", top, "log", "-1", "--format=%cs", "--", "docs"],
                          capture_output=True, text=True).stdout.strip()
    return {
        "name": os.path.basename(top),
        "focus": f"Shelved: {why}" if (why := shelving(top)) else _focus(state), "counts": counts, "updated": when or "?",
        "open_issues": sum(e.get("status") in ("open", "investigating") for e in records["issues"]),
        "planned": sum(e.get("status") == "planned" for e in records["plans"]),
        "active": [f"{e.get('id')} {e.get('title')}" for e in active],
    }


def overview_markdown(rows, roots):
    out = ["# Projects", "",
           f"Every repo with `docs/project-state.md` under {', '.join(roots)}, from its own records, made"
           f" {datetime.date.today().isoformat()} by `catalog.py overview --write`. The repo's records are the"
           " authority; regenerate before reading progress from here.", "",
           "| Project | Records updated | State (verified / partial / blocked / missing) | Open issues | Plans planned | Current focus |",
           "|---|---|---|---|---|---|"]
    for r in rows:
        c = r["counts"]
        focus = r["focus"].replace("|", "/")
        out.append(f"| {r['name']} | {r['updated']} | {c['verified']} / {c['partial']} / {c['blocked']} / {c['missing']}"
                   f" | {r['open_issues']} | {r['planned']} | {focus[:140] + ('...' if len(focus) > 140 else '')} |")
    out += ["", "## Plans in progress", ""]
    for r in rows:
        for title in r["active"]:
            out.append(f"- {r['name']}: {title}")
    return "\n".join(out) + "\n"


def cmd_overview(args):
    roots = [os.path.abspath(os.path.expanduser(d)) for d in args.root]
    tops = sorted({os.path.join(root, n) for root in roots for n in os.listdir(root)
                   if os.path.isfile(os.path.join(root, n, "docs", "project-state.md"))}, key=lambda t: os.path.basename(t).lower())
    text = overview_markdown([project_overview(t) for t in tops], [r.replace(os.path.expanduser("~"), "~") for r in roots])
    if args.write:
        with open(args.write, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"wrote {args.write}: {len(tops)} projects")
    else:
        print(text, end="")


AGENDA_STATUSES = {"issues": ("open", "investigating"), "plans": ("in-progress", "planned")}
# Trees that hold other repos' files, or none of ours.
AGENDA_SKIP = {".git", "node_modules", "build", "scratch", "thirdparty", "vendor", "external", "env-assets"}


def own_repos(root):
    """Every repo of its own under root, at any depth; submodules and worktrees have a .git file."""
    for top, dirs, _ in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in AGENDA_SKIP and not os.path.isfile(os.path.join(top, d, ".git")))
        if os.path.isdir(os.path.join(top, ".git")):
            yield top
            dirs.clear()


def repos_with_records(root):
    """The repos under root with docs/issues or docs/plans."""
    return (top for top in own_repos(root)
            if any(os.path.isdir(os.path.join(top, "docs", kind)) for kind in AGENDA_STATUSES))


def project_docs(top):
    """A repo's README, changelog and every Markdown file below docs/."""
    for name in ("README.md", "CHANGELOG.md"):
        if os.path.isfile(os.path.join(top, name)):
            yield os.path.join(top, name)
    for folder, dirs, names in os.walk(os.path.join(top, "docs")):
        dirs[:] = sorted(d for d in dirs if d not in AGENDA_SKIP)
        yield from (os.path.join(folder, n) for n in sorted(names) if n.endswith(".md"))


def lines_about(top, words):
    """The (file, line number, text) of a repo's docs that hold every word, in any case."""
    out = []
    for path in project_docs(top):
        with open(path, encoding="utf-8", errors="replace") as f:
            out += [(os.path.relpath(path, top), i, line.strip()) for i, line in enumerate(f, 1)
                    if all(w in line.lower() for w in words)]
    return out


def cmd_where(args):
    root = os.path.abspath(os.path.expanduser(args.root))
    words = [w.lower() for w in args.words]
    found = [(os.path.relpath(top, root), lines) for top in own_repos(root) if (lines := lines_about(top, words))]
    if not found:
        sys.exit(f"no project's docs under {root} have a line with {' '.join(args.words)!r}; try fewer words or the code")
    found.sort(key=lambda f: -len(f[1]))
    for name, lines in found:
        print(f"{name}: {len(lines)} lines")
        for path, number, text in lines[:args.limit]:
            print(f"  {path}:{number}: {text[:200]}")


def shelving(top):
    """What follows 'Shelved:' in a repo's state doc, '' for a project that may be worked on."""
    path = os.path.join(top, "docs", "project-state.md")
    if not os.path.isfile(path):
        return ""
    with open(path, encoding="utf-8") as f:
        found = re.search(r"^Shelved:[ \t]*(\S.*)$", f.read(), re.MULTILINE)
    return found.group(1).strip() if found else ""


def project_agenda(top):
    """A repo's (kind, entry) pairs still to be done, issues first, the one updated last first."""
    out = []
    for kind, statuses in AGENDA_STATUSES.items():
        entries = [e for e in _load_all(os.path.join(top, "docs", kind), refuse_if_missing=False)
                   if e.get("status") in statuses]
        entries.sort(key=_touched, reverse=True)
        out += [(kind[:-1], e) for e in entries]
    return out


def _touched(entry):
    return entry.get("updated") or entry.get("created") or ""


def cmd_agenda(args):
    root = os.path.abspath(os.path.expanduser(args.root))
    tops = {os.path.relpath(top, root): top for top in repos_with_records(root)}
    projects = [(name, project_agenda(top)) for name, top in tops.items()]
    if args.project:
        projects = [(name, items) for name, items in projects if args.project.lower() in name.lower()]
        if not projects:
            sys.exit(f"no project with records under {root} matches {args.project!r}")
    shelved = {name: why for name, top in tops.items() if (why := shelving(top))}
    # Asked for by name, a shelved project still shows its items.
    held = [(name, items) for name, items in projects if name in shelved and not args.project]
    projects = [(name, items) for name, items in projects if items and (args.project or name not in shelved)]
    projects.sort(key=lambda p: max(_touched(e) for _, e in p[1]), reverse=True)
    totals = dict.fromkeys(("issue", "plan"), 0)
    for name, items in projects:
        counts = {kind: sum(k == kind for k, _ in items) for kind in totals}
        for kind in totals:
            totals[kind] += counts[kind]
        mark = f" SHELVED {shelved[name]}:" if name in shelved else ""
        print(f"{name}:{mark} {counts['issue']} issues, {counts['plan']} plans, last updated {max(_touched(e) for _, e in items) or '?'}")
        if not args.counts:
            for kind, e in items:
                print(f"  {kind} {e.get('id', '?')} [{e['status']}] {e.get('title', '')}")
    print(f"\n{totals['issue']} issues and {totals['plan']} plans to be done in {len(projects)} projects under {root}")
    if held:
        print("\nShelved by the user, not to be taken up:")
        for name, items in held:
            print(f"  {name}: {shelved[name]} ({len(items)} items)")


def main(argv=None):
    p = argparse.ArgumentParser(description="tiny atomic-work and issue catalog")
    p.add_argument("--dir", default=DEFAULT_DIR,
                   help=f"catalog dir (default {DEFAULT_DIR}, or $CATALOG_DIR)")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add", help="create a new entry")
    a.add_argument("title")
    a.add_argument("--init", action="store_true",
                   help="allow creating the catalog directory")
    a.add_argument("--symptom", help="the observable symptom (search-weighted highest)")
    a.add_argument("--state-item", dest="state_items", action="append", default=[],
                   type=_state_item_id,
                   help="related project-state ID such as S014; repeatable")
    a.add_argument("--tags", "--tag", dest="tags", action="extend", default=[],
                   type=lambda s: [t for t in re.split(r"[,\s]+", s) if t],
                   help="comma/space separated; repeatable, and repeats accumulate")
    a.add_argument("--status", choices=STATUSES, default="open")
    a.add_argument("--body", help="full body markdown (else a template is written)")
    a.set_defaults(func=cmd_add)

    s = sub.add_parser("search", help="rank entries by symptom/title/tag/body match")
    s.add_argument("query")
    s.add_argument("--limit", type=int, default=10)
    s.set_defaults(func=cmd_search)

    l = sub.add_parser("list", help="list entries")
    l.add_argument("--status", choices=STATUSES)
    l.add_argument("--tag")
    l.add_argument("--state-item", type=_state_item_id,
                   help="only issues linked to this project-state ID")
    l.set_defaults(func=cmd_list)

    sh = sub.add_parser("show", help="print an entry")
    sh.add_argument("id")
    sh.set_defaults(func=cmd_show)

    for name, fn, help_ in [
        ("resolve", cmd_resolve, "mark resolved + append resolution note"),
        ("deadend", cmd_deadend, "append a dead-end note (keeps status)"),
        ("reopen", cmd_reopen, "set status open + append note"),
    ]:
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("id")
        sp.add_argument("note", nargs="?" if name == "reopen" else None, default="")
        sp.set_defaults(func=fn)

    n = sub.add_parser("note", help="append a note, optionally change status")
    n.add_argument("id")
    n.add_argument("note")
    n.add_argument("--status", choices=STATUSES)
    n.set_defaults(func=cmd_note)

    c = sub.add_parser("check", help="check every issue and plan states its status, and the "
                       "goals and state docs exist; exit 1 on a problem")
    c.add_argument("files", nargs="*", help="only these record files")
    c.set_defaults(func=cmd_check)
    o = sub.add_parser("overview", help="every project's progress in small detail (focus, state counts, open issues, "
                       "plans) from the records of each repo under the roots; markdown on stdout or --write FILE")
    o.add_argument("--root", action="append", default=None, help="folder of repos (repeatable; default ~/repo and ~/repo/shared)")
    o.add_argument("--write", help="write the overview to this file (re-harness docs/projects.md)")
    o.set_defaults(func=cmd_overview)

    g = sub.add_parser("agenda", help="what is still to be done in every repo under the root: open issues and plans "
                       "planned or in progress, the project updated last first; prints, writes nothing")
    g.add_argument("--root", default="~/repo", help="folder of repos, searched at any depth (default ~/repo)")
    g.add_argument("--project", help="only projects whose path holds this")
    g.add_argument("--counts", action="store_true", help="one line a project")
    g.set_defaults(func=cmd_agenda)

    w = sub.add_parser("where", help="which project a thing belongs to: every repo under the root whose README, "
                       "changelog or docs have a line with all the words, most lines first; prints, writes nothing")
    w.add_argument("words", nargs="+")
    w.add_argument("--root", default="~/repo", help="folder of repos, searched at any depth (default ~/repo)")
    w.add_argument("--limit", type=int, default=5, help="lines shown a project (default 5)")
    w.set_defaults(func=cmd_where)

    args = p.parse_args(argv)
    if getattr(args, "cmd", None) == "overview" and not args.root:
        args.root = ["~/repo", "~/repo/shared"]
    args.func(args)


if __name__ == "__main__":
    main()
