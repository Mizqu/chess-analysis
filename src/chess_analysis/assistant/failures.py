"""Why an answer failed, told to the user."""

from datetime import datetime
from typing import TYPE_CHECKING

from chess_analysis.assistant.events import AnswerFailed

# The application starts without loading the SDK, so this module does not load it.
if TYPE_CHECKING:
    from claude_agent_sdk import RateLimitInfo, ResultMessage

NOT_LOGGED_IN = "not_logged_in"

_LOGIN_ADVICE = "Uruchom `claude`, zaloguj się poleceniem /login i spróbuj ponownie."


class AssistantError(Exception):
    """The session with Claude Code cannot go on; `failure` is for the user."""

    def __init__(self, failure: AnswerFailed, details: str = "") -> None:
        super().__init__(details or failure.message)
        self.failure = failure


def not_logged_in() -> AnswerFailed:
    return AnswerFailed(
        NOT_LOGGED_IN,
        f"Claude Code nie jest zalogowany albo logowanie wygasło. {_LOGIN_ADVICE}",
    )


def not_subscription() -> AnswerFailed:
    return AnswerFailed(
        "not_subscription",
        "Claude Code nie używa logowania z subskrypcją Claude, więc aplikacja go nie "
        f"uruchamia. {_LOGIN_ADVICE}",
    )


def unexpected_permissions() -> AnswerFailed:
    return AnswerFailed(
        "unexpected_permissions",
        "Claude Code uruchomił się z innymi uprawnieniami niż ustawione przez aplikację, "
        "więc rozmowa została przerwana. Szczegóły są w logu aplikacji.",
    )


def silence() -> AnswerFailed:
    return AnswerFailed("timeout", "Claude przestał odpowiadać. Spróbuj ponownie.")


def ended_without_result() -> AnswerFailed:
    return AnswerFailed("failed", "Claude Code zakończył odpowiedź bez wyniku.")


def interrupted() -> AnswerFailed:
    return AnswerFailed("interrupted", "Odpowiedź została przerwana.")


def unavailable(error: Exception) -> AnswerFailed:
    return AnswerFailed(
        "unavailable",
        f"Nie można uruchomić Claude Code ({type(error).__name__}).",
    )


def broken(error: Exception) -> AnswerFailed:
    """The failure behind an exception from Claude Code or from handling its messages.

    Needs the SDK to be loadable.
    """
    from claude_agent_sdk import CLIConnectionError

    if isinstance(error, CLIConnectionError):
        return unavailable(error)
    return AnswerFailed(
        "failed", f"Rozmowa z Claude'em nie powiodła się ({type(error).__name__})."
    )


def failed_turn(
    result: "ResultMessage", error: str | None, limit: "RateLimitInfo | None"
) -> AnswerFailed:
    """The failure of a turn that ended with `result`.

    `error` is the error of the turn's assistant message, which can be a value that
    the SDK does not list, and `limit` the last reported state of the usage limits.
    """
    status = result.api_error_status
    if error == "authentication_failed":
        return not_logged_in()
    if error == "rate_limit":
        return _rate_limited(limit)
    if error == "server_error":
        if status is None:
            return AnswerFailed(
                "unreachable",
                "Brak połączenia z serwerem Claude. Sprawdź sieć i spróbuj ponownie.",
            )
        return AnswerFailed(
            "server_error",
            f"Serwer Claude zwrócił błąd {status}. Spróbuj ponownie później.",
        )
    if result.subtype == "error_max_turns":
        return AnswerFailed(
            "too_many_steps",
            "Claude potrzebował zbyt wielu kroków. Zadaj węższe pytanie.",
        )
    detail = "" if status is None else f" (status {status})"
    return AnswerFailed("failed", f"Zapytanie do Claude'a nie powiodło się{detail}.")


def _rate_limited(limit: "RateLimitInfo | None") -> AnswerFailed:
    # A short-lived 429 is reported without the type of a plan limit.
    if limit is not None and limit.status == "rejected" and limit.rate_limit_type:
        message = "Wyczerpany limit planu Claude."
        if limit.resets_at is not None:
            reset = datetime.fromtimestamp(limit.resets_at).strftime("%Y-%m-%d %H:%M")
            message += f" Odnowi się {reset}."
    else:
        message = "Claude chwilowo ogranicza liczbę zapytań. Spróbuj ponownie później."
    return AnswerFailed("rate_limited", message)
