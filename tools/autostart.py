"""``scale serve --install``: SCALE's local server started with the reader's computer, for the graph explorer.

The explorer's Local SCALE menu gives one line to copy (site/localscale.js, ``setupCommand``): it installs ``uv`` when
it is missing, installs scale-catal as a uv tool and runs ``scale-catal serve --install``, which registers ``scale-catal
serve`` to start at login and starts it now. From then on the page finds it at ``http://127.0.0.1:8765`` and connects
by itself; the server is given the open graph by the page (``POST /documents/<sha256>``, tools/http_server.py), so it
needs no ``--graph``. ``scale serve --uninstall`` removes what ``--install`` wrote and stops the server.

One registration per system, in the user's own account (never system-wide, never with administrator rights):

* macOS: a launch agent, ``~/Library/LaunchAgents/org.trace-ai.scale-serve.plist`` (``launchctl bootstrap``);
* Linux: a systemd user unit, ``~/.config/systemd/user/scale-serve.service`` (``systemctl --user enable --now``), or,
  without systemd, an XDG autostart entry, ``~/.config/autostart/scale-serve.desktop``, the server started now;
* Windows: a script in the Startup folder, ``scale-serve.vbs``, that starts the server without a window.

The command each one runs is the ``scale-catal`` this process runs from (``sys.argv[0]`` when it is that executable,
else the one on PATH): a uv tool install keeps it where it is; a ``uvx`` run's environment is a cache uv may clear, so
``--install`` refuses to register one.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from xml.sax.saxutils import escape

from .util import ScaleError

LABEL = "org.trace-ai.scale-serve"
UNIT = "scale-serve"


def _system() -> str:
    return {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")


def executable() -> str:
    """The scale-catal (or scale) executable this process runs from, else the one on PATH."""
    me = Path(sys.argv[0])
    if me.name.split(".")[0] in ("scale-catal", "scale") and me.is_file():
        return str(me.resolve())
    for name in ("scale-catal", "scale"):
        found = shutil.which(name)
        if found:
            return str(Path(found).resolve())
    raise ScaleError("no scale-catal executable to register: install it with "
                     "`uv tool install --from git+https://github.com/trace-ai-org/scale scale-catal`")


def _ephemeral(exe: str) -> bool:
    """A uvx run's environment (uv's cache), which uv may clear: not a command to start at every login."""
    parts = Path(exe).parts
    return any(p in ("archive-v0", "builds-v0") for p in parts) or ("uv" in parts and "cache" in [p.lower() for p in parts])


def command(exe: str, port: int = 8765, workspace: str | None = None, origins=()) -> list[str]:
    """The server's command line: ``serve`` and the options given to ``--install``, never ``--install`` itself."""
    out = [exe, "serve"]
    if port != 8765:
        out += ["--port", str(port)]
    if workspace:
        out += ["--workspace", str(Path(workspace).expanduser().resolve())]
    for o in origins:
        out += ["--allow-origin", o]
    return out


# The server, told from the process that installs or removes it: a command line that runs scale-catal (or scale) serve
# with no --install or --uninstall. Stopping by a looser pattern ("scale-catal serve") killed the installer itself.
# PowerShell's -match (.NET regex, which has lookahead); pkill -f reads a POSIX extended regex: SERVER_ERE. Neither
# holds a quote, which Windows would escape on its way to PowerShell.
SERVER_PATTERN = r"scale(-catal)?(\.exe)?.? +serve(?!.*--(un)?install)"
SERVER_ERE = r"scale(-catal)?(\.exe)? +serve( +--(port|workspace|allow-origin) .*)?$"


def plan(home: Path, system: str, exe: str, port: int = 8765, *, systemd: bool = True, workspace: str | None = None,
         origins=()) -> dict:
    """What ``--install`` writes and runs on ``system``, as data: {"file": path, "text": content, "run": [argv, ...],
    "start": argv or None (a process started detached), "stop": [argv, ...]} (a test reads it without running it)."""
    cmd = command(exe, port, workspace, origins)
    if system == "macos":
        logs = home / "Library" / "Logs" / "scale-serve.log"
        args = "".join(f"\n    <string>{escape(a)}</string>" for a in cmd)
        text = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>{LABEL}</string>
  <key>ProgramArguments</key>
  <array>{args}
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <dict>
    <key>SuccessfulExit</key>
    <false/>
  </dict>
  <key>ThrottleInterval</key>
  <integer>30</integer>
  <key>StandardErrorPath</key>
  <string>{escape(str(logs))}</string>
  <key>StandardOutPath</key>
  <string>{escape(str(logs))}</string>
