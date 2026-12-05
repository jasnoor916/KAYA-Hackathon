"""Text-to-speech output for Amber Computer.

Lets the agent speak its results — approval confirmations, denials, and
report summaries — so a procurement manager can hear the outcome without
reading every line. This is an *output* surface alongside the text report
and the web UI.

Strategy (zero runtime dependencies):
  - macOS: the native ``say`` command (no install needed).
  - Linux: ``espeak-ng`` / ``espeak`` / ``spd-say`` if present.
  - Otherwise: silent no-op (the app keeps working; speech is best-effort).

We deliberately avoid ``shell=True`` (shell-injection risk) and check for the
command with ``shutil.which`` first so the app never crashes on a platform
without a speech engine — speech is disabled gracefully.
"""

from __future__ import annotations

import shutil
import subprocess

# Can be toggled at runtime (e.g. a UI switch or env var).
ENABLED = True

# Default speech rate (words per minute). macOS "say" uses words-per-minute.
DEFAULT_RATE = 175


def _macos_say(text: str) -> bool:
    if shutil.which("say"):
        try:
            subprocess.run(
                ["say", "-r", str(DEFAULT_RATE), text],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except (OSError, ValueError):
            return False
    return False


def _linux_say(text: str) -> bool:
    for cmd in ("espeak-ng", "espeak", "spd-say"):
        if shutil.which(cmd):
            try:
                if cmd == "spd-say":
                    subprocess.run([cmd, text], check=False,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                else:
                    subprocess.run([cmd, "-s", str(DEFAULT_RATE), text],
                                   check=False,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            except (OSError, ValueError):
                continue
    return False


def speak(text: str, enabled: bool | None = None) -> bool:
    """Speak ``text`` aloud. Returns True if a speech engine was used.

    Best-effort and non-blocking-safe: on any failure (or no engine found)
    it returns False and does nothing. Never raises.
    """
    global ENABLED
    if enabled is not None:
        ENABLED = enabled
    if not ENABLED or not text:
        return False
    text = text.strip()
    if not text:
        return False
    if _macos_say(text):
        return True
    if _linux_say(text):
        return True
    return False


def available() -> bool:
    """True if a speech engine is installed on this platform."""
    return bool(shutil.which("say") or shutil.which("espeak-ng")
                or shutil.which("espeak") or shutil.which("spd-say"))
