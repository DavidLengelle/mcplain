"""Computes facts about code that may depend on each other in a loop, each one once, whatever the size of the file"""

from collections.abc import Callable

from mcplain.adapters.report import OUTSIDE, SERVER, Origin

MAX_ROUNDS = 8
MAX_DEPTH = 40


class Settling:
    """Class that keeps the origin of each node, and starts again while a loop still changes one of them"""

    def __init__(self) -> None:
        """Start without any fact"""

        self.known: dict[tuple[str, int], Origin] = {}
        self._guesses: dict[tuple[str, int], Origin] = {}
        self._round: dict[tuple[str, int], Origin] = {}
        self._running: set[tuple[str, int]] = set()
        self._looped = False
        self._changed = False

    def get(self, key: tuple[str, int], compute: Callable[[], Origin]) -> Origin:
        """Return a fact, computed once; a fact that depends on itself is computed again until nothing changes"""

        found = self.known.get(key)
        if found is not None:
            return found
        if self._running:
            return self._visit(key, compute)
        self._guesses.clear()
        for _ in range(MAX_ROUNDS):
            self._round.clear()
            self._looped = False
            self._changed = False
            found = self._visit(key, compute)
            if not self._looped or not self._changed:
                self.known.update(self._round)
                return found
        for seen in self._round:
            self.known[seen] = SERVER
        return SERVER

    def _visit(self, key: tuple[str, int], compute: Callable[[], Origin]) -> Origin:
        """Compute a fact once in this round, or return the guess of the last round when it depends on itself"""

        if key in self._round:
            return self._round[key]
        if key in self._running:
            self._looped = True
            return self._guesses.get(key, OUTSIDE)
        if len(self._running) > MAX_DEPTH:
            return SERVER
        self._running.add(key)
        try:
            found = compute().join(self._guesses.get(key, OUTSIDE))
        finally:
            self._running.discard(key)
        if found != self._guesses.get(key, OUTSIDE):
            self._guesses[key] = found
            self._changed = True
        self._round[key] = found
        return found
