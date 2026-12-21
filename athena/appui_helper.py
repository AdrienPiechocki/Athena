"""Lit et clique les boutons d'une application par AT-SPI. Lancé par le Python du système (il a `gi`).

usage : appui_helper.py list  TITRE APP            -> [{"i": 0, "label": "Succès"}, …]
        appui_helper.py texts TITRE APP            -> [{"text": …, "caret": …}]
        appui_helper.py select TITRE APP BLOC DÉBUT FIN TEXTE -> "ok" ou "gone"
        appui_helper.py click TITRE APP INDICE NOM -> "ok" ou "gone"
        appui_helper.py press TITRE APP INDICE NOM TOUCHE… -> "ok" ou "gone"  (ligne de liste : au clavier)

Une ligne de liste (une collection) n'a pas d'action, et GTK refuse de lui donner le focus : on y va avec Tab puis les
flèches, et Entrée n'est envoyée que sur la bonne ligne.
"""
import json
import subprocess
import sys
import time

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
    """[(nœud, libellé, numéro de l'action ou None pour une ligne de liste)] pour ce qui est à l'écran."""
    found = []
    for node in walk(root):
        if any(node == seen for seen, _, _ in found):   # GTK cite parfois cinq fois le même bouton
            continue
        if not node.get_state_set().contains(Atspi.StateType.SHOWING):
            continue
        action = node.get_action_iface()
        names = [action.get_action_name(k) for k in range(action.get_n_actions())] if action else []
        k = next((names.index(n) for n in CLICKS if n in names), None)
        if k is None and node.get_role_name() != "list item":
            continue
        label = node.get_name() or node.get_description() or next((c.get_name() for c in walk(node) if c.get_name()), "")
        if label:
            found.append((node, " ".join(label.split())[:120], k))
    return found


def texts(root):
    """[(nœud, texte, position du curseur ou None)] pour les textes affichés."""
    found = []
    for node in walk(root):
        if not node.get_state_set().contains(Atspi.StateType.SHOWING) or not node.get_text_iface():
            continue
        text = Atspi.Text.get_text(node, 0, min(Atspi.Text.get_character_count(node), 20000))
        if text.strip("\ufffc \n"):
            focused_here = node.get_state_set().contains(Atspi.StateType.FOCUSED)
            found.append((node, text, Atspi.Text.get_caret_offset(node) if focused_here else None))
    return found


def select(node, start, end):
    text = node.get_text_iface()
    done = (Atspi.Text.set_selection(node, 0, start, end) if Atspi.Text.get_n_selections(node)
            else Atspi.Text.add_selection(node, start, end))
    return bool(text and done)


def center(node):
    """Le milieu de l'élément, depuis le coin de sa fenêtre ; None s'il n'a pas de place à l'écran."""
    place = node.get_component_iface()
    r = place.get_extents(Atspi.CoordType.WINDOW) if place else None
    return [r.x + r.width // 2, r.y + r.height // 2] if r and r.width > 0 and r.height > 0 else None


def focused(root):
    for node in walk(root):
        node.clear_cache_single()   # sans boucle d'événements, les états restent ceux de la première lecture
        if node.get_role_name() != "frame" and node.get_state_set().contains(Atspi.StateType.FOCUSED):
            return node
    return None


def send(keys, key):
    """False si la touche n'est pas partie. La sortie de la commande est gardée pour elle : la nôtre est la réponse."""
    return subprocess.run([*keys, key], capture_output=True, timeout=5).returncode == 0


def press(root, row, keys, steps=60):
    """Amène le focus du clavier sur `row`, puis Entrée. False si on n'y arrive pas (Entrée n'est pas envoyée)."""
    rows = row.get_parent()
    for _ in range(steps):
        node = focused(root)
        while node and node.get_parent() != rows:   # le focus peut être sur un bouton à l'intérieur d'une ligne
            node = node.get_parent()
        if node == row:
            return send(keys, "Return")
        key = "Tab" if not node else "Down" if node.get_index_in_parent() < row.get_index_in_parent() else "Up"
        if not send(keys, key):
            return False
        time.sleep(0.08)
    return False


def main(argv):
    command, title, app = argv[:3]
    root = window(title, app)
    if command in ("texts", "select"):
        read = texts(root) if root else []
        if command == "texts":
            print(json.dumps([{"text": text, "caret": caret, "seen": True} for _, text, caret in read]))
            return
        i, start, end = map(int, argv[3:6])
        print("ok" if i < len(read) and read[i][1][start:end] == argv[6] and select(read[i][0], start, end) else "gone")
        return
    found = clickable(root) if root else []
    if command == "list":
        print(json.dumps([{"i": i, "label": label, "row": k is None, "at": center(node)}
                          for i, (node, label, k) in enumerate(found)]))
        return
    i, wanted = int(argv[3]), argv[4]
    if i >= len(found) or found[i][1] != wanted:
        print("gone")
        return
    node, _, k = found[i]
    if command == "press":
        print("ok" if press(root, node, argv[5:]) else "gone")
        return
    if k is None:
        print("gone")
        return
    print("ok" if node.get_action_iface().do_action(k) else "gone")


if __name__ == "__main__":
    main(sys.argv[1:])
