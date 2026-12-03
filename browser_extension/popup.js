// Runs only when the popup is opened by a click on the icon. It reads the address of the
// active tab (activeTab) and sends at most one request to the application.
const message = document.getElementById("message");
const openOptions = document.getElementById("open-options");

function show(text, isError) {
  message.textContent = text;
  message.className = isError ? "error" : "";
}

function askForAddress() {
  show("Ustaw adres aplikacji", true);
  openOptions.hidden = false;
  openOptions.addEventListener("click", () => {
    chrome.runtime.openOptionsPage();
    window.close();
  });
}

async function openReview(appAddress, uuid) {
  const target = `${appAddress}/#games/${uuid}`;
  const [appTab] = await chrome.tabs.query({ url: `${appAddress}/*` });
  if (appTab) {
    await chrome.tabs.update(appTab.id, { url: target, active: true });
    await chrome.windows.update(appTab.windowId, { focused: true });
  } else {
    await chrome.tabs.create({ url: target });
  }
  window.close();
}

async function refusalText(response) {
  try {
    const body = await response.json();
    if (typeof body.detail === "string" && body.detail !== "") return body.detail;
  } catch {
    // The body is not JSON; the status below is all there is.
  }
  return `Aplikacja odmówiła (status ${response.status})`;
}

async function main() {
  const stored = await chrome.storage.local.get(addresses.STORAGE_KEY);
  const appAddress = stored[addresses.STORAGE_KEY];
  if (!addresses.isAppAddress(appAddress)) {
    askForAddress();
    return;
  }

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const gameUrl = tab && tab.url;
  if (!addresses.isGamePage(gameUrl)) {
    show("To nie jest strona partii chess.com", true);
    return;
  }

  show("Wysyłanie…", false);
  let response;
  try {
    response = await fetch(`${appAddress}/api/games/import`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: gameUrl }),
    });
  } catch {
    show(`Aplikacja nie odpowiada pod ${appAddress}`, true);
    return;
  }

  if (!response.ok) {
    show(await refusalText(response), true);
    return;
  }
  let uuid;
  try {
    uuid = (await response.json()).uuid;
  } catch {
    uuid = undefined;
  }
  if (typeof uuid !== "string" || uuid === "") {
    show("Aplikacja odpowiedziała w nieoczekiwanym kształcie", true);
    return;
  }
  await openReview(appAddress, uuid);
}

main().catch((error) => show(`Błąd rozszerzenia: ${error.message}`, true));
