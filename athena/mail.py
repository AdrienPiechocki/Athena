"""Mails : préparer un brouillon prérempli, et ne l'envoyer qu'après confirmation.

« envoie un mail à Thibaut objet réunion message on se voit demain », « écris un mail de bonne année à Thibaut ».
Le destinataire doit être CONNU (`emails` dans config.yaml) : on n'écrit jamais à une adresse devinée.
"""
from __future__ import annotations

import re
from urllib.parse import quote

from .windows import _elide, split_contact

PROTON = "https://mail.proton.me/u/0/inbox/#mailto={mailto}"   # même adresse que « messagerie par défaut » de Proton
_SUBJECT = re.compile(r"(?:^|\s+)(?:(?:avec|en|with)\s+)?(?:pour\s+)?(?:objet|sujet|subject)\s+", re.I)
_BODY = re.compile(r"\s+(?:(?:et\s+)?(?:message|texte|body)|qui dit|disant|saying)\s+", re.I)
_SAYS = re.compile(r"\s*\b(?:qui dit|disant|saying)\b\s*", re.I)   # annonce le texte même sans objet


# « prépare un NOUVEAU mail POUR maman » : le mot qui précède le destinataire n'en fait pas partie
_NEW = re.compile(r"^(?:(?:nouveau|nouvel|new)\s+)?(?:(?:mail|courriel|email)\s+)?(?:(?:pour|à|a|to|for)\s+)?(?=\S)", re.I)


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def parse(spoken: str, emails: dict[str, str]) -> tuple[str, str, str]:
    """(adresse, objet, texte) ; adresse vide si le contact n'est pas connu."""
    subject, extra = "", ""
    if re.match(r"(?:nouveau|nouvel|new)\b", spoken, re.I):
        spoken = _NEW.sub("", spoken)
    head, *rest = _SUBJECT.split(spoken, maxsplit=1)
    if rest:
        subject, *body = _BODY.split(rest[0], maxsplit=1)
        extra = body[0] if body else ""
        # « … objet vacances à Thibaut » : le contact était à la fin
        if not split_contact(head, emails)[0]:
            address, left = split_contact(extra or subject, emails)
            if address:
                extra, subject = (left, subject) if extra else ("", left)
                head = next((name for name, a in emails.items() if a == address), head)
    else:
        head, *body = _SAYS.split(head, maxsplit=1)
        extra = body[0] if body else ""
    address, text = split_contact(head, emails)
    text = " ".join(t for t in (text, extra) if t)
    return address, _capital(_elide(subject.strip())), _capital(_elide(text.strip()))


def draft_url(address: str, subject: str, body: str, template: str = PROTON) -> str:
    """Adresse qui ouvre le brouillon. `template: mailto` : la messagerie par défaut du système."""
    query = "&".join(f"{k}={quote(v, safe='')}" for k, v in (("subject", subject), ("body", body)) if v)
    mailto = f"mailto:{quote(address, safe='@.+-_')}" + (f"?{query}" if query else "")
    return mailto if template == "mailto" else template.replace("{mailto}", quote(mailto, safe=""))
