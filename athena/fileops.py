"""Les commandes de base de Linux à la voix : ls, cp, mv, mkdir, touch, cat, gio trash, du, df, free…

Jamais de shell. Trois garde-fous, parce qu'un mot mal entendu ne doit rien détruire :
- rien n'est jamais écrasé, et « supprime » met à la corbeille (jamais `rm`) ;
- déplacer, renommer et supprimer demandent confirmation, en nommant le fichier trouvé ;
- si plusieurs fichiers correspondent, Athena les liste et attend « le deuxième ».
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable

from . import files, memory, vocabulary
from .config import config_dir
from .text import STOP, parse_number, similar, strip_accents, tokenize

CHOICE_SECONDS = 30
PENDING: dict = {}   # question en cours : {"kind": "choice"|"confirm", …}
STATUS = {"failed": False}   # la dernière action a-t-elle échoué ? (une phrase composée s'arrête alors)
SHOWN = 8

MSG = {
    "fr": {
        "opening": "J'ouvre {name}", "forgot": "Je n'ai pas de fichier en mémoire", "gone": "{name} n'existe plus",
        "no_file": "Je ne trouve pas {name}", "no_dir": "Je ne trouve pas le dossier {name}",
        "no_dest": "Vers quel dossier ?", "no_name": "Il me faut un nom", "bad_name": "Ce nom n'est pas possible",
        "exists": "{name} existe déjà dans {dir}, je ne l'écrase pas", "protected": "Je ne touche pas à ce dossier",
        "failed": "La commande a échoué", "missing": "Le programme {prog} est introuvable",
        "which": "Il y en a {count}. Lequel ? Le premier est {first}", "no_nth": "Il n'y a pas de résultat {n}",
        "copied": "J'ai copié {name} dans {dir}", "moved": "J'ai déplacé {name} dans {dir}",
        "renamed": "{old} s'appelle maintenant {name}", "trashed": "{name} est à la corbeille",
        "made_dir": "Dossier {name} créé dans {dir}", "made_file": "Fichier {name} créé dans {dir}",
        "ask_move": "Déplacer {name} dans {dir} ?", "ask_rename": "Renommer {old} en {name} ?",
        "ask_trash": "Mettre {name} à la corbeille ?",
        "empty": "{dir} est vide", "listing": "{count} éléments dans {dir} : {names}",
        "binary": "{name} n'est pas un fichier texte, dites « ouvre le premier »", "size": "{name} pèse {size}",
        "disk": "Il reste {free} libres sur {total}", "mem": "{used} de mémoire utilisés sur {total}",
        "uptime": "Allumé depuis {value}", "ip": "Votre adresse IP est {value}", "kernel": "Noyau Linux {value}",
        "online": "Internet fonctionne", "offline": "Pas de connexion à internet",
    },
    "en": {
        "opening": "Opening {name}", "forgot": "I have no file in memory", "gone": "{name} no longer exists",
        "no_file": "I can't find {name}", "no_dir": "I can't find the folder {name}",
        "no_dest": "To which folder?", "no_name": "I need a name", "bad_name": "That name is not possible",
        "exists": "{name} already exists in {dir}, I won't overwrite it", "protected": "I won't touch that folder",
        "failed": "The command failed", "missing": "The program {prog} is missing",
        "which": "There are {count}. Which one? The first is {first}", "no_nth": "There is no result {n}",
        "copied": "I copied {name} to {dir}", "moved": "I moved {name} to {dir}",
        "renamed": "{old} is now called {name}", "trashed": "{name} is in the trash",
        "made_dir": "Folder {name} created in {dir}", "made_file": "File {name} created in {dir}",
        "ask_move": "Move {name} to {dir}?", "ask_rename": "Rename {old} to {name}?",
        "ask_trash": "Move {name} to the trash?",
        "empty": "{dir} is empty", "listing": "{count} items in {dir}: {names}",
        "binary": "{name} is not a text file, say \"open the first\"", "size": "{name} takes {size}",
        "disk": "{free} free out of {total}", "mem": "{used} of memory used out of {total}",
        "uptime": "Up for {value}", "ip": "Your IP address is {value}", "kernel": "Linux kernel {value}",
        "online": "The internet is working", "offline": "No internet connection",
    },
}

# nom dit -> clé XDG (les vrais chemins viennent de ~/.config/user-dirs.dirs)
XDG_WORDS = {
    "DOCUMENTS": ("documents", "document"), "DOWNLOAD": ("telechargements", "telechargement", "downloads", "download"),
    "DESKTOP": ("bureau", "desktop"), "PICTURES": ("images", "image", "photos", "pictures"),
    "MUSIC": ("musique", "music"), "VIDEOS": ("videos", "video"),
}
HOME_WORDS = {"personnel", "dossier personnel", "maison", "home", "home folder", "racine"}
FOLDER_WORDS = {"dossier", "repertoire", "folder", "directory"}
FILE_WORDS = {"fichier", "file"}
LEAD = {"le", "la", "les", "l", "un", "une", "mon", "ma", "mes", "ce", "cet", "cette", "de", "du", "des", "d",
        "dans", "sur", "the", "my", "a", "of", "in", "on"}


class Problem(Exception):
    def __init__(self, code: str, **values):
        super().__init__(code)
        self.code, self.values = code, values


# -- question en cours -------------------------------------------------------
def pending() -> dict | None:
    if PENDING and time.monotonic() > PENDING["expires"]:
        PENDING.clear()
    return PENDING or None


def clear() -> None:
    PENDING.clear()


def _ask(kind: str, lang: str, seconds: float, **more) -> None:
    PENDING.clear()
    PENDING.update(kind=kind, lang=lang, expires=time.monotonic() + seconds, **more)


def choose(n: int) -> str:
    """Réponse à « lequel ? »."""
    options, then, lang = PENDING["options"], PENDING["then"], PENDING["lang"]
    if not 1 <= n <= len(options):
        return MSG[lang]["no_nth"].format(n=n)   # la question reste posée
    clear()
    return _guard(lang, lambda: then(options[n - 1]))


def destination(words: list[str]) -> str | None:
    """Réponse à « vers quel dossier ? » ; None si ces mots ne désignent pas un dossier."""
    words = _strip_lead(words, {"vers", "dans", "to", "into", "au", "aux", "a", "sur", "in"})
    run, lang = PENDING["run"], PENDING["lang"]
    if not words or not find_dir(words, PENDING["roots"]):
        return None
    clear()
    return _guard(lang, lambda: run(words))


def confirm() -> str:
    run, lang = PENDING["run"], PENDING["lang"]
    clear()
    return _guard(lang, run)


def spoken_number(text: str) -> int | None:
    """« le deuxième », « je veux le numéro trois » ; None si la phrase dit autre chose."""
    filler = {"le", "la", "numero", "resultat", "the", "number", "result", "one",
              "je", "veux", "voudrais", "prends", "prend", "choisis", "celui", "i", "want", "take", "choose"}
    words = tokenize(text)[1]
    rest = [w for w in words if w not in filler]
    return parse_number(rest) if rest else None


# -- dossiers et fichiers ------------------------------------------------------
def xdg_dirs() -> dict[str, Path]:
    home = Path.home()
    out = {"DOCUMENTS": home / "Documents", "DOWNLOAD": home / "Downloads", "DESKTOP": home / "Desktop",
           "PICTURES": home / "Pictures", "MUSIC": home / "Music", "VIDEOS": home / "Videos"}
    conf = config_dir().parent / "user-dirs.dirs"
    if conf.exists():
        for key, value in re.findall(r'^XDG_(\w+)_DIR="(.*)"', conf.read_text(), re.M):
            out[key] = Path(value.replace("$HOME", str(home)))
    return out


def _words(text: str) -> list[str]:
    """Mots normalisés ; les lettres épelées sont recollées (« c v » -> « cv »)."""
    out, letters = [], ""
    for w in tokenize(text)[0] + [""]:
        if len(w) == 1 and w.isalpha() and w not in ("a", "à", "y"):
            letters += w
            continue
        if len(letters) == 1 and letters in ("d", "l"):
            letters = ""
        if letters:
            out.append(letters)
            letters = ""
        if w:
            out.append(w)
    return out


def _norm(words: list[str]) -> list[str]:
    return [strip_accents(w) for w in words]


def _strip_lead(words: list[str], extra: set[str] = frozenset()) -> list[str]:
    while words and strip_accents(words[0]) in LEAD | extra:
        words = words[1:]
    return words


def _steps(words: list[str]) -> list[list[str]]:
    steps: list[list[str]] = [[]]
    for word in words:
        if strip_accents(word.lower()) in ("puis", "ensuite", "then", "dedans"):
            steps.append([])
        else:
            steps[-1].append(word)
    return [s for s in steps if s]


def _inside(words: list[str], parent: Path, deep: bool = True) -> Path | None:
    """Le sous-dossier de `parent` qu'on a nommé : d'abord ses enfants directs, sinon (`deep`) plus bas."""
    while words and strip_accents(words[0].lower()) in ("va", "ouvre", "dans", "open", "into"):
        words = words[1:]
    words = _strip_lead(words, FOLDER_WORDS)
    if not words:
        return None
    want = files._name_tokens(" ".join(words))
    try:
        children = sorted(p for p in parent.iterdir() if p.is_dir() and not p.name.startswith("."))
    except OSError:
        return None
    sound = lambda names: [re.sub(r"(?<=\w\w)(?:es|e|s|x)$", "", w) for w in names]   # « amie » : Amis
    for same in (lambda n: n == want, lambda n: sound(n) == sound(want),
                 lambda n: similar(" ".join(n), " ".join(want)) >= 0.84):
        for child in children:
            if same(files._name_tokens(child.name)):
                return child
    if not deep:
        return None
    found = [p for p in files.search(" ".join(words), [str(parent)], limit=50)
             if p.is_dir() and files._name_tokens(p.name) == want]
    return min(found, key=lambda p: len(p.parts)) if found else None


LAST_DIR: list[Path] = []   # le dernier dossier qu'Athena a ouvert


def shown_dir(title: str, roots: list[str]) -> Path | None:
    """Le dossier que montre l'explorateur, d'après son titre (son nom seulement) : le dernier ouvert par Athena,
    un dossier principal, ou le seul qui s'appelle ainsi."""
    want = files._name_tokens(title)
    if not want:
        return None
    if " ".join(want) in HOME_WORDS or want == files._name_tokens(Path.home().name):
        return Path.home()
    for path in [*LAST_DIR, *xdg_dirs().values()]:
        if files._name_tokens(path.name) == want and path.is_dir():
            return path
    same = [p for p in files.search(title, roots, limit=50) if p.is_dir() and files._name_tokens(p.name) == want]
    return same[0] if len(same) == 1 else None


