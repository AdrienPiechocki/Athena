// Exécuté dans la page : trouve ce qui est désigné (find), puis clique dessus (click).
var athenaPage = (function () {
  // Listes de messageries et de sites courants ; à défaut, la plus grande série d'éléments semblables.
  const KNOWN = {
    mail: ['tr.zA',                                                                     // Gmail
           '[role="option"][data-convid]',                                              // Outlook
           '#messagelist tbody tr'],                                                    // Roundcube
    result: ['article[data-testid="result"] h2 a', '#search a h3', '#b_results h2 a', '.mw-search-result-heading a'],
    video: ['ytd-rich-item-renderer a#video-title-link', 'ytd-video-renderer a#video-title',
            'yt-lockup-view-model h3 a', 'a#video-title', 'a[data-a-target="preview-card-image-link"]'],
    file: [],
    article: ['main article', 'article'],
    link: ['main a[href]', 'a[href]'],
    button: ['button', '[role="button"]', 'input[type="submit"]', 'input[type="button"]'],
    field: ['textarea, [contenteditable]:not([contenteditable="false"]), [role="textbox"], [role="searchbox"], ' +
            'input:not([type]), input[type="text"], input[type="search"], input[type="email"], input[type="url"], ' +
            'input[type="tel"], input[type="number"], input[type="password"]'],
  };
  const FIELD = KNOWN.field[0];
  const CLICKABLE = 'a[href], button, [role="button"], [role="link"], [role="tab"], [role="menuitem"], ' +
                    '[role="option"], input[type="submit"], input[type="button"], summary, [onclick]';

  const norm = (s) => (s || "").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
    .split(/[^a-z0-9]+/).filter(Boolean);

  function visible(e) {
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 2 && r.height > 2 && s.visibility !== "hidden" && s.display !== "none" && s.opacity !== "0";
  }

  // ordre de lecture : de haut en bas, puis de gauche à droite
  function ordered(list) {
    return [...new Set(list)].filter(visible).sort((a, b) => {
      const x = a.getBoundingClientRect(), y = b.getBoundingClientRect();
      return Math.abs(x.top - y.top) > 5 ? x.top - y.top : x.left - y.left;
    });
  }

  // les repères d'autres sites, donnés par une extension compagnon : ils passent d'abord
  let extra = {};
  const selectors = (kind) => [...(extra[kind] || []), ...(KNOWN[kind] || [])];

  function known(kind) {
    for (const selector of selectors(kind)) {
      const found = ordered(document.querySelectorAll(selector));
      if (found.length) return found;
    }
    return [];
  }

  // La liste principale de la page : des frères de même balise, avec du texte et quelque chose à cliquer.
  function repeated() {
    let best = [], score = 0;
    for (const parent of document.querySelectorAll("body, body *")) {
      if (parent.children.length < 2 || parent.closest("nav, header, footer, aside, select")) continue;
      const groups = {};
      for (const c of parent.children) (groups[c.tagName] = groups[c.tagName] || []).push(c);
      for (const group of Object.values(groups)) {
        const rows = group.filter((e) => visible(e) && (e.innerText || "").trim().length > 3 &&
          (e.matches(CLICKABLE) || e.querySelector(CLICKABLE) || getComputedStyle(e).cursor === "pointer"));
        if (rows.length < 2) continue;
        const area = rows.reduce((s, e) => s + e.getBoundingClientRect().width * e.getBoundingClientRect().height, 0);
        if (area * Math.min(rows.length, 10) > score) { score = area * Math.min(rows.length, 10); best = rows; }
      }
    }
    return ordered(best);
  }

  const flat = (s) => String(s || "").replace(/\s+/g, " ").trim();
  const label = (e) => e.matches(FIELD) ? fieldName(e)
    : flat(e.getAttribute("aria-label") || e.innerText || e.value || e.title || e.alt);

  // Un champ de saisie se nomme par son étiquette, jamais par ce qui y est écrit.
  function fieldName(e) {
    const by = (e.getAttribute("aria-labelledby") || "").split(/\s+/)
      .map((id) => id && e.ownerDocument.getElementById(id)).filter(Boolean).map((x) => x.innerText).join(" ");
    const tag = [...(e.labels || [])].map((l) => l.innerText).join(" ");
    const hint = e.querySelector("[data-placeholder], [data-slate-placeholder]");   // éditeurs riches
    const named = flat(by) || flat(e.getAttribute("aria-label")) || flat(tag) || flat(e.getAttribute("placeholder")) ||
      flat(e.getAttribute("aria-placeholder") || e.getAttribute("data-placeholder") ||
           (hint && (hint.getAttribute("data-placeholder") || hint.innerText))) || flat(e.title);
    const search = e.type === "search" || e.getAttribute("role") === "searchbox" || e.name === "q";
    if (search) return /recherch|search/i.test(named) ? named : flat("Recherche " + named);
    return named || (e.type === "password" ? "Mot de passe" : "Champ de texte");
  }

  // une zone modifiable dans une autre : une seule saisie
  const nested = (e) => e.parentElement && e.parentElement.closest('[contenteditable]:not([contenteditable="false"])');

  // les lignes de texte d'un élément, sans celles des boutons qu'il contient (« Ajouter aux Favoris »)
  function lines(e) {
    if (e.matches(FIELD)) return [fieldName(e)];
    const all = (e.innerText || label(e)).split("\n").map((l) => l.trim()).filter(Boolean);
    const buttons = new Set([...e.querySelectorAll('button, [role="button"]')].flatMap((b) => (b.innerText || "").split("\n"))
      .map((l) => l.trim()));
    const own = all.filter((l) => !buttons.has(l));
    return own.length ? own : all;
  }

  // Tous les mots dits dans le texte ; le plus court gagne (« Répondre » avant « Répondre à tous »).
  function byText(words, list) {
    const hits = ordered(list).filter((e) => {
      const have = norm(label(e) + " " + (e.title || ""));
      return words.every((w) => have.some((h) => h === w || (w.length >= 4 && h.startsWith(w))));
    });
    return hits.sort((a, b) => label(a).length - label(b).length);
  }

  function find(req) {
    let list;
    if (req.words && req.words.length) {
      const scope = req.kind && req.kind !== "item" ? (known(req.kind).length ? known(req.kind) : repeated())
                                                    : document.querySelectorAll(CLICKABLE);
      list = byText(req.words, scope);
      if (!list.length && (!req.kind || req.kind === "item")) list = byText(req.words, repeated());
    } else {
      list = req.kind && req.kind !== "item" ? known(req.kind) : [];
      if (!list.length && req.kind !== "button" && req.kind !== "link") list = repeated();
    }
    const n = req.n || 1;
    const target = list[n < 0 ? list.length + n : n - 1];
    if (!target) return {error: "none", count: list.length};
    window.athenaTarget = target;
    return {ok: true, label: lines(target).join(" ").slice(0, 80), count: list.length};
  }

  // Où cliquer pour un vrai clic de souris : en pixels depuis le coin de la fenêtre (barres de Firefox comprises).
  function point() {
    const e = window.athenaTarget;
    if (!e || !e.isConnected) return {error: "gone"};
    e.scrollIntoView({block: "nearest"});
    const r = e.getClientRects()[0] || e.getBoundingClientRect(), d = devicePixelRatio;
    return {ok: true, x: (mozInnerScreenX - screenX + r.left + r.width / 2) * d,
            y: (mozInnerScreenY - screenY + r.top + r.height / 2) * d};
  }

  function focus() {   // à défaut de souris : la touche « menu » sur l'élément sélectionné
    const e = window.athenaTarget;
    if (!e || !e.isConnected) return {error: "gone"};
    if (!e.matches(CLICKABLE)) e.setAttribute("tabindex", "-1");
    e.focus();
    return {ok: true};
  }

  function click() {
    let e = window.athenaTarget;
    if (!e || !e.isConnected) return {error: "gone"};
    if (e.matches(FIELD)) {   // un champ : on y place le curseur
      e.scrollIntoView({block: "center"});
      e.click();
      e.focus();
      return {ok: true};
    }
    // une ligne de liste : son lien principal s'il y en a un, pas la case à cocher ni l'étoile
    if (!e.matches(CLICKABLE)) {
      const link = [...e.querySelectorAll("a[href]")].filter(visible).sort((a, b) => label(b).length - label(a).length)[0];
      if (link && label(link)) e = link;
    }
    e.scrollIntoView({block: "center"});
    const r = e.getBoundingClientRect();
    const at = {bubbles: true, cancelable: true, view: window, button: 0,
                clientX: r.left + r.width / 2, clientY: r.top + r.height / 2};
    for (const type of ["pointerdown", "mousedown", "pointerup", "mouseup"]) {
      e.dispatchEvent(new (type.startsWith("pointer") ? PointerEvent : MouseEvent)(type, at));
    }
    e.click();
    return {ok: true};
  }

  const isSearch = (e) => e.type === "search" || e.getAttribute("role") === "searchbox" || e.name === "q" ||
    /recherch|search|cherch/i.test(fieldName(e));

  // avant d'écrire dans une recherche : l'ancienne est sélectionnée, la frappe la remplace
  function selectall() {
    const e = window.athenaTarget;
    if (!e || !e.isConnected) return {error: "gone"};
    if (!e.matches(FIELD) || !isSearch(e)) return {ok: true};
    if (e.select) e.select();
    else e.ownerDocument.getSelection().selectAllChildren(e);
    return {ok: true};
  }

  // « remplace pokémon par minecraft », « retire minecraft » (new vide), « vide le champ » (old vide) : dans le champ où est le curseur, sinon une recherche, sinon un autre.
  function replace(req) {
    const fold = (c) => c.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
    const span = (text) => {   // [début, fin] dans le texte, sans tenir compte des accents ni de la casse
      let folded = "";
      const at = [];
      for (let i = 0; i < text.length; i++) {
        for (const c of fold(text[i])) { folded += c; at.push(i); }
      }
      if (!req.old) return text.trim() ? [0, text.length] : null;   // tout le champ
      const wanted = [...req.old].map(fold).join(""), found = folded.indexOf(wanted);
      if (found < 0) return null;
      let start = at[found], end = at[found + wanted.length - 1] + 1;
      if (!req.new) {   // en retirant un mot, l'espace qui l'accompagne
        if (text[end] === " ") end++;
        else if (text[start - 1] === " ") start--;
      }
      return [start, end];
    };
    const rank = (e) => (e === document.activeElement ? 0 : isSearch(e) ? 1 : 2);
    const only = req.picked ? [window.athenaTarget].filter((e) => e && e.matches(FIELD)) : null;
    const fields = (only || ordered(document.querySelectorAll(FIELD)))
      .filter((e) => e.type !== "password" && !e.disabled && !e.readOnly && !nested(e))
      .sort((a, b) => rank(a) - rank(b));
    for (const e of fields) {
      e.focus();
      if (typeof e.value === "string") {
        const hit = span(e.value);
        if (!hit) continue;
        const after = e.value.slice(0, hit[0]) + req.new + e.value.slice(hit[1]);
        try { e.setSelectionRange(...hit); } catch (_) {}   // interdit sur les champs e-mail et nombre
        if (e.selectionStart !== hit[0] || !document.execCommand("insertText", false, req.new) || e.value !== after) {
          const proto = e.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
          Object.getOwnPropertyDescriptor(proto, "value").set.call(e, after);
          e.dispatchEvent(new Event("input", {bubbles: true}));
        }
        return {ok: true};
      }
      if (!req.old) {
        if (!e.textContent.trim()) continue;
        e.ownerDocument.getSelection().selectAllChildren(e);
        e.ownerDocument.execCommand("delete");
        return {ok: true};
      }
      const walker = e.ownerDocument.createTreeWalker(e, NodeFilter.SHOW_TEXT);
      for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        const hit = span(node.data);
        if (!hit) continue;
        const range = e.ownerDocument.createRange(), selection = e.ownerDocument.getSelection();
        range.setStart(node, hit[0]);
        range.setEnd(node, hit[1]);
        selection.removeAllRanges();
        selection.addRange(range);
        e.ownerDocument.execCommand(req.new ? "insertText" : "delete", false, req.new);
        return {ok: true};
      }
    }
    return {error: "none"};
  }

  function labels() {
    const rows = known("mail").length ? known("mail") : repeated();
    const buttons = ordered(document.querySelectorAll(KNOWN.button.join(",")));
    // d'une ligne de mail, la première ligne de texte : l'expéditeur, sans le sujet qui noierait les noms
    const first = (e) => (lines(e)[0] || "").slice(0, 60);
    return {ok: true, labels: [...new Set([...rows.slice(0, 40), ...buttons.slice(0, 15)].map(first))]};
  }

  // La vidéo affichée (la plus grande) : on agit sur elle, ses boutons se masquent d'eux-mêmes.
  async function video(req) {
    // à l'écran pour de bon : une vidéo masquée (lecteur refermé, aperçu) ne compte pas
    const onScreen = (v) => {
      const r = v.getBoundingClientRect();
      return visible(v) && v.checkVisibility({opacityProperty: true, visibilityProperty: true}) &&
        r.right > 0 && r.bottom > 0 && r.left < innerWidth && r.top < innerHeight;
    };
    const all = [...document.querySelectorAll("video")].filter(onScreen)
      .sort((a, b) => b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight);
    let v = all.find((x) => !x.paused) || all[0];
    if (!v && (req.to != null || req.by != null)) {   // se déplacer dans un son : le lecteur n'a pas d'image
      const sounds = [...document.querySelectorAll("audio")].filter((a) => Number.isFinite(a.duration));
      v = sounds.find((a) => !a.paused) || sounds.find((a) => a.currentTime > 0) || sounds[0];
    }
    if (!v) return {error: "none"};
    if (req.pause) { all.forEach((x) => x.pause()); return {ok: true}; }
    if (req.to != null || req.by != null) {   // se déplacer, sans changer lecture / pause
      const at = req.to != null ? req.to : v.currentTime + req.by;
      v.currentTime = Math.max(0, Math.min(at, Number.isFinite(v.duration) ? v.duration : at));
      return {ok: true, at: Math.round(v.currentTime)};
    }
    if (v.paused) await v.play().catch(() => {});
    await new Promise((done) => setTimeout(done, 500));   // Firefox peut la remettre en pause aussitôt
    if (!v.paused) return {ok: true};
    if (!v.hasAttribute("tabindex")) v.tabIndex = -1;
    v.focus();   // Firefox refuse le son sans geste : Athena appuiera sur Espace
    return {error: "blocked", focused: document.activeElement === v};
  }

  // Rétablir le son coupé dans le lecteur (Twitch, YouTube) : le système n'en voit alors aucun flux.
  async function unmute() {
    const all = [...document.querySelectorAll("video, audio")].filter((m) => m.readyState > 0);
    if (!all.length) return {error: "none"};
    for (const m of all) {
      const playing = !m.paused;
      m.muted = false;
      if (m.volume === 0) m.volume = 0.5;
      if (playing && m.paused) await m.play().catch(() => {});
    }
    return {ok: true};
  }

  // Ce que vous faites dans la page : le curseur est-il dans un texte ? une vidéo occupe-t-elle l'écran ?
  function state() {
    let e = document.activeElement;
    try {   // l'éditeur d'un mail vit dans une iframe
      while (e && e.tagName === "IFRAME" && e.contentDocument) e = e.contentDocument.activeElement;
    } catch (_) {}
    const writing = !!e && (e.isContentEditable || e.tagName === "TEXTAREA" ||
      (e.tagName === "INPUT" && ["text", "search", "email", "url", "tel", "number", "password"].includes(e.type)));
    // grande et entamée : ni les vignettes animées d'une liste, ni une vidéo jamais lancée
    const watching = [...document.querySelectorAll("video")].some((v) => {
      const r = v.getBoundingClientRect();
      return visible(v) && r.width >= innerWidth * 0.4 && r.bottom > 0 && r.top < innerHeight &&
        v.currentTime > 0 && !v.ended && !(v.muted && v.loop);
    });
    return {ok: true, writing, watching};
  }

  // Les textes à l'écran, pour sélectionner un mot, une phrase ou un paragraphe (le choix est fait par Athena).
  function texts() {
    const found = [];
    let focused = document.activeElement;
    try {
      while (focused && focused.tagName === "IFRAME" && focused.contentDocument) focused = focused.contentDocument.activeElement;
    } catch (_) {}
    if (focused && (focused.tagName === "TEXTAREA" || (focused.tagName === "INPUT" && typeof focused.selectionStart === "number"))) {
      found.push({field: focused, text: focused.value, caret: focused.selectionStart, seen: true});
    } else {
      const scan = (doc, shown) => {
        const walker = doc.createTreeWalker(doc.body || doc.documentElement, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
        const selection = doc.getSelection(), view = doc.defaultView;
        let block = null, owner = null;
        for (let node = walker.nextNode(); node; node = walker.nextNode()) {
          if (node.nodeType === 1) {
            if (node.tagName === "BR" && block) block.text += "\n";
            if (node.tagName === "IFRAME") {
              try { if (node.contentDocument && visible(node)) scan(node.contentDocument, shown && onScreen(node, window)); } catch (_) {}
            }
            continue;
          }
          const parent = node.parentElement;
          if (!parent || /^(SCRIPT|STYLE|NOSCRIPT|TEXTAREA)$/.test(parent.tagName) ||
              !parent.checkVisibility({visibilityProperty: true, opacityProperty: true})) continue;   // menus fermés
          let box = parent;
          while (box.parentElement && view.getComputedStyle(box).display.startsWith("inline")) box = box.parentElement;
          if (box !== owner) {
            owner = box;
            block = {doc, parts: [], text: "", caret: null, seen: shown && onScreen(box, view),
                     para: !!box.closest("p, blockquote"), menu: !!box.closest("nav, header, footer, aside")};
            found.push(block);
          }
          if (selection.anchorNode === node) block.caret = block.text.length + selection.anchorOffset;
          block.parts.push({node, at: block.text.length});
          // les retours à la ligne du code source ne se voient pas
          block.text += view.getComputedStyle(parent).whiteSpace.startsWith("pre") ? node.data : node.data.replace(/[\n\r\t]/g, " ");
        }
      };
      scan(document, true);
    }
    window.athenaTexts = found.filter((b) => b.text.trim()).slice(0, 2000);
    return {ok: true, blocks: window.athenaTexts.map((b) => ({text: b.text.slice(0, 5000), caret: b.caret, seen: b.seen,
                                                        para: b.para, menu: b.menu}))};
  }

  function onScreen(e, view) {
    const r = e.getBoundingClientRect();
    return r.bottom > 0 && r.right > 0 && r.top < view.innerHeight && r.left < view.innerWidth;
  }

  function select(req) {
    const block = (window.athenaTexts || [])[req.block];
    if (!block) return {error: "gone"};
    if (block.field) {
      block.field.focus();
      block.field.setSelectionRange(req.start, req.end);
      return {ok: true, text: block.field.value.slice(req.start, req.end)};
    }
    const locate = (at) => {   // position dans le bloc -> (nœud de texte, position dans ce nœud)
      const part = block.parts.filter((p) => p.at <= at).pop();
      return [part.node, Math.min(at - part.at, part.node.data.length)];
    };
    if (!block.parts.every((p) => p.node.isConnected)) return {error: "gone"};
    const range = block.doc.createRange(), selection = block.doc.getSelection();
    range.setStart(...locate(req.start));
    range.setEnd(...locate(req.end));
    selection.removeAllRanges();
    selection.addRange(range);
    const element = range.startContainer.parentElement;
    element.scrollIntoView({block: "nearest"});
    return {ok: true, text: selection.toString()};
  }

  // La recherche du site : son champ, ou le bouton qui l'ouvre.
  async function search(req) {
    const OPEN = [...(extra.searchOpen || []), 'header button[aria-label*="earch"]',
                  'header button[aria-label*="echerch"]'].join(", ");
    const isSearch = (i) => i.type === "search" || i.getAttribute("role") === "searchbox" || i.name === "q" ||
      norm([i.placeholder, i.getAttribute("aria-label"), i.name, i.id].join(" "))
        .some((w) => /^(search|recherch|cherch|filtr)/.test(w));
    // un menu « Rechercher des contacts » n'est pas la recherche de la page
    const skip = (extra.searchSkip || []).join(", ");
    const people = (e) => (skip && e.closest(skip)) || norm(label(e) + " " + e.placeholder).includes("contacts");
    const fields = () => [...document.querySelectorAll("input, textarea")].filter((i) => !people(i))
      .filter((i) => !["password", "hidden", "checkbox", "radio", "email"].includes(i.type) && visible(i) && isSearch(i));
    const open = [...document.querySelectorAll(OPEN)].find((e) => visible(e) && !people(e));
    // la recherche globale d'abord : le champ d'un dossier ne filtre que ce dossier
    let field = !(req.global && open) && fields()[0];
    if (!field && open) {
      const before = new Set(fields());
      open.click();
      for (let n = 0; n < 30 && !field; n++) {
        await new Promise((done) => setTimeout(done, 100));
        const now = fields();
        field = now.find((i) => !before.has(i)) || now.find((i) => i.closest('[role="dialog"]')) || (n > 10 && now[0]);
      }
    }
    if (!field) return {error: "none"};
    field.focus();
    const proto = field.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value").set.call(field, req.query);   // vu aussi par Vue et React
    field.dispatchEvent(new Event("input", {bubbles: true}));
    if (field.form) field.form.requestSubmit();
    else for (const type of ["keydown", "keyup"])
      field.dispatchEvent(new KeyboardEvent(type, {key: "Enter", code: "Enter", keyCode: 13, bubbles: true}));
    return {ok: true};
  }

  // Pages à lecteur audio (radio, podcasts) : « mets la musique » vise leur bouton, pas le lecteur d'un autre onglet.
  async function play() {
    const audios = [...document.querySelectorAll("audio")];
    if (!audios.length) return {error: "none"};
    const playing = () => [...document.querySelectorAll("audio")].some((a) => !a.paused);
    if (playing()) return {ok: true};
    const button = ordered(document.querySelectorAll('button, [role="button"]'))
      .find((b) => ["lecture", "play", "ecouter", "lire"].includes(norm(label(b) + " " + b.title)[0]));
    if (button) button.click();
    else await audios[0].play().catch(() => {});
    for (let i = 0; i < 20 && !playing(); i++) await new Promise((done) => setTimeout(done, 100));
    if (playing()) return {ok: true};
    if (button) button.focus();   // Firefox refuse le son sans geste : Athena appuiera sur Entrée
    return {error: "blocked", focused: !!button && document.activeElement === button};
  }

  // Ce que la page montre et sur quoi on peut cliquer : Athena y rapproche ce qu'elle entend.
  function items() {
    const kinds = ["file", "mail", "result", "video"];
    const fields = [...document.querySelectorAll(FIELD)].filter((e) => !e.disabled && !nested(e));
    // les champs sont peu nombreux : toujours gardés, même sur une page très longue
    const others = ordered([...kinds.flatMap(known), ...document.querySelectorAll(CLICKABLE), ...repeated()])
      .filter((e) => !e.matches(FIELD));
    const list = ordered([...ordered(fields).slice(0, 50), ...others.slice(0, 350)]);
    window.athenaItems = list;
    return {ok: true, items: list.map((e, i) => ({
      i, kind: e.matches(FIELD) ? "field" : kinds.find((k) => selectors(k).some((s) => e.matches(s))) || "",
      label: lines(e).join(" ").slice(0, 120),
    })).filter((x) => x.label)};
  }

  function pick(req) {
    window.athenaTarget = (window.athenaItems || [])[req.i];
    return window.athenaTarget ? {ok: true} : {error: "gone"};
  }

  function scroll(req) {
    if (req.to === "none") return {ok: true};
    const tall = (e) => e.scrollHeight > e.clientHeight + 20 && /auto|scroll/.test(getComputedStyle(e).overflowY);
    let box = document.scrollingElement;
    if (box.scrollHeight <= box.clientHeight + 20) {   // application : la plus grande zone qui défile
      box = [...document.querySelectorAll("body *")].filter(tall)
        .sort((a, b) => b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight)[0] || box;
    }
    const step = box.clientHeight * 0.8;
    if (req.to === "top") box.scrollTop = 0;
    else if (req.to === "middle") box.scrollTop = (box.scrollHeight - box.clientHeight) / 2;
    else if (req.to === "bottom") box.scrollTop = box.scrollHeight;
    else box.scrollTop += req.to === "up" ? -step : step;
    return {ok: true};
  }

  return (req) => {
    extra = req.selectors || {};
    return ({find, click, point, focus, scroll, labels, play, video, unmute, search, state, texts, select, items, pick, selectall, replace}[req.action])(req);
  };
})();
