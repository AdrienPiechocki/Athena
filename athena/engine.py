"""Cerveau d'Athena : wakeword -> récupération -> (confirmation) -> exécution."""
from __future__ import annotations

import re
import threading
import time
from dataclasses import replace
from difflib import SequenceMatcher
from typing import Callable

from . import appui, attach, bookmarks, browser, context, correction, delay, fileops, memory, rescue, situation, vocabulary, web, windows
from .commands import SLOT_RE, Command
from .config import BOOKS
from .executor import execute
from .retrieval import Match, Retriever
from .text import STOP, is_number_token, similar, strip_accents, tokenize

TXT = {
    "fr": {"listening": "Oui ?", "unknown": "Je n'ai pas compris", "sure": "Êtes-vous sûr ?", "cancel": "Annulé",
           "guess": "Tu voulais dire « {} » ?"},
    "en": {"listening": "Yes?", "unknown": "Sorry, I didn't understand", "sure": "Are you sure?", "cancel": "Cancelled",
           "guess": "Did you mean “{}”?"},
}
CONJ = {"et", "and", "puis", "ensuite", "then"}  # séparent deux commandes dans une même phrase
# « va sur proton ouvre le mail… » : le « et » est court, il se perd. Un verbe suivi d'un article ouvre une 2e demande.
HEADS = {"ouvre", "ferme", "clique", "va", "passe", "affiche", "lance", "open", "close", "click", "go", "show", "launch"}
STARTS = HEADS | {"mets", "coupe", "arrete", "monte", "baisse"}   # « METS en pause et ouvre le marque-page … »
SEARCH = {"cherche", "recherche", "search"}
GOING = {"va", "ouvre", "lance", "go", "open", "launch"}
SEQUENCE = re.compile(r"\b(?:puis|ensuite|then)\b", re.I)   # annonce une suite, contrairement à « et »
DICTATED = {"web_search", "site_search", "file_search", "content_search", "bookmark_search", "type_text", "page_type", "page_replace", "page_clear", "select_text"}
# « va dans le dossier musique ET playlists » : playlists est DANS musique, pas une seconde demande.
# Un verbe ou un article après le « et » annonce autre chose (« … et ferme firefox », « … et le dossier images »).
_NEW_DEMAND = (r"(?:va|ouvre|ferme|lance|affiche|montre|copie|colle|cree|crée|supprime|renomme|deplace|déplace|mets|met|passe"
               r"|clique|cherche|liste|joue|lis|joins|envoie|le|la|les|l|un|une|mon|ma|mes)\b")
_INTO = re.compile(r" (?:et|puis|ensuite) (?:(?:va |ouvre )?dans (?=le (?:sous[- ])?dossier ))?(?!" + _NEW_DEMAND + ")")
_SUBFOLDER = re.compile(r"((?:va dans|ouvre) le dossier )(.+)$")
# « … de l'explorateur de fichiers » dit où regarder, pas comment s'appelle le dossier
_IN_EXPLORER = re.compile(r" (?:de|dans|sur) (?:l ?['’]? ?explorateur(?: de fichiers)?|le gestionnaire de fichiers)$")
REFINE: list = []     # f(moteur, commande comprise, texte) -> commande
ACCEPT: list = []     # accroches des extensions : f(id de commande, texte) -> False pour écarter
REWRITES: list = []   # f(texte, cfg) -> demande reformulée
SELECTION_BOOKS: list = []   # (table de contacts, phrase) : à qui « envoie la sélection à X »
# noms de boutons courants : entendus tels quels, on ne les échange pas contre un nom de la page
UI_WORDS = {"repondre", "envoyer", "suivant", "suivante", "precedent", "precedente", "fermer", "retour", "valider",
            "annuler", "supprimer", "enregistrer", "telecharger", "partager", "accueil", "menu", "parametres", "connexion",
            "reply", "send", "next", "previous", "close", "back", "save", "download", "share", "home", "settings"}
WRITE = re.compile(r"^(?:écri[stv]\w*|write)\b", re.I)
COPIED = re.compile(r"\bcopie\b", re.I)
FORWARD = re.compile(r"(?P<send>)\benvoie(?:-| )?(?P<what>le message|un message|la s[ée]lection|le texte|ça|cela|le|la)? (?:à|a) "
                     r"(?P<name>[\w' -]+?)$", re.I)
_FILE = r"(?:fichier|document|photo|image|vid[ée]o|pdf)\b.*?"
SEND_FILE = re.compile(r"^envoie (?:le |la |l['’ ] ?|mon |ma )(?P<thing>" + _FILE + r")(?P<by_mail> par (?:mail|courriel))? "
                       r"(?:à|a) (?P<name>[\w' -]+?)(?P<by_mail2> par (?:mail|courriel))?$", re.I)
# « envoie-la à » entendu « envolée », « en voilà à » : après une copie de la sélection, ce ne peut être qu'un envoi
GARBLED_SEND = re.compile(r"^copie (?:la s[ée]lection|ça|cela|le texte) (?:et|puis) "
                          r"(?P<send>en\w*(?: voil[àa])?(?: (?:à|a))? )(?P<name>[\w' -]+?)$", re.I)
