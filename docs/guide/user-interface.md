# User interface

The interface is in Polish; labels are quoted here as they appear on screen, with an English gloss.

## Sections and layout

At the top are the sections `Repertuar` (Repertoire), `Partie` (Games) and `Katalog` (Catalog); the selected one is in the address (`#repertoire`, `#games`, `#catalog`), so reloading the page returns to it. `Partie` is the list of games from chess.com (described in [Game collection](game-collection.md)) and the [game review](game-review.md), and `Katalog` is a cheat sheet with positions of the variations (described in [Catalog](catalog.md)). In Repertuar, on the left are the openings, the variations and the chat, in the middle the board, the move buttons and the variation plan, on the right the analysis, my move and the tabs `Ruchy` (Moves), `Błędy przeciwnika` (Opponent mistakes) and `Co grają ludzie` (What people play) with a legend of the move categories (after practice the legend is under `Kategorie ruchów` (Move categories) in its card). The layout works from a width of 1280 px.

## Theme

The look is the "Klub szachowy" (Chess club) theme: all colours, shadows, textures and the font are defined by CSS variables in `src/chess_analysis/web/static/theme.css`, and the other stylesheets only use them (tests enforce this, together with WCAG AA text contrast). A second theme is a second set of values. The symbols and colours of the move categories are the `move-category` classes from `move_categories.css`.

## Where each part is described

- Openings, variation, board, move table, my move and variation plan: [Repertoire](repertoire.md#study-page)
- Analysis: [Live analysis](live-analysis.md#on-the-board)
- Move categories: [Move categories](move-categories.md#on-the-board)
- Saved lines and checkpoint: [Saved lines](saved-lines.md#recording)
- Chat: [Chat with Claude](chat.md#on-the-study-page)
- Your games from this position: [Position search](position-search.md#card-next-to-the-board)
- Practice: [Practice](practice.md)
