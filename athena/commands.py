"""Catalogue de commandes : YAML livré + ~/.config/athena/commands.d/*.yaml (l'id surcharge)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

import yaml

from .config import config_dir

SLOT_RE = re.compile(r"\{(\w+)\}")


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


def _parse(entry: dict) -> Command:
    cmd = Command(
        id=entry["id"],
        phrases=entry.get("phrases", {}),
        slots=entry.get("slots", {}) or {},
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
    )
    if not (cmd.exec or cmd.builtin or cmd.steps):
        raise ValueError(f"commande {cmd.id!r} : 'exec', 'steps' ou 'builtin' requis")
    for phrases in [*cmd.phrases.values(), *(p for w in cmd.when.values() for p in w.values())]:
        for p in phrases:
            for name in SLOT_RE.findall(p):
                cmd.slots.setdefault(name, {"type": "browser" if name == "browser" else "text"})
    return cmd


def load_commands(extra_dirs: list[Path] | None = None) -> list[Command]:
    sources = [resources.files("athena").joinpath("data/commands.yaml").read_text()]
    dirs = [config_dir() / "commands.d"] + (extra_dirs or [])
    for d in dirs:
        if d.is_dir():
            sources += [f.read_text() for f in sorted(d.glob("*.yaml"))]
    by_id: dict[str, Command] = {}
    for src in sources:
        for entry in yaml.safe_load(src) or []:
            cmd = _parse(entry)
            by_id[cmd.id] = cmd
    return list(by_id.values())
