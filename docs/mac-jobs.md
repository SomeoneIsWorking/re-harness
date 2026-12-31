# Jobs on the user's Mac

The Mac (Apple silicon) runs two kinds of job for agents on Fedora: `check`, an ARM64 check of a project in
`CHECK_PROJECTS` (`spec.py`), and `package`, a macOS app package of any project under SomeoneIsWorking. Agents use `tools/mac_job.py`
(`--help` has examples). Nothing else runs there, and no agent gets a shell on it.

## Asking for a job

`mac_job.py submit <kind> <project> --commit <pushed commit> --step '<command>' --author <agent> --why <line>` prints
the job's name; `wait`, `log`, `list` and `cancel` take it from there. The Mac clones the commit from GitHub with its
history, tags and submodules (a submodule's history is cut to one commit), and runs the steps in the checkout, in order, until one fails. A step is one
command without a shell; what needs a shell goes in a script passed with `--input` (`bash {inputs}/run.sh`).

- `--beside jit-common=<commit>` checks out another repository next to the project (`x86port` needs it).
- `--carry` is for a private repository, which a job has no login for: the commit goes to the Mac with the job, from the
  checkout `submit` is run in. Its submodules still have to be public.
- `--game` copies game files from `/mnt/Boy/Games`, `/mnt/Boy/ROM/PS2`, `/mnt/Boy/ROM/PSX CHD` or Steam's `common` folder; name the parts needed when a game is large.
- What comes back is in the job's folder under `results/`: everything a step wrote to `{out}`, and each `--result`.
  Links are left out, so an `.app` comes back as a zip: `ditto -c -k --sequesterRsrc --keepParent <app> {out}/<name>.zip`.
- A check may use local ports 18450 to 18469 for a game's control channel; no other local port is open.
- Games run hidden and silent: every program that could open a window or play sound is started as `hidden <program or .app>
  [arguments...]`, on a job's PATH, whatever flags of its own it has. It loads a library that keeps windows from being shown,
  the focus, the pointer and the Dock alone and sound from starting, for the program and those it starts. The program still
  draws, so its own captures work. `hidden` prints what it stopped, exits with the program's code, and with 97 when the
  library cannot load. An `.app` is changed in place, so results never take that copy.
- `HOME` is the job's own folder for Cocoa programs too (`CFFIXED_USER_HOME`).
- Homebrew's libraries there need macOS 26, so a package for an older macOS builds its own (Benefactor does).
- Homebrew's programs on the Mac can be used; a missing one is asked of the user's Mac session, never installed by a job.
- .NET cannot check certificates in a job, since there is no keychain: NuGet packages come with `--input`. Its build helpers
  and compiler server talk over unix sockets, which the sandbox closes, so a build waits for minutes unless it gets
  `--env MSBUILDDISABLENODEREUSE=1` and `-p:UseSharedCompilation=false` (`switchport`, 2026-12-31).
- A script gives its downloads a time limit of their own (`curl --max-time`): a hung one holds up every job behind it, up to the 2 hours.
- Packages are signed ad hoc. The keys on the Mac are outside a job's reach.

Exit codes of the Mac's own: 96 ended by a limit or cancelled, 97 refused, 98 the worker failed or restarted. The log
says why. Jobs older than a week are removed from the queue at the next submit.

## Limits

One job at a time, 3 GB of memory for all its processes, 5 GB of files with the game counted in, 2 hours, 4 compile jobs.
A job starts only while the Mac is plugged in or has at least 40% battery, is not hot or busy, has 30% of its memory available and keeps 20 GB of
disk free. On battery below 40%, when hot or critically short of memory it pauses and goes on later; paused time is not counted.
Speeds and cycle counts are not comparable between runs, since the user works on the Mac meanwhile; instruction counts are.

## How it works

| Module in `tools/mac_jobs/` | Owns |
|---|---|
| `spec.py` | what a job may ask for; both sides check with it |
| `worker.py` | taking a job, bringing its files, running it, sending results, clearing up |
| `sandbox.py`, `job.sb` | one command inside the macOS sandbox and the limits on it |
| `processes.py` | every process a job started, by PID |
| `hidden/` | `hidden`: a program run where the user cannot see or hear it |
| `machine.py` | the Mac's condition: power, heat, load, memory, disk |
| `results.py` | taking results out without following links |
| `queue.py` | the queue on Fedora over ssh |
| `install.py` | the installed copy in `~/mac-jobs` and its launchd agent `local.mac-jobs` |

Fedora cannot reach the Mac, so the worker asks: every 5 seconds it looks in `fedora:~/agents/queue`, and it writes its
state to `mac.json` there. A job is a folder with `job.json` and `inputs/`; the worker adds `claimed/`, `log`,
`results/` and `done`.

The worker goes over the connection the user's ssh config keeps open (`ControlPersist`). While the Mac is locked the
key's passphrase cannot be read, so if that connection ends too, jobs wait until the next login to Fedora after unlocking.

The Mac holds the user's private and work files, so a job is treated as unknown code. It reads and writes only
`~/mac-jobs/work`, reaches only web ports, and has no keychain, clipboard, Spotlight, other apps' settings, other
processes or way to start a program outside the sandbox. A job's files are deleted when it ends; downloads and compiler
caches stay per kind and are dropped above 2 GB.

The worker runs from its installed copy, so a push here changes nothing on the Mac until `tools/mac_jobs/install.py` is
run there. It lets a running job finish and starts none meanwhile (`~/mac-jobs/pause`). A change to `job.sb` is proven by trying what it should refuse, in the sandbox, before it is installed.

The projects a check runs for are `CHECK_PROJECTS` in `spec.py`; private ones are in `~/mac-jobs/private-projects` on the Mac
alone, since this repository is public. The user's Mac session adds another of the user's own
projects when its agent asks, without asking the user (user, 2026-12-31); the sandbox and the limits stay as they are.

Tests, on the Mac: `python3 -m unittest discover -s tools/mac_jobs/tests -t tools`.
