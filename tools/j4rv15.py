"""
tools/j4rv15.py — the "j4rv15" command.

    j4rv15 --start     start the assistant and return
    j4rv15 --stop      stop the assistant that is running
    j4rv15 --restart   stop it, then start it again
    j4rv15 --status    say whether it is running, and nothing else
    j4rv15 --freio     the emergency brake: ligar, desligar, estado

WHY A COMMAND AND NOT AN ALIAS
    An alias cannot take arguments: "alias j4rv15=..." can start the
    assistant but it cannot stop it, and a shell function would only exist in
    the shell that defined it. This is a real program, on the PATH, so it
    works in every terminal, in a script, and from systemd.

WHY IT DETACHES
    The assistant has its own window. Started from a terminal it should not
    take that terminal hostage — the user closes the terminal and the
    assistant goes with it. So --start hands the launcher its own session
    (setsid) and returns; the window is what the user sees. --foreground is
    there for the times when the output on the terminal IS the point (a
    traceback, a crash).

WHY IT STOPS BY PID AND NOT BY PATTERN
    "pkill -f main.py" on this machine would also match the other assistant
    and every Python program in the user's shell history. The instances of
    THIS install are found by their own prefix (core/app_process.py), and
    only those are ever signalled.

WHERE THE PREFIX COMES FROM
    The install copies this file into <prefix>/app/tools/, so the prefix is
    two folders up — the install knows where it is without being told. Run
    from the project's own folder, the default install is used.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
# <prefix>/app/tools/j4rv15.py
#   HERE         — the folder this file is in
#   APP_DIR      — <prefix>/app: the folder that holds main.py and core/
#   ROOT         — the folder that goes on the path, so "core" can be imported
#   INSTALL_PREFIX — <prefix>: the install itself, when this file was copied
#                    there by the installer (in the project's own folder it is
#                    simply the folder above, and it is not used)
APP_DIR = HERE.parent
ROOT = APP_DIR
INSTALL_PREFIX = APP_DIR.parent

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import app_process  # noqa: E402  (needs ROOT on the path first)

DEFAULT_PREFIX = Path.home() / ".local" / "share" / "J4RV15"
LAUNCHER_NAME = "j4rv15.sh"


# ---------------------------------------------------------------------------
# The install this command acts on
# ---------------------------------------------------------------------------
def default_prefix() -> Path:
    """Where the install is.

    The installed copy of this file lives inside the install — in
    <prefix>/app/tools/ — so it knows where it is without being told. Run
    from the project's own folder, the default install is used.
    """
    if (APP_DIR / "main.py").is_file() and (INSTALL_PREFIX / LAUNCHER_NAME).is_file():
        return INSTALL_PREFIX
    return DEFAULT_PREFIX


def launcher_of(prefix: Path) -> Path:
    return prefix / LAUNCHER_NAME


def describe(prefix: Path) -> str:
    """One line about the install and what is running."""
    launcher = launcher_of(prefix)
    if not launcher.is_file():
        return (f"{prefix} has no launcher ({launcher}) — "
                f"run: python tools/install_j4rv15.py")
    pids = app_process.running_instances(prefix)
    if not pids:
        return f"{prefix}: installed, not running."
    return f"{prefix}: running (pid {', '.join(str(p) for p in pids)})."


# ---------------------------------------------------------------------------
# start
# ---------------------------------------------------------------------------
def start(prefix: Path, foreground: bool = False) -> int:
    """Start the assistant. Returns the exit code."""
    launcher = launcher_of(prefix)
    if not launcher.is_file():
        print(f"j4rv15: there is no launcher at {launcher}.", file=sys.stderr)
        print("Install it first:  python tools/install_j4rv15.py", file=sys.stderr)
        return 1

    running = app_process.running_instances(prefix)
    if running:
        print(f"J4RV15 is already running (pid "
              f"{', '.join(str(p) for p in running)}).")
        return 0

    if foreground:
        # The output on the terminal IS the point here: a traceback, a
        # crash, a log line. So the app is not detached.
        print("starting J4RV15 in the foreground (Ctrl-C to stop)…")
        try:
            os.execv(str(launcher), [str(launcher)])
        except OSError as e:
            print(f"j4rv15: the launcher could not be run ({e}).", file=sys.stderr)
            return 1
        return 0

    # The launcher writes the session's log and moves the previous one
    # aside; its own stdout goes nowhere useful from here, so it is sent to
    # the same place.
    log = prefix / "j4rv15.log"
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        handle = log.open("a", encoding="utf-8")
    except OSError:
        handle = subprocess.DEVNULL
    try:
        subprocess.Popen(
            [str(launcher)],
            stdout=handle,
            stderr=subprocess.STDOUT,
            cwd=str(prefix / "app"),
            stdin=subprocess.DEVNULL,
            start_new_session=True,     # its own session: it outlives the shell
            env={k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"},
        )
    except OSError as e:
        print(f"j4rv15: the assistant could not be started ({e}).", file=sys.stderr)
        return 1
    finally:
        if handle is not subprocess.DEVNULL:
            handle.close()

    # Did it really come up? A launcher that fails says so in the log, and
    # a start that is reported as a start when nothing happened is the kind
    # of lie nobody forgives.
    deadline = time.time() + 20
    while time.time() < deadline:
        time.sleep(0.5)
        pids = app_process.running_instances(prefix)
        if pids:
            print(f"J4RV15 started (pid {', '.join(str(p) for p in pids)}).")
            return 0
        if not launcher.exists():
            break
    print("j4rv15: the assistant did not come up.", file=sys.stderr)
    print(f"  the log says: {prefix / 'j4rv15.log'}", file=sys.stderr)
    return 1


# ---------------------------------------------------------------------------
# stop
# ---------------------------------------------------------------------------
def stop(prefix: Path, timeout: float = app_process.DEFAULT_TIMEOUT) -> int:
    """Stop the assistant. Returns the exit code."""
    pids = app_process.running_instances(prefix)
    if not pids:
        print("J4RV15 is not running.")
        return 0
    outcome = app_process.stop_all(prefix, timeout=timeout)
    problems = False
    for pid, what in sorted(outcome.items()):
        if what == "stopped":
            print(f"stopped (pid {pid}).")
        elif what == "killed":
            print(f"it would not stop, so it was killed (pid {pid}).")
        elif what == "gone":
            print(f"it was already gone (pid {pid}).")
        elif what == "denied":
            print(f"it belongs to another user and was left alone (pid {pid}).",
                  file=sys.stderr)
            problems = True
        else:
            print(f"it is still running (pid {pid}).", file=sys.stderr)
            problems = True
    return 1 if problems else 0


# ---------------------------------------------------------------------------
# restart
# ---------------------------------------------------------------------------
def restart(prefix: Path) -> int:
    code = stop(prefix)
    if code:
        return code
    time.sleep(1)
    return start(prefix)


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------
def status(prefix: Path) -> int:
    print(describe(prefix))
    return 0


# ---------------------------------------------------------------------------
# the emergency brake
# ---------------------------------------------------------------------------
def _notify(title: str, body: str, kind: str = "warning") -> None:
    """A notification on the desktop, when the session can show one.

    THE COMPOSITOR'S OSD FIRST, AND MEASURED WHY
        `hyprctl notify` draws a toast in the top corner of the focused
        output, and that is the one that WORKS here. The desktop's own
        notifier (`omarchy-notification-send`) returns "ok" and draws
        NOTHING: the shell's plugin list on this machine has no
        notifications plugin in it, so the toast has no surface to be drawn
        on. The order below is the order that was measured, not the order
        that looks tidier.

    `hyprctl notify` also exits 0 when it REFUSES the call ("invalid arg 3"
        for a colour without the 0x prefix), so its answer is read, not its
        exit code. A message that nobody saw is the same as no message.
    """
    import shutil
    import subprocess
    icons = {"warning": "0", "info": "1", "ok": "5"}
    # The colour is the same format as in hyprland.lua, and it wants the
    # 0x: "ff5f5f" is refused with "invalid arg 3" and the OSD never shows.
    colors = {"warning": "0xff5f5f", "info": "0x89b4fa", "ok": "0xa6e3a1"}
    if shutil.which("hyprctl"):
        try:
            # notify takes ONE message. A NEWLINE makes a second line, and
            # that is not a detail: the toast is a fixed width, and a single
            # long line is cut off at the edge of the screen. Measured here:
            # "J4RV15: freio ACIONADO - as maos do assistente sairam do
            # computador" lost its last words, and the same words in two
            # lines fit whole.
            result = subprocess.run(
                ["hyprctl", "notify", icons.get(kind, "1"), "4000",
                 colors.get(kind, "0x89b4fa"), f"{title}\n{body}"],
                capture_output=True, text=True, timeout=5)
            answer = (result.stdout or "").strip().lower()
            if not answer.startswith(("invalid", "error", "usage")):
                return
            print(f"j4rv15: the compositor refused the notice ({answer})")
        except Exception:
            pass
    if shutil.which("omarchy-notification-send"):
        try:
            subprocess.run(["omarchy-notification-send", "--app-name", "J4RV15",
                            title, body],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=5)
            return
        except Exception:
            pass
    if shutil.which("notify-send"):
        try:
            subprocess.run(["notify-send", title, body], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=5)
        except Exception:
            pass


def freio(what: str) -> int:
    """The emergency brake: put the assistant's hands off the computer, take
    them back, or say where they stand.

    WHY IT IS HERE AND NOT ONLY IN THE ASSISTANT
        The brake is a FILE, and the point of a file is that anything can
        create it: a hotkey bound to this command, a line in a script, a
        person at a terminal. The assistant can also ask for it in words
        (actions/emergency_stop.py) - and while it is engaged the assistant
        still answers, it just does not touch the computer.

    WHY THE HOTKEY ONLY ENGAGES IT
        Putting the brake on is always safe. Taking it off hands the
        computer back to something that was moving the mouse on its own a
        moment ago, and that is the person's decision, not the assistant's.
        So the key only engages. To release it: say "resume" to the
        assistant - it asks on the screen before it does - or run this
        command yourself.
    """
    from core import guard
    action = str(what or "estado").strip().lower()

    if action in ("ligar", "on", "parar", "stop"):
        try:
            guard.engage("o freio de emergencia foi acionado por comando")
        except Exception as exc:
            print(f"j4rv15: o freio nao pode ser acionado ({exc})", file=sys.stderr)
            return 1
        print(f"j4rv15: freio ACIONADO - as maos do assistente estao fora do "
              f"computador ({guard.stop_file()})")
        print("         para devolver o computador: fale 'resume' com o "
              "assistente (ele confirma na tela), ou rode: "
              "j4rv15 --freio desligar")
        _notify("J4RV15: freio ACIONADO",
                "As maos do assistente sairam do computador.\n"
                "Para devolver: diga 'resume'", "warning")
        return 0

    if action in ("desligar", "off", "soltar", "resume"):
        released = guard.release()
        if released:
            print("j4rv15: freio DESLIGADO - o assistente pode usar o "
                  "computador de novo")
            _notify("J4RV15: freio DESLIGADO",
                    "O assistente pode usar o computador de novo", "ok")
        else:
            print("j4rv15: o freio nao estava acionado")
        return 0

    if action in ("estado", "status"):
        info = guard.stop_status()
        if info.get("stopped"):
            print(f"j4rv15: freio ACIONADO desde {info.get('since') or '?'} "
                  f"({info.get('reason') or 'sem motivo'})")
        else:
            print("j4rv15: freio desligado - o assistente pode usar o computador")
        return 0

    print(f"j4rv15: acao de freio desconhecida: {action!r} "
          f"(ligar, desligar, estado)", file=sys.stderr)
    return 2


# ---------------------------------------------------------------------------
# the command line
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="j4rv15",
        description="Start and stop J4RV15.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__.splitlines()[0] if __doc__ else None,
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--start", action="store_true", help="start the assistant")
    group.add_argument("--stop", action="store_true", help="stop the assistant")
    group.add_argument("--restart", action="store_true",
                       help="stop the assistant and start it again")
    group.add_argument("--status", action="store_true",
                       help="say whether it is running")
    group.add_argument("--freio", nargs="?", const="ligar", default=None,
                       metavar="AÇÃO",
                       help="the emergency brake: ligar (the assistant's hands "
                            "leave the computer), desligar, estado")
    parser.add_argument("--foreground", action="store_true",
                        help="with --start: keep it in this terminal")
    parser.add_argument("--prefix", type=Path, default=None,
                        help="the install to act on (default: %(default)s)")
    parser.add_argument("--timeout", type=float,
                        default=app_process.DEFAULT_TIMEOUT,
                        help="how long the app gets to stop by itself "
                             "(default: %(default)s seconds)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    prefix = (args.prefix or default_prefix()).expanduser()

    if args.stop:
        return stop(prefix, timeout=args.timeout)
    if args.restart:
        return restart(prefix)
    if args.start:
        return start(prefix, foreground=args.foreground)
    if args.status:
        return status(prefix)
    if args.freio:
        return freio(args.freio)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
