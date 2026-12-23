"""Names of one file and the ranges where each one is visible, found quickly even in a bundle"""

from bisect import bisect_right
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum

from tree_sitter import Node


class BindingKind(StrEnum):
    """Class that lists the ways a name receives its value"""

    VALUE = "value"
    PART = "part"
    PARAMETER = "parameter"
    FUNCTION = "function"
    CLASS = "class"
    IMPORT = "import"
    OUTSIDE = "outside"


@dataclass(frozen=True)
class Binding:
    """Class that holds one way a name receives its value, and the range where the name is visible"""

    start: int
    end: int
    kind: BindingKind
    node: Node | None = None
    key: str | None = None


@dataclass
class _Ranges:
    """Class that holds the ranges where one name is declared, sorted, with the range around each"""

    starts: list[int]
    scopes: list[tuple[int, int]]
    outer: list[int]
    items: list[list[Binding]]


class Names:
    """Class that finds how a name receives its value in the innermost scope that holds an offset"""

    def __init__(self) -> None:
        """Start without any name"""

        self._bindings: dict[str, dict[tuple[int, int], list[Binding]]] = {}
        self._sorted: dict[str, _Ranges] = {}

    def add(self, name: str, binding: Binding) -> None:
        """Record one way a name receives its value"""

        self._bindings.setdefault(name, {}).setdefault((binding.start, binding.end), []).append(binding)
        self._sorted.pop(name, None)

    def all(self) -> Iterator[tuple[str, Binding]]:
        """Yield every name with each way it receives its value"""

        for name, scopes in self._bindings.items():
            for items in scopes.values():
                for item in items:
                    yield name, item

    def within(self, name: str, start: int, end: int) -> list[Binding]:
        """Return the ways a name receives its value in one exact range"""

        return self._bindings.get(name, {}).get((start, end), [])

    def _index(self, name: str) -> _Ranges:
        """Sort the ranges of a name once, outer ranges first, and link each to the range around it"""

        found = self._sorted.get(name)
        if found is not None:
            return found
        scopes = sorted(self._bindings.get(name, {}), key=lambda scope: (scope[0], -scope[1]))
        outer: list[int] = []
        stack: list[int] = []
        for index, (start, _) in enumerate(scopes):
            while stack and scopes[stack[-1]][1] <= start:
                stack.pop()
            around = -1
            if stack:
                around = stack[-1]
            outer.append(around)
            stack.append(index)
        items = [self._bindings[name][scope] for scope in scopes]
        found = _Ranges([start for start, _ in scopes], scopes, outer, items)
        self._sorted[name] = found
        return found

    def at(self, name: str, offset: int) -> list[Binding]:
        """Return every way a name receives its value in the innermost scope that holds an offset"""

        if name not in self._bindings:
            return []
        ranges = self._index(name)
        index = bisect_right(ranges.starts, offset) - 1
        while index >= 0:
            if offset < ranges.scopes[index][1]:
                return ranges.items[index]
            index = ranges.outer[index]
        return []
