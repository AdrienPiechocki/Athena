"""Backends de bureau : lister, focaliser, fermer les fenêtres selon le compositeur.

Chaque backend normalise ses fenêtres en {"wid", "app_id", "title", "hidden"}.
Détection automatique (config `desktop: auto`) ou forcée (`desktop: sway`, etc.) :

  cyberrealm  IPC cyberrealm-exec (complet : focus, fermer, épingler, cacher)
  sway        swaymsg -t get_tree                          (JSON documenté)
  hyprland    hyprctl clients -j                           (JSON documenté)
  x11         wmctrl -lx + xdotool/xprop                   (X11 : i3, GNOME/KDE sur X11, etc.)
  kde         kdotool (KDE Plasma Wayland)                 (syntaxe de `search` non documentée : non testé)
  gnome       extension « Window Calls » (D-Bus, Wayland)  (non testé ; l'extension doit être installée)
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

from . import windows


def _out(argv: list[str], timeout: float = 5.0) -> str | None:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def _session() -> str:
    return os.environ.get("XDG_SESSION_TYPE", "").lower()


def _desktop_env() -> str:
    return os.environ.get("XDG_CURRENT_DESKTOP", "").upper()


class Backend:
    name = "?"
    caps = ("focus", "close")

    def available(self) -> bool:
        return False

    def windows(self) -> list[dict]:
        return []

    def active_id(self):
        return None

    def find(self, targets: list[str]) -> dict | None:
        return windows.match_window(self.windows(), targets)

    def find_all(self, targets: list[str]) -> list[dict]:
        return windows.match_windows(self.windows(), targets)

    def argv(self, action: str, wid) -> list[str] | None:
        return None

    def act(self, action: str, wid, dry: bool = False) -> None:
        argv = self.argv(action, wid) if action in self.caps else None
        if argv is None:
            raise windows.WindowError("no_focus", f"'{action}' n'est pas disponible avec le bureau « {self.name} »")
        if windows._run(argv, dry):
            raise windows.WindowError("no_focus", f"{argv[0]} {action} a échoué")


class CyberRealm(Backend):
    name = "cyberrealm"
    caps = ("focus", "close", "pin", "hide")

    def available(self):
        return windows.cyberrealm_available()

    def windows(self):
        return windows.cyberrealm_windows()

    def active_id(self):
        return windows.cyberrealm_focus_id()

    def find(self, targets):
        return windows.cyberrealm_find(targets)

    def find_all(self, targets):
        return windows.match_windows(windows.cyberrealm_windows(), targets)

    def argv(self, action, wid):
        return ["cyberrealm-exec", action, str(wid)]


class Sway(Backend):
    name = "sway"

    def available(self):
        return bool(shutil.which("swaymsg") and os.environ.get("SWAYSOCK"))

    def _leaves(self) -> list[dict]:
        out = _out(["swaymsg", "-t", "get_tree"])
        try:
            tree = json.loads(out) if out else {}
        except ValueError:
            return []
        leaves, stack = [], [tree]
        while stack:
            n = stack.pop()
            stack += n.get("nodes", []) + n.get("floating_nodes", [])
            if n.get("pid") and n.get("type") in ("con", "floating_con") and not n.get("nodes"):
                leaves.append(n)
        return leaves

    def windows(self):
        return [{"wid": n["id"], "app_id": n.get("app_id") or (n.get("window_properties") or {}).get("class", ""),
                 "title": n.get("name") or "", "hidden": False} for n in self._leaves()]

    def active_id(self):
        return next((n["id"] for n in self._leaves() if n.get("focused")), None)

    def argv(self, action, wid):
        return {"focus": ["swaymsg", f"[con_id={wid}] focus"],
                "close": ["swaymsg", f"[con_id={wid}] kill"]}.get(action)


class Hyprland(Backend):
    name = "hyprland"

    def available(self):
        return bool(shutil.which("hyprctl") and os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"))

    def windows(self):
        out = _out(["hyprctl", "clients", "-j"])
        try:
            clients = json.loads(out) if out else []
        except ValueError:
            return []
        return [{"wid": c["address"], "app_id": c.get("class", ""), "title": c.get("title", ""),
                 "hidden": bool(c.get("hidden"))} for c in clients if c.get("mapped", True)]

    def active_id(self):
        out = _out(["hyprctl", "activewindow", "-j"])
        try:
            return (json.loads(out) if out else {}).get("address") or None
        except ValueError:
            return None

    def argv(self, action, wid):
        return {"focus": ["hyprctl", "dispatch", "focuswindow", f"address:{wid}"],
                "close": ["hyprctl", "dispatch", "closewindow", f"address:{wid}"]}.get(action)


class X11(Backend):
    name = "x11"

    def available(self):
        return bool(shutil.which("wmctrl") and os.environ.get("DISPLAY") and _session() != "wayland")

    def windows(self):
        wins = []
        for line in (_out(["wmctrl", "-lx"]) or "").splitlines():
            p = re.split(r"\s+", line.strip(), maxsplit=4)  # id, bureau, classe, hôte, titre
            if len(p) >= 4:
                wins.append({"wid": p[0], "app_id": p[2], "title": p[4] if len(p) > 4 else "", "hidden": False})
        return wins

    def active_id(self):
        out = _out(["xdotool", "getactivewindow"]) if shutil.which("xdotool") else None
        if out and out.strip().isdigit():
            return f"0x{int(out):08x}"
        m = re.search(r"0x[0-9a-f]+", _out(["xprop", "-root", "_NET_ACTIVE_WINDOW"]) or "")
        return f"0x{int(m.group(), 16):08x}" if m else None

    def argv(self, action, wid):
        return {"focus": ["wmctrl", "-i", "-a", str(wid)], "close": ["wmctrl", "-i", "-c", str(wid)]}.get(action)


class Kde(Backend):
    """KDE Plasma via kdotool. Documenté : getactivewindow, getwindowname, getwindowclassname,
    windowactivate, windowclose. NON documenté : la syntaxe de `search` (essayée ici à la xdotool)."""
    name = "kde"

    def available(self):
        return bool(shutil.which("kdotool") and "KDE" in _desktop_env())

    def windows(self):
        out = _out(["kdotool", "search", "--name", "."]) or _out(["kdotool", "search", "."]) or ""
        wins = []
        for wid in [l.strip() for l in out.splitlines() if l.strip()][:40]:
            title = (_out(["kdotool", "getwindowname", wid]) or "").strip()
            app = (_out(["kdotool", "getwindowclassname", wid]) or "").strip()
            if title and app:
                wins.append({"wid": wid, "app_id": app, "title": title, "hidden": False})
        return wins

    def active_id(self):
        return (_out(["kdotool", "getactivewindow"]) or "").strip() or None

    def argv(self, action, wid):
        return {"focus": ["kdotool", "windowactivate", wid], "close": ["kdotool", "windowclose", wid]}.get(action)


class Gnome(Backend):
    """GNOME Wayland via l'extension « Window Calls » (D-Bus). `List` ne donne pas les titres :
    un appel GetTitle par fenêtre. Les signatures de Activate/Close ne sont pas documentées (uint32 supposé)."""
    name = "gnome"
    _DEST = ["--session", "--print-reply=literal", "--dest=org.gnome.Shell", "/org/gnome/Shell/Extensions/Windows"]
    _IFACE = "org.gnome.Shell.Extensions.Windows."
    _probe: bool | None = None

    def _call(self, method: str, *args: str) -> list[str]:
        return ["dbus-send", *self._DEST, self._IFACE + method, *args]

    def available(self):
        if not (shutil.which("dbus-send") and "GNOME" in _desktop_env()):
            return False
        if Gnome._probe is None:
            Gnome._probe = "[" in (_out(self._call("List")) or "")
        return Gnome._probe

    def _list(self) -> list[dict]:
        out = _out(self._call("List")) or ""
        try:
            return json.loads(out[out.index("["):]) if "[" in out else []
        except ValueError:
            return []

    def windows(self):
        wins = []
        for w in self._list()[:25]:
            title = (_out(self._call("GetTitle", f"uint32:{w['id']}")) or "").strip()
            wins.append({"wid": w["id"], "app_id": w.get("wm_class") or w.get("wm_class_instance", ""),
                         "title": title, "hidden": False})
        return wins

    def active_id(self):
        for w in self._list()[:25]:
            try:
                if json.loads((_out(self._call("Details", f"uint32:{w['id']}")) or "{}").strip() or "{}").get("focus"):
                    return w["id"]
            except ValueError:
                continue
        return None

    def argv(self, action, wid):
        return {"focus": self._call("Activate", f"uint32:{wid}"), "close": self._call("Close", f"uint32:{wid}")}.get(action)


BACKENDS = [CyberRealm, Sway, Hyprland, Kde, Gnome, X11]


def get(cfg: dict | None = None) -> Backend | None:
    """Backend du bureau courant (None si aucun : les commandes de fenêtres répondent proprement)."""
    want = (cfg or {}).get("desktop", "auto")
    for cls in BACKENDS:
        b = cls()
        if want in ("auto", b.name) and b.available():
            return b
    return None
