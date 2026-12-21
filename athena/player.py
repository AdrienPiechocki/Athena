"""Le volume de la musique, par le contrôleur multimédia (MPRIS, via playerctl) : le lecteur règle son propre
volume, sans toucher aux flux PipeWire."""
from __future__ import annotations

import shutil
import subprocess

MUSIC = {"musique", "musiques", "music", "chanson", "morceau", "song", "track"}
BROWSERS = ("firefox", "chromium", "chrome", "brave", "plasma-browser-integration", "vivaldi", "opera", "edge")
_muted: dict[str, str] = {}   # lecteur -> volume d'avant la coupure


def _run(*args: str) -> str:
    try:
        r = subprocess.run(["playerctl", *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def players() -> list[tuple[str, str]]:
    """[(lecteur, état)]"""
    if not shutil.which("playerctl"):
        return []
    lines = _run("-a", "status", "--format", "{{playerInstance}}|{{status}}").splitlines()
    return [(name, state) for name, sep, state in (line.partition("|") for line in lines) if sep]


def music(found: list[tuple[str, str]]) -> list[str]:
    """Les lecteurs de la musique : un vrai lecteur avant un navigateur, ce qui joue avant ce qui est en pause."""
    names = [n for n, _ in found]
    if any(n.startswith("plasma-browser-integration") for n in names):
        # Firefox se déclare aussi lui-même, mais ignore les réglages de volume
        found = [(n, s) for n, s in found if not n.startswith("firefox")]
    apps = [(n, s) for n, s in found if not n.startswith(BROWSERS)]
    for group in (apps, found):
        if playing := [n for n, s in group if s == "Playing"]:
            return playing
    return [n for n, _ in (apps or found)][:1]


def volume(action: str, names: list[str], level: int = 0, dry: bool = False) -> bool:
    """action : set | up | down | mute (bascule) | unmute."""
    ok = True
    for name in names:
        if action in ("mute", "unmute"):
            now = _run("-p", name, "volume")
            silent = bool(now) and float(now.replace(",", ".")) == 0
            if action == "unmute" and not silent:
                continue
            value = _muted.pop(name, "0.5") if silent else "0"
            if not silent and not dry:
                _muted[name] = now.replace(",", ".")
        else:
            value = {"set": f"{level / 100:.2f}", "up": "0.1+", "down": "0.1-"}[action]
        if dry:
            print("  [dry-run]", ["playerctl", "-p", name, "volume", value])
        else:
            ok &= subprocess.run(["playerctl", "-p", name, "volume", value], stdin=subprocess.DEVNULL,
                                 capture_output=True, timeout=5).returncode == 0
    return ok