</dict>
</plist>
"""
        f = home / "Library" / "LaunchAgents" / f"{LABEL}.plist"
        dom = f"gui/{os.getuid() if hasattr(os, 'getuid') else 0}"
        return {"file": f, "text": text, "start": None,
                "stop": [["launchctl", "bootout", f"{dom}/{LABEL}"]],
                "run": [["launchctl", "bootstrap", dom, str(f)]]}
    if system == "windows":
        quoted = " ".join(f'""{a}""' for a in cmd)
        text = f'CreateObject("WScript.Shell").Run "{quoted}", 0, False\r\n'
        appdata = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
        f = appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "scale-serve.vbs"
        return {"file": f, "text": text, "start": cmd, "run": [],
                "stop": [["powershell", "-NoProfile", "-Command",
                          "Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $PID -and $_.Name -notlike "
                          f"'powershell*' -and $_.CommandLine -match '{SERVER_PATTERN}' }} "
                          "| ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"]]}
    if systemd:
        line = " ".join(f'"{a}"' if " " in a else a for a in cmd)
        text = (f"[Unit]\nDescription=SCALE for the graph explorer (Local SCALE)\n\n"
                f"[Service]\nExecStart={line}\nRestart=on-failure\nRestartSec=30\n\n"
                f"[Install]\nWantedBy=default.target\n")
        f = home / ".config" / "systemd" / "user" / f"{UNIT}.service"
        return {"file": f, "text": text, "start": None,
                "stop": [["systemctl", "--user", "disable", "--now", f"{UNIT}.service"]],
                "run": [["systemctl", "--user", "daemon-reload"],
                        ["systemctl", "--user", "enable", "--now", f"{UNIT}.service"]]}
    line = " ".join(f'"{a}"' if " " in a else a for a in cmd)
    text = (f"[Desktop Entry]\nType=Application\nName=SCALE (Local SCALE)\nExec={line}\nTerminal=false\n"
            f"X-GNOME-Autostart-enabled=true\n")
    return {"file": home / ".config" / "autostart" / f"{UNIT}.desktop", "text": text, "start": cmd, "run": [],
            "stop": [["pkill", "-f", SERVER_ERE]]}


def _run(argv: list[str], check: bool = True, retry: bool = False) -> None:
    for attempt in range(6 if retry else 1):
        r = subprocess.run(argv, capture_output=True, text=True)
        if not r.returncode:
            return
        if attempt < (5 if retry else 0):
            time.sleep(1)
    if check and r.returncode:
        raise ScaleError(f"{' '.join(argv)} failed: {(r.stderr or r.stdout).strip()}")


def _detach(argv: list[str]) -> None:
    kw: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if sys.platform == "win32":
        kw["creationflags"] = 0x00000008 | 0x08000000      # DETACHED_PROCESS | CREATE_NO_WINDOW
    else:
        kw["start_new_session"] = True
    subprocess.Popen(argv, **kw)


def install(port: int = 8765, workspace: str | None = None, origins=()) -> dict:
    """Registers ``scale-catal serve`` to start at login and starts it now; returns what it did."""
    exe = executable()
    if _ephemeral(exe):
        raise ScaleError(f"{exe} runs from uv's cache (uvx), which uv may clear: install SCALE as a tool first "
                         "(uv tool install --from git+https://github.com/trace-ai-org/scale scale-catal) and run "
                         "scale-catal serve --install")
    system = _system()
    p = plan(Path.home(), system, exe, port, systemd=system == "linux" and _has_systemd(), workspace=workspace,
             origins=origins)
    for argv in p["stop"]:                       # an earlier registration, replaced
        _run(argv, check=False)
    p["file"].parent.mkdir(parents=True, exist_ok=True)
    p["file"].write_text(p["text"], encoding="utf-8")
    for argv in p["run"]:
        _run(argv, retry=argv[:2] == ["launchctl", "bootstrap"])   # launchd may still be stopping the one replaced
    if p["start"]:
        _detach(p["start"])
    return {"installed": str(p["file"]), "runs": command(exe, port, workspace, origins), "address": f"http://127.0.0.1:{port}",
            "next": "Open the graph explorer: Local SCALE connects by itself. Remove it with scale-catal serve --uninstall."}


def uninstall() -> dict:
    system = _system()
    try:
        exe = executable()
    except ScaleError:
        exe = "scale-catal"
    p = plan(Path.home(), system, exe, systemd=system == "linux" and _has_systemd())
    for argv in p["stop"]:
        _run(argv, check=False)
    removed = p["file"].exists()
    p["file"].unlink(missing_ok=True)
    return {"removed": str(p["file"]) if removed else None,
            "kept": "the graphs the explorer gave the server, in its working directory's .cache/served/ (delete it to free the space)"}


def _has_systemd() -> bool:
    if not shutil.which("systemctl"):
        return False
    return subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True).returncode == 0
