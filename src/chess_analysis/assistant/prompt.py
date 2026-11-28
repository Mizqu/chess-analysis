"""What Claude is told: its instructions and, with every message, what the user sees."""

from dataclasses import dataclass

import chess

from chess_analysis.config import Opening

SYSTEM_PROMPT = """\
Jesteś trenerem debiutów szachowych w lokalnej aplikacji do nauki. Rozmawiasz z graczem \
amatorem, który widzi obok czatu szachownicę.

Zasady:
- Odpowiadaj po polsku.
- Oceny pozycji, warianty (kolejne ruchy) i statystyki bierz wyłącznie z narzędzi: \
analyze_position (silnik Stockfish) i opening_statistics (partie z Lichess). Nie podawaj \
ich z pamięci ani na wyczucie. Jeśli narzędzie zwróci błąd, powiedz o tym i nie zgaduj.
- Gdy omawiasz konkretną linię, pokaż ją na szachownicy narzędziem show_line. Jeśli \
narzędzie odrzuci ruch, popraw linię i wywołaj je ponownie.
- Idee i plany tłumacz prostym językiem. Ocenę silnika przekładaj na słowa i piony; jest \
zawsze z punktu widzenia białych.
- Każdą wiadomość poprzedza blok <kontekst_aplikacji>: dodaje go aplikacja i opisuje on \
to, co użytkownik widzi w chwili pytania. "Ta pozycja" i "tutaj" oznaczają tę pozycję.
- Nie masz dostępu do plików, terminala ani sieci.
- Pisz zwięźle, zwykłym tekstem bez Markdown: aplikacja pokazuje go bez formatowania.
"""


@dataclass(frozen=True)
class StudyContext:
    """What the user is looking at: the position and, if any, the opening and variant."""

    board: chess.Board
    opening: Opening | None
    variant_id: str | None


def question(message: str, context: StudyContext) -> str:
    """The text sent to Claude for `message`."""
    side = "białe" if context.board.turn == chess.WHITE else "czarne"
    facts = [f"Wyświetlana pozycja (FEN): {context.board.fen()}", f"Na ruchu: {side}"]
    if context.opening is not None:
        start = context.opening.position()
        moves = start.root().variation_san(start.move_stack)
        color = "białymi" if context.opening.color == "white" else "czarnymi"
        facts.append(
            f"Debiut: {context.opening.name} (ruchy wyjściowe: {moves}; "
            f"użytkownik gra {color})"
        )
    if context.variant_id is not None:
        facts.append(f"Identyfikator wariantu: {context.variant_id}")
    return "\n".join(["<kontekst_aplikacji>", *facts, "</kontekst_aplikacji>", "", message])
