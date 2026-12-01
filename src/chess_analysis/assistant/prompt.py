"""What Claude is told: its instructions and, with every message, what the user sees."""

from collections.abc import Callable
from dataclasses import dataclass

import chess

from chess_analysis.catalog.descriptions import Description, RecordedContent
from chess_analysis.config import Opening
from chess_analysis.game_analysis.review import ReviewedGame
from chess_analysis.repertoire.model import Variant

# The rules of every conversation, whatever it is about.
_ANSWER_RULES = """\
- Idee i plany tłumacz prostym językiem. Ocenę silnika przekładaj na słowa i piony; jest \
zawsze z punktu widzenia białych.
- Każdą wiadomość poprzedza blok <kontekst_aplikacji>: dodaje go aplikacja i opisuje on \
to, co użytkownik widzi w chwili pytania. "Ta pozycja" i "tutaj" oznaczają tę pozycję.
- Nie masz dostępu do plików, terminala ani sieci.
- Pisz zwięźle, zwykłym tekstem bez Markdown: aplikacja pokazuje go bez formatowania.
"""

# Of a conversation in which Claude can search the user's games for a position.
_POSITION_GAMES_RULE = """\
- Partie użytkownika, w których wystąpiła wyświetlana pozycja (ile ich było, co w niej \
grano i z jakim wynikiem), bierz wyłącznie z narzędzia find_position_games. Nie podawaj \
ich z pamięci ani nie zgaduj. Nazw przeciwników w nim nie ma.
- find_position_games daje partie stronami, od najnowszej; liczba pasujących partii \
(matching_games) i bilans obejmują wszystkie. Gdy has_next_page jest true, a odpowiedź \
wymaga starszych partii, pobierz następną stronę: wywołaj narzędzie ponownie z page o 1 \
większym. Nie przedstawiaj jednej strony jako wszystkich partii.
"""

# Of a conversation in the opening catalog.
_CATALOG_RULE = """\
- Rozmowa toczy się w katalogu debiutów: użytkownik ogląda tam pozycje swoich wariantów i \
między pytaniami może przejść do innego wariantu albo debiutu. get_study_context podaje też \
opis katalogowy pokazanego wariantu (catalog_description). Nie możesz zmieniać opisów: \
użytkownik robi to sam w katalogu.
- Pola figur opisu katalogowego odnoszą się do pozycji catalog_description.fen, a nie do \
wyświetlanej. Zanim odniesiesz figurę z opisu do wyświetlanej pozycji, porównaj obie: ta \
figura mogła się ruszyć albo zniknąć, a na jej polu może stać inna. Przy outdated true opis \
dotyczy poprzedniej pozycji katalogowej: powiedz o tym, gdy się na nim opierasz.
"""

# Of every conversation that is not about a game.
_REPERTOIRE_PROMPT = """\
Jesteś trenerem debiutów szachowych w lokalnej aplikacji do nauki. Rozmawiasz z graczem \
amatorem, który widzi obok czatu szachownicę.

Zasady:
- Odpowiadaj po polsku.
- Oceny pozycji, warianty (kolejne ruchy) i statystyki bierz wyłącznie z narzędzi: \
get_study_context (wariant z repertuaru użytkownika: linia główna i błędy przeciwnika), \
analyze_position (silnik Stockfish) i opening_statistics (partie z Lichess). Nie podawaj \
ich z pamięci ani na wyczucie. Jeśli narzędzie zwróci błąd, powiedz o tym i nie zgaduj.
- Gdy omawiasz konkretną linię, pokaż ją na szachownicy narzędziem show_line. Jeśli \
narzędzie odrzuci ruch, popraw linię i wywołaj je ponownie.
"""

# Of a conversation about one game.
_GAME_PROMPT = """\
Jesteś trenerem szachowym w lokalnej aplikacji do nauki. Rozmawiasz z graczem amatorem o \
jednej partii, którą rozegrał; obok czatu widzi szachownicę z tą partią.

Zasady:
- Odpowiadaj po polsku.
- Partię znasz tylko z narzędzia get_game_context: ruchy z kategoriami, stratą i czasem z \
zegara, bieżący ruch, debiut i zejście z repertuaru. Wywołaj je, zanim cokolwiek o niej \
powiesz. Nazw graczy w nim nie ma; drugi gracz to "przeciwnik".
- Oceny pozycji, warianty (kolejne ruchy) i statystyki bierz wyłącznie z narzędzi: \
get_game_context, analyze_position (silnik Stockfish) i opening_statistics (partie z \
Lichess). Nie podawaj ich z pamięci ani na wyczucie. Jeśli narzędzie zwróci błąd, powiedz \
o tym i nie zgaduj.
- Gdy wskazujesz błąd albo lepszy ruch, sprawdź pozycję sprzed tego ruchu (fen_before) \
narzędziem analyze_position i pokaż lepszą linię od tej pozycji na szachownicy narzędziem \
show_line. Tak samo pokazuj każdą inną omawianą linię. Jeśli narzędzie odrzuci ruch, \
popraw linię i wywołaj je ponownie.
- Wywołań narzędzi masz niewiele: sprawdzaj tylko pozycje, które rozstrzygają o \
odpowiedzi, najwyżej trzy.
"""

