// Relais entre Athena (hôte « athena_web ») et l'onglet affiché. Rien n'est envoyé sans demande d'Athena.
let port = null;

function connect() {
  port = browser.runtime.connectNative("athena_web");
  port.onMessage.addListener(handle);
  port.onDisconnect.addListener(() => { port = null; setTimeout(connect, 5000); });
}

// L'onglet demandé : même adresse, sinon même titre (sans compteur de non-lus), sinon le seul du même site
// (l'adresse et le titre enregistrés par Firefox peuvent dater de quelques secondes).
async function activate(req) {
  const tabs = await browser.tabs.query({});
  const bare = (t) => (t || "").replace(/^\s*\(\d+\+?\)\s*/, "");
  const host = (u) => { try { return new URL(u).host; } catch (e) { return ""; } };
  const only = (list) => (list.length === 1 ? list[0] : null);
  const tab = tabs.find((t) => t.url === req.url) || tabs.find((t) => bare(t.title) === bare(req.tab)) ||
              (host(req.url) && only(tabs.filter((t) => host(t.url) === host(req.url))));
  if (!tab) return {error: "none"};
  await browser.tabs.update(tab.id, {active: true});
  await browser.windows.update(tab.windowId, {focused: true});
  return {ok: true};
}

// L'onglet affiché, sinon ceux du site demandé (ou de Twitch et YouTube) : son de l'onglet puis du lecteur.
async function unmute(req, active) {
  const sites = req.site ? [req.site] : ["twitch", "youtube"];
  const host = (t) => { try { return new URL(t.url).host; } catch (e) { return ""; } };
  const others = (await browser.tabs.query({})).filter((t) => sites.some((s) => host(t).includes(s)));
  const shown = !req.site || host(active).includes(req.site);
  for (const tab of [...(shown ? [active] : []), ...others]) {
    try {
      await browser.tabs.update(tab.id, {muted: false});
      await browser.tabs.executeScript(tab.id, {file: "page.js"});
      const [result] = await browser.tabs.executeScript(tab.id, {code: 'athenaPage({action: "unmute"})'});
      if (result && result.ok) return result;
    } catch (e) { /* page interdite ou onglet déchargé : le suivant */ }
  }
  return {error: "none"};
}

// Couper ou rétablir le son d'UN onglet. Le système, lui, retient « muet » pour tout Firefox.
async function sound(req) {
  const tabs = await browser.tabs.query({});
  const bare = (t) => (t || "").replace(/^\s*\(\d+\+?\)\s*/, "");
  const named = (t) => !req.words.length || req.words.some((w) => `${t.title} ${t.url}`.toLowerCase().includes(w));
  const hits = req.mute ? tabs.filter((t) => bare(t.title) === bare(req.tab))
                        : tabs.filter((t) => t.mutedInfo && t.mutedInfo.muted && named(t));
  for (const t of hits) await browser.tabs.update(t.id, {muted: req.mute});
  return hits.length ? {ok: true} : {error: "none"};
}

// Extensions compagnes (nommées par Athena) : elles ajoutent des repères de sites et des actions que celle-ci
// ne connaît pas. Absente ou muette : on continue sans.
const PAGE_ACTIONS = ["find", "click", "point", "focus", "scroll", "labels", "play", "video", "unmute", "search",
                      "state", "texts", "select", "items", "pick",
                      "selectall", "replace"];

async function ask(id, message) {
  try { return await browser.runtime.sendMessage(id, message); } catch (e) { return null; }
}

async function companionSelectors(ids) {
  const all = {};
  for (const id of ids) {
    for (const [kind, list] of Object.entries(await ask(id, {action: "selectors"}) || {})) {
      all[kind] = [...(all[kind] || []), ...list];
    }
  }
  return all;
}

async function delegate(req) {
  for (const id of req.companions || []) {
    const reply = await ask(id, req);
    if (reply && reply.error !== "unsupported") return reply;
  }
  return {error: "unsupported"};
}

async function handle(req) {
  let reply;
  try {
    const win = await browser.windows.getLastFocused({populate: false});
    const [tab] = await browser.tabs.query({active: true, windowId: win.id});
    if (req.action === "activate") {
      reply = await activate(req);
    } else if (req.action === "navigate" && /^https?:/.test(req.url)) {
      await browser.tabs.update(tab.id, {url: req.url});
      reply = {ok: true};
    } else if (req.action === "sound") {
      reply = await sound(req);
    } else if (req.action === "unmute") {
      reply = await unmute(req, tab);
    } else if (req.action === "back") {
      await browser.tabs.goBack(tab.id);
      reply = {ok: true};
    } else if (!PAGE_ACTIONS.includes(req.action)) {
      reply = await delegate(req);
    } else {
      req.selectors = await companionSelectors(req.companions || []);
      await browser.tabs.executeScript(tab.id, {file: "page.js"});
      const [result] = await browser.tabs.executeScript(tab.id, {code: `athenaPage(${JSON.stringify(req)})`});
      reply = result || {error: "page"};
    }
    reply.focused = win.focused;
    reply.title = tab.title;
  } catch (e) {
    reply = {error: "page", detail: String(e)};   // pages internes (about:, addons.mozilla.org) : interdites
  }
  if (port) port.postMessage({id: req.id, reply});
}

connect();
