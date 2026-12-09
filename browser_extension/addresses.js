// Closed grammars shared by the scripts of the extension. The game page grammar is the
// one from section 5.1 of the finished game import specification (the application checks it
// the same way); the path of a game in progress is from section 5.2 of the game preparation one.
const addresses = (() => {
  const N = String.raw`[1-9][0-9]{0,19}`;
  const gamePage = new RegExp(
    String.raw`^https://www\.chess\.com/(?:(?:game/live|live/game|game)/${N}` +
      String.raw`|analysis/game/live/${N}(?:/(?:review|analysis))?)/?(?:[?#]\S*)?$`
  );
  const gameInProgressPath = new RegExp(String.raw`^/game/(?:live/)?(${N})/?$`);
  const appAddress = /^http:\/\/(?:127\.0\.0\.1|localhost):([1-9][0-9]{0,4})$/;

  return {
    STORAGE_KEY: "appAddress",
    isGamePage: (url) => typeof url === "string" && gamePage.test(url),
    // The number of the game, or null for the path of another page.
    gameInProgressNumber: (path) => gameInProgressPath.exec(path)?.[1] ?? null,
    isAppAddress: (value) => {
      if (typeof value !== "string") return false;
      const match = appAddress.exec(value);
      return match !== null && Number(match[1]) <= 65535;
    },
  };
})();
