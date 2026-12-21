"""Un bureau factice qui sait tout faire (fenêtres, saisie, clics), comme le ferait une extension."""
import json
import os
import shutil
import subprocess

from athena import desktop, windows


def fake_available():
    return False   # chaque test qui en veut un le déclare présent


def fake_windows():
    try:
        r = subprocess.run(["fakedesk-exec", "windows"], capture_output=True, text=True, timeout=8)
        return json.loads(r.stdout) if r.returncode == 0 else []
    except (OSError, subprocess.SubprocessError, ValueError):
        return []


def fake_focus_id():
    return None


def fake_find(targets):
    return windows.match_window(fake_windows(), targets)


def fake_input(kind, arg, dry):
    argv = ["fakedesk-exec", kind, arg]
    if dry:
        print("  [dry-run]", argv)
        return True
    r = subprocess.run(argv, capture_output=True, text=True, timeout=10)
    if r.returncode == 0:
        return True
    if "unknown command" in r.stderr:
        return False
    raise windows.WindowError("no_input", r.stderr.strip() or "fakedesk-exec a échoué")


class FakeDesktop(desktop.Backend):
    name = "fakedesk"
    caps = ("focus", "close", "pin", "hide")
    focus_is_fullscreen = True
    key_command = ["fakedesk-exec", "key"]

    def available(self):
        return fake_available()

    def windows(self):
        return fake_windows()

    def active_id(self):
        return fake_focus_id()

    def find(self, targets):
        return fake_find(targets)

    def find_all(self, targets):
        return windows.match_windows(fake_windows(), targets)

    def argv(self, action, wid):
        return ["fakedesk-exec", action, str(wid)]

    def send_keys(self, combo, dry):
        return fake_input("key", combo, dry)

    def send_text(self, text, dry):
        return fake_input("type", text, dry)


desktop.BACKENDS.insert(0, FakeDesktop)
