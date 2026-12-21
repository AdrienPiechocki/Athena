"""Les commandes créées dans l'interface : vérification et enregistrement (commands.d/ui.yaml)."""
from __future__ import annotations

import re

import yaml

from . import apps, vocabulary, windows
from .commands import SLOT_RE, load_commands, modules, read_settings, user_path, write_settings, write_yaml
from .config import BOOKS, people_path, read_aliases, read_people, write_aliases
from .text import STOP, tokenize

LANGS = ("fr", "en")
STEPS = ("run", "open", "focus", "keys", "type", "wait", "close")
SLOT_TYPES = ("text", "int", "app", "choice", "contact")
RESERVED = {"time", "date", "home", "browser"}
ALWAYS = {"time", "date", "home"}   # variables disponibles sans être dans la phrase
_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,60}")
_VAR = re.compile(r"\{(\w+)(?:\|(?:url|short))?\}")


class Invalid(ValueError):
    """Message destiné à la personne qui remplit le formulaire."""


def builtin_ids() -> set[str]:
    return {e["id"] for m in modules() for e in m["commands"]}


def read() -> list[dict]:
    path = user_path()
    if not path.exists():
        return []
    try:
        data = yaml.safe_load(path.read_text()) or []
    except yaml.YAMLError as e:
        raise Invalid(f"{path} est illisible, corrigez-le avant d'enregistrer : {e}") from e
    if not isinstance(data, list):
        raise Invalid(f"{path} ne contient pas une liste de commandes")
    return data


def _write(entries: list[dict]) -> None:
    write_yaml(user_path(), "Vos commandes (géré par `athena config`)", entries)


def _phrases(raw) -> dict[str, list[str]]:
    out = {}
    for lang in LANGS:
        lines = [" ".join(str(p).split()) for p in (raw or {}).get(lang) or []]
        if lines := [p for p in lines if p]:
            out[lang] = lines
    for phrases in out.values():
        for p in phrases:
            words = tokenize(SLOT_RE.sub(" ", p))[1]
            if not [w for w in words if w not in STOP]:
                raise Invalid(f"« {p} » : il faut au moins un mot significatif en plus des variables")
            if re.search(r"[{}]", SLOT_RE.sub("", p)):
                raise Invalid(f"« {p} » : une variable s'écrit {{nom}}, sans espace")
    return out


def _slot(name: str, raw: dict) -> dict:
    kind = raw.get("type", "text")
    if "values" in raw:
        kind = "choice"
    if kind not in SLOT_TYPES:
        raise Invalid(f"variable {{{name}}} : type inconnu « {kind} »")
    if kind == "int":
        try:
            low, high = int(raw.get("min", 0)), int(raw.get("max", 100))
        except (TypeError, ValueError):
            raise Invalid(f"variable {{{name}}} : minimum et maximum doivent être des nombres") from None
        if low > high:
            raise Invalid(f"variable {{{name}}} : le minimum dépasse le maximum")
        return {"type": "int", "min": low, "max": high}
    if kind == "app":
        return {"type": "app"}
    out = {"type": "text", "joined": True}   # « et » fait partie de la valeur
    if kind == "contact":
        book = str(raw.get("book", ""))
        if book not in BOOKS or BOOKS[book].get("tab"):
            raise Invalid(f"variable {{{name}}} : choisissez un type de contacts")
        return {**out, "map": book, "known_only": True}   # jamais un contact deviné
    if kind == "choice":
        values = {str(k).strip().lower(): str(v).strip() for k, v in (raw.get("values") or {}).items()}
        out["values"] = {k: v for k, v in values.items() if k and v}
        if not out["values"]:
            raise Invalid(f"variable {{{name}}} : donnez au moins un choix (mot dit = valeur)")
    return out


def _step(step: dict, check) -> dict:
    if not isinstance(step, dict) or len(step) != 1:
        raise Invalid("étape mal formée")
    (op, arg), = step.items()
    if op not in STEPS:
        raise Invalid(f"étape inconnue : {op}")
    if op == "wait":
        try:
            seconds = float(arg)
        except (TypeError, ValueError):
            raise Invalid("attendre : indiquez un nombre de secondes") from None
        if not 0 <= seconds <= 30:
            raise Invalid("attendre : entre 0 et 30 secondes")
        return {op: seconds}
    if op == "run":
        if not isinstance(arg, list) or not arg or not str(arg[0]).strip():
            raise Invalid("lancer : indiquez un programme")
        if "{" in str(arg[0]):
            raise Invalid("lancer : le nom du programme ne peut pas être une variable")
        return {op: [check(str(a)) for a in arg]}
    value = str(arg)
    if not value.strip():
        raise Invalid(f"étape « {op} » vide")
    if op == "open" and value.startswith("-"):
        raise Invalid("ouvrir : ce n'est pas une adresse")
    if op == "keys":
        try:
            _, key = windows.parse_combo(value)
        except (KeyError, IndexError, ValueError):
            raise Invalid(f"raccourci incompris : « {value} » (ex. : ctrl+shift+t)") from None
        if len(key) > 1 and key not in windows.KEYSYM and not re.fullmatch(r"f\d{1,2}", key):
            raise Invalid(f"touche inconnue : « {key} »")
        return {op: value}
    return {op: check(value)}


