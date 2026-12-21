"""Lit et clique les boutons d'une application par AT-SPI. Lancé par le Python du système (il a `gi`).

usage : appui_helper.py list  TITRE APP            -> [{"i": 0, "label": "Succès"}, …]
        appui_helper.py click TITRE APP INDICE NOM -> "ok" ou "gone"
"""
import json
import sys

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi  # noqa: E402

CLICKS = ("click", "activate", "press", "toggle")


def walk(node, depth=0):
    yield node
    for i in range(min(node.get_child_count(), 300) if depth < 40 else 0):
        child = node.get_child_at_index(i)
        if child:
            yield from walk(child, depth + 1)


def window(title, app):
    """La fenêtre de ce titre ; sinon la première de l'application de ce nom."""
    desktop = Atspi.get_desktop(0)
    fallback = None
    for a in (desktop.get_child_at_index(i) for i in range(desktop.get_child_count())):
        if not a:
            continue
        for w in (a.get_child_at_index(i) for i in range(a.get_child_count())):
            if w and title and w.get_name() == title:
                return w
            if w and app and app in (a.get_name() or "").lower():
                fallback = fallback or w
    return fallback


def clickable(root):
    """[(nœud, libellé, numéro de l'action)] pour ce qui est à l'écran."""
    found = []
    for node in walk(root):
        if any(node == seen for seen, _, _ in found):   # GTK cite parfois cinq fois le même bouton
            continue
        action = node.get_action_iface()
        if not action or not node.get_state_set().contains(Atspi.StateType.SHOWING):
            continue
        names = [action.get_action_name(k) for k in range(action.get_n_actions())]
        k = next((names.index(n) for n in CLICKS if n in names), None)
        if k is None:
            continue
        label = node.get_name() or node.get_description() or next((c.get_name() for c in walk(node) if c.get_name()), "")
        if label:
            found.append((node, " ".join(label.split())[:120], k))
    return found


def main(argv):
    command, title, app = argv[:3]
    root = window(title, app)
    found = clickable(root) if root else []
    if command == "list":
        print(json.dumps([{"i": i, "label": label} for i, (_, label, _) in enumerate(found)]))
        return
    i, wanted = int(argv[3]), argv[4]
    if i >= len(found) or found[i][1] != wanted:
        print("gone")
        return
    node, _, k = found[i]
    print("ok" if node.get_action_iface().do_action(k) else "gone")


if __name__ == "__main__":
    main(sys.argv[1:])
