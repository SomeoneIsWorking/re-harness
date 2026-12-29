"""Tests of rm_hook.py through its stdin and stdout; the commands are only text and never run.

Run: uv run --no-project python -m unittest discover -s tools/tests
"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "rm_hook.py"

# Two calls Claude Code asked the user about on 2026-12-29. In the second, rm is only in a file the script writes.
OUTER_RM = """T=/repo/themes
env -C $T cleanup-files a/Old.ttf a/OFL.txt || git -C $T rm -q a/Old.ttf a/OFL.txt
S="uv run python s.py"; R=scratch/real
env bash -c "$S a.png $R/b-{home,library}.jpg; $S b.png $R/c.jpg"; git -C $T status --short"""
INNER_HEREDOC = """bash -c 'J=/repo/scratch
cat > $J/far.sh <<"E"
trap "ssh box \\"rm -- run/a.log\\"" EXIT
E
$J/far.sh one two'"""

WRAPPERS = (
    "bash", "sh", "zsh", "/bin/sh", "env bash", "env -C /repo A=1 bash", "timeout 60 bash", "nice -n 5 sh",
    "sudo -u me sh", "xargs -I{} sh", "flock -w 4 lock sh", "podman run --rm -v $W:/w image sh",
    "nohup setsid bash", "find . -name x -exec sh", "bash -euo pipefail", "bash -e",
)
SCRIPT_REFUSED = [
    OUTER_RM,
    INNER_HEREDOC,
    *(f"{wrapper} -c 'rm a.txt'" for wrapper in WRAPPERS),
    "bash -lc 'rm a.txt'",
    "echo a; if true; then bash -c 'ls; rm a.txt'; fi",
    "x=$(bash -c 'rm a.txt')",
    "bash -c 'git -C /repo rm -q a.txt'",
    "bash -c 'ls | xargs rm'",
    "bash -c 'find a -name b -exec rm {} +'",
    "bash -c \"sh -c 'rm a.txt'\"",
    "flock lock sh -c \"adb -s $S pull /x; adb -s $S shell 'rm /data/x/a.rgba; rmdir /data/x'\"",
    "adb shell run-as pkg sh -c \"'rm files/a files/b; ls files'\"",
    "rm a.txt; bash -c '$TOOL a'",
    "rm a.txt; bash -c \"$(cat script)\"",
    "rm a.txt; timeout 5 sh -c '`which ls` a'",
]
PATH_REFUSED = ["rm $J/*.log", "rm $D/$f", "rm -r /nonexistent", "rmdir $A/$b", "bash -c 'rm $J/x'"]
PASSES = [
    "rm a.txt b.txt",
    "rm -f scratch/a.log; cmake --build build && rm -r scratch/run",
    "git rm -q a.txt",
    'rm -r "${J:?}"/run',
    "rmdir build/old",
    "rmdir $R/external/psxport",
    "env -C /repo cleanup-files a.txt",
    "bash -c 'echo hi'",
    "bash -c 'echo \"never rm this\"'",
    "bash -c '$TOOL a; $TOOL b'",
    "sh -c \"$R/build.sh > $R/build.log 2>&1\"",
    "podman run --rm image sh -c '$TOOL a'",
    "rm a.log; setsid sh -c \"sh $T/run.sh > $T/a.log 2>&1; echo ended\"",
    "rm a.txt; bash run.sh -c rm",
    "echo \"bash -c 'rm a'\"",
    "git commit -m \"fix: bash -c 'rm a' is refused\"",
    "grep -rn \"rm\" tools | head",
    "rg 'sh -c .*rm ' docs",
    "cat > run.sh <<'E'\nbash -c 'rm a.txt'\n$TOOL\nE",
    "python3 - <<'E'\nprint(\"rm $x/*\")\nE",
    "ssh box 'rm run/a.log'",
    "print -l ${=V}",
    "for w in ${=$(cat names)}; do echo $w; done",
    "echo ${V:?} ${V:?unset} ${V:-x} ${V:-${W}} ${V#a/} ${V##*/} ${V%.*} ${V//a/b} ${#V} ${V:0:3} ${V:$N}",
    "echo \"${a[@]}\" ${#a[@]} ${a[@]:1} ${!V}",
    "echo '${${f:t}:r} ${F:#*.hpp}'",
    "echo \\${F:#*.hpp}",
    "python3 - <<'E'\nprint('${${f:t}:r}', '${F:#a}')\nE",
    "cat > run.zsh <<'E'\nprint -l ${F:#*.hpp}\nE\nzsh run.zsh",
    "grep -n '${F:#' run.zsh",
    "echo a # ${F:#b}",
]
ZSH_REFUSED = [
    "F=(a b); F=(${F:#vendor*}); print -l $F",
    "clang-tidy ${F:#*hpp} | head",
    "echo \"${a[@]:#x}\"",
    "for f in *.png; do cp $f out/${${f:t}#frame_}; done",
    "echo ${${m:t}:r}",
    "echo ${#${=V}}",
    "echo ${$(command -v a):-b}",
    "x=$(echo ${F:#b})",
]


def reason(command):
    """The hook's reason for refusing the command; None when it lets it pass."""
    done = subprocess.run([sys.executable, str(HOOK)], input=json.dumps({"tool_input": {"command": command}}),
                          capture_output=True, text=True, check=True)
    if not done.stdout:
        return None
    output = json.loads(done.stdout)["hookSpecificOutput"]
    assert output["permissionDecision"] == "deny"
    return output["permissionDecisionReason"]


class RmHookTest(unittest.TestCase):
    def test_script_that_cannot_be_checked_is_refused_with_the_hint(self):
        for command in SCRIPT_REFUSED:
            with self.subTest(command):
                self.assertIn("cleanup-files PATHS", reason(command) or "")

    def test_path_an_empty_variable_changes_is_refused(self):
        for command in PATH_REFUSED:
            with self.subTest(command):
                self.assertIn("Dangerous delete", reason(command) or "")

    def test_zsh_expansion_that_cannot_be_read_is_refused_with_the_hint(self):
        for command in ZSH_REFUSED:
            with self.subTest(command):
                self.assertIn("Write it plainly", reason(command) or "")

    def test_other_commands_pass(self):
        for command in PASSES:
            with self.subTest(command):
                self.assertIsNone(reason(command))


if __name__ == "__main__":
    unittest.main()