def build(raw: dict) -> dict:
    """Le formulaire -> une entrée de catalogue propre. Lève Invalid."""
    cid = str(raw.get("id", "")).strip()
    if not _ID.fullmatch(cid):
        raise Invalid("nom : lettres minuscules sans accent, chiffres, points et tirets (ex. : perso.vpn)")
    if cid in builtin_ids():
        raise Invalid(f"« {cid} » est déjà une commande livrée : choisissez un autre nom")
    phrases = _phrases(raw.get("phrases"))
    if not phrases:
        raise Invalid("ajoutez au moins une phrase à dire")
    every = [p for ps in phrases.values() for p in ps]
    names = list(dict.fromkeys(n for p in every for n in SLOT_RE.findall(p)))
    if bad := RESERVED & set(names):
        raise Invalid(f"nom de variable réservé : {{{sorted(bad)[0]}}}")
    slots = {n: _slot(n, (raw.get("slots") or {}).get(n) or {}) for n in names}
    for p in every:
        if sum(slots[n]["type"] != "int" for n in SLOT_RE.findall(p)) > 1:
            raise Invalid(f"« {p} » : une seule variable de texte par phrase")
    common = set.intersection(*(set(SLOT_RE.findall(p)) for p in every))

    def check(text: str) -> str:
        for name in _VAR.findall(text):
            if name not in common | ALWAYS:
                raise Invalid(f"{{{name}}} est utilisée mais manque dans au moins une phrase")
        return text

    entry: dict = {"id": cid, "phrases": phrases}
    if slots:
        entry["slots"] = slots
    steps = [_step(s, check) for s in raw.get("steps") or []]
    say = {k: check(str(v).strip()) for k, v in (raw.get("say") or {}).items() if k in LANGS and str(v).strip()}
    if steps:
        entry["steps"] = steps
    elif say:
        entry["builtin"] = "say"   # seulement répondre
    else:
        raise Invalid("ajoutez au moins une étape ou une réponse à voix haute")
    if say:
        entry["say"] = say
    if raw.get("confirm"):
        entry["confirm"] = True
    return entry


def save(raw: dict, previous: str = "") -> dict:
    """Ajoute ou remplace (`previous` : ancien nom quand on modifie)."""
    entry = build(raw)
    entries = read()
    if entry["id"] != previous and any(e.get("id") == entry["id"] for e in entries):
        raise Invalid(f"vous avez déjà une commande « {entry['id']} »")
    at = next((i for i, e in enumerate(entries) if e.get("id") == previous), None)
    if at is None:
        entries.append(entry)
    else:
        entries[at] = entry
    _write(entries)
    return entry


def delete(cid: str) -> None:
    _write([e for e in read() if e.get("id") != cid])


def toggle(kind: str, ident: str, enabled: bool) -> None:
    if kind not in ("module", "command"):
        raise Invalid("réglage inconnu")
    settings = read_settings()
    off = set(settings[f"disabled_{kind}s"])
    off.discard(ident) if enabled else off.add(ident)
    settings[f"disabled_{kind}s"] = sorted(off)
    write_settings(settings)


def set_confirm(cid: str, ask: bool) -> None:
    """Demander « oui » avant une commande d'un module ; son réglage d'origine n'est pas noté."""
    original = next((bool(e.get("confirm", False)) for m in modules() for e in m["commands"] if e["id"] == cid), None)
    if original is None:
        raise Invalid(f"commande inconnue : {cid}")
    settings = read_settings()
    settings["confirm"].pop(cid, None)
    if ask != original:
        settings["confirm"][cid] = ask
    write_settings(settings)


def set_phrases(cid: str, raw: dict) -> None:
    """Vos formulations en plus pour une commande livrée."""
    entry = next((e for m in modules() for e in m["commands"] if e["id"] == cid), None)
    if entry is None:
        raise Invalid(f"commande inconnue : {cid}")
    phrases = _phrases(raw)
    known = set(entry.get("slots") or {}) | {n for ps in entry["phrases"].values() for p in ps for n in SLOT_RE.findall(p)}
    for p in (p for ps in phrases.values() for p in ps):
        if set(SLOT_RE.findall(p)) != known:
            expected = ", ".join(f"{{{n}}}" for n in sorted(known)) or "aucune"
            raise Invalid(f"« {p} » : variables attendues : {expected}")
    settings = read_settings()
    if phrases:
        settings["phrases"][cid] = phrases
    else:
        settings["phrases"].pop(cid, None)
    write_settings(settings)


