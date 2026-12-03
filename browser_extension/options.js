const form = document.getElementById("form");
const input = document.getElementById("app-address");
const status = document.getElementById("status");

function show(text, isError) {
  status.textContent = text;
  status.className = isError ? "error" : "";
}

chrome.storage.local.get(addresses.STORAGE_KEY).then((stored) => {
  const saved = stored[addresses.STORAGE_KEY];
  if (typeof saved === "string") input.value = saved;
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const value = input.value.trim();
  if (!addresses.isAppAddress(value)) {
    show("Wpisz http://127.0.0.1:<port> albo http://localhost:<port>, bez ukośnika na końcu.", true);
    return;
  }
  await chrome.storage.local.set({ [addresses.STORAGE_KEY]: value });
  input.value = value;
  show("Zapisano.", false);
});
