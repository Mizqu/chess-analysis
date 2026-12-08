"""Tell whoever follows the collection what happens to it."""

import queue
import threading

from pydantic import BaseModel

from chess_analysis.chess_com import Accuracies
from chess_analysis.game_accuracy import GameAccuracy
from chess_analysis.game_collection.analyses import AnalysisState, ErrorCounts


class AnalysisProgress(BaseModel):
    """The data of an `analysis_progress` event."""

    uuid: str
    analysis_state: AnalysisState
    # Of the user's moves; null unless the state is "ready".
    error_counts: ErrorCounts | None
    # Of both sides; null unless the state is "ready".
    accuracy: GameAccuracy | None
    # As in the entry of the list, whatever the state.
    chess_com_accuracy: Accuracies | None
    # Null unless the state is "running".
    analysed_positions: int | None = None
    total_positions: int | None = None


class Subscription:
    """The events published since it was made, until `close`."""

    def __init__(self, feed: "GameFeed") -> None:
        self._feed = feed
        self._pending: queue.SimpleQueue[tuple[str, dict]] = queue.SimpleQueue()

    def deliver(self, name: str, data: dict) -> None:
        self._pending.put((name, data))

    def take(self) -> list[tuple[str, dict]]:
        """The events not taken yet, in the order they were published."""
        taken = []
        while not self._pending.empty():
            taken.append(self._pending.get())
        return taken

    def close(self) -> None:
        self._feed.unsubscribe(self)


class GameFeed:
    """Safe to share between threads; a subscription has one reader."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscriptions: set[Subscription] = set()

    def subscribe(self) -> Subscription:
        subscription = Subscription(self)
        with self._lock:
            self._subscriptions.add(subscription)
        return subscription

    def unsubscribe(self, subscription: Subscription) -> None:
        with self._lock:
            self._subscriptions.discard(subscription)

    def publish(self, name: str, data: dict) -> None:
        """Give the event, a name and JSON data, to every open subscription."""
        with self._lock:
            for subscription in self._subscriptions:
                subscription.deliver(name, data)
