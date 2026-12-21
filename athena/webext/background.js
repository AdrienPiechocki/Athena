// Relais entre Athena (hôte « athena_web ») et l'onglet affiché. Rien n'est envoyé sans demande d'Athena.
let port = null;

function connect() {
  port = browser.runtime.connectNative("athena_web");
  port.onMessage.addListener(handle);
  port.onDisconnect.addListener(() => { port = null; setTimeout(connect, 5000); });
}

async function handle(req) {
  let reply;
  try {
    const win = await browser.windows.getLastFocused({populate: false});
    const [tab] = await browser.tabs.query({active: true, windowId: win.id});
    if (req.action === "back") {
      await browser.tabs.goBack(tab.id);
      reply = {ok: true};
    } else {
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