def open_below(spoken: str, base: Path, dry: bool) -> bool:
    """« va dans le dossier playlists » devant un dossier : celui qu'il contient, avant tout autre."""
    steps = _steps(_words(spoken))
    found = steps and _inside(steps[0], base, deep=False)
    for step in steps[1:]:
        found = found and _inside(step, found)
    if not found:
        return False
    LAST_DIR[:] = [found]
    _run(["xdg-open", str(found)], dry)
    return True


def nth(base: Path, spoken: str, folders: bool, dry: bool) -> Path | None:
    """Le Nième dossier ou fichier de `base`, rangés par nom comme l'explorateur les montre d'ordinaire."""
    words = [w for w in tokenize(spoken)[1] if w not in LEAD]
    last = words in (["dernier"], ["derniere"], ["last"])
    n = None if last else spoken_number(spoken)
    natural = lambda p: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", strip_accents(p.name.lower()))]
    try:
        shown = sorted((p for p in base.iterdir() if not p.name.startswith(".") and p.is_dir() == folders), key=natural)
    except OSError:
        return None
    if not shown or not (last or n and n <= len(shown)):
        return None
    path = shown[-1 if last else n - 1]
    if folders:
        LAST_DIR[:] = [path]
    else:
        memory.remember(path)
    _run(["xdg-open", str(path)], dry)
    return path