SEARCHES = ("files.search", "files.content", "bookmarks.search", "bookmarks.list")
ADDRESSED = re.compile(r"\b(?:écri[st]|write)\s+(?:à|a|to|un message|un test|a message|a test)\b", re.I)   # à un contact
AFTER_HEAD = {"le", "la", "les", "l", "un", "une", "sur", "mon", "ma", "mes", "the", "on", "my", "to"}
MAIL_WORDS = {"mail", "message", "courriel", "email"}
CLOSE_IT = (["ferme"], ["ferme", "la"], ["ferme", "le"], ["ferme", "les"], ["ferme", "ca"], ["close", "it"])
CANCEL = {"annule", "cancel"}
NO_DELAY = {"fr": "Je ne sais pas différer cette commande", "en": "I can't delay that command"}
NOT_BEFORE = CONJ | {"tu", "te", "je", "j", "me", "on", "que", "qu", "l", "peux", "pouvez", "veux", "you", "to", "can"}
HEARD = [(re.compile(r"\bavis sur (?=le |la )", re.I), "appuie sur "),   # « appuie sur le bouton »
         (re.compile(r"\bmais (?=(?:l['’] ?audio|la vid[ée]o) à )", re.I), "mets "),
         (re.compile(r"\bmais (?=.*\bplein [ée]cran\b)", re.I), "mets "),
         (re.compile(r"\bun nul\b", re.I), "annule"),
         # « mute le stream » : le mot anglais est entendu « mieux que », « mi-août » (en tête de demande seulement)
         (re.compile(r"(^(?:ath\w+ )?|\b(?:puis|et) )(?:mute[rsz]?|mieux que|mi[- ]ao[uû]t) (?:le |la )?(?=(?:stream|live|twitch|youtube|discord)\b)", re.I),
          r"\1coupe le son du "),
         (re.compile(r"\b(?:aimer|aimait|émet) (?=(?:la |le |l['’] ?)?\w+.*\ben (?:pause|son)\b)", re.I), "et mets "),
         (re.compile(r"\bplus (?=(?:ouvre|ferme|clique|va|mets|lance)\b)", re.I), "puis ")]   # « puis » mal entendu


def normalize(text: str) -> str:
    for pattern, name in HEARD:
        text = pattern.sub(name, text)
    return text


COMPLETELY = re.compile(r"\b(?:compl[eè]tement|enti[eè]rement|completely|entirely)\b", re.I)
YES = {"oui", "ouais", "confirme", "yes", "yeah", "confirm", "sure"}
NO = {"non", "annule", "no", "cancel", "stop"}
PLAY_VERBS = {"joue", "jouer", "ecoute", "ecouter", "lance", "lancer", "lis", "lire", "play", "listen"}

NAMES: list = []   # accroches des extensions : f() -> noms à reconnaître à la réécoute (titres de jeux…)


def extension_names() -> list[str]:
    return [name for names in NAMES for name in names()]


