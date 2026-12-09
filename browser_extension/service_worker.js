// Sends each report of the content script, the moves of the game in progress, to the
// application (game preparation specification 4.1, point 3). It works on that event alone,
// shows nothing, and neither retries nor keeps a report: the next one carries the whole list.
importScripts("addresses.js");

async function send({ number, moves }) {
  const stored = await chrome.storage.local.get(addresses.STORAGE_KEY);
  const appAddress = stored[addresses.STORAGE_KEY];
  if (!addresses.isAppAddress(appAddress)) return;
  try {
    await fetch(`${appAddress}/api/games/in-progress`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ number, moves }),
    });
  } catch {
    // The application is not running.
  }
}

chrome.runtime.onMessage.addListener((report) => {
  send(report);
});
