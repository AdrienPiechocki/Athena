"""Catalogue de commandes : des modules livrés (data/modules/) et vos commandes (~/.config/athena/commands.d/).

- un module ou une commande se désactive dans ~/.config/athena/modules.yaml (géré par `athena config`) ;
- un fichier de commands.d/ est une liste de commandes ; un `id` identique remplace une commande livrée ;
- commands.d/ui.yaml est écrit par `athena config` et lu en dernier.
"""
from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

import yaml

from . import extensions
from .config import aliases_path, config_dir, people_path

SLOT_RE = re.compile(r"\{(\w+)\}")
# l'ordre départage deux commandes à score égal
MODULES = ("apps", "web", "sound", "video", "system", "power", "windows", "files", "editing")
USER = "user"   # module d'une commande venant de commands.d/
_which = shutil.which


@dataclass
class Command:
    id: str
    phrases: dict[str, list[str]]
    slots: dict[str, dict] = field(default_factory=dict)
    exec: list[str] | None = None
    before: list[list[str]] = field(default_factory=list)  # commandes lancées d'abord (ex. lever le mode muet)
    builtin: str | None = None
    steps: list[dict] | None = None
    by_app: dict[str, list[dict]] = field(default_factory=dict)  # steps propres à l'appli active
    say: dict[str, str] = field(default_factory=dict)
    confirm: bool = False
    wait: bool = False
    engine: str = "default"
    when: dict[str, dict[str, list[str]]] = field(default_factory=dict)  # nature de fenêtre -> phrases (situation.py)
    module: str = USER


def _parse(entry: dict, module: str = USER) -> Command:
    cmd = Command(
        id=entry["id"],
        phrases={k: list(v) for k, v in (entry.get("phrases") or {}).items()},
        slots=dict(entry.get("slots") or {}),
        exec=entry.get("exec"),
        before=entry.get("before") or [],
        builtin=entry.get("builtin"),
        steps=entry.get("steps"),
        by_app=entry.get("by_app") or {},
        say=entry.get("say", {}) or {},
        confirm=bool(entry.get("confirm", False)),
        wait=bool(entry.get("wait", False)),
        engine=entry.get("engine", "default"),
        when=entry.get("when") or {},
        module=module,
    )
    if not (cmd.exec or cmd.builtin or cmd.steps):
        raise ValueError(f"commande {cmd.id!r} : 'exec', 'steps' ou 'builtin' requis")
    for phrases in [*cmd.phrases.values(), *(p for w in cmd.when.values() for p in w.values())]:
        for p in phrases:
            for name in SLOT_RE.findall(p):
                cmd.slots.setdefault(name, {"type": "browser" if name == "browser" else "text"})
    return cmd


# -- modules et réglages ---------------------------------------------
def modules() -> list[dict]:
    """[{id, title, description, requires, missing, commands: [entrées YAML]}], dans l'ordre de chargement."""
    out = []
    files = [(n, resources.files("athena").joinpath(f"data/modules/{n}.yaml")) for n in MODULES]
    files += [(n, d / "module.yaml") for n, d in extensions.load().items() if (d / "module.yaml").is_file()]
    for name, file in files:
        try:
            data = yaml.safe_load(file.read_text())
        except (OSError, yaml.YAMLError) as e:
            print(f"  ! module {name} ignoré : {e}")
            continue
        requires = data.get("requires") or []
        out.append({**data, "id": name, "requires": requires, "missing": [p for p in requires if not _which(p)]})
    return out


def settings_path() -> Path:
    return config_dir() / "modules.yaml"


def user_path() -> Path:
    return config_dir() / "commands.d" / "ui.yaml"


def read_settings() -> dict:
    """{disabled_modules: [...], disabled_commands: [...], phrases: {id: {langue: [...]}}, confirm: {id: bool}}"""
    path = settings_path()
    try:
        data = (yaml.safe_load(path.read_text()) if path.exists() else None) or {}
        return {"disabled_modules": list(data.get("disabled_modules") or []),
                "disabled_commands": list(data.get("disabled_commands") or []),
                "phrases": dict(data.get("phrases") or {}),
                "confirm": dict(data.get("confirm") or {})}
    except (OSError, yaml.YAMLError, AttributeError, TypeError, ValueError) as e:
        print(f"  ! {path} illisible : {e}")
        return {"disabled_modules": [], "disabled_commands": [], "phrases": {}, "confirm": {}}


def write_yaml(path: Path, head: str, data) -> None:
    """Écriture d'un coup : Athena peut relire le fichier à tout moment."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(f"# {head}\n" + yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=110))
    tmp.replace(path)


def write_settings(settings: dict) -> None:
    write_yaml(settings_path(), "Modules et commandes désactivés, phrases ajoutées, confirmations (géré par `athena config`)", settings)


# -- chargement -------------------------------------------------------
def user_files(extra_dirs: list[Path] | None = None) -> list[Path]:
    dirs = [config_dir() / "commands.d"] + (extra_dirs or [])
    files = [f for d in dirs if d.is_dir() for f in sorted(d.glob("*.yaml"))]
    return sorted(files, key=lambda f: f == user_path())


def load_commands(extra_dirs: list[Path] | None = None) -> list[Command]:
    settings = read_settings()
    off = set(settings["disabled_commands"])
    by_id: dict[str, Command] = {}
    for module in modules():
        if module["id"] in settings["disabled_modules"] or module["missing"]:
            continue
        for entry in module["commands"]:
            by_id[entry["id"]] = _parse(entry, module["id"])
    for path in user_files(extra_dirs):   # une erreur dans vos fichiers ne doit pas empêcher Athena de démarrer
        try:
            for entry in yaml.safe_load(path.read_text()) or []:
                try:
                    by_id[entry["id"]] = _parse(entry)
                except (KeyError, TypeError, AttributeError, ValueError) as e:
                    print(f"  ! {path.name} : commande ignorée ({e})")
        except (OSError, yaml.YAMLError, TypeError) as e:
            print(f"  ! {path.name} ignoré : {e}")
    for cid, extra in settings["phrases"].items():   # vos formulations en plus
        if cmd := by_id.get(cid):
            for lang, phrases in extra.items():
                known = cmd.phrases.get(lang, [])
                cmd.phrases[lang] = known + [p for p in phrases if set(SLOT_RE.findall(p)) <= set(cmd.slots)]
    for cid, ask in settings["confirm"].items():   # vos choix pour les commandes des modules
        if (cmd := by_id.get(cid)) and cmd.module != USER:   # les vôtres le disent elles-mêmes
            cmd.confirm = bool(ask)
    return [c for c in by_id.values() if c.id not in off]


def stamp() -> tuple:
    """Change quand vos commandes, vos réglages ou vos contacts changent."""
    out = []
    for path in [settings_path(), people_path(), aliases_path(), *user_files()]:
        try:
            out.append((str(path), path.stat().st_mtime_ns))
        except OSError:
            pass
    return tuple(out)