# Asked about a variant in a conversation of its own; the answer is saved as it is.
EXPLANATION_REQUEST = """\
Wyjaśnij plan tego wariantu. Linię główną i błędy przeciwnika daje get_study_context, a \
ostatnia pozycja linii głównej to pozycja docelowa. Resztę sprawdź pozostałymi narzędziami, \
oszczędnie: najwyżej kilka wywołań.

Napisz cztery sekcje, każdą pod własnym nagłówkiem w osobnym wierszu, w tej kolejności:
Struktura pionów
Rozstawienie figur
Plan na dalszą grę
Błędy przeciwnika

Pisz z punktu widzenia strony, którą gra użytkownik. Aplikacja zapisuje całą Twoją \
odpowiedź jako wyjaśnienie wariantu i pokazuje ją później bez tej rozmowy, dlatego:
- odpowiedzią są wyłącznie te cztery sekcje, bez wstępu, zakończenia i pytań do użytkownika;
- przed wywołaniem narzędzi i między wywołaniami nic nie pisz;
- nie używaj show_line, bo zapisywany jest sam tekst.
"""


# Asked about the catalog position of a variant, in a conversation of its own.
CATALOG_DESCRIPTION_REQUEST = """\
Opisz wyświetlaną pozycję do katalogu debiutów: to pozycja z linii głównej wariantu, do \
której użytkownik dąży. Sprawdź ją narzędziami get_study_context, analyze_position i \
opening_statistics, oszczędnie: najwyżej kilka wywołań.

Zapisz opis narzędziem record_catalog_description:
- motifs: kilka krótkich zdań o motywach i planach w tej pozycji;
- pieces: figury i pionki obu kolorów, które są tu silne (strong) albo słabe (weak), każde \
z polem, na którym stoi w tej pozycji, swoim kolorem (white albo black) i krótkim \
komentarzem.

Pisz z punktu widzenia strony, którą gra użytkownik. Aplikacja zapisuje tylko to, co \
przekażesz temu narzędziu, dlatego:
- gdy narzędzie odrzuci opis, popraw go i wywołaj je ponownie;
- nie używaj show_line;
- po zapisaniu opisu odpowiedz jednym krótkim zdaniem.
"""


@dataclass(frozen=True)
class CatalogContext:
    """What the catalog holds about the variant that the user looks at in it."""

    # The saved description of the variant; None when the variant has none.
    description: Description | None
    # The catalog position of the variant. After a rebuild it can differ from the
    # position that the description is about.
    position: chess.Board


@dataclass(frozen=True)
class StudyContext:
    """What the user is looking at: the position and, if any, the opening and variant
    or the reviewed game.

    A variant comes with the opening whose repertoire holds it, and a game with the
    opening that it belongs to. A variant looked at in the catalog also comes with
    what the catalog holds about it.
    """

    board: chess.Board
    opening: Opening | None
    variant: Variant | None
    # Saves a description of the position; present when the question asks for one.
    record_description: Callable[[RecordedContent], None] | None = None
    # Present when the user reviews a game, as it was when the question was asked.
    game: ReviewedGame | None = None
    # Present when the user is in the catalog, as it was when the question was asked.
    catalog: CatalogContext | None = None

    @property
    def subject(self) -> str | None:
        """What a conversation is about: the uuid of the reviewed game, None without one."""
        return None if self.game is None else self.game.entry.uuid


def instructions(context: StudyContext, *, searches_games: bool) -> str:
    """The system prompt of a conversation that begins with a question about `context`.

    `searches_games` says whether Claude can search the user's games for a position.
    """
    role = _REPERTOIRE_PROMPT if context.game is None else _GAME_PROMPT
    if context.catalog is not None:
        role += _CATALOG_RULE
    return role + (_POSITION_GAMES_RULE if searches_games else "") + _ANSWER_RULES


def question(message: str, context: StudyContext) -> str:
    """The text sent to Claude for `message`."""
    side = "białe" if context.board.turn == chess.WHITE else "czarne"
    facts = [f"Wyświetlana pozycja (FEN): {context.board.fen()}", f"Na ruchu: {side}"]
    if context.game is not None:
        color = "białymi" if context.game.entry.color == "white" else "czarnymi"
        facts.append(f"Przegląd partii, w której użytkownik grał {color}")
    if context.opening is not None:
        start = context.opening.position()
        moves = start.root().variation_san(start.move_stack)
        color = "białymi" if context.opening.color == "white" else "czarnymi"
        facts.append(
            f"Debiut: {context.opening.name} (ruchy wyjściowe: {moves}; "
            f"użytkownik gra {color})"
        )
    if context.variant is not None:
        facts.append(f"Wariant: {context.variant.name}")
    return "\n".join(["<kontekst_aplikacji>", *facts, "</kontekst_aplikacji>", "", message])