class Engine:
    def __init__(self, cfg: dict, commands: list[Command], dry_run: bool = False,
                 speaker: Callable[[str, str], None] | None = None):
        self.cfg, self.dry_run, self.speaker = cfg, dry_run, speaker
        memory.simulate(dry_run)
        self.load(commands)
        self.wakes = [strip_accents(w.lower()) for w in cfg["wakewords"]]
        self.armed_until = 0.0
        self.followup_until = 0.0              # « maintenant, ouvre-le » sans redire « Athena »
        self.previous: correction.Request | None = None   # la dernière demande, pour « je voulais dire … »
        self.previous_at = 0.0
        self.queued: list[Match] = []          # suite d'une phrase composée, en attente d'une réponse
        self.pending: tuple[Match, float, context.Context] | None = None
        self.heard_again: tuple[str, str] | None = None   # (langue, phrase) réentendue pour ce qui n'est pas compris
        self.guess: tuple[str, str, float] | None = None  # « Tu voulais dire … ? » : (langue, phrase, échéance)
        self.lock = threading.RLock()          # une action différée ne doit pas en croiser une autre
        self.timers: list[threading.Timer] = []
        self.searched_at = float("-inf")       # « ouvre le premier » après une recherche : ses résultats
        self.looked: tuple[float, context.Context] | None = None   # contexte relevé pour la phrase en cours

    def load(self, commands: list[Command]) -> None:
        """(Re)charge le catalogue sans perdre l'état de la conversation."""
        cfg = self.cfg
        self.registry = {c.id: c for c in commands}
        self.retrievers = {l: r for l in cfg["languages"] if (r := Retriever(commands, l))}
        self.situated: dict[tuple[str, str], Retriever] = {}   # (langue, nature de fenêtre) -> phrases propres
        for lang in cfg["languages"]:
            for kind in dict.fromkeys(k for c in commands for k in c.when):
                own = [replace(c, phrases=c.when[kind]) for c in commands if kind in c.when]
                if r := Retriever(own, lang):
                    self.situated[lang, kind] = r

    # -- sortie ---------------------------------------------------------
    def say(self, text: str, lang: str) -> None:
        if text:
            print(f"  Athena : {text}")
            if self.speaker and self.cfg["feedback"] == "speak":
                self.speaker(text, lang)

    # -- wakeword -------------------------------------------------------
    def _is_wake(self, token: str) -> bool:
        sim = self.cfg["wake_similarity"]
        return len(token) >= 4 and any(token == w or SequenceMatcher(None, token, w).ratio() >= sim for w in self.wakes)

    def split_wake(self, text: str) -> tuple[bool, str]:
        """(wakeword trouvé ?, texte restant sans le wakeword)."""
        raw, norm = tokenize(text)
        for i, t in enumerate(norm):
            if self._is_wake(t):
                return True, " ".join(raw[:i] + raw[i + 1:])
            # « a tena » -> « atena » ; mais pas « nul athena », qui avalerait le « nul » de « un nul »
            if i + 1 < len(norm) and norm[i + 1] not in self.wakes and self._is_wake(t + norm[i + 1]):
                return True, " ".join(raw[:i] + raw[i + 2:])
        return False, text

    # -- recherche ------------------------------------------------------
    def interpret(self, lang: str, text: str, kinds: tuple[str, ...] = ()) -> Match | None:
        """La fenêtre devant vous d'abord, le catalogue général ensuite.

        Une phrase propre à la situation l'emporte à égalité ; une demande générale qui explique PLUS de mots
        (« cherche … sur wikipédia » devant YouTube) reste prioritaire.
        """
        r = self.retrievers.get(lang)
        if not r or not text:
            return None
        ok = self.cfg["threshold"]
        found = [m for m in r.search(text) if all(ok_for(m.command.id, text) for ok_for in ACCEPT)]
        general = replace(found[0], kinds=kinds) if found and found[0].score >= ok else None
        for kind in kinds:
            if kind == "mail" and time.monotonic() - self.searched_at < self.cfg["followup_seconds"]:
                continue
            own = self.situated.get((lang, kind))
            found = [m for m in own.search(text) if all(ok_for(m.command.id, text) for ok_for in ACCEPT)] if own else []
            if not found or found[0].score < ok:
                continue
            m = found[0]
            if m.command.id == "window.type" and ADDRESSED.search(text):
                continue
            if not general or (m.score, m.matched) >= (general.score, general.matched):
                return replace(m, kinds=kinds)
        for refine in REFINE:
            general = refine(self, general, text)
        return general

    def best_match(self, texts: dict[str, str], kinds: tuple[str, ...] = ()) -> Match | None:
        found = [m for lang, text in texts.items() if (m := self.interpret(lang, text, kinds))]
        return max(found, key=lambda m: (m.score, m.matched, m.typed), default=None)

    # -- phrases composées : « ferme l'onglet actif et l'explorateur de fichiers » --
    @staticmethod
    def split_clauses(text: str) -> list[str]:
        raw, norm = tokenize(text)
        clauses: list[list[str]] = [[]]
        for i, (r, n) in enumerate(zip(raw, norm)):
            inside_number = 0 < i < len(norm) - 1 and is_number_token(norm[i - 1]) and is_number_token(norm[i + 1])
            if n in CONJ and not inside_number:  # « vingt et un » reste un seul nombre
                clauses.append([])
            else:
                clauses[-1].append(r)
        return [" ".join(c) for c in clauses if c]

    @staticmethod
    def _opens_two_things(whole: Match, clauses: list[str]) -> bool:
        """« ouvre le dossier vidéo ET LA VIDÉO x » : un article et une nature de chose, pas la suite d'un nom."""
        if any(sp.get("joined") and sp.get("type") == "text" for sp in whole.command.slots.values()):
            return False   # recherche, message dicté : tout est du texte
        later = [tokenize(c)[1] for c in clauses[1:]]
        if any(len(w) > 1 and w[0] in HEADS and w[1] in AFTER_HEAD for w in later):   # « et OUVRE LA vidéo »
            return True
        return whole.command.builtin in ("fs_open", "app_open") and any(
            len(w) > 1 and w[0] in ("le", "la", "l", "the") and w[1] in correction.SORTS for w in later)

    @staticmethod
    def split_verbs(clause: str) -> list[str]:
        """Coupe là où un nouvel ordre commence sans « et »."""
        raw, norm = tokenize(clause)
        cuts = [0] + [i for i in range(2, len(norm) - 1)
                      if norm[i - 1] not in NOT_BEFORE
                      and (norm[i] in HEADS and norm[i + 1] in AFTER_HEAD
                           or norm[i] in SEARCH and norm[0] in GOING)]   # « va sur youtube cherche … »
        parts = [" ".join(raw[a:b]) for a, b in zip(cuts, cuts[1:] + [len(raw)])]
        # « ouvre proton le mail de x » : le verbe du mail a été sous-entendu ou avalé
        for i in range(2, len(norm) - 1):
            if len(cuts) == 1 and norm[i] in ("le", "the") and norm[i + 1] in MAIL_WORDS \
                    and norm[i - 1] not in HEADS | NOT_BEFORE | {"sur", "dans", "de", "a", "moi", "on", "in"}:
                verb = "open" if norm[i] == "the" else "ouvre"
                return [" ".join(raw[:i]), f"{verb} " + " ".join(raw[i:])]
        return parts

    @staticmethod
    def head_verb(phrase: str) -> str:
        """Premier mot de la phrase d'exemple (« ferme l'onglet {tab} » -> « ferme »), hérité par « … et l'explorateur »."""
        raw = tokenize(SLOT_RE.sub(" ", phrase))[0]
        return raw[0] if raw else ""

    def _announced(self, lang: str, text: str, kinds: tuple[str, ...]) -> bool:
        """« … PUIS descends » : ce qui suit est à lui seul une demande, pas la fin d'une recherche."""
        later = [p.strip() for p in SEQUENCE.split(text)[1:]]
        return bool(later) and all(
            (m := self.interpret(lang, self.split_clauses(p)[0] if self.split_clauses(p) else "", kinds))
            and m.score >= 0.9 for p in later)

    def _clause_match(self, retriever: Retriever, clause: str, head: str,
                      kinds: tuple[str, ...] = ()) -> Match | None:
        """Meilleure lecture d'une partie de phrase, seule ou avec le verbe de la partie précédente."""
        cands = []
        first = tokenize(clause)[1][:1]
        verbs = {w for p in retriever.phrases for w in tokenize(p.template)[1][:1]}
        if first and first[0] in verbs:   # « et allume la musique » a son verbe : « va allume… » n'a aucun sens
            head = ""
        for text in ([clause, f"{head} {clause}"] if head else [clause]):
            if found := self.interpret(retriever.lang, text, kinds):
                cands.append(found)
        return max(cands, key=lambda m: (m.score, m.matched)) if cands else None

    def plan_compound(self, texts: dict[str, str], kinds: tuple[str, ...] = ()) -> list[Match] | None:
        """Liste de commandes si la phrase en contient plusieurs, sinon None (comportement habituel).

        On ne découpe pas quand « et » peut faire partie d'une valeur (recherche, pseudo : `joined`),
        ni quand une commande demande confirmation.
        """
        best: tuple[float, list[Match]] | None = None
        for lang, text in texts.items():
            r = self.retrievers.get(lang)
            clauses = self.split_clauses(text) if r and text else []
            if not clauses:
                continue
            whole = r.search(text)
            announced, opening = self._announced(lang, text, kinds), tokenize(text)[1][:1]
            announced = announced or any(tokenize(c)[1][:1] in (["tape"], ["saisis"]) for c in clauses[1:])
            # « OUVRE youtube puis cherche … » : la recherche n'est qu'une partie de la phrase
            other_start = bool(whole and opening) and opening[0] in STARTS \
                and similar(opening[0], self.head_verb(whole[0].phrase)) < 0.9
            # dans une recherche ou un message dicté, un verbe fait partie du texte
            free_text = bool(whole) and whole[0].score >= self.cfg["threshold"] and any(
                sp.get("joined") and sp.get("type") == "text" for sp in whole[0].command.slots.values()) \
                and not announced and not other_start
            if not free_text:
                clauses = [part for c in clauses for part in self.split_verbs(c)]
            if len(clauses) < 2 and (free_text or not delay.take(text)[1]):
                continue
            if not announced and not other_start and whole and whole[0].score >= self.cfg["threshold"] and any(
                    sp.get("joined") and CONJ & set(tokenize(str(whole[0].slots.get(name, "")))[1])
                    for name, sp in whole[0].command.slots.items()) \
                    and memory.REF not in tokenize(clauses[-1])[1] \
                    and not self._opens_two_things(whole[0], clauses):
                continue   # le « et » est DANS la valeur (« Tom et Jerry »)
            plan, head, seen, wait, thing = [], "", kinds, 0, ""
            for c in clauses:
                c, seconds = delay.take(c)
                wait += seconds
                words = tokenize(c)[1]
                if seconds and (not words or set(words) <= delay.WAIT):   # « attends cinq secondes »
                    continue
                if thing and words in CLOSE_IT:   # « ouvre la vidéo X puis FERME-LA » : la vidéo X
                    c = f"{'close' if lang == 'en' else 'ferme'} {thing}"
                m = self._clause_match(r, c, head, seen)
                if not m:
                    plan = []
                    break
                plan.append(replace(m, delay=wait))
                wait = 0
                if m.command.id in ("app.open", "fs.open"):
                    thing = next((v for v in m.slots.values() if isinstance(v, str)), "")
                seen = situation.after(m) or seen   # la suite se comprend là où celle-ci nous mène
                head = self.head_verb(m.phrase) or head
            if (len(plan) >= 2 or (plan and plan[0].delay)) and not any(m.command.confirm for m in plan):
                score = min(m.score for m in plan)
                if best is None or score > best[0]:
                    best = (score, plan)
        return best[1] if best else None

    # -- noms propres : seconde écoute --------------------------------------
    def _look(self) -> context.Context:
        """Le contexte, relevé une seule fois pour la réécoute puis l'exécution d'une même phrase (~0,3 s)."""
        if not self.looked or time.monotonic() - self.looked[0] > 2.0:
            env = context.gather(self.cfg, self.registry)
            self.looked = (time.monotonic(), env)
        return self.looked[1]

    def known_names(self, page: bool = True) -> dict[str, str]:
        env = self._look()
        if env.active and browser.named(env.active_app) is None:   # devant une application : ses boutons, pas la page derrière
            buttons = [b["label"] for b in appui.items(env.active, env.active_app)]
            if buttons:
                running = [context.pretty(w) for w in env.windows] + [i["name"] for i in env.background]
                return vocabulary.collect(vocabulary.read(), [], [], buttons + running + extension_names())
        seen = web.labels() + [t["title"] for t in env.tabs] + [x["label"] for x in env.page if page]
        running = [context.pretty(w) for w in env.windows] + [i["name"] for i in env.background]
        marks = [n for m in bookmarks.load()[-20:] for n in vocabulary.names_in(m["title"])]
        folder = fileops.xdg_dirs()["VIDEOS"]
        videos = sorted((p for p in folder.glob("*") if p.suffix.lower() in (".mp4", ".mkv", ".webm", ".avi", ".mov")),
                        key=lambda p: p.stat().st_mtime, reverse=True)[:15] if folder.is_dir() else []
        marks += [p.stem for p in videos]
        contacts = [name for book, spec in BOOKS.items() if not spec.get("tab") for name in self.cfg.get(book) or {}]
        return vocabulary.collect(vocabulary.read(), contacts + extension_names(), seen, running + marks)

    @staticmethod
    def _on_screen(match: Match, env: context.Context) -> bool:
        """Les mots de la demande sont tous dans un élément de la page : rien à deviner."""
        value = next((v for v in match.slots.values() if isinstance(v, str)), "")
        words = [w for w in tokenize(value)[1] if w not in STOP and w not in ("bouton", "button", "lien", "link", "vers")]
        return bool(words) and (bool(UI_WORDS & set(words)) or any(web.likeness(words, x["label"]) == 3 for x in env.page))

    def _plausible(self, free: str, heard: str, said: dict[str, str]) -> bool:
        """Une bonne réécoute remplace des mots incompris par UN nom ; elle n'en sème pas et n'allonge pas la phrase."""
        before = set(tokenize(free)[1])
        new, rest = set(), heard
        for p in sorted(said, key=len, reverse=True):
            rest, n = re.subn(rf"(?<!\w){re.escape(p)}(?!\w)", " ", rest)
            if n and not set(tokenize(p)[1]) <= before:
                new.add(said[p])
        content = lambda t: len([w for w in tokenize(t)[1] if w not in STOP and not self._is_wake(w)])
        shorter_names = content(rest) + len(new)          # un sigle épelé compte pour un seul mot
        return len(new) <= 1 and shorter_names <= content(free) and sum(map(self._is_wake, tokenize(heard)[1])) <= 1

    def _lost_words(self, lang: str, free: str, fixed: str) -> set[str]:
        """Mots de commande entendus la première fois et disparus : la seconde écoute a forcé autre chose."""
        r = self.retrievers.get(lang)
        known = {w for w in r.vocab if len(w) >= 3} if r else set()
        return (set(tokenize(free)[1]) & known) - set(tokenize(fixed)[1])

    def _lost_on_screen(self, free: str, fixed: str, env: context.Context) -> bool:
        """Deux mots de suite entendus la première fois, écrits tels quels à l'écran, et que la réécoute casse :
        elle s'est trompée (« flash info » devenu « flash af cho »)."""
        def pairs(text: str) -> set[tuple[str, str]]:
            words = tokenize(text)[1]
            return {(a, b) for a, b in zip(words, words[1:])
                    if all(len(w) >= 3 and w not in STOP and not self._is_wake(w) for w in (a, b))}

        lost = pairs(free) - pairs(fixed)
        return bool(lost) and any(lost & pairs(x.get("label") or x.get("title") or "") for x in [*env.page, *env.tabs])

    def refine(self, texts: dict[str, str], ear) -> dict[str, str]:
        """Si la commande porte sur un nom (ou n'est pas comprise), réécoute en cherchant les noms connus ; sinon,
        ce qui reste incompris est réécouté parmi les phrases du catalogue (voir rescue.py)."""
        self.heard_again = self.looked = None
        if self.pending or self.guess or fileops.pending():
            return texts
        armed = time.monotonic() < self.armed_until
        texts = {l: normalize(t) for l, t in texts.items()}
        rest = {l: (r if woke else t) for l, t in texts.items() for woke, r in [self.split_wake(t)] if woke or armed}
        if not any(rest.values()):   # pas pour Athena
            return texts
        env = self._look()
        kinds = situation.kinds(env)
        if split := self._hear_head(texts, rest, ear, kinds, armed):
            return split
        free = self.best_match(rest, kinds)
        if free and not free.slots:  # commande sans valeur (« monte le volume ») : déjà comprise
            return texts
        if free and self._on_screen(free, env):   # « clique sur le bouton répondre » : déjà écrit devant vous
            return texts
        # ce que l'on dicte (recherche, saisie, message) n'est pas un élément de la page : ne pas l'y ramener
        names = self.known_names(not (free and str(free.command.builtin or free.command.id) in DICTATED))
        squeeze = lambda t: "".join(w for w in tokenize(t)[1] if w not in STOP)
        value = next((v for v in free.slots.values() if isinstance(v, str)), "") if free else ""
        if value and squeeze(value) in {squeeze(n) for n in names}:   # « steam complètement » : le nom est déjà là
            return texts
        for lang in self._reheard(texts):
            phrases, said = vocabulary.grammar(names, lang, self.wakes[0], lambda w: ear.known(lang, w))
            if not phrases:
                continue
            heard, confidence = ear.decode(lang, phrases)
            fixed = vocabulary.restore(heard, said)
            if fixed and "[unk]" not in heard and confidence >= vocabulary.MIN_CONFIDENCE \
                    and (armed or self.split_wake(fixed)[0]) and self.best_match({lang: self.split_wake(fixed)[1]}, kinds) \
                    and not self._lost_words(lang, texts[lang], fixed) and self._plausible(texts[lang], heard, said) \
                    and not self._lost_on_screen(texts[lang], fixed, env):
                print(f"  nom reconnu : « {fixed} » (confiance {confidence:.2f}, première écoute : « {texts[lang]} »)")
                return {lang: fixed}
        if not free and not self.plan_compound(rest, kinds):
            self.heard_again = self._hear_again(texts, ear, kinds, armed)
        return texts

    def _hear_head(self, texts: dict[str, str], rest: dict[str, str], ear, kinds: tuple[str, ...],
                   armed: bool) -> dict[str, str] | None:
        """« mélodieux on pose eva sur github » : une commande de son mal entendue, puis une autre.

        La réécoute parmi les phrases du catalogue ET les noms connus donne les deux. La seconde n'est crue que si
        elle ressemble à la fin de l'écoute libre ; sinon on garde ce que celle-ci a entendu après « et ».
        Sans question : seulement si la première touche au son ou à la lecture, qui se rattrapent d'un mot.
        """
        lang = self.cfg["languages"][0]
        said = self.split_wake(texts.get(lang, ""))[1]
        if not said or self.plan_compound(rest, kinds):
            return None
        retrievers = [self.retrievers.get(lang), *(self.situated.get((lang, k)) for k in kinds)]
        known = [p for r in retrievers if r for p in r.phrases]
        sounds = [p for p in known if not p.slots and not p.command.confirm
                  and p.command.id.startswith(("media.", "audio."))]
        squeeze = lambda t: "".join(tokenize(t)[1])
        looks = lambda a, b: SequenceMatcher(None, a, b, autojunk=False).ratio()
        # rien qui commence comme une commande de son : inutile de réécouter deux fois
        if not any(looks(squeeze(said)[:len(squeeze(p.template))], squeeze(p.template)) >= 0.5 for p in sounds) \
                or len(tokenize(said)[1]) < 4:
            return None
        names, spoken = vocabulary.grammar(self.known_names(), lang, self.wakes[0], lambda w: ear.known(lang, w))
        phrases = list(dict.fromkeys([*rescue.grammar(known, lang, self.wakes[0]), *names]))
        if not phrases:
            return None
        heard, confidence = ear.decode(lang, phrases)
        woke = armed or self.split_wake(heard)[0] or any(self.split_wake(t)[0] for t in texts.values())
        text = heard.removeprefix(f"{self.wakes[0]} ")
        first = max((p.template for p in sounds if text.startswith(f"{p.template} ")), key=len, default="")
        if not (woke and first and confidence >= vocabulary.MIN_CONFIDENCE):
            return None
        then = re.sub(r"^(?:(?:et|puis|athena) )+", "", text[len(first):].strip())
        then = vocabulary.restore(then, spoken) or then
        end = squeeze(said)[-len(squeeze(then)):]
        if "[unk]" in then or not then or looks(end, squeeze(then)) < 0.8:
            *before, tail = re.split(r"\b(?:et|puis)\b", said)
            then = tail.strip() if before else ""
        if not then or not set(tokenize(then)[1][:1]) & STARTS:
            return None
        head = squeeze(said)[:-len(squeeze(then))]
        fixed = f"{first} et {then}"
        if looks(head, squeeze(first)) < 0.5 or not self.plan_compound({lang: fixed}, kinds):   # ça doit y ressembler
            return None
        print(f"  début réécouté : « {fixed} » (confiance {confidence:.2f}, première écoute : « {said} »)")
        return {lang: f"{self.wakes[0]} {fixed}"}

    def _reheard(self, texts: dict[str, str]):
        """Les langues à réécouter, la principale d'abord : écoutée en anglais, du français donne du charabia sûr de lui.

        Une langue secondaire n'est réécoutée que si sa 1re écoute avait déjà un verbe de commande :
        sinon une phrase française, « reconnue » en anglais, devient un ordre imaginaire.
        """
        for lang in texts:
            r = self.retrievers.get(lang)
            verbs = {w for p in (r.phrases if r else []) for w in tokenize(p.template)[1][:1]}
            if lang == self.cfg["languages"][0] or verbs & set(tokenize(texts[lang])[1]):
                yield lang

    def _hear_again(self, texts: dict[str, str], ear, kinds: tuple[str, ...], armed: bool) -> tuple[str, str] | None:
        """La phrase du catalogue qui ressemble à ce qui a été dit, ou None."""
        for lang in self._reheard(texts):
            retrievers = [self.retrievers.get(lang), *(self.situated.get((lang, k)) for k in kinds)]
            known = [p for r in retrievers if r for p in r.phrases]
            phrases = rescue.grammar(known, lang, self.wakes[0])
            if not phrases:
                continue
            heard, confidence = ear.decode(lang, phrases)
            woke = self.split_wake(heard)[0]
            # tel quel (split_wake perdrait les apostrophes) ; « Athena » se dit aussi à la fin
            text = heard.removeprefix(f"{self.wakes[0]} ").removesuffix(f" {self.wakes[0]}")
            ok = "[unk]" not in heard and confidence >= rescue.MIN_CONFIDENCE and (armed or woke) \
                and rescue.is_sentence(text, known, lang) \
                and bool(self.best_match({lang: text}, kinds))
            print(f"  réécoute ({lang}) : « {heard} » (confiance {confidence:.2f}{'' if ok else ', écartée'})")
            if ok:
                return lang, text
        return None

    # -- flux principal -------------------------------------------------
    def _later(self, plan: list[Match], seconds: int) -> None:
        def resume() -> None:
            with self.lock:
                if timer not in self.timers:   # annulée entre-temps
                    return
                self.timers.remove(timer)
                fileops.STATUS["failed"] = False
                self._run_plan(plan, waited=True)

        timer = threading.Timer(seconds, resume)
        timer.daemon = True
        self.timers.append(timer)
        timer.start()

    def on_utterance(self, texts: dict[str, str]) -> str:
        """texts : {langue: transcription}. Renvoie un statut (utile pour les tests)."""
        with self.lock:
            return self._on_utterance(texts)

    def _on_utterance(self, texts: dict[str, str]) -> str:
        now = time.monotonic()
        print("  entendu :", {l: t for l, t in texts.items() if t})

        again, self.heard_again = self.heard_again, None
        if self.guess:   # ni oui ni non : la question tombe, et la phrase est une nouvelle demande
            (lang, text, expires), self.guess = self.guess, None
            words = {w for t in texts.values() for w in tokenize(self.split_wake(t)[1])[1]}
            if now < expires and words & YES:
                return self.run_command({lang: text})
            if now < expires and words & NO:
                self.say(TXT[lang]["cancel"], lang)
                return "cancelled"

        if self.pending:
            match, expires, env = self.pending
            self.pending = None
            if now < expires:
                words = {strip_accents(w) for t in texts.values() for w in t.lower().split()}
                if words & YES:
                    self.say(execute(match, self.cfg, self.dry_run, env), match.lang)
                    return "executed"
                self.say(TXT[match.lang]["cancel"], match.lang)
                return "cancelled"

        if fileops.pending():
            status = self._answer(texts)
            if status:
                return status

        # « non » après une réponse : rien à refaire, même si l'écoute de l'autre langue a cru entendre « again »
        first = self.split_wake(texts.get(self.cfg["languages"][0], ""))[1]
        if tokenize(first)[1] and set(tokenize(first)[1]) <= NO and not self.timers:
            return "ignored"

        armed = now < self.armed_until
        rest: dict[str, str] = {}
        woke_lang = None
        for lang, text in texts.items():
            found, remainder = self.split_wake(text)
            if found:
                woke_lang = woke_lang or lang
                rest[lang] = remainder
            elif armed or (now < self.followup_until and self._is_followup(text)) \
                    or (now < self.previous_at + self.cfg["followup_seconds"] and correction.is_correction(text)):
                rest[lang] = text
        if not rest:
            return "ignored"
        if not any(t.strip() for t in rest.values()):  # "Athena" tout seul
            self.armed_until = now + self.cfg["armed_seconds"]
            self.say(TXT[woke_lang or "fr"]["listening"], woke_lang or "fr")
            return "armed"
        self.armed_until = 0.0
        return self.run_command(rest, again)

    @staticmethod
    def _is_followup(text: str) -> bool:
        """Sans « Athena », seulement « maintenant … » suivi d'un pronom : le reste est de la conversation."""
        norm = tokenize(text)[1]
        return bool(norm) and norm[0] in ("maintenant", "now") and memory.refer(text) != text

    def _resume(self) -> None:
        """Après la réponse : lance la suite de la phrase composée, sauf si l'action a échoué."""
        if fileops.pending():
            return
        plan, self.queued = self.queued, []
        self.followup_until = time.monotonic() + self.cfg["followup_seconds"]
        if plan and not fileops.STATUS["failed"]:
            self._run_plan(plan)

    def _answer(self, texts: dict[str, str]) -> str | None:
        """Réponse à « Déplacer … ? » ou « Lequel ? » ; None si la phrase n'en est pas une."""
        question = fileops.pending()
        lang = question["lang"]
        replies = [self.split_wake(normalize(t)) for t in texts.values() if t]
        words = {w for _, t in replies for w in tokenize(t)[1]}
        if question["kind"] == "dictate":   # tout ce qui est dit est le message, « non » compris
            said = texts.get(self.cfg["languages"][0], "").strip()
            woke, rest = self.split_wake(normalize(said))
            if woke:                        # « Athena … » : une autre demande
                fileops.clear()
                return None
            heard = set(tokenize(rest)[1])
            if not heard:
                return "ignored"
            write = question["run"]
            fileops.clear()                 # vide aussi `question`, qui est l'attente elle-même
            if heard <= {"annule", "annuler", "non", "rien", "laisse", "tomber", "cancel"}:
                self.say(TXT[lang]["cancel"], lang)
                return "cancelled"
            self.say(write(said), lang)
            self._resume()
            return "executed"
        if words & NO:
            fileops.clear()
            self.say(TXT[lang]["cancel"], lang)
            return "cancelled"
        if question["kind"] == "dest":
            for _, t in replies:
                if (said := fileops.destination(tokenize(t)[0])) is not None:
                    self.say(said, lang)
                    self._resume()
                    return "executed"
            if any(woke for woke, _ in replies):
                fileops.clear()
            return None
        if question["kind"] == "confirm":
            if words & YES:
                self.say(fileops.confirm(), lang)
                self._resume()
                return "executed"
            fileops.clear()
            self.say(TXT[lang]["cancel"], lang)
            return "cancelled"
        n = next((n for _, t in replies if (n := fileops.spoken_number(t)) is not None), None)
        if n is not None:
            self.say(fileops.choose(n), lang)
            self._resume()
            return "executed"
        if any(woke for woke, _ in replies):   # une autre demande : la question tombe
            fileops.clear()
        return None

    def run_command(self, texts: dict[str, str], again: tuple[str, str] | None = None) -> str:
        env = self._look()   # relevé AVANT de choisir : il départage
        self.looked = None   # ce qui suit peut le changer
        texts = {l: memory.refer(self._forward(self._attachments(attach.pointed(normalize(t), env))))
                 for l, t in texts.items()}
        for lang, text in texts.items():   # « je voulais dire X » : la demande précédente, corrigée
            fixed = correction.correct(text, self.previous)
            if fixed:
                print(f"  reprise de « {self.previous.text} » : « {fixed} »")
                texts = {lang: fixed}
                break
        self.queued = []
        if self.timers and any(CANCEL & set(tokenize(t)[1]) for t in texts.values()):
            for t in self.timers:
                t.cancel()
            self.timers = []
            lang = next(iter(texts), "fr")
            self.say(TXT.get(lang, TXT["fr"])["cancel"], lang)
            return "cancelled"
        fileops.STATUS["failed"] = False
        kinds = situation.kinds(env)
        plan = self.plan_compound(texts, kinds)
        if plan:
            return self._run_plan(plan, env)
        match = self.best_match(texts, kinds) or self._button_said(texts, env)
        if not match and again:
            lang, text = again
            self.say(TXT[lang]["guess"].format(text), lang)
            self.guess = (lang, text, time.monotonic() + self.cfg["confirm_seconds"])   # après la question, dite
            return "confirm"
        if not match:
            lang = next(iter(texts), "fr")
            self.say(TXT.get(lang, TXT["fr"])["unknown"], lang)
            return "unknown"
        match = self._complete(texts.get(match.lang, ""), match)
        if delay.take(texts.get(match.lang, ""))[1] and match.command.confirm:   # surtout pas tout de suite
            self.say(NO_DELAY[match.lang], match.lang)
            return "unknown"
        env.kinds = match.kinds
        print(f"  {env.summary()}")
        print(f"  -> {match.command.id} {match.slots} (score {match.score}, « {match.phrase} »)")
        self._note(texts.get(match.lang, ""), match)
        if match.command.confirm and not self.dry_run:
            self.pending = (match, time.monotonic() + self.cfg["confirm_seconds"], env)
            self.say(TXT[match.lang]["sure"], match.lang)
            return "confirm"
        said = execute(match, self.cfg, self.dry_run, env)
        if said and self._hushed(match, env):
            print(f"  Athena (sans le dire, vous regardez une vidéo) : {said}")
        else:
            self.say(said, match.lang)
        if str(match.command.builtin).startswith(("fs_", "file_")):
            self.followup_until = time.monotonic() + self.cfg["followup_seconds"]
        return "executed"

    @staticmethod
    def _hushed(match: Match, env: context.Context) -> bool:
        """Pendant une vidéo, on ne parle pas par-dessus pour confirmer ce qui se voit ou s'entend déjà."""
        return ("watching" in env.activity and not fileops.STATUS["failed"] and not fileops.pending()
                and match.command.id.startswith(("media.", "video.", "audio.", "window.", "page.", "stream.")))

    def _forward(self, text: str) -> str:
        """« envoie ça à Thibaut », « copie … et envoie le message à Thibaut » : préparer la sélection pour lui."""
        found = FORWARD.search(text) or GARBLED_SEND.search(text)
        if not found:
            return text
        head, what, name = text[:found.start("send")], found.groupdict().get("what"), windows.without_place(found["name"].strip())
        if found.re is FORWARD and what in (None, "le message", "un message") and not COPIED.search(head):
            return text   # « envoie le message » sans rien avoir copié : un autre sens
        for book, order in SELECTION_BOOKS:
            known, rest = windows.split_contact(name, self.cfg.get(book) or {})
            if known and not rest:
                # « puis » : ce qui suit est une demande à part, pas la suite du texte
                return re.sub(r"\bet\s*$", "puis ", head) + order.format(name)
        return text

    def _attachments(self, text: str) -> str:
        """« envoie le fichier X à Thibaut » : une extension dit comment le joindre."""
        text = _SUBFOLDER.sub(lambda m: m[1] + _INTO.sub(" dedans ", _IN_EXPLORER.sub("", m[2])), attach.pronoun(text))
        for rewrite in REWRITES:
            if (new := rewrite(text, self.cfg)) != text:
                return new
        return text

    def _complete(self, text: str, match: Match) -> Match:
        if match.command.id != "window.close" or not COMPLETELY.search(text) or "apps.quit" not in self.registry:
            return match
        return Match(self.registry["apps.quit"], match.lang, match.slots, match.score, match.phrase)

    def _button_said(self, texts: dict[str, str], env: context.Context) -> Match | None:
        """« génère le flash info du jour » : aucune commande, mais la page a un bouton « Générer le flash du jour »."""
        app = env.active_app
        if not env.page or "page.click" not in self.registry or not (browser.named(app) or app in situation.APPS["terminal"]):
            return None
        verb = lambda w: re.sub(r"(?:er|ez|es|e|r)$", "", w) if len(w) >= 4 else w
        content = lambda t: [w for w in tokenize(t)[1] if w not in STOP and not self._is_wake(w)]
        def parts(words: list[str]) -> tuple[str, list[str]]:
            """(verbe, reste) ; « joue », « écouter », « lance »… disent la même chose, même à la suite."""
            n = next((i for i, w in enumerate(words) if w not in PLAY_VERBS), len(words))
            return ("play", words[n:]) if n else (verb(words[0]) if words else "", words[1:])

        for lang, text in texts.items():
            did, said = parts(content(text))
            for item in env.page:
                does, label = parts(content(item["label"]))
                # le même verbe d'abord, puis tous les mots du bouton ; un seul mot en trop (« info »)
                if item["kind"] == "" and label and did == does and len(said) - len(label) <= 1 \
                        and set(label) <= set(said):
                    return Match(self.registry["page.click"], lang, {"what": item["label"]}, 1.0, "clique sur {what}")
        return None

    def _note(self, text: str, match: Match) -> None:
        value = next((v for v in match.slots.values() if isinstance(v, str)), "")
        self.previous = correction.Request(text, self.head_verb(match.phrase), value)
        self.previous_at = time.monotonic()
        if match.command.id in SEARCHES:
            self.searched_at = self.previous_at

    @staticmethod
    def _opened_browser(m: Match) -> str | None:
        """Navigateur que cette commande vient de lancer ("" : celui par défaut), sinon None."""
        if m.command.builtin == "browser":
            return ""
        return browser.named(str(m.slots.get("app", ""))) if m.command.builtin == "app_open" else None

    def _run_plan(self, plan: list[Match], fresh: context.Context | None = None, waited: bool = False) -> str:
        """Exécute les commandes dans l'ordre, en relevant le contexte avant chacune (la précédente l'a pu changer)."""
        print(f"  {len(plan)} commandes : " + " puis ".join(m.command.id for m in plan))
        said, just_opened = [], ""
        for i, m in enumerate(plan):
            if m.delay and not (waited and i == 0):
                if self.dry_run:
                    print(f"  [dry-run] attente de {m.delay} s")
                else:   # sans bloquer l'écoute : la suite reprendra seule
                    self._later(plan[i:], m.delay)
                    said.append(f"Dans {m.delay} secondes" if m.lang == "fr" else f"In {m.delay} seconds")
                    break
            env = fresh if fresh and i == 0 else context.gather(self.cfg, self.registry)
            env.kinds = m.kinds
            env.just_opened = just_opened          # « ouvre brave et youtube » : youtube dans Brave
            env.page_next = i + 1 < len(plan) and str(plan[i + 1].command.builtin).startswith("page_")
            print(f"  {env.summary()}")
            print(f"  -> {m.command.id} {m.slots} (score {m.score}, « {m.phrase} »)")
            # la phrase entière, pour que « je parlais de … » refasse la même chose avec un autre nom
            self._note(SLOT_RE.sub(lambda s: str(m.slots.get(s[1], "")), m.phrase), m)
            said.append(execute(m, self.cfg, self.dry_run, env))
            if fileops.pending():   # une question attend sa réponse : la suite attendra
                self.queued = plan[i + 1:]
                break
            if fileops.STATUS["failed"]:   # « ouvre-le » viserait un autre fichier
                break
            opened = self._opened_browser(m)
            just_opened = opened or just_opened
            if i + 1 < len(plan) and not self.dry_run and (situation.after(m) or m.command.builtin == "page_click"
                    or m.command.id == "browser.tab.goto"):   # ou un onglet dans la page, et son lecteur
                time.sleep(float(self.cfg.get("step_settle", 1.5)))   # la page ou la fenêtre suivante se charge
            if opened is not None and i + 1 < len(plan) and not self.dry_run:
                context.wait_browser(self.cfg, opened)   # sa fenêtre doit exister avant la suite
        self.followup_until = time.monotonic() + self.cfg["followup_seconds"]
        self.say(". ".join(t for t in said if t), plan[-1].lang)
        return "executed"
