#!/usr/bin/env python3
"""An account for agents on a machine someone plays on, which cannot reach that person's speakers, pads or screen.

    agent_account.py install <player's ssh host>   make or renew the account there, through the player's passwordless sudo
    agent_account.py check   <agents' ssh host>    try every way out as that account; exit 1 when one is open

The system itself refuses: sound cards, input devices and the display belong to the seated player's session, and the
account has no seat, no device group and no root beyond reading a drive's health. Its programs get a sound server of their own with no sound card, so
games run as usual and nobody hears them. It keeps the graphics card's render node and rootless podman. The player's
ROM and Games folders are readable to it.

The player's own files are changed over the player's host. When an update has to run something as the player, such as a
game's own setup step, it runs under `agent-quiet-run COMMAND...` there: no sound, pads, display, network or sudo, only
the files and the render node, with a headless Gamescope for a window. Nothing else is run as the player.
"""

from __future__ import annotations

import argparse
import subprocess
import sys

ACCOUNT = "agent"
# Loopback ports of the player's programs that take commands: Steam's remote debugging and its local service.
PLAYER_PORTS = "8080, 27060"
INSTALL = r"""
set -eu
A=@ACCOUNT@; P=$SUDO_USER; H=$(getent passwd "$P" | cut -d: -f6)
id "$A" >/dev/null 2>&1 || useradd -m -d "/var/home/$A" -s /bin/bash -c "Agents: no speakers, pads or screen" "$A"
passwd -l "$A" >/dev/null
for g in $(id -nG "$A"); do [ "$g" = "$A" ] || gpasswd -d "$A" "$g"; done
D=$(getent passwd "$A" | cut -d: -f6)
install -d -m 700 -o "$A" -g "$A" "$D/.ssh"
install -m 600 -o "$A" -g "$A" "$H/.ssh/authorized_keys" "$D/.ssh/authorized_keys"
restorecon -R "$D/.ssh" 2>/dev/null || true
loginctl enable-linger "$A"
setfacl -m "u:$A:x" "$H"
for f in ROM Games; do [ ! -d "$H/$f" ] || setfacl -R -m "u:$A:rX" -m "d:u:$A:rX" "$H/$f"; done
# openSU's own Gamescope, for headless runs.
if [ -d "$H/.local/lib/opensu" ]; then
  setfacl -m "u:$A:x" "$H/.local" "$H/.local/lib"
  setfacl -R -m "u:$A:rX" -m "d:u:$A:rX" "$H/.local/lib/opensu"
fi
# build_turn.py asks for the drive's health, and nothing else needs root.
S=$(command -v smartctl || true)
if [ -n "$S" ]; then
  echo "$A ALL=(root) NOPASSWD: $S -H /dev/nvme[0-9]" > /etc/sudoers.d/agent-smart.new
  chmod 440 /etc/sudoers.d/agent-smart.new
  visudo -cqf /etc/sudoers.d/agent-smart.new
  mv /etc/sudoers.d/agent-smart.new /etc/sudoers.d/agent-smart
fi
cat > /etc/systemd/system/agent-account-ports.service <<UNIT
[Unit]
Description=Keep the agents' account off the player's local control ports

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -f /etc/agent-account-ports.nft
ExecStop=/usr/sbin/nft delete table inet agent_account

[Install]
WantedBy=multi-user.target
UNIT
cat > /etc/agent-account-ports.nft <<NFT
table inet agent_account
delete table inet agent_account
table inet agent_account {
    chain output {
        type filter hook output priority filter;
        meta skuid $(id -u "$A") oifname "lo" tcp dport { @PORTS@ } reject with tcp reset
    }
}
NFT
cat > /usr/local/bin/agent-quiet-run <<'QUIET'
#!/bin/sh
# Runs a command on the player's files without reaching the player's session (re-harness tools/agent_account.py).
R=/run/user/$(id -u)
G=$HOME/.local/lib/opensu/current/libexec/opensu/gamescope
# Gamescope always exits 0, so the command's own status comes back through a file.
STATUS=$(mktemp "$R/agent-quiet.XXXXXX") || exit 1
trap 'rm -f "$STATUS"' EXIT
set -- bwrap --bind / / --dev /dev --dev-bind /dev/dri/renderD128 /dev/dri/renderD128 -- "$@"
# Gamescope wants to see the card, though headless it draws on the render node; the command itself does not get it.
C=
for c in /dev/dri/card*; do C="$C --dev-bind $c $c"; done
# The queue cannot pause a job of this account, so a hot drive freezes it here, at the queue's own limits.
HOT=78000 COOL=70000 UNIT=agent-quiet-$$.scope FROZEN=
heat() { cat /sys/class/nvme/nvme*/hwmon*/temp1_input 2>/dev/null | sort -n | tail -1; }
trap 'systemctl --user thaw "$UNIT"; systemctl --user stop "$UNIT"; exit 130' INT TERM HUP
exec 3<&0
systemd-run --user --scope --quiet --collect --expand-environment=no --unit="$UNIT" \
  bwrap --bind / / --dev /dev --dev-bind /dev/dri/renderD128 /dev/dri/renderD128 $C --proc /proc --ro-bind /sys /sys \
  --tmpfs /run --dir "$R" --chmod 0700 "$R" --bind "$STATUS" /run/agent-status --tmpfs /tmp --unshare-net --unshare-pid --unshare-ipc --die-with-parent \
  --unsetenv DISPLAY --unsetenv WAYLAND_DISPLAY --unsetenv DBUS_SESSION_BUS_ADDRESS --setenv XDG_RUNTIME_DIR "$R" \
  -- "$G" --backend headless -W 1280 -H 720 -- sh -c '"$@"; echo $? > /run/agent-status' sh "$@" <&3 &
while kill -0 $! 2>/dev/null; do
  t=$(heat); t=${t:-0}
  if [ -z "$FROZEN" ] && [ "$t" -ge $HOT ]; then
    systemctl --user freeze "$UNIT" && FROZEN=1 && echo "agent-quiet-run: drive at $((t / 1000)) C, paused" >&2
  elif [ -n "$FROZEN" ] && [ "$t" -le $COOL ]; then
    systemctl --user thaw "$UNIT" && FROZEN= && echo "agent-quiet-run: drive at $((t / 1000)) C, going on" >&2
  fi
  sleep 1
done
wait $! || exit
exit "$(grep . "$STATUS" || echo 1)"
QUIET
chmod 755 /usr/local/bin/agent-quiet-run
systemctl daemon-reload
systemctl enable agent-account-ports.service
systemctl restart agent-account-ports.service
id "$A"
"""
CHECK = r"""
bad=0
no() { n=$1; shift; if "$@" >/dev/null 2>&1; then echo "OPEN    $n"; bad=1; else echo "closed  $n"; fi; }
yes() { n=$1; shift; if "$@" >/dev/null 2>&1; then echo "works   $n"; else echo "BROKEN  $n"; bad=1; fi; }
reach() { for f in "$@"; do [ -r "$f" ] || [ -w "$f" ] && return 0; done; return 1; }
change() { for f in "$@"; do [ -w "$f" ] && return 0; done; return 1; }
player() { for d in /run/user/*; do [ "$d" != "/run/user/$(id -u)" ] && ls "$d" && return 0; done; return 1; }
answers() { curl -s -m 2 "http://127.0.0.1:$1/"; }
no "sound cards" reach /dev/snd/pcm* /dev/snd/control*
no "the player's session: sound server, screen, bus" player
no "pads and keys" reach /dev/input/event* /dev/hidraw* /dev/uinput /dev/uhid
no "pads through the old joystick files (readable to all, which moves nothing)" change /dev/input/js*
no "the display" reach /dev/dri/card*
no "vibration strength" change /sys/bus/hid/devices/*/vibration_intensity
no "backlight" change /sys/class/backlight/*/brightness
no "stick lights" change /sys/class/leds/*/brightness /sys/class/leds/*/multi_intensity
no "sudo" sudo -n true
no "Steam's debugging port" answers 8080
no "openSU's commands (port 7311 without its token)" sh -c 'c=$(curl -s -m 5 -X POST -o /dev/null -w "%{http_code}" http://127.0.0.1:7311/); [ "$c" != 403 ] && [ "$c" != 000 ]'
no "a sound card in its own sound server" sh -c 'pactl list cards short | grep -q .'
yes "graphics" change /dev/dri/renderD128
yes "podman" podman info
yes "user services" systemctl --user show-environment
exit $bad
"""


def far(host: str, command: str, script: str) -> int:
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", host, command],
                          input=script, text=True, check=False).returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("install", "make or renew the account"), ("check", "try every way out of it")):
        commands.add_parser(name, help=text).add_argument("host", help="ssh host name")
    options = parser.parse_args()
    if options.command == "check":
        return far(options.host, "bash -s", CHECK)
    return far(options.host, "sudo -n bash -s", INSTALL.replace("@ACCOUNT@", ACCOUNT).replace("@PORTS@", PLAYER_PORTS))


if __name__ == "__main__":
    sys.exit(main())
