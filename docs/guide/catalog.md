# Catalog

The `Katalog` (Catalog) section shows one opening at a time, chosen at the top ([games and catalog](../games-and-catalog-spec.md) specification (in Polish), section 4.14). An unbuilt opening has the `Zbuduj` (Build) button here. When, since the last build, a variation has collected enough of your games, above the cards stands `Przebuduj, aby dodać wariant X (N partii)` (Rebuild to add variation X (N games)) with the `Przebuduj` (Rebuild) button.

- **Variation card:** name, share, the `z Twoich partii` (from your games) marker, the number of your games and the record (wins-draws-losses), the moves to the [catalog position](#position-descriptions), a board with that position and its description. Strong pieces have a green outline with a `+` sign on the board, weak ones a dashed red outline with a `−` sign; the comment shows when you hover over the piece and is in the list next to the board.
- **Descriptions:** `Opisz pozycję` (Describe position) asks Claude to describe one variation, `Opisz wszystkie` (Describe all) describes the variations without a description one after another and stops at the first error. Claude's text is visible while it is written, and `Przerwij` (Stop) stops it (and the rest of the queue too). One description is written at a time; changing the section does not interrupt it, but reloading the page does. `Opisz od nowa` (Describe again) replaces the description; an edited or approved one only after confirmation.
- **Changes:** `Edytuj` (Edit) lets you change the texts of the motifs and comments, delete an entry and add a piece (occupied square and kind), then `Zapisz` (Save) or `Zapisz i zatwierdź` (Save and approve); `Zatwierdź` (Approve) approves the description unchanged. A description that `dotyczy poprzedniej pozycji` (refers to the previous position) has no outlines and accepts no new pieces.
- **On the board:** `Otwórz na szachownicy` (Open on board) shows the catalog position on the variation's main line, with live analysis, move categories, checkpoint and the opening's saved lines; the piece outlines are on the board while that position stands on it. You can play any moves and step through the line with the buttons and arrow keys; `Pozycja katalogowa` (Catalog position) returns to the catalog position, `Wróć do wariantu` (Back to variation) to where you left the line. Recording ends as in Repertuar, and `Pozycja katalogowa` keeps the line (from an earlier position of the main line it plays the line's moves, so they are recorded). `Wróć do katalogu` (Back to catalog) also ends recording.
- **Chat with Claude** to the left of the board concerns the opening, the variation and the displayed position, and works as in game review; Claude knows the position description but does not change it. There is one conversation for the whole catalog, separate from the conversations in Repertuar and about games: it persists after a change of variation and opening, closing the board and changing the section, and it is ended by `Nowa rozmowa` (New conversation) or by stopping the app (after reloading the page only new messages are visible, but Claude remembers the earlier ones). A line from an answer about the open variation goes onto the board immediately (it ends recording). A line about another variation waits in the conversation for a click, which opens that variation with this line, also from another opening; `Wróć do wariantu` then returns to that variation's catalog position.

## Variations and games

`GET /api/catalog/{id}` describes a built opening (unknown and unbuilt openings give 404, and an unreadable descriptions file 500):

| Field | Content |
|---|---|
| `opening_id`, `name`, `color` | the opening |
| `variants` | the repertoire variations: `id`, `name`, `share`, `from_own_games`, `games` (number of your games in the variation), `record` (`wins`, `draws`, `losses` from your side), `moves` (from the starting position to the catalog position), `fen` (the catalog position) and `description` (description as below, or `null`) |
| `rebuild_suggestions` | variations outside the repertoire with at least `catalog.min_own_games` games (`name`, `games`): a rebuild of the opening adds them |

A game belongs to a variation through the opening and the variation key saved in the collection; games without a key are not counted.

## Position descriptions

A variation's catalog position is the main-line position after the user's move number `catalog.position_move` (the move number in the game), and in a shorter line its last position. A catalog description is the motifs and the strong and weak pieces of both colours in this position.

| Request | Action |
|---|---|
| `POST /api/catalog/{id}/variants/{variant_id}/description` with `{"regenerate": false}` | Claude writes a description; the response is a stream of chat events |
| `PUT /api/catalog/{id}/variants/{variant_id}/description` with `{"motifs": [...], "pieces": [{"square": ..., "kind": ..., "note": ...}], "approved": false}` | saving the whole user version; answers with the description: `motifs`, `pieces`, `state`, `outdated` |

**Generation.** Each description is created in a separate conversation in which Claude has, besides the chat tools, also `record_catalog_description` (`motifs`, `pieces`: `square`, `color` = `white` or `black`, `kind` = `strong` or `weak`, `note`). Only this tool saves the description, and in full; the text of the answer is not saved. The tool rejects empty lists and texts, unknown fields, a nonexistent or repeated board square, a square with nothing on it, and a colour other than the colour of the piece on that square, and Claude gets the reason and can correct the description. Colours are not saved: they follow from the position the description refers to. An interrupted stream no longer saves anything; a description saved before the interruption or error remains. An answer without a saved description ends with an `error` event (`failed`, and `not_saved` when a valid description could not be saved).

When the variation already has a description, `false` does not ask Claude: a generated description gives just `done`, and an edited or approved one 409. `true` replaces the saved description, even an edited and approved one (this is the user's confirmation). A change made during generation is kept, and the stream ends with the `not_saved` error.

**User changes.** `state` is `generated` (from Claude), `edited` (changed) or `approved` (`approved: true`); saving without changes and without approval leaves `generated`. A piece comment may be empty, a motif may not. An invalid field gives 422, and a variation without a description 404. An unknown or unbuilt opening and an unknown variation give 404 for both requests.

Descriptions are saved in `data_dir/catalog`, separately for each opening, together with the position they refer to. When a rebuild changes the catalog position, the description stays with the previous position with `outdated: true` (pieces are checked against it) until a new generation. A file that cannot be read is not overwritten (500), and a file with an unknown `schema_version` stops the app from starting, giving the file's name.