def find_dir(words: list[str], roots: list[str]) -> Path | None:
    """Dossier désigné : dossier XDG, dossier personnel, sinon un dossier portant exactement ces mots."""
    words = _strip_lead(words, FOLDER_WORDS)
    if not words:
        return None
    steps = _steps(words)
    if len(steps) > 1:   # « musique puis jeux vidéo » : chaque dossier est cherché DANS le précédent
        found = find_dir(steps[0], roots)
        for step in steps[1:]:
            found = found and _inside(step, found)
        # « Tom et Jerry » : le « et » était dans le nom
        return found or ("dedans" in words and find_dir(["et" if w == "dedans" else w for w in words], roots)) or None
    name = " ".join(_norm(words))
    if name in HOME_WORDS:
        return Path.home()
    dirs = xdg_dirs()
    for key, said in XDG_WORDS.items():
        if (name in said or name.removesuffix("s") in said) and dirs[key].is_dir():   # « des musiques »
            return dirs[key]
    for i in range(len(words) - 2, 0, -1):   # « CV de Documents »
        if strip_accents(words[i]) in ("de", "du", "des", "dans", "in", "of"):
            parent = find_dir(words[i + 1:], roots)
            if parent and (child := _inside(words[:i], parent)):
                return child
    want = _norm(words)
    found = [p for p in files.search(" ".join(words), roots, limit=50) if p.is_dir()]
    exact = [p for p in found if files._name_tokens(p.name) == want]
    if not exact:   # une petite erreur de transcription
        exact = [p for p in found if similar(" ".join(files._name_tokens(p.name)), " ".join(want)) >= 0.84]
    return min(exact, key=lambda p: len(p.parts)) if exact else None


