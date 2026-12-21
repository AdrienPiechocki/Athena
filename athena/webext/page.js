// Exécuté dans la page : trouve ce qui est désigné (find), puis clique dessus (click).
var athenaPage = (function () {
  // Listes de messageries et de sites courants ; à défaut, la plus grande série d'éléments semblables.
  const KNOWN = {
    mail: ['[data-shortcut-target="item-container"]', '[data-testid^="message-item"]',   // Proton Mail
           'tr.zA',                                                                     // Gmail
           '[role="option"][data-convid]',                                              // Outlook
           '#messagelist tbody tr',                                                     // Roundcube
           '.mail-message-list [role="listitem"]', '.envelope'],                        // Nextcloud Mail
    result: ['article[data-testid="result"] h2 a', '#search a h3', '#b_results h2 a', '.mw-search-result-heading a'],
    video: ['ytd-rich-item-renderer a#video-title-link', 'ytd-video-renderer a#video-title',
            'yt-lockup-view-model h3 a', 'a#video-title', 'a[data-a-target="preview-card-image-link"]'],
    file: ['[data-cy-files-list-row-name-link]', '.files-list__row-name-link'],   // Nextcloud Fichiers
    article: ['main article', 'article'],
    link: ['main a[href]', 'a[href]'],
    button: ['button', '[role="button"]', 'input[type="submit"]', 'input[type="button"]'],
  };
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

  function known(kind) {
    for (const selector of KNOWN[kind] || []) {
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
        const rows = group.filter((e) => visible(e) && e.innerText.trim().length > 3 &&
          (e.matches(CLICKABLE) || e.querySelector(CLICKABLE) || getComputedStyle(e).cursor === "pointer"));
        if (rows.length < 2) continue;
        const area = rows.reduce((s, e) => s + e.getBoundingClientRect().width * e.getBoundingClientRect().height, 0);
        if (area * Math.min(rows.length, 10) > score) { score = area * Math.min(rows.length, 10); best = rows; }
      }
    }
    return ordered(best);
  }

  const label = (e) => (e.getAttribute("aria-label") || e.innerText || e.value || e.title || e.alt || "")
    .replace(/\s+/g, " ").trim();

  // les lignes de texte d'un élément, sans celles des boutons qu'il contient (« Ajouter aux Favoris »)
  function lines(e) {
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

  function click() {
    let e = window.athenaTarget;
    if (!e || !e.isConnected) return {error: "gone"};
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

  function labels() {
    const rows = known("mail").length ? known("mail") : repeated();
    const buttons = ordered(document.querySelectorAll(KNOWN.button.join(",")));
    // d'une ligne de mail, la première ligne de texte : l'expéditeur, sans le sujet qui noierait les noms
    const first = (e) => (lines(e)[0] || "").slice(0, 60);
    return {ok: true, labels: [...new Set([...rows.slice(0, 40), ...buttons.slice(0, 15)].map(first))]};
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
    else if (req.to === "bottom") box.scrollTop = box.scrollHeight;
    else box.scrollTop += req.to === "up" ? -step : step;
    return {ok: true};
  }

  return (req) => ({find, click, scroll, labels, play}[req.action])(req);
})();
