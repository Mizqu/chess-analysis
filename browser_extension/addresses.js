// Closed grammars shared by the popup and the options page. The game page grammar is the
// one from section 5.1 of the specification (the application checks it the same way).
const addresses = (() => {
  const N = String.raw`[1-9][0-9]{0,19}`;
  const gamePage = new RegExp(
    String.raw`^https://www\.chess\.com/(?:(?:game/live|live/game|game)/${N}` +
      String.raw`|analysis/game/live/${N}(?:/(?:review|analysis))?)/?(?:[?#]\S*)?$`
  );
  const appAddress = /^http:\/\/(?:127\.0\.0\.1|localhost):([1-9][0-9]{0,4})$/;

  return {
    STORAGE_KEY: "appAddress",
    isGamePage: (url) => typeof url === "string" && gamePage.test(url),
    isAppAddress: (value) => {
      if (typeof value !== "string") return false;
      const match = appAddress.exec(value);
      return match !== null && Number(match[1]) <= 65535;
    },
  };
})();