def _strip_relative(words: list[str]) -> list[str]:
    """« mon cv qui est (dans…) », « the report that is » : la relative n'est pas dans le nom du fichier."""
    norm = [strip_accents(w.lower()) for w in words]
    for i in range(len(words) - 1, 0, -1):
        if norm[i] in ("qui", "that", "which") and all(w in ("est", "se", "trouve", "is") for w in norm[i + 1:]):
            return words[:i]
    return words


def _split_source(words: list[str], roots: list[str]) -> tuple[list[str], Path | None]:
    """« mon cv du dossier documents » -> (["mon", "cv"], ~/Documents).

    « lettre de motivation » reste un nom : « motivation » n'est pas un dossier.
    """
    norm = _norm(words)
    for i in range(1, len(words)):
        if norm[i] not in ("de", "du", "depuis", "dans", "from", "in"):
            continue
        tail = words[i + 1:]
        folder = find_dir(tail, roots)
        if folder:
            head = words[:i]
            while head and strip_accents(head[-1]) in FOLDER_WORDS:
                head = head[:-1]
            head = _strip_relative(head)
            return head, folder
        if tail and _norm(tail)[0] in FOLDER_WORDS:
            raise Problem("no_dir", name=" ".join(tail[1:]))
    return words, None


CODE = {".py", ".js", ".ts", ".c", ".h", ".cpp", ".rs", ".go", ".java", ".php", ".rb", ".sh", ".css", ".gd", ".cs", ".lua"}


def _mend_names(words: list[str]) -> list[str]:
    """Un nom mal entendu : « c'est », « cé vé » -> CV ; les prononciations de votre vocabulaire aussi."""
    text = " ".join(_norm(words))
    text = re.sub(r"\b(?:c[ '’]est|c v|ce ve)\b", "cv", text)
    for name, how in vocabulary.read().items():
        for said in sorted((" ".join(tokenize(form)[1]) for form in how.split(",")), key=len, reverse=True):
            if said:
                text = re.sub(rf"(?<!\w){re.escape(said)}(?!\w)", lambda _: " ".join(tokenize(name)[1]), text)
    return text.split() if text != " ".join(_norm(words)) else words


def find_entries(words: list[str], folder: Path | None, roots: list[str], exclude: Path | None = None) -> list[Path]:
    """Ce que désignent les mots : des fichiers, ou des dossiers si on l'a dit (ou faute de fichier)."""
    if memory.is_reference(words):
        return [recalled()]
    spoken, words = words, _strip_lead(words)
    dirs_only = bool(words) and strip_accents(words[0]) in FOLDER_WORDS
    words = _strip_lead(words, FOLDER_WORDS | FILE_WORDS)
    query = [w for w in _norm(words) if w not in STOP]
    if not query:
        raise Problem("no_name")
    found = files.search(" ".join(query), [str(folder)] if folder else roots, limit=50)
    if "curriculum" in query and not any("curriculum" in p.name.lower() for p in found):
        # « curriculum (vitae) », bien mieux reconnu que « CV » ; la recherche approchée trouverait autre chose
        return find_entries(re.sub(r"\bcurriculum(?: vitae)?\b", "cv", " ".join(_norm(spoken))).split(), folder, roots, exclude)
    if exclude:
        found = [p for p in found if p.parent != exclude]
    dirs = [p for p in found if p.is_dir()]
    picked = dirs if dirs_only else [p for p in found if not p.is_dir()] or dirs
    exact = [p for p in picked if [t for t in files._name_tokens(p.stem) if t not in STOP] == query]
    if len(exact) == 1 and (exact[0].suffix.lower() not in CODE or all(p.suffix.lower() in CODE for p in picked)):
        return exact   # « mon cv » : pas le cv.py d'un projet quand des documents portent ce nom
    if len(exact) == 1:
        picked = [p for p in picked if p != exact[0]] + exact
    if not picked:
        mended = _mend_names(spoken)   # rien sous ce nom : l'a-t-on mal entendu ?
        if mended != spoken and _norm(mended) != _norm(spoken):
            return find_entries(mended, folder, roots, exclude)
        raise Problem("no_file", name=" ".join(words))
    return picked