def _rows(rows: list) -> list[tuple[str, str]]:
    """Les lignes remplies d'une table de l'interface."""
    out = [(" ".join(str(name).split()), str(value).strip()) for name, value in rows]
    return [(name, value) for name, value in out if name or value]


def save_aliases(rows: list) -> str:
    """Mots mal entendus (aliases.yaml, comme `athena alias`). Renvoie un avertissement, ou ""."""
    table: dict[str, str] = {}
    for heard, meant in _rows(rows):
        heard, meant = heard.lower(), meant.lower()
        if len(tokenize(heard)[0]) != 1 or len(tokenize(meant)[0]) != 1:
            raise Invalid(f"« {heard or meant} » : un alias relie un seul mot à un seul mot")
        if heard in table:
            raise Invalid(f"« {heard} » est présent deux fois")
        table[heard] = meant
    write_aliases(table)
    known = {w for c in load_commands() for phrases in c.phrases.values() for p in phrases
             for w in re.findall(r"[^\W_]+", p.lower())}
    unknown = [m for m in table.values() if m not in known]
    return f"Attention : aucune commande n'emploie « {', '.join(unknown)} », vérifiez l'orthographe." if unknown else ""


def save_words(rows: list) -> None:
    """Noms propres à reconnaître (vocabulary.yaml, comme `athena word`) ; la prononciation est facultative."""
    table: dict[str, str] = {}
    for name, said in _rows(rows):
        if not name:
            raise Invalid(f"« {said} » : indiquez le nom")
        if name.casefold() in (n.casefold() for n in table):
            raise Invalid(f"« {name} » est présent deux fois")
        table[name] = " ".join(said.lower().split())
    vocabulary.write(table)


def save_table(table: str, rows: list) -> str:
    if table == "word_aliases":
        return save_aliases(rows)
    if table == "words":
        save_words(rows)
    else:
        save_people(table, rows)
    return ""


def tables(cfg: dict) -> list[dict]:
    """Toutes les tables de l'interface, avec leurs lignes actuelles."""
    mine = read_aliases()
    fixed = sorted(f"{k} → {v}" for k, v in (cfg.get("word_aliases") or {}).items() if k not in mine)
    out = [{"id": "word_aliases", "tab": "vocab", "title": "Mots mal entendus", "left": "Mot entendu",
            "right": "Mot voulu", "rows": list(mine.items()),
            "help": "Si « mets » est entendu « mais » : mais, puis mets."
                    + (f" Dans config.yaml, et toujours actifs : {', '.join(fixed)}." if fixed else "")},
           {"id": "words", "tab": "vocab", "title": "Noms propres", "left": "Nom écrit",
            "right": "Prononciation (facultatif)", "rows": list(vocabulary.read().items()),
            "help": "Noms de marques, de personnes, sigles. La prononciation s'écrit en mots ordinaires : a n f r. Après une virgule, d'autres formes qu'Athena entend : elles servent quand un fichier est introuvable."}]
    out += [{"id": name, "tab": spec.get("tab", "people"), "rows": list((cfg.get(name) or {}).items()),
             **{k: spec[k] for k in ("title", "left", "right", "help")}} for name, spec in BOOKS.items()]
    return out


def save_people(book: str, rows: list) -> None:
    """Une table de l'onglet Contacts : [[nom dit, valeur], …], la table entière."""
    if book not in BOOKS:
        raise Invalid("table inconnue")
    table: dict[str, str] = {}
    for name, value in _rows(rows):
        name = name.lower()
        if book == "app_aliases":
            name = apps._norm(name)   # la forme sous laquelle le nom est cherché
        if not name or not value:
            raise Invalid(f"« {name or value} » : remplissez les deux cases")
        if name in table:
            raise Invalid(f"« {name} » est présent deux fois")
        if (check := BOOKS[book].get("check")) and (problem := check(value)):
            raise Invalid(problem)
        if not value.isprintable():   # un retour à la ligne tapé dans Discord enverrait le message
            raise Invalid(f"« {name} » : la valeur tient sur une seule ligne")
        table[name] = value
    write_yaml(people_path(), "Contacts et adresses (géré par `athena config`) : remplacent ceux de config.yaml",
               {**read_people(), book: table})
