// Content script: sends the moves of a standard game that the user is playing now to the
// service worker, whenever they change (game preparation specification 4.1, 5.2).
//
// The only place that depends on how chess.com's page looks. Outside the move list it only
// asks whether certain elements of the game tab are there. It writes nothing into the page
// and never copies an element of it (`cloneNode` once emptied chess.com's move list).
(() => {
  const SIDEBAR = "#board-layout-sidebar";
  const GAME_TAB = `${SIDEBAR} [data-tab="game"].tabs-active`;
  // chess.com gives this button to a finished game and to one that is only watched.
  const CLOSE_BUTTON = "button.tabs-close";
  // Variants have `game-type-*` icons and correspondence games `game-time-daily`.
  const LIVE_STANDARD_ICON = ["hyper", "bullet", "blitz", "rapid", "classic"]
    .map((kind) => `svg[data-glyph="game-time-${kind}"]`)
    .join(", ");
  const MOVE_LIST = `${SIDEBAR} wc-simple-move-list`;
  const PLY = ".main-line-ply";
  const PLY_TEXT = ".node-highlight-content";

  const SAN = /^(?:O-O(?:-O)?|[KQRBN][a-h]?[1-8]?x?[a-h][1-8]|(?:[a-h]x)?[a-h][1-8](?:=[QRBN])?)[+#]?$/;
  // The piece of a promotion is text in the language of the interface; these are the Polish ones.
  const POLISH_PIECES = { H: "Q", W: "R", G: "B", S: "N" };

  function only(selector) {
    const found = document.querySelectorAll(selector);
    return found.length === 1 ? found[0] : null;
  }

  function isOwnStandardGameBeingPlayed() {
    const tab = only(GAME_TAB);
    return tab !== null && tab.querySelector(CLOSE_BUTTON) === null && tab.querySelector(LIVE_STANDARD_ICON) !== null;
  }

  // A figurine is an element that names its piece; other elements add nothing.
  function sanOf(ply) {
    const text = ply.querySelector(PLY_TEXT);
    if (text === null) return null;
    const parts = Array.from(text.childNodes, (node) => {
      if (node.nodeType === Node.TEXT_NODE) return node.textContent.trim();
      return node.nodeType === Node.ELEMENT_NODE ? node.getAttribute("data-figurine") ?? "" : "";
    });
    const san = parts.join("").replace(/=([HWGS])/, (_, piece) => `=${POLISH_PIECES[piece]}`);
    return SAN.test(san) ? san : null;
  }

  // The whole list from the initial position, or null when any part of it cannot be read.
  function movesOnPage() {
    const list = only(MOVE_LIST);
    if (list === null) return null;
    const moves = Array.from(list.querySelectorAll(PLY), (ply, index) =>
      ply.getAttribute("data-node") === `0-${index}` ? sanOf(ply) : null
    );
    return moves.includes(null) ? null : moves;
  }

  function gameInProgress() {
    const number = addresses.gameInProgressNumber(location.pathname);
    if (number === null || !isOwnStandardGameBeingPlayed()) return null;
    const moves = movesOnPage();
    // A list without a move gives the application nothing to prepare.
    return moves === null || moves.length === 0 ? null : { number, moves };
  }

  // The last report given to the service worker, so that each change of the list is one.
  let sent = "";

  function report() {
    const game = gameInProgress();
    if (game === null) return;
    const key = JSON.stringify(game);
    if (key === sent) return;
    sent = key;
    // Nothing is retried: the next change carries the whole list. The call throws in a page
    // that outlived a reload of the extension.
    try {
      chrome.runtime.sendMessage(game).catch(() => {});
    } catch {
      observer.disconnect();
    }
  }

  // The tabs and the list come after the page has loaded and are replaced while it lives.
  const observer = new MutationObserver(report);
  observer.observe(document.documentElement, {
    subtree: true,
    childList: true,
    characterData: true,
    attributes: true,
    attributeFilter: ["id", "class", "data-tab", "data-glyph", "data-node", "data-figurine"],
  });
  report();
})();