def recalled() -> Path:
    """Le dernier fichier manipulé, s'il existe toujours."""
    path = memory.last()
    if not path:
        raise Problem("forgot")
    if not memory.exists(path):
        raise Problem("gone", name=path.name)
    return path


def _short(p: Path) -> str:
    home = str(Path.home())
    return str(p).replace(home, "~", 1)


def _protected(p: Path) -> bool:
    p = p.resolve()
    home = Path.home().resolve()
    return p == home or home.is_relative_to(p) or p in {d.resolve() for d in xdg_dirs().values()}


def _new_name(words: list[str]) -> str:
    words = _strip_lead(words, FILE_WORDS | FOLDER_WORDS | {"nomme", "appele", "named", "called"})
    name = " ".join(words).strip()
    if not name:
        raise Problem("no_name")
    if "/" in name or name.startswith(".") or len(name.encode()) > 200:
        raise Problem("bad_name")
    return name


def _free_target(folder: Path, name: str) -> Path:
    target = folder / name
    if target.exists() or target.is_symlink():
        raise Problem("exists", name=name, dir=folder.name)
    return target


def _run(argv: list[str], dry: bool) -> None:
    if dry:
        print("  [dry-run]", argv)
        return
    if not shutil.which(argv[0]):
        raise Problem("missing", prog=argv[0])
    if argv[0] == "xdg-open":   # ne rend la main qu'à la fermeture de la fenêtre : ne pas l'attendre
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return
    r = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=600)
    if r.returncode:
        print(f"  ! {r.stderr.strip()[:300]}")
        raise Problem("failed")


def _output(argv: list[str], timeout: float = 30) -> str:
    """Sortie d'une commande de lecture (lancée même en dry-run : elle ne change rien)."""
    if not shutil.which(argv[0]):
        raise Problem("missing", prog=argv[0])
    r = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                       timeout=timeout, env={**os.environ, "LC_ALL": "C.UTF-8"})
    if not r.stdout.strip():
        raise Problem("failed")
    return r.stdout.strip()


def _size(n: float, lang: str) -> str:
    units = ["octets", "Ko", "Mo", "Go", "To"] if lang == "fr" else ["bytes", "KB", "MB", "GB", "TB"]
    i = 0
    while n >= 1024 and i < len(units) - 1:
        n, i = n / 1024, i + 1
    number = f"{n:.0f}" if n >= 10 or i == 0 else f"{n:.1f}"
    return f"{number.replace('.', ',') if lang == 'fr' else number} {units[i]}"


def _guard(lang: str, action: Callable[[], str]) -> str:
    STATUS["failed"] = True
    try:
        said = action()
        STATUS["failed"] = False
        return said
    except Problem as e:
        return MSG[lang][e.code].format(**e.values)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"  ! {e}")
        return MSG[lang]["failed"]


# -- commandes ----------------------------------------------------------------
_KINDS_OF_MEDIA = {   # « la vidéo de X » : le mot dit -> dossier habituel, extensions
    ("video", "film"): ("VIDEOS", {".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v"}),
    ("photo", "image"): ("PICTURES", {".jpg", ".jpeg", ".png", ".webp", ".gif"}),
    ("musique", "morceau", "chanson", "song"): ("MUSIC", {".mp3", ".flac", ".ogg", ".opus", ".m4a", ".wav"}),
}


def media_request(spoken: str) -> tuple[str, set[str], list[str]] | None:
    """(dossier XDG, extensions, mots du nom) si la demande porte sur une vidéo, une photo ou un morceau nommé."""
    words = _strip_lead(_words(spoken))
    head = strip_accents(words[0]) if words else ""
    for said, (folder, extensions) in _KINDS_OF_MEDIA.items():
        name = [w for w in _norm(words[1:]) if w not in STOP]
        if head in said and name:
            return folder, extensions, name
    return None


