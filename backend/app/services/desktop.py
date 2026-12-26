"""What the Hub asks of the Mac it runs on: stay awake while an unattended scan runs, and tell the
user when it has ended. On another system, or without the tool, each is a no-op."""

from __future__ import annotations

import shutil
import subprocess
import sys
from typing import Any

AWAKE_MINUTES = 45  # a scan takes 10 to 17 minutes; this only ends the request if a run never does


def keep_awake(minutes: int = AWAKE_MINUTES) -> Any | None:
    """Stop the Mac from sleeping while idle for ``minutes``. A closed lid on battery power still sleeps it."""
    if sys.platform != "darwin" or shutil.which("caffeinate") is None:
        return None
    try:
        return subprocess.Popen(
            ["caffeinate", "-i", "-t", str(minutes * 60)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return None


def release(handle: Any | None) -> None:
    if handle is None:
        return
    try:
        handle.terminate()
    except OSError:
        pass


def notify(title: str, body: str) -> bool:
    """One macOS notification. False when it could not be shown."""
    if sys.platform != "darwin" or shutil.which("osascript") is None:
        return False
    script = f"display notification {_quoted(body)} with title {_quoted(title)}"
    try:
        result = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def _quoted(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