class _Op:
    def __init__(self, cfg: dict, lang: str, dry: bool, show: Callable[[list[Path]], None],
                 notify: Callable[[str, list[str]], None]):
        self.cfg, self.lang, self.dry, self.show, self.notify = cfg, lang, dry, show, notify
        self.roots = cfg.get("search_roots") or ["~"]

    def say(self, code: str, **values) -> str:
        return MSG[self.lang][code].format(**values)

    def pick(self, found: list[Path], then: Callable[[Path], str]) -> str:
        """Un seul candidat : on agit ; sinon on demande lequel."""
        if len(found) == 1:
            return then(found[0])
        shown = found[:SHOWN]
        files.remember(shown)   # « ouvre le deuxième » permet de vérifier avant de choisir
        self.show(shown)
        _ask("choice", self.lang, CHOICE_SECONDS, options=shown, then=then)
        return self.say("which", count=len(found), first=shown[0].name)

    def confirmed(self, question: str, run: Callable[[], str]) -> str:
        if self.dry:
            return run()
        print(f"  {question}")
        _ask("confirm", self.lang, float(self.cfg["confirm_seconds"]), run=run)
        return question

    def _source_last(self, words: list[str]) -> list[str]:
        """« copie X vers Y, il est dans Z » -> « copie X dans Z vers Y »."""
        norm = _norm(words)
        found = next(((i, j) for i in range(1, len(words) - 2) if norm[i] in ("il", "elle", "qui", "it")
                      for j in (i + 2, i + 3) if j < len(words) - 1 and norm[j] in ("dans", "in")
                      and norm[i + 1:j] in (["est"], ["is"], ["se", "trouve"])), None)
        if not found or set(norm[found[1]:]) & {"vers", "to", "into"}:
            return words
        head, source = words[:found[0]], words[found[1]:]
        cut = next((k for k, w in enumerate(_norm(head)) if w in ("vers", "to", "into")), None)
        if cut is None:   # « vers » avalé par la reconnaissance : le dossier dit juste avant
            cut = next((k for k in range(1, len(head)) if find_dir(head[k:], self.roots)), len(head))
            head = head[:cut] + (["vers"] if head[cut:] else []) + head[cut:]
        return head[:cut] + source + head[cut:]

    def transfer(self, words: list[str], move: bool) -> str:
        words = self._source_last(words)
        norm = _norm(words)
        places = {w for said in XDG_WORDS.values() for w in said}
        if (len(words) > 1 and norm[-1] in places and not set(norm) & {"vers", "to", "into"}
                and norm[-2] not in LEAD | FOLDER_WORDS | {"dans", "sur", "in", "a"}
                and _strip_lead(words[:-1], FOLDER_WORDS | FILE_WORDS)):
            words = words[:-1] + ["vers", words[-1]]
            norm = _norm(words)
        cut = next((i for keys in (("vers", "to", "into"), ("dans", "sur", "in", "a"))
                    for i in range(len(words) - 2, 0, -1) if norm[i] in keys), None)
        if cut is None:
            if not words:
                raise Problem("no_dest")
            _ask("dest", self.lang, float(self.cfg["confirm_seconds"]), roots=self.roots,
                 run=lambda reply: self.transfer(words + ["vers"] + reply, move))
            return MSG[self.lang]["no_dest"]
        dest = find_dir(words[cut + 1:], self.roots)
        if not dest:
            raise Problem("no_dir", name=" ".join(_strip_lead(words[cut + 1:], FOLDER_WORDS)))
        what, source = _split_source(words[:cut], self.roots)

        def act(src: Path) -> str:
            if move and _protected(src):
                raise Problem("protected")
            if (dest / src.name).exists():
                memory.remember(dest / src.name)   # « ouvre-le » : celui qui y est déjà
            target = _free_target(dest, src.name)

            def run() -> str:
                _free_target(dest, src.name)   # a pu apparaître pendant la confirmation
                _run(["mv", "-n", "--", str(src), str(target)] if move
                     else ["cp", "-a", "-n", "--", str(src), str(target)], self.dry)
                if move:
                    memory.forget(src)
                memory.remember(target)
                return self.say("moved" if move else "copied", name=src.name, dir=dest.name)

            if not move:
                return run()
            print(f"  {_short(src)} -> {_short(target)}")
            return self.confirmed(self.say("ask_move", name=src.name, dir=dest.name), run)

        return self.pick(find_entries(what, source, self.roots, exclude=dest), act)

    def rename(self, words: list[str]) -> str:
        norm = _norm(words)
        cut = next((i for i in range(len(words) - 2, 0, -1) if norm[i] in ("en", "to", "as")), None)
        if cut is None:
            raise Problem("no_name")
        new = _new_name(words[cut + 1:])
        what, source = _split_source(words[:cut], self.roots)

        def act(src: Path) -> str:
            if _protected(src):
                raise Problem("protected")
            name = new if src.is_dir() or Path(new).suffix else new + src.suffix   # on garde l'extension
            target = _free_target(src.parent, name)

            def run() -> str:
                _free_target(src.parent, name)
                _run(["mv", "-n", "--", str(src), str(target)], self.dry)
                memory.forget(src)
                memory.remember(target)
                return self.say("renamed", old=src.name, name=name)

            print(f"  {_short(src)} -> {_short(target)}")
            return self.confirmed(self.say("ask_rename", old=src.name, name=name), run)

        return self.pick(find_entries(what, source, self.roots), act)

    def trash(self, words: list[str]) -> str:
        what, source = _split_source(words, self.roots)

        def act(src: Path) -> str:
            if _protected(src):
                raise Problem("protected")

            def run() -> str:
                _run(["gio", "trash", "--", str(src)], self.dry)
                memory.forget(src)
                return self.say("trashed", name=src.name)

            print(f"  {_short(src)}")
            return self.confirmed(self.say("ask_trash", name=src.name), run)

        return self.pick(find_entries(what, source, self.roots), act)

    def create(self, words: list[str], directory: bool) -> str:
        norm = _norm(words)
        folder = Path.home()
        for i in range(len(words) - 2, 0, -1):
            if norm[i] in ("dans", "in", "sur"):
                found = find_dir(words[i + 1:], self.roots)
                if not found:
                    raise Problem("no_dir", name=" ".join(_strip_lead(words[i + 1:], FOLDER_WORDS)))
                words, folder = words[:i], found
                break
        name = _new_name(words)
        _free_target(folder, name)
        _run(["mkdir" if directory else "touch", "--", str(folder / name)], self.dry)
        memory.remember(folder / name)
        return self.say("made_dir" if directory else "made_file", name=name, dir=folder.name)

    def folder(self, words: list[str]) -> Path:
        found = find_dir(words, self.roots)
        if not found:
            raise Problem("no_dir", name=" ".join(_strip_lead(words, FOLDER_WORDS)))
        return found

    def listing(self, words: list[str]) -> str:
        folder = self.folder(words)
        out = subprocess.run(["ls", "-1", "-t", "--zero", "--", str(folder)], capture_output=True, timeout=10)
        if out.returncode:
            raise Problem("failed")
        names = [n for n in out.stdout.decode(errors="replace").split("\0") if n]
        if not names:
            return self.say("empty", dir=folder.name)
        shown = [folder / n for n in names[:SHOWN]]
        files.remember(shown)
        self.show(shown)
        return self.say("listing", count=len(names), dir=folder.name, names=", ".join(names[:4]))

    def read(self, words: list[str]) -> str:
        what, source = _split_source(words, self.roots)

        def act(path: Path) -> str:
            files.remember([path])
            memory.remember(path)
            with open(path, "rb") as f:   # équivalent de `head`
                data = f.read(4000) if path.is_file() else b"\0"
            if b"\0" in data:
                raise Problem("binary", name=path.name)
            lines = data.decode(errors="replace").splitlines()[:20]
            self.notify(path.name, lines)
            return " ".join(" ".join(lines).split())[:300] or self.say("empty", dir=path.name)

        return self.pick(find_entries(what, source, self.roots), act)

    def du(self, words: list[str]) -> str:
        def act(path: Path) -> str:
            size = int(_output(["du", "-s", "-b", "--", str(path)], 120).split()[0])
            memory.remember(path)
            return self.say("size", name=path.name, size=_size(size, self.lang))

        folder = find_dir(words, self.roots)
        if folder:
            return act(folder)
        what, source = _split_source(words, self.roots)
        return self.pick(find_entries(what, source, self.roots), act)

    def open(self, path: Path) -> str:
        if path.is_dir():
            LAST_DIR[:] = [path]
        _run(["xdg-open", str(path)], self.dry)
        return ""

    def open_folder(self, words: list[str]) -> str:
        """Le dossier ; à défaut, le fichier de ce nom dans le dossier cité (« le dossier X dans Vidéos »)."""
        try:
            return self.open(self.folder(words))
        except Problem:
            what, source = _split_source(words, self.roots)
            if not source:
                raise
            found = find_entries(what, source, self.roots)
            videos = [p for p in found if p.suffix.lower() in _KINDS_OF_MEDIA[("video", "film")][1]]
            return self.pick(videos if len(videos) == 1 else found, self.open_file)

    def open_file(self, path: Path) -> str:
        memory.remember(path)
        self.open(path)
        return self.say("opening", name=path.name)

    def open_recalled(self, words: list[str]) -> str:
        """« ouvre-le » ; « ouvre le CV que tu as copié » : le plus récent en mémoire qui porte ces mots."""
        words = _strip_lead(words)
        if not words or memory.is_reference(words):
            return self.open(recalled())
        query = [w for w in _norm(words) if w not in STOP]
        path = next((p for p in memory.recent() if memory.exists(p) and files._match(query, files._name_tokens(p.name))), None)
        if not path:
            raise Problem("no_file", name=" ".join(words))
        memory.remember(path)
        return self.open(path)

    def media(self, spoken: str) -> str:
        """Ouvre la vidéo (photo, morceau) nommée : dans son dossier habituel, sinon partout."""
        key, extensions, name = media_request(spoken)
        for where in ([str(xdg_dirs()[key])], self.roots):
            found = [p for p in files.search(" ".join(name), where, limit=50) if p.suffix.lower() in extensions]
            if found:
                return self.pick(found, self.open_file)
        # nom écorché (entendu à peu près) : le plus ressemblant du dossier habituel
        said, folder = "".join(name), xdg_dirs()[key]
        close = [(SequenceMatcher(None, said, "".join(files._name_tokens(p.stem))).ratio(), p)
                 for p in (folder.rglob("*") if folder.is_dir() else []) if p.suffix.lower() in extensions]
        score, best = max(close, key=lambda c: c[0], default=(0, None))
        if best and len(said) >= 5 and score >= 0.7:
            return self.open_file(best)
        # un seul mot juste (« sébum realm ») : assez s'il ne désigne qu'un fichier
        only = [p for _, p in close if any(len(w) >= 5 and w in "".join(files._name_tokens(p.stem)) for w in name)]
        if len(only) == 1:
            return self.open_file(only[0])
        raise Problem("no_file", name=" ".join(name))

    def system(self, what: str) -> str:
        if what == "disk":
            total, free = _output(["df", "-B1", "--output=size,avail", "--", str(Path.home())]).split()[-2:]
            return self.say("disk", free=_size(int(free), self.lang), total=_size(int(total), self.lang))
        if what == "memory":
            f = _output(["free", "-b"]).splitlines()[1].split()
            total, available = int(f[1]), int(f[-1])
            return self.say("mem", used=_size(total - available, self.lang), total=_size(total, self.lang))
        if what == "uptime":
            value = _output(["uptime", "-p"]).removeprefix("up ")
            if self.lang == "fr":
                for en, fr in (("week", "semaine"), ("day", "jour"), ("hour", "heure"), ("minute", "minute")):
                    value = value.replace(en, fr)
            return self.say("uptime", value=value)
        if what == "ip":
            found = re.search(r"\bsrc (\S+)", _output(["ip", "route", "get", "1.1.1.1"]))  # aucun paquet envoyé
            if not found:
                raise Problem("offline")
            return self.say("ip", value=found[1])
        if what == "kernel":
            return self.say("kernel", value=_output(["uname", "-r"]))
        if not shutil.which("ping"):
            raise Problem("missing", prog="ping")
        r = subprocess.run(["ping", "-c", "1", "-W", "3", "1.1.1.1"], capture_output=True, timeout=10)
        return self.say("offline" if r.returncode else "online")


def with_file(spoken: str, cfg: dict, lang: str, dry: bool, show: Callable[[list[Path]], None],
              then: Callable[[Path], str]) -> str:
    """Trouve LE fichier désigné (« le rapport du dossier documents ») puis le passe à `then` ; demande s'il y en a
    plusieurs."""
    clear()
    op = _Op(cfg, lang, dry, show, lambda *_: None)

    def action() -> str:
        what, source = _split_source(_words(spoken), op.roots)

        def act(path: Path) -> str:
            if not path.is_file():
                raise Problem("no_file", name=path.name)
            memory.remember(path)
            return then(path)

        return op.pick(find_entries(what, source, op.roots), act)

    return _guard(lang, action)


def run(builtin: str, spoken: str, cfg: dict, lang: str, dry: bool, show: Callable[[list[Path]], None],
        notify: Callable[[str, list[str]], None]) -> str:
    """Exécute `fs_*` (fichiers) ou `sys_*` (état de la machine) et renvoie la phrase à prononcer."""
    clear()
    op = _Op(cfg, lang, dry, show, notify)
    words = _words(spoken)
    if builtin == "fs_media":
        return _guard(lang, lambda: op.media(spoken))
    kind, _, name = builtin.partition("_")

    def action() -> str:
        if kind == "sys":
            return op.system(name)
        if name in ("copy", "move"):
            return op.transfer(words, move=name == "move")
        if name in ("mkdir", "touch"):
            return op.create(words, directory=name == "mkdir")
        if name == "open":
            return op.open_folder(words)
        if name == "last":
            return op.open_recalled(words)
        if name == "lastdir":
            return op.open(recalled().parent)
        return {"rename": op.rename, "trash": op.trash, "list": op.listing, "read": op.read, "du": op.du}[name](words)

    return _guard(lang, action)
